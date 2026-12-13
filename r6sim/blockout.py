"""Wandelt eine Map-JSON (Räume als Rechtecke + Verbindungen) in einen
zusammenhängenden Graubox-Blockout um.

Vorgehen: Jede Etage wird auf ein 0,5-m-Raster gelegt. Jede Zelle gehört genau
einem Raum (kleine Räume liegen über großen, kleine Lücken werden geschlossen).
Wände entstehen genau dort, wo zwei verschiedene Räume (oder Raum und Außen)
aneinanderstoßen, also gibt es keine doppelten oder schwebenden Wände.
Verbindungen werden als Tür-/Fensteröffnung bzw. zerstörbare Wandfläche in die
passende Wand gesetzt, Luken und Treppen als Löcher im Boden.

Genaue Maps ("exact": true) können mehr angeben:
- Raum "poly": Umriss als Punktliste statt Rechteck (L-Formen, Nischen).
- "voids": massive Blöcke / frei stehende Trennwände (floor, x0, y0, x1, y1).
- Verbindung "at": [x, y] legt Tür, Fenster, Wandfläche oder Luke genau fest, "w" die Breite.
- Verbindung "tag": zweite Verbindung zwischen denselben Räumen (z. B. Tür UND weiche Wand).
- Verbindung "line": [[x, y] unten, [x, y] oben] legt den Treppenlauf fest.
- Art "open": offener Übergang ohne Wand (ein Flur, der in den nächsten übergeht).

Reines Python. Ergebnis: Liste von Quadern für tools/blender_blockout.py.
Koordinaten: x rechts, y nach unten wie im Grundriss, z oben, Meter.
"""
from __future__ import annotations

import math
from collections import defaultdict

CELL = 0.5
FLOOR_H = 3.5
SLAB = 0.3
WALL_T = 0.2
WALL_H = FLOOR_H - SLAB
DOOR_W, DOOR_H = 1.5, 2.3
WIN_W, WIN_SILL, WIN_TOP = 2.0, 1.0, 2.3
SOFT_W = 4.0
HATCH = 1.5
FLOOR_NAMES = {-1: "Keller", 0: "EG", 1: "OG", 2: "Dach"}


def _cells(r):
    x0, y0 = r["x"] - r["w"] / 2, r["y"] - r["d"] / 2
    x1, y1 = r["x"] + r["w"] / 2, r["y"] + r["d"] / 2
    return range(round(x0 / CELL), round(x1 / CELL)), range(round(y0 / CELL), round(y1 / CELL))


def link_key(l):
    """Schlüssel einer Verbindung: sortiertes Raumpaar, bei einer zweiten Verbindung plus Tag."""
    k = tuple(sorted((l["a"], l["b"])))
    return k + (str(l["tag"]),) if l.get("tag") else k


def _poly_cells(poly):
    """Rasterzellen, deren Mittelpunkt im Vieleck liegt."""
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    out = []
    n = len(poly)
    for i in range(math.floor(min(xs) / CELL), math.ceil(max(xs) / CELL)):
        for j in range(math.floor(min(ys) / CELL), math.ceil(max(ys) / CELL)):
            x, y = (i + 0.5) * CELL, (j + 0.5) * CELL
            inside = False
            for k in range(n):
                (x1, y1), (x2, y2) = poly[k], poly[(k + 1) % n]
                if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
                    inside = not inside
            if inside:
                out.append((i, j))
    return out


def _runs(sorted_ints):
    runs, start, prev = [], None, None
    for v in sorted_ints:
        if start is None:
            start = prev = v
        elif v == prev + 1:
            prev = v
        else:
            runs.append((start, prev + 1))
            start = prev = v
    if start is not None:
        runs.append((start, prev + 1))
    return runs


def _rects(cells):
    """Zellen zu möglichst wenigen Rechtecken zusammenfassen: ((i0, i1), j0, j1)."""
    rows = defaultdict(list)
    for i, j in cells:
        rows[j].append(i)
    open_rects = {}
    rects = []
    for j in sorted(rows):
        nxt = {}
        for run in _runs(sorted(rows[j])):
            if run in open_rects and open_rects[run][1] == j:
                nxt[run] = (open_rects[run][0], j + 1)
            else:
                nxt[run] = (j, j + 1)
        for run, (j0, j1) in open_rects.items():
            if run not in nxt or nxt[run][0] != j0:
                rects.append((run, j0, j1))
        open_rects = nxt
    rects += [(run, j0, j1) for run, (j0, j1) in open_rects.items()]
    return sorted(rects)


class Builder:
    def __init__(self, data):
        self.data = data
        self.rooms = {r["id"]: r for r in data["rooms"]}
        self.links = data["links"]
        self.boxes = []
        self.grid: dict[int, dict] = defaultdict(dict)   # floor -> {(i,j): room}
        self.unrealized = []
        # Für Simulator: Wandsegmente (volle Höhe) und Durchgänge ("Portale") pro Verbindung
        self.segs = defaultdict(list)    # floor -> [(x0, y0, x1, y1, kind, link_key|None, rooms)]
        self.portals = {}                # (a, b) sortiert -> {"x", "y", "floor", "kind", ...}
        self.stair_cells = defaultdict(set)   # (unten, oben) -> Lochzellen über der Treppe (für Geländer)
        self.hatch_cells = defaultdict(set)   # room -> Zellen unter einer (geschlossenen) Luke
        # Für die Laufwege: Zellen, auf denen niemand stehen kann (Treppenloch, Treppenkörper), je Etage;
        # Geländehöhe je Außenzelle (Graben unter der Einfahrt, Damm unter der Rampe, Podest an der Treppe)
        self.blocked: dict[int, set] = defaultdict(set)
        self.ground_top: dict[tuple, float] = {}

    def z(self, rid):
        return self.rooms[rid]["floor"] * FLOOR_H

    def box(self, name, coll, kind, cx, cy, z0, z1, sx, sy, rot=0.0, tilt=0.0, **props):
        self.boxes.append({"name": name, "coll": coll, "kind": kind, "loc": [cx, cy, (z0 + z1) / 2],
                           "size": [sx, sy, z1 - z0], "rot": rot, "tilt": tilt, "props": props})

    # ------------------------------------------------------------ Raster
    def rasterize(self):
        indoor = [r for r in self.data["rooms"] if not r.get("outside")]
        for r in sorted(indoor, key=lambda r: -r["w"] * r["d"]):
            g = self.grid[r["floor"]]
            if r.get("poly"):
                for c in _poly_cells(r["poly"]):
                    g[c] = r["id"]
                continue
            xs, ys = _cells(r)
            for i in xs:
                for j in ys:
                    g[(i, j)] = r["id"]
        for v in self.data.get("voids", []):
            g = self.grid[v["floor"]]
            for i in range(round(v["x0"] / CELL), round(v["x1"] / CELL)):
                for j in range(round(v["y0"] / CELL), round(v["y1"] / CELL)):
                    g.pop((i, j), None)
        if self.data.get("exact"):
            return
        # kleine Lücken (Ablesefehler) schließen
        for g in self.grid.values():
            for _ in range(3):
                add = {}
                keys = list(g)
                cand = {(i + di, j + dj) for i, j in keys for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1))} - set(g)
                for (i, j) in cand:
                    for (a, b) in (((i - 1, j), (i + 1, j)), ((i, j - 1), (i, j + 1)),
                                   ((i - 1, j), (i + 2, j)), ((i, j - 1), (i, j + 2))):
                        if a in g and b in g:
                            add[(i, j)] = g[a]
                            break
                g.update(add)

    # ------------------------------------------------------------ Wände
    def boundaries(self, floor):
        """Kanten zwischen Zellen verschiedener Räume, zu Läufen zusammengefasst.
        Rückgabe: {(orient, line, roomA, roomB): [(start, end), ...]} in Zelleinheiten.
        orient 'v' = Wand entlang y bei x=line, 'h' = entlang x bei y=line. roomB None = außen."""
        g = self.grid[floor]
        edges = defaultdict(list)
        for (i, j), r in g.items():
            for di, dj, orient in ((1, 0, "v"), (-1, 0, "v"), (0, 1, "h"), (0, -1, "h")):
                o = g.get((i + di, j + dj))
                if o == r:
                    continue
                if o is not None and (di < 0 or dj < 0):
                    continue  # Innenkante nur einmal zählen
                line = i + (1 if di > 0 else 0) if orient == "v" else j + (1 if dj > 0 else 0)
                pos = j if orient == "v" else i
                a, b = (r, o) if o is None or r < o else (o, r)
                edges[(orient, line, a, b)].append(pos)
        return {k: _runs(sorted(set(v))) for k, v in edges.items()}

    def build(self):
        self.rasterize()
        holes = defaultdict(set)     # room -> Zellen ohne Boden
        for l in self.links:
            a, b = self.rooms[l["a"]], self.rooms[l["b"]]
            if l["kind"] == "hatch":
                self._hatch(a, b, holes, l.get("at"))
            elif l["kind"] in ("stairs", "ladder") and a["floor"] != b["floor"] \
                    and (l.get("line") or not (a.get("outside") or b.get("outside"))):
                self._stairs(a, b, holes, l.get("line"), l["kind"])
            elif l["kind"] == "overlook":
                self._overlook(a, b, holes)
        self.stair_holes = holes
        self._block_cells(holes)
        for floor in sorted(self.grid):
            self._walls(floor)
            self._floors(floor, holes)
        self._block_ramps()
        self._roofs()
        self._stair_rails(holes)
        for p in self.data.get("props", []):
            h = 1.0 if p.get("height", "low") == "low" else 1.7
            z = self.z(p["room"])
            self.box(f"prop_{p['id']}", "Objekte", "prop_" + p.get("height", "low"), p["x"], p["y"], z, z + h,
                     p["w"], p["d"], prop=p["id"], prop_name=p.get("name", p["id"]), room=p["room"],
                     cover=p.get("height", "low"))
        self._ground()
        return self.boxes

    HEAD_ROOM = 2.25      # unter der Treppe kann man durchgehen, sobald sie so hoch über dem Boden ist
    STEP_OVER = 0.45      # bis zu dieser Höhe steigt man seitlich auf die Stufen, darüber steht man im Treppenkörper

    def _block_cells(self, holes):
        """Wo kann niemand stehen? Oben: Zellen ohne Boden (Treppenloch, Galerie; Luken sind zu und tragen).
        Unten: Zellen im Treppenkörper (Stufen höher als ein Schritt, darunter noch keine Kopfhöhe).
        Vorher liefen Bots quer über das Treppenloch und seitlich durch die Stufen."""
        for rid, cs in holes.items():
            r = self.rooms.get(rid)
            if r is not None and not r.get("outside"):
                self.blocked[r["floor"]] |= cs - self.hatch_cells.get(rid, set())
        for p in self.portals.values():
            if p.get("kind") != "stairs" or p.get("ladder") or "low" not in p:
                continue
            (ax, ay), (bx, by) = p["low"], p["high"]
            run = math.hypot(bx - ax, by - ay)
            if run < 1e-6:
                continue
            ux, uy = (bx - ax) / run, (by - ay) / run
            lo, hi = self.rooms[p["low_room"]], self.rooms[p["high_room"]]
            dz = self.z(hi["id"]) - self.z(lo["id"])
            r = run + self.STAIR_W
            for i in range(math.floor((min(ax, bx) - r) / CELL), math.ceil((max(ax, bx) + r) / CELL)):
                for j in range(math.floor((min(ay, by) - r) / CELL), math.ceil((max(ay, by) + r) / CELL)):
                    x, y = (i + 0.5) * CELL - ax, (j + 0.5) * CELL - ay
                    s, lat = x * ux + y * uy, -x * uy + y * ux
                    # auch Zellen, in die der Treppenkörper nur hineinragt (ab 5 cm): sonst läuft man an
                    # der Kante entlang mit der Schulter durch die Stufen
                    if abs(lat) > self.STAIR_W / 2 + CELL / 2 - 0.05 or not 0.0 <= s <= run:
                        continue
                    h = dz * s / run
                    if self.STEP_OVER < h < self.HEAD_ROOM:
                        self.blocked[lo["floor"]].add((i, j))

    def _block_ramps(self):
        """Rampe zu einer höheren Tür: quer darunter durch geht es erst, wo Kopfhöhe ist. (Die abgesenkte
        Einfahrt regelt die Geländehöhe: dort liegt der Boden nicht auf der Höhe des Außenbereichs.)"""
        for p in self.portals.values():
            rp = p.get("ramp")
            if not rp or rp["z_door"] <= rp["z_outer"]:
                continue
            (ax, ay), (bx, by) = rp["outer"], rp["door"]
            run = math.hypot(bx - ax, by - ay)
            ux, uy = (bx - ax) / run, (by - ay) / run
            dz = rp["z_door"] - rp["z_outer"]
            f = self.rooms[rp["room"]]["floor"]
            r = run + rp["w"]
            for i in range(math.floor((min(ax, bx) - r) / CELL), math.ceil((max(ax, bx) + r) / CELL)):
                for j in range(math.floor((min(ay, by) - r) / CELL), math.ceil((max(ay, by) + r) / CELL)):
                    x, y = (i + 0.5) * CELL - ax, (j + 0.5) * CELL - ay
                    s, lat = x * ux + y * uy, -x * uy + y * ux
                    if abs(lat) <= rp["w"] / 2 + 0.25 and 0.0 <= s <= run \
                            and self.STEP_OVER < dz * s / run < self.HEAD_ROOM + 0.25:
                        self.blocked[f].add((i, j))

    @staticmethod
    def _run_pt(key, s, e, at):
        """Abstand eines Punkts zum Wandlauf und seine Lage entlang des Laufs."""
        pos, lo, hi = key[1] * CELL, s * CELL, e * CELL
        along, across = (at[1], at[0]) if key[0] == "v" else (at[0], at[1])
        c = min(max(along, lo), hi)
        return math.hypot(along - c, across - pos), c

    def _walls(self, floor):
        coll = FLOOR_NAMES.get(floor, str(floor))
        z0 = floor * FLOOR_H
        runs = self.boundaries(floor)
        g = self.grid[floor]
        openings = defaultdict(list)   # (key, run_index) -> [(Mitte oder None, Breite, kind, link)]
        open_pairs = set()
        for l in self.links:
            a, b = self.rooms[l["a"]], self.rooms[l["b"]]
            if l["kind"] not in ("door", "window", "soft_wall", "stairs", "open"):
                continue
            ins, out = (a, b) if not a.get("outside") else (b, a)
            if ins.get("outside") or ins["floor"] != floor:
                continue
            at = l.get("at")
            inner = not out.get("outside") and out["floor"] == floor
            if not inner and not out.get("outside"):
                continue
            if inner and l["kind"] == "stairs":
                continue
            kind = l["kind"] if inner or l["kind"] != "stairs" else "door"
            width = l.get("w") or {"door": DOOR_W, "window": WIN_W, "soft_wall": SOFT_W, "open": 2.0}[kind]
            pair = tuple(sorted((ins["id"], out["id"])))
            best = None
            for key, rs in runs.items():
                if inner and (key[2], key[3]) != pair:
                    continue
                if not inner and (key[2] != ins["id"] or key[3] is not None):
                    continue
                for k, (s, e) in enumerate(rs):
                    length = (e - s) * CELL
                    if at:
                        d, c = self._run_pt(key, s, e, at)
                        score = d + (5.0 if length < min(width, 1.0) else 0.0)
                    elif inner:
                        if length < 1.0:
                            continue
                        score, c = -length, None
                    else:
                        if length < 2.0 or openings.get((key, k)):
                            continue
                        mid = (s + e) / 2 * CELL
                        px, py = (key[1] * CELL, mid) if key[0] == "v" else (mid, key[1] * CELL)
                        score, c = math.hypot(px - out["x"], py - out["y"]), None
                    if best is None or score < best[0]:
                        best = (score, key, k, c)
            if best is None or (at and best[0] > 3.0):
                self.unrealized.append((l["a"], l["b"], l["kind"]))
                continue
            _, key, k, c = best
            s, e = runs[key][k]
            lo, hi = s * CELL, e * CELL
            w = min(width, hi - lo - 0.2)
            c = (lo + hi) / 2 if c is None else min(max(c, lo + w / 2 + 0.1), hi - w / 2 - 0.1)
            pos = key[1] * CELL
            px, py = (pos, c) if key[0] == "v" else (c, pos)
            self.portals[link_key(l)] = {"x": px, "y": py, "floor": floor, "kind": kind, "orient": key[0]}
            if kind == "open":
                open_pairs.add(pair)
                continue
            openings[(key, k)].append((c, w, kind, l))
            if not inner:
                # nach außen zeigt die Seite, auf der keine Raumzelle liegt
                if key[0] == "v":
                    sign = -1 if g.get((key[1], math.floor(c / CELL))) == ins["id"] else 1
                else:
                    sign = -1 if g.get((math.floor(c / CELL), key[1])) == ins["id"] else 1
                ramp = self._path(ins, out, px, py, key[0], sign, kind, w)
                if ramp:
                    # Rampe (Tür liegt höher oder tiefer als draußen): die Sim läuft sie entlang
                    self.portals[link_key(l)]["ramp"] = ramp
        # Wo endet ein Wandlauf, ohne dass auf derselben Linie ein anderer weitergeht? Dort trifft er
        # auf eine Querwand oder eine Außenecke: ohne Verlängerung bliebe an der Ecke ein Spalt
        # von halber Wandstärke (Licht und Blicke fielen durch die Ecke).
        ends = defaultdict(list)
        vruns = defaultdict(list)
        for (orient, line, ra, rb), rs in runs.items():
            for s, e in rs:
                ends[(orient, line)] += [s, e]
                if orient == "v":
                    vruns[line].append((s, e))

        def free_end(line, p):
            # endet hier frei oder an einer L-Ecke? An einem T-Stoß (Querwand läuft durch) nicht
            # verlängern, sonst läge die Stirnseite in der Außenfläche der Querwand (Flimmern)
            if ends[("h", line)].count(p) != 1:
                return False
            return not any(s < line < e for s, e in vruns.get(p, ()))
        for key, rs in runs.items():
            orient, line, ra, rb = key
            if rb is not None and (ra, rb) in open_pairs:
                continue   # offener Übergang: keine Wand zwischen diesen Räumen
            for k, (s, e) in enumerate(rs):
                name = f"wall_{ra}_{rb or 'aussen'}_{len(self.boxes)}"
                props = {"rooms": f"{ra}|{rb or 'aussen'}"}
                if rb is None:
                    props["exterior"] = True
                    # Seite nach außen (Grundriss-Achsen): dort sitzt die Außenverkleidung
                    if orient == "v":
                        props["out"] = "+x" if g.get((line - 1, s)) == ra else "-x"
                    else:
                        props["out"] = "+y" if g.get((s, line - 1)) == ra else "-y"
                ext = (orient == "h" and free_end(line, s), orient == "h" and free_end(line, e))
                below = False
                if rb is None:
                    # steht darunter dieselbe Außenwand? Dann nicht nach unten ziehen (sonst zwei
                    # Wände in derselben Ebene übereinander: Beton gegen Holz flimmert)
                    gb = self.grid.get(floor - 1, {})
                    mid = (s + e) // 2
                    cin = ((line - 1, mid) if props["out"] == "+x" else (line, mid)) if orient == "v" else \
                        ((mid, line - 1) if props["out"] == "+y" else (mid, line))
                    cout = ((line, mid) if props["out"] == "+x" else (line - 1, mid)) if orient == "v" else \
                        ((mid, line) if props["out"] == "+y" else (mid, line - 1))
                    below = cin in gb and cout not in gb
                self._wall(orient, line * CELL, s * CELL, e * CELL, z0, coll, name,
                           sorted(openings.get((key, k), []), key=lambda o: o[0]), props, ext, below)

    def _wall(self, orient, pos, lo, hi, z0, coll, name, ops, props, ext=(False, False), below=False):
        top = z0 + WALL_H
        fl = round(z0 / FLOOR_H)
        outer = props.get("exterior", False)

        def seg(a, b, za, zb, k="wall", extra=None, lk=None):
            if b - a < 0.05 or zb - za < 0.05:
                return
            p = dict(props, **(extra or {}))
            if za <= z0 + 1e-6 and zb >= top - 1e-6:
                rooms = props.get("rooms", "")
                if orient == "v":
                    self.segs[fl].append((pos, a, pos, b, k, lk, rooms))
                else:
                    self.segs[fl].append((a, pos, b, pos, k, lk, rooms))
            # Nur Darstellung (die Simulator-Segmente oben bleiben unverändert):
            # Ecken schließen, Außenwände über die Deckenkante ziehen, damit zwischen den Etagen
            # und unter dem Dach kein Streifen offen bleibt.
            if ext[0] and a <= lo + 1e-6:
                a -= WALL_T / 2
            if ext[1] and b >= hi - 1e-6:
                b += WALL_T / 2
            if outer:
                # Außenwand deckt die Deckenkante ab: oben bis knapp unter die nächste Etage (stößt dort
                # stumpf an die Wand darüber bzw. endet 5 mm unter der Dachoberfläche), unten nur, wenn
                # darunter keine Außenwand steht (Auskragung)
                if za <= z0 + 1e-6:
                    za = z0 - 0.005 if below else z0 - SLAB - 0.01
                if zb >= top - 1e-6:
                    zb = z0 + FLOOR_H - 0.005
            if orient == "v":
                self.box(f"{name}_{len(self.boxes)}", "Destructible" if k == "soft_wall" else coll, k,
                         pos, (a + b) / 2, za, zb, WALL_T, b - a, **p)
            else:
                self.box(f"{name}_{len(self.boxes)}", "Destructible" if k == "soft_wall" else coll, k,
                         (a + b) / 2, pos, za, zb, b - a, WALL_T, **p)

        cur = lo
        for c, w, kind, l in ops:
            a, b = max(c - w / 2, cur), min(c + w / 2, hi)
            if b - a < 0.3:
                continue
            key = link_key(l)
            lp = {"link_kind": kind, "link": "|".join(key)}
            seg(cur, a, z0, top)
            if kind in ("door", "window"):
                # Marker für die Öffnung selbst (keine Wand): hier sitzen Barrikaden
                za, zb = (z0, z0 + DOOR_H) if kind == "door" else (z0 + WIN_SILL, z0 + WIN_TOP)
                sx, sy = (WALL_T, b - a) if orient == "v" else (b - a, WALL_T)
                cx, cy = (pos, (a + b) / 2) if orient == "v" else ((a + b) / 2, pos)
                self.box(f"opening_{name}_{len(self.boxes)}", "Öffnungen", "opening", cx, cy, za, zb, sx, sy,
                         **dict(props, **lp))
            if kind == "door":
                seg(a, b, z0 + DOOR_H, top, extra=lp)
            elif kind == "window":
                seg(a, b, z0, z0 + WIN_SILL, extra=lp)
                seg(a, b, z0 + WIN_TOP, top, extra=lp)
            else:
                seg(a, b, z0, top, "soft_wall", dict(lp, destructible=True), lk=key)
            cur = b
        seg(cur, hi, z0, top)

    def _path(self, ins, out, px, py, orient, sign, kind="door", width=DOOR_W):
        """Weg vom Außenbereich zur Öffnung. Türen und Tore bekommen einen Weg (bei Höhenunterschied
        eine Rampe), der vor der Wand beginnt und nicht breiter als die Öffnung ist. Fenster über
        dem Boden bekommen ein Seil zum Abseilen statt einer Rampe, damit nichts durch Wände läuft."""
        dz = self.z(out["id"]) - self.z(ins["id"])
        off = WALL_T / 2 + 0.05
        if kind == "window":
            if abs(dz) < 0.1:
                return None
            # Seil 0,4 m vor der Wand, vom Fenster bis zum Boden oder bis zum Dach darunter
            x, y = (px + sign * 0.4, py) if orient == "v" else (px, py + sign * 0.4)
            bottom = self.z(out["id"])
            c = (math.floor(x / CELL), math.floor(y / CELL))
            for f in range(ins["floor"] - 1, out["floor"] - 1, -1):
                if c in self.grid.get(f, {}):
                    bottom = f * FLOOR_H + WALL_H
                    break
            top = self.z(ins["id"]) + WIN_TOP
            self.box(f"rope_{ins['id']}_{out['id']}_{len(self.boxes)}", "Außen", "path", x, y, bottom, top,
                     0.12, 0.12, link=f"{ins['id']}|{out['id']}", rope=True)
            return None
        length = max(3.0, abs(dz) * 1.8)
        if orient == "v":
            cx, cy, rot = px + sign * (off + length / 2), py, 0.0
            door, outer = (px + sign * off, py), (px + sign * (off + length), py)
        else:
            cx, cy, rot = px, py + sign * (off + length / 2), math.pi / 2
            door, outer = (px, py + sign * off), (px, py + sign * (off + length))
        z = self.z(ins["id"]) + dz / 2
        tilt = -math.atan2(dz, length) * sign
        W = min(1.8, max(0.8, width - 0.1))
        # Oberseite der Rampe liegt genau auf der Linie Tür - Wegende (darauf laufen die Bots)
        tv = 0.1 / math.cos(tilt)
        self.box(f"path_{ins['id']}_{out['id']}_{len(self.boxes)}", "Außen", "path", cx, cy, z - tv - 0.1, z - tv + 0.1,
                 math.hypot(length, dz), W, rot=rot, tilt=tilt,
                 link=f"{ins['id']}|{out['id']}")
        if abs(dz) < 0.3:
            return None
        if dz < 0:
            # Türschwelle: die Rampe beginnt vor der Wand, der Boden endet in der Wandmitte. Dazwischen
            # (in der Türöffnung) fehlte ein Streifen, durch den man nach unten sah.
            sx, sy = ((px + door[0]) / 2, py) if orient == "v" else (px, (py + door[1]) / 2)
            self.box(f"path_{ins['id']}_{out['id']}_schwelle_{len(self.boxes)}", "Außen", "path", sx, sy,
                     self.z(ins["id"]) - 0.2, self.z(ins["id"]), off, W, rot=rot,
                     link=f"{ins['id']}|{out['id']}", sill=True)
        return {"door": door, "outer": outer, "z_door": self.z(ins["id"]), "z_outer": self.z(out["id"]),
                "w": W, "room": out["id"]}

    def _cells_of(self, rid):
        f = self.rooms[rid]["floor"]
        return {c for c, r in self.grid[f].items() if r == rid}

    def _overlap(self, a, b):
        ca, cb = self._cells_of(a["id"]), self._cells_of(b["id"])
        both = ca & cb if a["floor"] == b["floor"] else {c for c in ca if c in cb}
        src = both or cb or ca
        xs = [c[0] for c in src]
        ys = [c[1] for c in src]
        return (sum(xs) / len(xs) + 0.5) * CELL, (sum(ys) / len(ys) + 0.5) * CELL

    def _hatch(self, upper, lower, holes, at=None):
        cx, cy = at or self._overlap(upper, lower)
        n = int(HATCH / CELL)
        i0, j0 = int(cx / CELL) - n // 2, int(cy / CELL) - n // 2
        cells = {(i0 + di, j0 + dj) for di in range(n) for dj in range(n)}
        holes[upper["id"]] |= cells
        self.hatch_cells[upper["id"]] |= cells
        self.portals[tuple(sorted((upper["id"], lower["id"])))] = {
            "x": (i0 + n / 2) * CELL, "y": (j0 + n / 2) * CELL, "floor": upper["floor"], "kind": "hatch"}
        z = self.z(upper["id"])
        self.box(f"hatch_{upper['id']}_{lower['id']}", "Destructible", "hatch",
                 (i0 + n / 2) * CELL, (j0 + n / 2) * CELL, z - SLAB, z, n * CELL, n * CELL,
                 destructible=True, link=f"{upper['id']}|{lower['id']}")

    def _stair_line(self, lo, hi):
        """Treppenlauf so legen, dass er ganz im unteren Raum liegt und der obere Teil
        (dort, wo man schon über der Decke ist) ganz im oberen Raum endet. Sonst läuft man
        auf der Treppe durch Wände der oberen Etage."""
        cl = self._cells_of(lo["id"])
        ch = self._cells_of(hi["id"])
        inner_l = {c for c in cl if all((c[0] + dx, c[1] + dy) in cl for dx in (-1, 0, 1) for dy in (-1, 0, 1))}
        inner_h = {c for c in ch if all((c[0] + dx, c[1] + dy) in ch for dx in (-1, 0, 1) for dy in (-1, 0, 1))}
        if not inner_l or not inner_h:
            return None
        best = None
        for run in (6.0, 5.0, 4.0, 3.5):
            n = int(run / CELL)
            for (i, j) in sorted(inner_l):
                for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    pts = [(i + di * k, j + dj * k) for k in range(n + 1)]
                    if not all(p in inner_l for p in pts):
                        continue
                    if not all(p in inner_h for p in pts[int(n * 0.3):]):
                        continue
                    end = pts[-1]
                    score = sum((p in inner_h) for p in pts) - abs(di) * 0.01
                    if best is None or score > best[0]:
                        best = (score, pts[0], end)
            if best:
                break
        if not best:
            return None
        (i0, j0), (i1, j1) = best[1], best[2]
        return ((i0 + 0.5) * CELL, (j0 + 0.5) * CELL), ((i1 + 0.5) * CELL, (j1 + 0.5) * CELL)

    def _stairs(self, a, b, holes, line=None, kind="stairs"):
        lo, hi = (a, b) if a["floor"] < b["floor"] else (b, a)
        line = (tuple(line[0]), tuple(line[1])) if line else self._stair_line(lo, hi)
        if line and kind == "ladder" and (lo.get("outside") or hi.get("outside")):
            return self._ladder_on(lo, hi, line)
        if line:
            return self._stairs_on(lo, hi, line, holes)
        cl = self._cells_of(lo["id"])
        xs, ys = [c[0] for c in cl], [c[1] for c in cl]
        x0, x1, y0, y1 = min(xs) * CELL, (max(xs) + 1) * CELL, min(ys) * CELL, (max(ys) + 1) * CELL
        dz = self.z(hi["id"]) - self.z(lo["id"])
        coll = FLOOR_NAMES.get(lo["floor"], "x")
        if x1 - x0 >= y1 - y0:
            run = min(x1 - x0 - 1.0, 7.0)
            sx0, cy = x0 + 0.5, (y0 + y1) / 2 if (y1 - y0) < 3 else y0 + 1.2
            self.box(f"stairs_{lo['id']}_{hi['id']}", coll, "stairs", sx0 + run / 2, cy,
                     self.z(lo["id"]) + dz / 2 - 0.15, self.z(lo["id"]) + dz / 2 + 0.15,
                     math.hypot(run, dz), 1.6, tilt=-math.atan2(dz, run), link=f"{lo['id']}|{hi['id']}")
            hole = (sx0 + run * 0.35, cy - 1.0, sx0 + run + 0.3, cy + 1.0)
            ends = ((sx0, cy), (sx0 + run, cy))
        else:
            run = min(y1 - y0 - 1.0, 7.0)
            sy0, cx = y0 + 0.5, (x0 + x1) / 2 if (x1 - x0) < 3 else x0 + 1.2
            self.box(f"stairs_{lo['id']}_{hi['id']}", coll, "stairs", cx, sy0 + run / 2,
                     self.z(lo["id"]) + dz / 2 - 0.15, self.z(lo["id"]) + dz / 2 + 0.15,
                     math.hypot(run, dz), 1.6, rot=math.pi / 2, tilt=-math.atan2(dz, run),
                     link=f"{lo['id']}|{hi['id']}")
            hole = (cx - 1.0, sy0 + run * 0.35, cx + 1.0, sy0 + run + 0.3)
            ends = ((cx, sy0), (cx, sy0 + run))
        self.portals[tuple(sorted((lo["id"], hi["id"])))] = {
            "x": (ends[0][0] + ends[1][0]) / 2, "y": (ends[0][1] + ends[1][1]) / 2, "floor": lo["floor"],
            "kind": "stairs", "low": ends[0], "high": ends[1], "low_room": lo["id"], "high_room": hi["id"]}
        # Loch in jedem Raum der oberen Etage, der über der Treppe liegt
        g = self.grid[hi["floor"]]
        cut = set()
        for i in range(int(hole[0] / CELL), int(math.ceil(hole[2] / CELL))):
            for j in range(int(hole[1] / CELL), int(math.ceil(hole[3] / CELL))):
                if (i, j) in g:
                    holes[g[(i, j)]].add((i, j))
                    cut.add((i, j))
        self._landing(hi, cut, ends[0], ends[1], f"{lo['id']}_{hi['id']}")

    def _stairs_on(self, lo, hi, line, holes):
        (ax, ay), (bx, by) = line
        dz = self.z(hi["id"]) - self.z(lo["id"])
        coll = "Außen" if lo.get("outside") else FLOOR_NAMES.get(lo["floor"], "x")
        run = math.hypot(bx - ax, by - ay)
        rot = math.atan2(by - ay, bx - ax)
        self._stair_geo(lo, hi, (ax, ay), (bx, by), coll)
        self.portals[tuple(sorted((lo["id"], hi["id"])))] = {
            "x": (ax + bx) / 2, "y": (ay + by) / 2, "floor": lo["floor"],
            "kind": "stairs", "low": (ax, ay), "high": (bx, by), "low_room": lo["id"], "high_room": hi["id"]}
        # Loch in der oberen Etage über dem oberen Teil des Laufs (nur im oberen Raum)
        g = self.grid[hi["floor"]]
        steps = max(2, int(run / (CELL / 2)))
        for k in range(steps + 1):
            t = k / steps
            if t < 0.3:
                continue
            x, y = ax + (bx - ax) * t, ay + (by - ay) * t
            for ox in (-0.75, -0.25, 0.25, 0.75):
                px = x + ox * abs(math.sin(rot))
                py = y + ox * abs(math.cos(rot))
                c = (math.floor(px / CELL), math.floor(py / CELL))
                if g.get(c) == hi["id"]:
                    holes[hi["id"]].add(c)
                    self.stair_cells[(lo["id"], hi["id"])].add(c)
        self._landing(hi, self.stair_cells[(lo["id"], hi["id"])], (ax, ay), (bx, by), f"{lo['id']}_{hi['id']}")

    def _landing(self, hi, cells, low, high, name):
        """Das Treppenloch endet an Zellgrenzen, die Treppe meist mitten in einer Zelle: zwischen der
        letzten Stufe und dem Boden klaffte ein Spalt, über den die Bots liefen. Diesen Rest hinter dem
        oberen Ende schließt ein Stück Boden (nur bei geraden Läufen längs x oder y)."""
        (ax, ay), (bx, by) = low, high
        if not cells or (abs(bx - ax) > 1e-6 and abs(by - ay) > 1e-6):
            return
        x0, x1 = min(c[0] for c in cells) * CELL, (max(c[0] for c in cells) + 1) * CELL
        y0, y1 = min(c[1] for c in cells) * CELL, (max(c[1] for c in cells) + 1) * CELL
        if abs(by - ay) <= 1e-6:
            x0, x1 = (max(x0, bx), x1) if bx > ax else (x0, min(x1, bx))
        else:
            y0, y1 = (max(y0, by), y1) if by > ay else (y0, min(y1, by))
        if x1 - x0 < 0.02 or y1 - y0 < 0.02:
            return
        z = self.z(hi["id"])
        self.box(f"floor_{hi['id']}_podest_{name}", FLOOR_NAMES.get(hi["floor"], str(hi["floor"])), "floor",
                 (x0 + x1) / 2, (y0 + y1) / 2, z - SLAB, z, x1 - x0, y1 - y0, room=hi["id"],
                 room_name=hi.get("name", hi["id"]), landing=True)

    STAIR_W = 1.6
    RISE = 0.18

    def _stair_geo(self, lo, hi, p0, p1, coll):
        """Treppe zum Draufschauen: Unterplatte (schräg), einzelne Stufen und Handläufe.
        Der Lauf (p0 unten, p1 oben) und damit Laufweg und Simulator bleiben gleich."""
        (ax, ay), (bx, by) = p0, p1
        z0 = self.z(lo["id"])
        dz = self.z(hi["id"]) - z0
        run = math.hypot(bx - ax, by - ay)
        rot = math.atan2(by - ay, bx - ax)
        ca, sa = math.cos(rot), math.sin(rot)
        tilt = -math.atan2(dz, run)
        W = self.STAIR_W
        link = f"{lo['id']}|{hi['id']}"
        # Unterplatte etwas unter der Stufenlinie, damit sie nie über eine Stufe ragt
        drop = 0.2 / math.cos(tilt)
        self.box(f"stairs_{lo['id']}_{hi['id']}", coll, "stairs", (ax + bx) / 2, (ay + by) / 2,
                 z0 + dz / 2 - drop - 0.07, z0 + dz / 2 - drop + 0.07,
                 math.hypot(run, dz), W, rot=rot, tilt=tilt, link=link, floor=lo["floor"])
        n = max(2, round(abs(dz) / self.RISE))
        tread = run / n
        for k in range(n):
            t = (k + 0.5) / n
            top = z0 + dz * (k + 1) / n
            self.box(f"step_{lo['id']}_{hi['id']}_{k}", coll, "step", ax + (bx - ax) * t, ay + (by - ay) * t,
                     top - dz / n - 0.12, top, tread + 0.02, W, rot=rot, link=link, step=k,
                     floor=lo["floor"])
        # Handläufe links und rechts: 0,9 m über der Stufenkante, mit Pfosten oben und unten
        for side in (-1, 1):
            ox, oy = -sa * side * (W / 2 - 0.04), ca * side * (W / 2 - 0.04)
            self.box(f"handrail_{lo['id']}_{hi['id']}_{side}", coll, "handrail", (ax + bx) / 2 + ox,
                     (ay + by) / 2 + oy, z0 + dz / 2 + 0.88, z0 + dz / 2 + 0.94, math.hypot(run, dz), 0.05,
                     rot=rot, tilt=tilt, link=link, floor=lo["floor"])
            for t, zz in ((0.0, z0), (1.0, z0 + dz)):
                self.box(f"post_{lo['id']}_{hi['id']}_{side}_{t}", coll, "handrail", ax + (bx - ax) * t + ox,
                         ay + (by - ay) * t + oy, zz, zz + 0.94, 0.06, 0.06, link=link,
                         floor=lo["floor"] if t == 0.0 else hi["floor"])

    LADDER_W = 0.55

    def _ladder_on(self, lo, hi, line):
        """Leiter statt Rampe: zwei Holme und Sprossen, steil vom unteren Punkt an die Kante oben,
        oben 1 m über die Kante hinaus zum Festhalten. Der Simulator klettert entlang derselben Linie."""
        (ax, ay), (bx, by) = line
        z0 = self.z(lo["id"])
        dz = self.z(hi["id"]) - z0
        run = math.hypot(bx - ax, by - ay)
        rot = math.atan2(by - ay, bx - ax)
        ca, sa = math.cos(rot), math.sin(rot)
        tilt = -math.atan2(dz, run)
        L = math.hypot(run, dz)
        ext = 1.0                       # Holme ragen oben über die Kante
        ex, ey, ez = ca * ext * run / L, sa * ext * run / L, ext * dz / L
        coll = "Außen" if lo.get("outside") else FLOOR_NAMES.get(lo["floor"], "x")
        link = f"{lo['id']}|{hi['id']}"
        cx, cy, cz = (ax + bx + ex) / 2, (ay + by + ey) / 2, z0 + (dz + ez) / 2
        for side in (-1, 1):
            ox, oy = -sa * side * self.LADDER_W / 2, ca * side * self.LADDER_W / 2
            self.box(f"ladder_rail_{lo['id']}_{hi['id']}_{side}", coll, "ladder", cx + ox, cy + oy,
                     cz - 0.03, cz + 0.03, L + ext, 0.06, rot=rot, tilt=tilt, link=link, ladder=True, floor=lo["floor"])
        k = 0
        d = 0.3
        while d < L + ext - 0.15:
            t = d / L
            self.box(f"ladder_rung_{lo['id']}_{hi['id']}_{k}", coll, "ladder", ax + (bx - ax) * t,
                     ay + (by - ay) * t, z0 + dz * t - 0.02, z0 + dz * t + 0.02, 0.04, self.LADDER_W, rot=rot,
                     link=link, ladder=True, floor=lo["floor"])
            d += 0.3
            k += 1
        self.portals[tuple(sorted((lo["id"], hi["id"])))] = {
            "x": (ax + bx) / 2, "y": (ay + by) / 2, "floor": lo["floor"], "kind": "stairs", "ladder": True,
            "low": (ax, ay), "high": (bx, by), "low_room": lo["id"], "high_room": hi["id"]}

    def _overlook(self, upper, lower, holes):
        cu = self._cells_of(upper["id"])
        cl = {c for c, r in self.grid[lower["floor"]].items() if r == lower["id"]}
        over = cu & cl
        if not over:
            return
        # 1,5 m Laufsteg an der Kante zur Etage bleibt, der Rest ist offen
        ys = sorted({c[1] for c in over})
        keep = set(ys[:3])
        xs = sorted({c[0] for c in over})
        # Geht der obere Raum hinter der Öffnung weiter, bleiben links und rechts Stege von 1,5 m:
        # sonst wäre der hintere Teil nur quer durch die Luft zu erreichen
        side = set(xs[:3]) | set(xs[-3:]) if any(c[1] > ys[-1] for c in cu) and len(xs) > 8 else set()
        hole = {c for c in over if c[1] not in keep and c[0] not in side}
        holes[upper["id"]] |= hole
        z = self.z(upper["id"])
        # Durchgang zum Runterspringen: an der Geländerkante, auf dem Laufsteg
        edge = sorted(c[0] for c in over if c[1] == ys[min(2, len(ys) - 1)])
        if edge:
            self.portals[tuple(sorted((upper["id"], lower["id"])))] = {
                "x": (edge[len(edge) // 2] + 0.5) * CELL, "y": (ys[min(2, len(ys) - 1)] + 0.5) * CELL,
                "floor": upper["floor"], "kind": "overlook"}
        # Geländer an jeder Kante zwischen Öffnung und Boden des oberen Raums, in Stücken von etwa 1 m
        lines = defaultdict(list)
        for (i, j) in hole:
            for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                o = (i + di, j + dj)
                if o in hole or o not in cu:
                    continue
                if di:
                    lines[("v", i + (1 if di > 0 else 0))].append(j)
                else:
                    lines[("h", j + (1 if dj > 0 else 0))].append(i)
        posts = set()
        for (orient, pos), idx in sorted(lines.items()):
            for a0, a1 in _runs(sorted(idx)):
                n = max(1, round((a1 - a0) * CELL / 1.0))
                for k in range(n):
                    u0, u1 = (a0 + (a1 - a0) * k / n) * CELL, (a0 + (a1 - a0) * (k + 1) / n) * CELL
                    if orient == "v":
                        self._rail(upper, (pos * CELL, u0), (pos * CELL, u1), z, posts)
                    else:
                        self._rail(upper, (u0, pos * CELL), (u1, pos * CELL), z, posts)

    def _floors(self, floor, holes):
        g = self.grid[floor]
        coll = FLOOR_NAMES.get(floor, str(floor))
        z = floor * FLOOR_H
        by_room = defaultdict(set)
        for c, r in g.items():
            if c not in holes[r]:
                by_room[r].add(c)
        for r, cells in by_room.items():
            for n, ((i0, i1), j0, j1) in enumerate(_rects(cells)):
                self.box(f"floor_{r}_{n}", coll, "floor", (i0 + i1) / 2 * CELL, (j0 + j1) / 2 * CELL,
                         z - SLAB, z, (i1 - i0) * CELL, (j1 - j0) * CELL, room=r,
                         room_name=self.rooms[r].get("name", r))

    # ------------------------------------------------------------ nur Darstellung
    def _outside_rect_cells(self, r):
        i0, i1 = math.floor((r["x"] - r["w"] / 2) / CELL), math.ceil((r["x"] + r["w"] / 2) / CELL)
        j0, j1 = math.floor((r["y"] - r["d"] / 2) / CELL), math.ceil((r["y"] + r["d"] / 2) / CELL)
        return {(i, j) for i in range(i0, i1) for j in range(j0, j1)}

    def _roofs(self):
        """Decke/Dach über jeder Zelle, über der keine Etage mehr liegt: sonst ist das Haus von oben
        offen (OG ohne Dach, Keller ohne Decke unter dem Garten). Nur Darstellung."""
        top_outside = defaultdict(set)
        for r in self.data["rooms"]:
            if r.get("outside") and r["floor"] > 0:
                # Balkon & Co. haben eine eigene Platte; Außenbereiche am Boden liegen über dem Keller
                # auf dessen Decke (sonst klafft z. B. unter der Terrasse ein Loch in den Weinkeller)
                top_outside[r["floor"]] |= self._outside_rect_cells(r)
        for f in sorted(self.grid):
            above = self.grid.get(f + 1, {})
            cells = {c for c in self.grid[f] if c not in above and c not in top_outside[f + 1]}
            z = (f + 1) * FLOOR_H
            coll = "Dach" if f >= 0 else FLOOR_NAMES.get(f + 1, "EG")
            for n, ((i0, i1), j0, j1) in enumerate(_rects(cells)):
                self.box(f"roof_{f}_{n}", coll, "roof", (i0 + i1) / 2 * CELL, (j0 + j1) / 2 * CELL,
                         z - SLAB, z, (i1 - i0) * CELL, (j1 - j0) * CELL, roof_of=f)

    def _ground(self):
        """Gelände: jede Zelle rund ums Haus bekommt einen massiven Block bis zur Höhe ihres
        Außenbereichs (Seeseite tiefer, Garten auf EG-Höhe). Unter Rampen und Außentreppen liegt das
        Gelände auf der unteren Höhe, damit nichts im Boden steckt. Keine Lücke zwischen
        Außenbereichen mehr und kein schwarzer Abgrund neben dem Haus. Nur Darstellung."""
        house = set()
        for g in self.grid.values():
            house |= set(g)
        outs = [r for r in self.data["rooms"] if r.get("outside")]
        if not outs:
            return
        level, owner = {}, {}
        for r in sorted(outs, key=lambda r: r["w"] * r["d"], reverse=True):
            if r["floor"] > 0:
                continue
            for c in self._outside_rect_cells(r):
                level[c], owner[c] = r["floor"] * FLOOR_H, r["id"]
        lo = min([r["floor"] for r in outs if r["floor"] <= 0] + [0]) * FLOOR_H - SLAB
        xs = [c[0] for c in level] + [c[0] for c in house]
        ys = [c[1] for c in level] + [c[1] for c in house]
        m = int(12 / CELL)
        bound = (min(xs) - m, max(xs) + m, min(ys) - m, max(ys) + m)
        # Rampen und Außentreppen: Gelände darunter auf die untere Höhe, je Durchgang als ein
        # zusammenhängender Graben (zwei Garagentore = eine Einfahrt, keine Rippen dazwischen)
        groups = defaultdict(list)
        for b in self.boxes:
            if b["kind"] not in ("path", "stairs") or b["props"].get("rope"):
                continue
            if b["kind"] == "stairs" and b["coll"] != "Außen":
                continue
            if abs(b["size"][0] * math.sin(b["tilt"])) < 0.3:
                continue        # flacher Weg auf gleicher Höhe: Gelände bleibt
            lk = b["props"].get("link", b["name"])
            ends = [r for r in lk.split("|") if r in self.rooms]
            if b["kind"] == "path" and len(ends) == 2 and self.z(ends[0]) > self.z(ends[1]):
                continue        # Rampe hinauf zur Tür: eine Brücke über dem Gelände, kein Graben (auch nicht am Fuß)
            groups[(lk, round(b["rot"], 2))].append(b)
        # je Durchgang ein Streifen in Laufrichtung (zwei Garagentore = eine Einfahrt, keine Rippe
        # dazwischen), nur unter dem Lauf selbst: vorher war es das achsparallele Rechteck um den Lauf,
        # bei der schrägen Außentreppe also ein breiter Graben, über dem das obere Treppenende frei hing
        strips = []
        for (lk, _), bs in groups.items():
            ca, sa = math.cos(bs[0]["rot"]), math.sin(bs[0]["rot"])
            ends_z = [self.z(r) for r in lk.split("|") if r in self.rooms]
            runs = []
            for b in bs:
                L, W = b["size"][0], b["size"][1]
                run = L * math.cos(b["tilt"])
                sc = b["loc"][0] * ca + b["loc"][1] * sa
                lc = -b["loc"][0] * sa + b["loc"][1] * ca
                tv = b["size"][2] / math.cos(b["tilt"])       # Dicke senkrecht gemessen
                runs.append({"s0": sc - run / 2, "s1": sc + run / 2, "l0": lc - W / 2, "l1": lc + W / 2, "sc": sc,
                             "under": b["loc"][2] - tv / 2, "tv": tv, "slope": -math.tan(b["tilt"])})
            slope = runs[0]["slope"]
            s0, s1 = min(r["s0"] for r in runs), max(r["s1"] for r in runs)
            strips.append({"ca": ca, "sa": sa, "s0": s0, "s1": s1, "runs": runs, "slope": slope,
                           "l0": min(r["l0"] for r in runs) - 0.35, "l1": max(r["l1"] for r in runs) + 0.35,
                           "top_s": s1 if slope > 0 else s0,       # oberes Ende des Laufs
                           "z_high": max(ends_z) if ends_z else None, "z_low": min(ends_z) if ends_z else None, "stairs": bs[0]["kind"] == "stairs"})
        sunk, landing = {}, {}
        half = CELL * 0.71      # halbe Diagonale einer Zelle
        for st in strips:
            ca, sa = st["ca"], st["sa"]
            cx = [sv * ca - l * sa for sv in (st["s0"], st["s1"]) for l in (st["l0"], st["l1"])]
            cy = [sv * sa + l * ca for sv in (st["s0"], st["s1"]) for l in (st["l0"], st["l1"])]
            lc = (st["l0"] + st["l1"]) / 2
            for i in range(math.floor(min(cx) / CELL) - 3, math.floor(max(cx) / CELL) + 4):
                for j in range(math.floor(min(cy) / CELL) - 3, math.floor(max(cy) / CELL) + 4):
                    x, y = (i + 0.5) * CELL, (j + 0.5) * CELL
                    s, l = x * ca + y * sa, -x * sa + y * ca
                    if st["s0"] <= s <= st["s1"] and st["l0"] <= l <= st["l1"]:
                        # Gelände nie höher als der Lauf, an der tiefsten Stelle der Zelle gemessen: unter
                        # dem Lauf knapp unter der Unterseite, daneben (Rand, Streifen zwischen zwei
                        # Einfahrten) auf Höhe der Lauffläche. Nur absenken: eine Rampe zu einer höheren
                        # Tür bleibt eine Brücke, unter der man an der Wand entlang durchkommt.
                        r = min(st["runs"], key=lambda r: max(r["l0"] - l, l - r["l1"], 0.0))
                        line = r["under"] + r["slope"] * (s - r["sc"]) - abs(r["slope"]) * half
                        z = line - 0.05 if r["l0"] <= l <= r["l1"] else line + r["tv"]
                        if st["z_low"] is not None:
                            z = max(z, st["z_low"])     # nie tiefer als das untere Ende: keine Grube am Fuß
                        sunk[(i, j)] = min(sunk.get((i, j), 1e9), z)
                    elif st["stairs"] and st["z_high"] is not None:
                        # Podest: hinter dem oberen Ende einer Außentreppe liegt das Gelände auf der oberen
                        # Höhe, damit man von der letzten Stufe auf festen Boden tritt
                        beyond = (s - st["top_s"]) * (1 if st["slope"] > 0 else -1)
                        if -0.25 < beyond and math.hypot(s - st["top_s"], l - lc) <= 0.8:
                            landing[(i, j)] = st["z_high"]
        # Freies Gelände fällt zu tiefer liegenden Außenbereichen hin als Hang ab (Terrassen),
        # statt als 3,5 m tiefe Grube mit senkrechten Wänden
        low_cells = [c for c, z in level.items() if z < 0]
        slope = {}
        if low_cells:
            from collections import deque
            dist = {c: 0 for c in low_cells}
            origin = {c: level[c] for c in low_cells}
            dq = deque(low_cells)
            reach = int(12 / CELL)
            while dq:
                c = dq.popleft()
                if dist[c] >= reach:
                    continue
                for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    n = (c[0] + d[0], c[1] + d[1])
                    if n not in dist and n not in level and n not in house:
                        dist[n] = dist[c] + 1
                        origin[n] = origin[c]
                        dq.append(n)
            for c, d in dist.items():
                if d and c not in level:
                    base = origin[c]
                    z = base + (-base) * d / reach
                    slope[c] = round(round(z / 0.35) * 0.35, 3)
        tops = {}
        for i in range(bound[0], bound[1]):
            for j in range(bound[2], bound[3]):
                c = (i, j)
                if c in house:
                    continue
                z = level.get(c, slope.get(c, 0.0))
                if c in sunk:
                    z = max(lo + 0.05, min(z, sunk[c]))
                elif c in landing:
                    z = max(z, landing[c])
                tops[c] = round(z, 2)
        # Überstand: ragt das Haus über tieferes Gelände hinaus (Erdgeschoss 0,5 m vor der Kellerwand),
        # läuft das Gelände darunter bis an die Wand weiter. Sonst klafft dort ein Spalt ohne Boden,
        # genau dort, wo man an der Kellerwand steht.
        self.ground_top = dict(tops)        # Standhöhe draußen: ohne die Zellen unter dem Haus
        low_floor = {}
        for f, g in self.grid.items():
            for c in g:
                low_floor[c] = min(low_floor.get(c, f), f)
        for _ in range(4):
            add = {}
            for c, f in low_floor.items():
                if c in tops:
                    continue
                for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    n = (c[0] + d[0], c[1] + d[1])
                    z = tops.get(n)
                    if z is not None and z <= f * FLOOR_H - 2.0 and z < add.get(c, (1e9,))[0]:
                        add[c] = (z, owner.get(n))
            if not add:
                break
            for c, (z, rid) in add.items():
                tops[c] = z
                if rid:
                    owner[c] = rid
        by_level = defaultdict(set)
        for c, z in tops.items():
            by_level[(z, owner.get(c))].add(c)
        for (z, rid), cells in by_level.items():
            room = self.rooms.get(rid, {})
            for n, ((i0, i1), j0, j1) in enumerate(_rects(cells)):
                props = {"room": rid, "room_name": room.get("name", rid)} if rid else {"terrain": True}
                # 1 cm Überlappung, sonst blitzen an den Stoßkanten feine Linien durch (lap: das Modell
                # ohne Durchdringungen, r6sim/model.py, nimmt sie wieder heraus)
                self.box(f"ground_{rid or 'gelaende'}_{len(self.boxes)}", "Außen", "outside" if rid else "terrain",
                         (i0 + i1) / 2 * CELL, (j0 + j1) / 2 * CELL, lo - 0.5 if z > lo else lo - 0.3, z,
                         (i1 - i0) * CELL + 0.01, (j1 - j0) * CELL + 0.01, lap=0.01, **props)
        # Außenbereiche über dem Boden (Balkon): Platte wie bisher, ohne die Zellen von Innenräumen
        for r in outs:
            if r["floor"] <= 0:
                continue
            cells = self._outside_rect_cells(r) - set(self.grid.get(r["floor"], {}))
            z = self.z(r["id"])
            for n, ((i0, i1), j0, j1) in enumerate(_rects(cells)):
                self.box(f"ground_{r['id']}_{n}", "Außen", "outside", (i0 + i1) / 2 * CELL, (j0 + j1) / 2 * CELL,
                         z - SLAB, z, (i1 - i0) * CELL, (j1 - j0) * CELL, room=r["id"],
                         room_name=r.get("name", r["id"]))

    def _stair_rails(self, holes):
        """Geländer um Treppenlöcher in der oberen Etage, außer an der Seite, an der man oben
        von der Treppe tritt. Nur Darstellung."""
        for p in self.portals.values():
            if p.get("kind") != "stairs" or p.get("ladder") or self.rooms[p["high_room"]].get("outside"):
                continue
            hi = self.rooms[p["high_room"]]
            g = self.grid.get(hi["floor"], {})
            hs = self.stair_cells.get((p["low_room"], p["high_room"]), set())
            z = hi["floor"] * FLOOR_H
            hx, hy = p["high"]
            lx, ly = p["low"]
            dx, dy = hx - lx, hy - ly
            n = math.hypot(dx, dy) or 1.0
            dx, dy = dx / n, dy / n
            posts = set()
            for (i, j) in hs:
                for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    o = (i + di, j + dj)
                    if o in hs or g.get(o) != hi["id"]:
                        continue
                    # Kante, über die man oben von der Treppe auf den Boden tritt: offen lassen
                    if di * dx + dj * dy > 0.7:
                        continue
                    if di:
                        x = (i + (1 if di > 0 else 0)) * CELL
                        self._rail(hi, (x, j * CELL), (x, (j + 1) * CELL), z, posts)
                    else:
                        y = (j + (1 if dj > 0 else 0)) * CELL
                        self._rail(hi, (i * CELL, y), ((i + 1) * CELL, y), z, posts)

    def _rail(self, room, a, b, z, posts):
        """Offenes Geländer von a nach b: Handlauf, Knieleiste und Pfosten an den Enden.
        Man sieht hindurch (Sicht zwischen den Etagen), nur Darstellung."""
        coll = FLOOR_NAMES.get(room["floor"], "x")
        (ax, ay), (bx, by) = a, b
        L = math.hypot(bx - ax, by - ay)
        alx = abs(by - ay) < 1e-9
        for zz, h in ((z + 0.95, 0.06), (z + 0.48, 0.04)):
            self.box(f"rail_{room['id']}_{len(self.boxes)}", coll, "railing", (ax + bx) / 2, (ay + by) / 2,
                     zz, zz + h, L if alx else 0.05, 0.05 if alx else L)
        for q in (a, b):
            k = (round(q[0], 2), round(q[1], 2), round(z, 2))
            if k in posts:
                continue
            posts.add(k)
            self.box(f"rail_post_{room['id']}_{len(self.boxes)}", coll, "railing", q[0], q[1], z, z + 1.01,
                     0.07, 0.07)


def build_boxes(data):
    b = Builder(data)
    boxes = b.build()
    return boxes, b.unrealized
