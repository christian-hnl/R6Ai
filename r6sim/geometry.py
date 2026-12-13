"""Echte Geometrie für den Simulator: Sichtlinien und Laufwege.

Aus derselben Map-JSON wie der Blender-Blockout (r6sim/blockout.py) entstehen
Wandsegmente und Durchgänge. Damit gilt:
- Sicht und Schüsse nur entlang einer freien Linie (durch Türen, Fenster,
  zerstörte Wände), nie durch intakte Wände.
- Laufen von Raum zu Raum immer über den Durchgang (Tür, Fenster, Loch, Treppe, Luke).
"""
from __future__ import annotations

import math
import random

from .blockout import CELL, FLOOR_H, WIN_SILL, Builder


def _cross(ax, ay, bx, by, cx, cy):
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def segments_intersect(p, q, a, b) -> bool:
    d1 = _cross(a[0], a[1], b[0], b[1], p[0], p[1])
    d2 = _cross(a[0], a[1], b[0], b[1], q[0], q[1])
    d3 = _cross(p[0], p[1], q[0], q[1], a[0], a[1])
    d4 = _cross(p[0], p[1], q[0], q[1], b[0], b[1])
    return (d1 > 1e-9) != (d2 > 1e-9) and (d3 > 1e-9) != (d4 > 1e-9) and \
        abs(d1) > 1e-9 and abs(d2) > 1e-9


class MapGeometry:
    def __init__(self, data: dict):
        import copy
        data = copy.deepcopy(data)
        for r in data["rooms"]:
            r.setdefault("w", 8.0)
            r.setdefault("d", 8.0)
        b = Builder(data)
        b.build()
        self.portals = b.portals
        self.rooms = {r["id"]: r for r in data["rooms"]}
        # Wandsegmente pro Raum (eine Wand gehört zu beiden Räumen, die sie trennt)
        self.room_segs: dict[str, list] = {rid: [] for rid in self.rooms}
        for floor, segs in b.segs.items():
            for sg in segs:
                for rid in sg[6].split("|"):
                    if rid in self.room_segs:
                        self.room_segs[rid].append(sg)
        # Begehbare Zellen pro Raum (für Positionen im Raum)
        self.cells: dict[str, list] = {}
        for floor, g in b.grid.items():
            for (i, j), rid in g.items():
                self.cells.setdefault(rid, []).append(((i + 0.5) * CELL, (j + 0.5) * CELL))
        self._outdoor_cells(b)
        self._open_floor(b)
        # Raumfläche (für "steht im Raum") bleibt vollständig; begehbar sind nur Zellen ohne Möbel
        self.area = {rid: set(cs) for rid, cs in self.cells.items()}
        self._block_floor(b)
        self._block_props(data.get("props", []))
        self._inner: dict[str, list] = {}
        for rid, cs in self.cells.items():
            s = set(cs)
            inner = [c for c in cs if all((c[0] + dx, c[1] + dy) in s
                                          for dx, dy in ((CELL, 0), (-CELL, 0), (0, CELL), (0, -CELL)))]
            self._inner[rid] = inner or cs

    def _open_floor(self, b):
        """Dauerhaft offene Stellen im Boden (Treppenlöcher, Galerien): dort sieht man zwischen
        zwei Etagen hindurch. Luken zählen nicht, die sind zu, bis sie zerstört werden.
        open_floor[etage][(i, j)] = (oberer Raum, unterer Raum, Treppe oder None)"""
        stair_of = {}
        for (lo, hi), cs in b.stair_cells.items():
            p = self.portals.get(tuple(sorted((lo, hi))))
            if p and "low" in p:
                for c in cs:
                    stair_of[c, hi] = (p["low"], p["high"])
        self.open_floor: dict[int, dict] = {}
        for rid, cs in b.stair_holes.items():
            r = self.rooms.get(rid)
            if r is None or r.get("outside"):
                continue
            f = r["floor"]
            below = b.grid.get(f - 1, {})
            for c in cs - b.hatch_cells.get(rid, set()):
                low = below.get(c)
                if low is None:
                    continue
                self.open_floor.setdefault(f, {})[c] = (rid, low, stair_of.get((c, rid)))

    def open_floor_pairs(self) -> set:
        """Raumpaare (beide Richtungen), die sich durch eine Bodenöffnung sehen könnten: jeder Raum
        mit Durchgang zum Raum über bzw. unter dem Loch zählt mit. Grober Vorfilter für die Sim."""
        near: dict[str, set] = {}
        for k in self.portals:
            a, b = k[0], k[1]
            near.setdefault(a, {a}).add(b)
            near.setdefault(b, {b}).add(a)
        out = set()
        for cells in self.open_floor.values():
            for up, low, _ in set(cells.values()):
                for u in near.get(up, {up}):
                    for lo in near.get(low, {low}):
                        if u != lo:
                            out.add((u, lo))
                            out.add((lo, u))
        return out

    STAIR_HALF_W = 0.8

    def _stair_blocks(self, stair, pu, zu, pl, zl) -> bool:
        """Verdeckt der Treppenlauf unter dem Loch die Linie? Höhen relativ zur unteren Etage.
        Treppe als schräge Platte (0,45 m dick) von low (z=0) nach high (z=FLOOR_H)."""
        (lx, ly), (hx, hy) = stair
        ax, ay = hx - lx, hy - ly
        L2 = ax * ax + ay * ay or 1.0
        L = math.sqrt(L2)
        for k in range(1, 24):
            t = k / 24
            x, y = pu[0] + (pl[0] - pu[0]) * t, pu[1] + (pl[1] - pu[1]) * t
            z = zu + (zl - zu) * t
            sp = ((x - lx) * ax + (y - ly) * ay) / L2
            if not 0.0 <= sp <= 1.0:
                continue
            if abs((x - lx) * ay - (y - ly) * ax) / L > self.STAIR_HALF_W:
                continue
            top = sp * FLOOR_H
            if top - 0.45 < z < top - 0.02:
                return True
        return False

    def see_open_floor(self, p1, r1, f1, p2, r2, f2, destroyed, dest=None, h1=1.6, h2=1.6) -> bool:
        """Sicht zwischen zwei benachbarten Etagen durch ein Treppenloch oder eine Galerie."""
        if abs(f1 - f2) != 1:
            return False
        (pu, ru, hu, pl, rl, hl, fu) = ((p1, r1, h1, p2, r2, h2, f1) if f1 > f2 else
                                        (p2, r2, h2, p1, r1, h1, f2))
        cells = self.open_floor.get(fu)
        if not cells:
            return False
        zl = hl - FLOOR_H
        if hu <= zl:
            return False
        t = hu / (hu - zl)
        c = (pu[0] + (pl[0] - pu[0]) * t, pu[1] + (pl[1] - pu[1]) * t)
        hole = cells.get((math.floor(c[0] / CELL), math.floor(c[1] / CELL)))
        if hole is None:
            return False
        up, low, stair = hole
        if stair is not None:
            # nur durch die Öffnung über dem Lauf, nicht durch den Schlitz hinter dem Treppenkopf
            (lx, ly), (hx, hy) = stair
            ax, ay = hx - lx, hy - ly
            if ((c[0] - lx) * ax + (c[1] - ly) * ay) / (ax * ax + ay * ay or 1.0) > 1.0:
                return False
            if self._stair_blocks(stair, pu, hu + FLOOR_H, pl, hl):
                return False
        return self.clear(pu, ru, c, up, destroyed, (), dest, hu, 0.0) and             self.clear(c, low, pl, rl, destroyed, (), dest, FLOOR_H, hl)

    BODY_R = 0.3   # halbe Körperbreite: so weit bleibt man von Möbeln weg

    def _block_floor(self, b):
        """Begehbar ist nur, wo man stehen kann: nicht über dem Treppenloch, nicht im Treppenkörper oder
        unter der niedrigen Rampe, und draußen nur dort, wo das Gelände auf der Höhe des Außenbereichs
        liegt (nicht im Graben der Einfahrt, nicht über dem tieferen Hof der Außentreppe). Solche Zellen
        fallen aus den Laufwegen, und gerade Wegstücke dürfen sie nicht queren. Die Treppe selbst und
        die Rampe läuft die Sim auf ihrer Linie (r6sim/sim.py)."""
        self.nowalk: dict[int, set] = {f: set(cs) for f, cs in b.blocked.items()}
        self.ramps = {k: p["ramp"] for k, p in b.portals.items() if p.get("ramp")}
        for f in {r["floor"] for r in self.rooms.values() if r.get("outside") and r["floor"] <= 0}:
            lvl = f * FLOOR_H
            self.nowalk.setdefault(f, set()).update(c for c, z in b.ground_top.items() if abs(z - lvl) > 0.4)
        for rid, cs in self.cells.items():
            nw = self.nowalk.get(self.rooms[rid]["floor"])
            if not nw:
                continue
            keep = [c for c in cs if (math.floor(c[0] / CELL), math.floor(c[1] / CELL)) not in nw]
            if len(keep) >= 4:
                self.cells[rid] = keep
        # Abgeschnittene Reste (der Winkel unter dem hohen Teil einer Treppe, das Podest hinter dem Loch)
        # sind keine Ziele: begehbar bleibt je Innenraum das zusammenhängende Stück mit den Durchgängen.
        # Lässt sich ein Durchgang so nicht erreichen, ist die Map dort widersprüchlich: dann bleibt
        # alles begehbar, und nav_issues nennt den Raum (Test: für die mitgelieferten Maps leer).
        # Für die Standhöhe: Geländehöhe je Zelle (draußen steht man auf dem Gelände, nicht auf der Soll-Höhe
        # des Außenbereichs) und der Fuß jeder Treppe (die ersten Stufen betritt man auch von der Seite)
        self.ground = dict(b.ground_top)
        self.stair_feet: dict[str, list] = {}
        for p in b.portals.values():
            if p.get("kind") != "stairs" or p.get("ladder") or "low" not in p:
                continue
            (ax, ay), (bx, by) = p["low"], p["high"]
            run = math.hypot(bx - ax, by - ay)
            if run > 1e-6:
                self.stair_feet.setdefault(p["low_room"], []).append(
                    (ax, ay, (bx - ax) / run, (by - ay) / run, run, b.z(p["high_room"]) - b.z(p["low_room"])))
        # Fensterbrüstungen je Etage: in den Sichtlinien sind Fenster Lücken, für den Körper nicht
        self.sills: dict[int, list] = {}
        for bx in b.boxes:
            if bx["kind"] != "wall" or bx["props"].get("link_kind") != "window":
                continue
            top = bx["loc"][2] + bx["size"][2] / 2
            f = round((top - WIN_SILL) / FLOOR_H)
            if abs(top - WIN_SILL - f * FLOOR_H) > 0.05:
                continue        # das Stück über dem Fenster
            (cx, cy), (sx, sy) = bx["loc"][:2], bx["size"][:2]
            seg = (cx - sx / 2, cy, cx + sx / 2, cy) if sx >= sy else (cx, cy - sy / 2, cx, cy + sy / 2)
            self.sills.setdefault(f, []).append(seg + ("sill", None))
        self.nav_issues: list = []
        for rid, cs in self.cells.items():
            if self.rooms[rid].get("outside") or not cs:
                continue
            comps = self._components(cs)
            if len(comps) < 2:
                continue
            main = comps[0]
            ok = True
            for k, p in self.portals.items():
                if rid not in k[:2] or "x" not in p:
                    continue
                q = (p["x"], p["y"])
                if p.get("kind") == "stairs" and "low" in p:
                    q = p["low"] if p["low_room"] == rid else p["high"]
                near = min(cs, key=lambda c: (c[0] - q[0]) ** 2 + (c[1] - q[1]) ** 2)
                if (round(near[0], 3), round(near[1], 3)) not in main:
                    ok = False
                    self.nav_issues.append((rid, k))
            if ok:
                self.cells[rid] = [c for c in cs if (round(c[0], 3), round(c[1], 3)) in main]
            else:
                self.cells[rid] = list(self.area[rid])

    def wall_push(self, room: str, x: float, y: float, destroyed=(), keep: float = 0.22) -> tuple:
        """Körpermitte von Wänden und Fensterbrüstungen fernhalten: wer näher als keep an einer Wandlinie
        steht (Deckung suchen, Ecke schneiden, an der Wand arbeiten), rückt auf seine Raumseite heraus.
        Türen und offene Durchgänge sind Lücken, aufgesprengte Wände zählen nicht."""
        f = self.rooms[room]["floor"]
        cache = self.__dict__.setdefault("_wall_idx", {})
        idx = cache.get(f)
        if idx is None:
            idx = cache[f] = {}
            segs = set(self.sills.get(f, ()))
            for rid, r in self.rooms.items():
                if r["floor"] == f:
                    segs.update(sg[:6] for sg in self.room_segs.get(rid, ()))
            for sg in sorted(segs, key=lambda sg: sg[:4]):
                x0, y0, x1, y1 = sg[:4]
                for i in range(math.floor((min(x0, x1) - keep) / CELL), math.floor((max(x0, x1) + keep) / CELL) + 1):
                    for j in range(math.floor((min(y0, y1) - keep) / CELL), math.floor((max(y0, y1) + keep) / CELL) + 1):
                        idx.setdefault((i, j), []).append(sg)
        home = None
        for _ in range(2):
            segs = idx.get((math.floor(x / CELL), math.floor(y / CELL)))
            if not segs:
                break
            moved = False
            for x0, y0, x1, y1, kind, lk in segs:
                if kind == "soft_wall" and lk in destroyed:
                    continue
                dx, dy = x1 - x0, y1 - y0
                L2 = dx * dx + dy * dy
                t = 0.0 if L2 < 1e-9 else max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / L2))
                px, py = x0 + dx * t, y0 + dy * t
                d = math.hypot(x - px, y - py)
                if d >= keep - 1e-6:
                    continue
                if home is None:
                    c = ((math.floor(x / CELL) + 0.5) * CELL, (math.floor(y / CELL) + 0.5) * CELL)
                    ok = c in self.area.get(room, ()) or (self.rooms[room].get("outside") and c in self._path_cells(room))
                    # in der eigenen Zelle bleibt man auf seiner Seite; wer daneben geraten ist, rückt zum Raum
                    home = (x, y) if ok and d > 0.02 else c if ok else self.nearest_cell(room, (x, y))
                if 0.0 < t < 1.0:
                    # neben der Wand: senkrecht heraus, auf die eigene Seite
                    n = math.sqrt(L2)
                    nx, ny = -dy / n, dx / n
                    if (home[0] - px) * nx + (home[1] - py) * ny < 0:
                        nx, ny = -nx, -ny
                elif d > 0.02:
                    nx, ny = (x - px) / d, (y - py) / d        # am Wandende (Türpfosten, Ecke): radial weg
                else:
                    hd = math.hypot(home[0] - px, home[1] - py) or 1.0
                    nx, ny = (home[0] - px) / hd, (home[1] - py) / hd
                x, y = px + nx * keep, py + ny * keep
                moved = True
            if not moved:
                break
        return x, y

    @staticmethod
    def _components(cs) -> list:
        """Zusammenhängende Stücke einer Zellenmenge (über die Kanten), größtes zuerst."""
        left = {(round(c[0], 3), round(c[1], 3)) for c in cs}
        out = []
        while left:
            st = left.pop()
            seen, stack = {st}, [st]
            while stack:
                c = stack.pop()
                for dx, dy in ((CELL, 0), (-CELL, 0), (0, CELL), (0, -CELL)):
                    n = (round(c[0] + dx, 3), round(c[1] + dy, 3))
                    if n in left:
                        left.discard(n)
                        seen.add(n)
                        stack.append(n)
            out.append(seen)
        return sorted(out, key=len, reverse=True)

    def _crosses_nowalk(self, p, q, room: str) -> bool:
        """Führt die Strecke p-q über Zellen, auf denen man nicht stehen kann? Die Enden zählen nicht
        (ein Treppenende liegt genau an der Kante des Lochs)."""
        nw = self.nowalk.get(self.rooms[room]["floor"])
        if not nw:
            return False
        dx, dy = q[0] - p[0], q[1] - p[1]
        n = math.hypot(dx, dy)
        k = int(n / 0.2)
        for t in range(2, k - 1):
            u = t / k
            if (math.floor((p[0] + dx * u) / CELL), math.floor((p[1] + dy * u) / CELL)) in nw:
                return True
        return False

    def _block_props(self, props):
        """Möbel und Deckungsobjekte haben Kollision: Zellen unter dem Objekt (plus Körperbreite)
        sind nicht begehbar, und gerade Wegstücke dürfen das Objekt nicht schneiden. Zellen direkt
        an Durchgängen bleiben frei, damit kein Objekt eine Tür ganz versperrt."""
        self.prop_rects: dict[str, list] = {}
        for pr in props:
            room = pr["room"]
            x0, x1 = pr["x"] - pr["w"] / 2, pr["x"] + pr["w"] / 2
            y0, y1 = pr["y"] - pr["d"] / 2, pr["y"] + pr["d"] / 2
            self.prop_rects.setdefault(room, []).append((x0, y0, x1, y1))
            cs = self.cells.get(room)
            if not cs:
                continue
            r = self.BODY_R
            portal_pts = [(p["x"], p["y"]) for k, p in self.portals.items()
                          if room in k[:2] and "x" in p and p["kind"] not in ("hatch", "overlook")]
            keep = [c for c in cs
                    if not (x0 - r < c[0] < x1 + r and y0 - r < c[1] < y1 + r)
                    or any(math.dist(c, q) < 1.0 for q in portal_pts)]
            if len(keep) >= 4:
                self.cells[room] = keep

    def _hits_prop(self, p, q, room: str, r: float = 0.0) -> bool:
        for x0, y0, x1, y1 in self.prop_rects.get(room, ()):
            x0, y0, x1, y1 = x0 - r, y0 - r, x1 + r, y1 + r
            # Liang-Barsky: schneidet die Strecke p-q das Rechteck?
            dx, dy = q[0] - p[0], q[1] - p[1]
            t0, t1 = 0.0, 1.0
            ok = True
            for pp, qq in ((-dx, p[0] - x0), (dx, x1 - p[0]), (-dy, p[1] - y0), (dy, y1 - p[1])):
                if abs(pp) < 1e-12:
                    if qq < 0:
                        ok = False
                        break
                    continue
                t = qq / pp
                if pp < 0:
                    t0 = max(t0, t)
                else:
                    t1 = min(t1, t)
                if t0 > t1:
                    ok = False
                    break
            if ok:
                return True
        return False

    def _outdoor_cells(self, b):
        """Außenbereiche haben keine Zellen im Grundriss. Ohne Zellen liefen Bots draußen geradeaus
        zum nächsten Punkt, also auch quer durchs Haus. Darum: begehbar ist das Rechteck des
        Außenbereichs ohne die Zellen der Innenräume derselben Etage; die Außenwände zählen als
        Wände des Außenbereichs (Laufwege und Sicht)."""
        outs = [r for r in self.rooms.values() if r.get("outside")]
        if not outs:
            return
        segs_by_floor: dict[int, list] = {}
        for floor, segs in b.segs.items():
            segs_by_floor[floor] = [sg for sg in segs if "aussen" in sg[6].split("|")]
        for r in outs:
            fl = r["floor"]
            taken = b.grid.get(fl, {})
            i0, i1 = math.floor((r["x"] - r["w"] / 2) / CELL), math.ceil((r["x"] + r["w"] / 2) / CELL)
            j0, j1 = math.floor((r["y"] - r["d"] / 2) / CELL), math.ceil((r["y"] + r["d"] / 2) / CELL)
            cells = {(i, j) for i in range(i0, i1) for j in range(j0, j1) if (i, j) not in taken}
            # Durchgänge nach außen müssen erreichbar sein, auch wenn das Rechteck knapp davor endet
            for key, p in self.portals.items():
                if r["id"] not in key[:2] or p.get("floor") != fl or p["kind"] not in ("door", "window", "soft_wall", "open"):
                    continue
                pi, pj = math.floor(p["x"] / CELL), math.floor(p["y"] / CELL)
                for di in (-1, 0):
                    for dj in (-1, 0):
                        c = (pi + di if p["orient"] == "v" else pi, pj + dj if p["orient"] == "h" else pj)
                        if c not in taken:
                            # Streifen vom Durchgang bis ins Rechteck
                            ci, cj = c
                            while (ci, cj) not in cells and i0 - 40 < ci < i1 + 40 and j0 - 40 < cj < j1 + 40:
                                if (ci, cj) in taken:
                                    break
                                cells.add((ci, cj))
                                ci += (1 if ci < i0 else -1 if ci >= i1 else 0)
                                cj += (1 if cj < j0 else -1 if cj >= j1 else 0)
                                if i0 <= ci < i1 and j0 <= cj < j1:
                                    break
            if cells:
                self.cells[r["id"]] = [((i + 0.5) * CELL, (j + 0.5) * CELL) for i, j in sorted(cells)]
            self.room_segs[r["id"]] = list(segs_by_floor.get(fl, []))

    @classmethod
    def for_layout(cls, layout) -> "MapGeometry":
        g = getattr(layout, "_geometry", None)
        if g is None:
            g = cls(layout.raw)
            layout._geometry = g
        return g

    # ------------------------------------------------------------ Positionen
    def spot(self, room: str, rng: random.Random) -> tuple[float, float]:
        """Zufälliger Platz im Raum, nicht direkt an der Wand."""
        cs = self._inner.get(room)
        if cs:
            x, y = rng.choice(cs)
            return x + rng.uniform(-0.2, 0.2), y + rng.uniform(-0.2, 0.2)
        r = self.rooms[room]
        return (r["x"] + rng.uniform(-r["w"] / 3, r["w"] / 3), r["y"] + rng.uniform(-r["d"] / 3, r["d"] / 3))

    def inside(self, room: str, x: float, y: float) -> bool:
        cs = self.cells.get(room)
        if not cs:
            r = self.rooms[room]
            return abs(x - r["x"]) <= r["w"] / 2 and abs(y - r["y"]) <= r["d"] / 2
        i, j = math.floor(x / CELL), math.floor(y / CELL)
        return ((i + 0.5) * CELL, (j + 0.5) * CELL) in self.area.get(room, ())

    def waypoints(self, a: str, b: str) -> list[tuple[float, float]]:
        """Punkte, über die man von Raum a nach Raum b kommt (Tür, Treppenenden, Luke)."""
        p = self.portals.get(tuple(sorted((a, b))))
        if p is None:
            # ohne gebauten Durchgang (Leiter, offener Übergang): die Stelle, an der sich die beiden
            # Räume am nächsten kommen, nicht die Richtung zur Raummitte (das ließ Bots meterweit springen)
            return [self.closest(a, b)[0]]
        if p.get("ladder"):
            # Leiter: nur bis zum eigenen Ende, das Klettern selbst ist ein Übergang (r6sim/sim.py)
            return [p["low"]] if p["low_room"] == a else [p["high"]]
        if p["kind"] == "stairs":
            if p["low_room"] == a:
                return [p["low"], p["high"]]
            return [p["high"], p["low"]]
        return [(p["x"], p["y"])]

    def ladder_end(self, a: str, b: str):
        """Leiter zwischen a und b: (Fußpunkt in a, Ende in b), sonst None."""
        p = self.portals.get(tuple(sorted((a, b))))
        if not p or not p.get("ladder"):
            return None
        return (p["low"], p["high"]) if p["low_room"] == a else (p["high"], p["low"])

    def closest(self, a: str, b: str) -> tuple:
        """Begehbares Punktepaar (in a, in b) mit dem kleinsten Abstand im Grundriss."""
        cache = self.__dict__.setdefault("_closest", {})
        if (a, b) not in cache:
            ca, cb = self.cells.get(a), self.cells.get(b)
            if not ca or not cb:
                ra, rb = self.rooms[a], self.rooms[b]
                pa = self.nearest_cell(a, (rb["x"], rb["y"]))
                cache[(a, b)] = (pa, self.nearest_cell(b, pa))
            else:
                # erst grob (jede 3. Zelle), dann um den Treffer herum genau: reicht und bleibt schnell
                def best(xs, ys):
                    return min(((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2, p, q) for p in xs for q in ys)
                _, p0, q0 = best(ca[::3] or ca, cb[::3] or cb)
                na = [p for p in ca if abs(p[0] - p0[0]) + abs(p[1] - p0[1]) < 4.0]
                nb = [q for q in cb if abs(q[0] - q0[0]) + abs(q[1] - q0[1]) < 4.0]
                _, pa, pb = best(na, nb)
                cache[(a, b)] = (pa, pb)
            cache[(b, a)] = cache[(a, b)][::-1]
        return cache[(a, b)]

    # ------------------------------------------------------------ Laufen im Raum
    def nearest_cell(self, room: str, p) -> tuple:
        cs = self.cells.get(room)
        if not cs:
            return p
        i, j = math.floor(p[0] / CELL), math.floor(p[1] / CELL)
        c = ((i + 0.5) * CELL, (j + 0.5) * CELL)
        if c in self._cellset(room):
            return c
        return min(cs, key=lambda q: (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2)

    def inside_inner(self, room: str, x: float, y: float) -> bool:
        """Im Raum und mit Körperabstand zur Wand (nicht halb in der Wand stehen)."""
        cache = self.__dict__.setdefault("_innersets", {})
        if room not in cache:
            cache[room] = set(self._inner.get(room, ()))
        if not cache[room]:
            return self.inside(room, x, y)
        i, j = math.floor(x / CELL), math.floor(y / CELL)
        return ((i + 0.5) * CELL, (j + 0.5) * CELL) in cache[room]

    def _cellset(self, room: str) -> set:
        cache = self.__dict__.setdefault("_cellsets", {})
        if room not in cache:
            cache[room] = set(self.cells.get(room, ()))
        return cache[room]

    def route(self, room: str, p, q) -> list:
        """Weg innerhalb eines Raums von p nach q über die begehbaren Zellen, nie durch Wände
        (wichtig bei L-förmigen Räumen). Rückgabe: Zwischenpunkte, zuletzt q."""
        if room not in self.cells:
            return [q]
        a, b = self.nearest_cell(room, p), self.nearest_cell(room, q)
        here = self.inside(room, *p)
        if self.rooms[room].get("outside"):
            pc = self._path_cells(room)
            if math.dist(b, q) > 1.0:
                # Ziel liegt außerhalb des eigenen Außenbereichs (z. B. Fenster im Obergeschoss an einer
                # anderen Hausseite): draußen ums Haus herum, über die Zellen aller Außenbereiche
                b = min(pc, key=lambda c: (c[0] - q[0]) ** 2 + (c[1] - q[1]) ** 2)
            c = ((math.floor(p[0] / CELL) + 0.5) * CELL, (math.floor(p[1] / CELL) + 0.5) * CELL)
            if c in pc:
                a, here = c, True       # unterwegs ums Haus: von hier weiter, nicht erst zurück in den eigenen Bereich
        start = [] if here and math.dist(a, p) < 0.3 else [a]
        if self._clear_body(a, q, room) and self._clear_body(a, b, room):
            # geprüft ist die Linie ab der Zellenmitte: wer bis zu 0,3 m daneben steht, läuft sonst
            # knapp an der Ecke durch die Wand oder über die Kante des Treppenlochs
            if not start and not self._clear_body(p, q, room):
                start = [a]
            return start + [q]
        cache = self.__dict__.setdefault("_routes", {})
        key = (room, a, b)
        path = cache.get(key)
        if path is None:
            if len(cache) > 20000:
                cache.clear()      # vorher leeren: sonst fehlte der gerade berechnete Weg (KeyError in langen Läufen)
            path = cache[key] = self._grid_path(room, a, b)
        last = path[-1] if path else a
        if not start and path and not self._clear_body(p, path[0], room):
            start = [a]
        # das letzte Stück nur gehen, wenn es frei ist: nie geradeaus durch eine Wand zum Ziel
        if math.dist(last, q) < 1.0 or self._clear_body(last, q, room):
            return start + list(path) + [q]
        return start + list(path) if (start or path) else [a]

    def _path_cells(self, room: str) -> set:
        """Zellen für die Wegsuche: drinnen die des Raums, draußen die aller Außenbereiche der Etage
        (man läuft ums Haus, auch wenn der eigene Außenbereich dort endet)."""
        cache = self.__dict__.setdefault("_pathcells", {})
        if room not in cache:
            r = self.rooms[room]
            if r.get("outside"):
                rnd = lambda c: (round(c[0], 3), round(c[1], 3))
                cache[room] = {rnd(c) for o in self.rooms.values()
                               if o.get("outside") and o["floor"] == r["floor"] for c in self.cells.get(o["id"], ())}
                if r["floor"] <= 0:
                    # dazu das Gelände auf gleicher Höhe zwischen den Außenbereichen (deren Rechtecke
                    # schließen nicht überall ums Haus): sonst endet der Weg zu einem Fenster an der
                    # Hausseite ohne Außenbereich an der nächsten Ecke
                    lvl, nw = r["floor"] * FLOOR_H, self.nowalk.get(r["floor"], ())
                    cache[room] |= {rnd(((i + 0.5) * CELL, (j + 0.5) * CELL)) for (i, j), z in self.ground.items()
                                    if abs(z - lvl) <= 0.4 and (i, j) not in nw}
            else:
                cache[room] = {(round(c[0], 3), round(c[1], 3)) for c in self._cellset(room)}
        return cache[room]

    def _clear_body(self, p, q, room: str, r: float = 0.25) -> bool:
        """Freie Linie mit Körperbreite: auch links und rechts versetzt keine Wand."""
        dx, dy = q[0] - p[0], q[1] - p[1]
        n = math.hypot(dx, dy)
        if n < 1e-6:
            return True
        ox, oy = -dy / n * r, dx / n * r
        if self._hits_prop(p, q, room, r * 0.6) or self._crosses_nowalk(p, q, room):
            return False
        return all(self.clear((p[0] + k * ox, p[1] + k * oy), room, (q[0] + k * ox, q[1] + k * oy), room, set())
                   for k in (0, 1, -1))

    def _grid_path(self, room: str, a, b) -> list:
        import heapq
        S = self._path_cells(room)
        steps = [(CELL, 0, 1.0), (-CELL, 0, 1.0), (0, CELL, 1.0), (0, -CELL, 1.0),
                 (CELL, CELL, 1.414), (CELL, -CELL, 1.414), (-CELL, CELL, 1.414), (-CELL, -CELL, 1.414)]
        rnd = lambda c: (round(c[0], 3), round(c[1], 3))
        a, b = rnd(a), rnd(b)
        dist, prev, pq = {a: 0.0}, {}, [(0.0, a)]
        while pq:
            d, c = heapq.heappop(pq)
            if c == b:
                break
            if d > dist.get(c, 1e9):
                continue
            for dx, dy, w in steps:
                n = rnd((c[0] + dx, c[1] + dy))
                if n not in S:
                    continue
                if dx and dy and (rnd((c[0] + dx, c[1])) not in S or rnd((c[0], c[1] + dy)) not in S):
                    continue   # keine Ecken schneiden
                nd = d + w + math.hypot(n[0] - b[0], n[1] - b[1]) * 0   # Dijkstra
                if nd < dist.get(n, 1e9):
                    dist[n], prev[n] = nd, c
                    heapq.heappush(pq, (nd, n))
        if b not in dist:
            # nicht erreichbar: so nah heran wie möglich, statt geradeaus durch die Wand
            b = min(dist, key=lambda c: (c[0] - b[0]) ** 2 + (c[1] - b[1]) ** 2)
            if b == a:
                return []
        path = [b]
        while path[-1] != a:
            path.append(prev[path[-1]])
        path.reverse()
        # Punkte glätten: nur Knicke behalten, an denen man sonst durch eine Wand liefe
        out, i = [], 0
        while i < len(path) - 1:
            j = len(path) - 1
            while j > i + 1 and not self._clear_body(path[i], path[j], room):
                j -= 1
            out.append(path[j])
            i = j
        return out

    # ------------------------------------------------------------ Sicht
    def barricade_seg(self, key):
        """Barrikade quer über einer Tür/einem Fenster (blockiert Sicht, nicht Kugeln)."""
        p = self.portals.get(tuple(sorted(key)))
        if not p or p["kind"] not in ("door", "window"):
            return None
        h = 1.0
        if p["orient"] == "v":
            return (p["x"], p["y"] - h, p["x"], p["y"] + h)
        return (p["x"] - h, p["y"], p["x"] + h, p["y"])

    def clear(self, p1, r1: str, p2, r2: str, destroyed: set, blockers=(), dest=None,
              h1: float = 1.6, h2: float = 1.6) -> bool:
        """Freie Linie zwischen zwei Positionen (gleiche Etage). Intakte Wände blockieren.
        Fenster- und Türöffnungen sind Lücken in den Segmenten. Weiche Wände: mit `dest`
        (r6sim.destruction) nur durch ein echtes Loch auf der Linie (Augenhöhen h1, h2),
        ohne `dest` ist eine Wand in `destroyed` ganz offen."""
        segs = self.room_segs.get(r1, []) + (self.room_segs.get(r2, []) if r2 != r1 else [])
        for x0, y0, x1, y1, kind, lk, _ in segs:
            if kind == "soft_wall" and lk in destroyed:
                if dest is None or lk not in dest.walls:
                    continue
                if not segments_intersect(p1, p2, (x0, y0), (x1, y1)):
                    continue
                if dest.see_through(lk, p1, p2, h1, h2):
                    continue
                return False
            if segments_intersect(p1, p2, (x0, y0), (x1, y1)):
                return False
        for x0, y0, x1, y1 in blockers:
            if segments_intersect(p1, p2, (x0, y0), (x1, y1)):
                return False
        return True

    def los(self, p1, r1: str, f1: int, p2, r2: str, f2: int, destroyed: set, blockers=(), dest=None,
            h1: float = 1.6, h2: float = 1.6) -> bool:
        if f1 != f2 and dest is not None and abs(f1 - f2) == 1 and dest.floor_holes:
            # Vertikalspiel: durch ein Loch im Boden des oberen Raums
            (pu, ru, hu, pl, rl, hl, fu) = ((p1, r1, h1, p2, r2, h2, f1) if f1 > f2 else
                                            (p2, r2, h2, p1, r1, h1, f2))
            if (ru, rl) in dest.vert:
                zl = hl - FLOOR_H
                if dest.see_floor(pu, hu, ru, pl, zl, fu):
                    c = dest.floor_cross(pu, hu, pl, zl)
                    if self.clear(pu, ru, c, ru, destroyed, (), dest, hu, 0.0) and \
                            self.clear(c, rl, pl, rl, destroyed, (), dest, FLOOR_H, hl):
                        return True
        if f1 != f2 and self.see_open_floor(p1, r1, f1, p2, r2, f2, destroyed, dest, h1, h2):
            return True
        if f1 != f2:
            # zwischen Etagen nur über den direkten Durchgang und nur nahe daran
            # (Treppe, Luke, Galerie); nie durch Decken oder Böden
            p = self.portals.get(tuple(sorted((r1, r2))))
            if p is None:
                return False
            if p["kind"] == "stairs":
                e1 = p["low"] if p["low_room"] == r1 else p["high"]
                e2 = p["low"] if p["low_room"] == r2 else p["high"]
                return math.dist(p1, e1) < 6.0 and math.dist(p2, e2) < 6.0
            if p["kind"] in ("door", "window"):
                # Gelände mit Höhenversatz (z. B. Tür zum Hang): wie auf einer Ebene
                return self.clear(p1, r1, p2, r2, destroyed, blockers, dest, h1, h2)
            c = (p["x"], p["y"])
            return math.dist(p1, c) < 6.0 and math.dist(p2, c) < 6.0
        return self.clear(p1, r1, p2, r2, destroyed, blockers, dest, h1, h2)
