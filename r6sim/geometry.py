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

from .blockout import CELL, Builder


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
        self._inner: dict[str, list] = {}
        for rid, cs in self.cells.items():
            s = set(cs)
            inner = [c for c in cs if all((c[0] + dx, c[1] + dy) in s
                                          for dx, dy in ((CELL, 0), (-CELL, 0), (0, CELL), (0, -CELL)))]
            self._inner[rid] = inner or cs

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
        return ((i + 0.5) * CELL, (j + 0.5) * CELL) in set(cs)

    def waypoints(self, a: str, b: str) -> list[tuple[float, float]]:
        """Punkte, über die man von Raum a nach Raum b kommt (Tür, Treppenenden, Luke)."""
        p = self.portals.get(tuple(sorted((a, b))))
        if p is None:
            ra, rb = self.rooms[a], self.rooms[b]
            return [((ra["x"] + rb["x"]) / 2, (ra["y"] + rb["y"]) / 2)]
        if p["kind"] == "stairs":
            if p["low_room"] == a:
                return [p["low"], p["high"]]
            return [p["high"], p["low"]]
        return [(p["x"], p["y"])]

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

    def clear(self, p1, r1: str, p2, r2: str, destroyed: set, blockers=()) -> bool:
        """Freie Linie zwischen zwei Positionen (gleiche Etage). Intakte Wände blockieren,
        zerstörte weiche Wände nicht. Fenster- und Türöffnungen sind Lücken in den Segmenten."""
        segs = self.room_segs.get(r1, []) + (self.room_segs.get(r2, []) if r2 != r1 else [])
        for x0, y0, x1, y1, kind, lk, _ in segs:
            if kind == "soft_wall" and lk in destroyed:
                continue
            if segments_intersect(p1, p2, (x0, y0), (x1, y1)):
                return False
        for x0, y0, x1, y1 in blockers:
            if segments_intersect(p1, p2, (x0, y0), (x1, y1)):
                return False
        return True

    def los(self, p1, r1: str, f1: int, p2, r2: str, f2: int, destroyed: set, blockers=()) -> bool:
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
                return self.clear(p1, r1, p2, r2, destroyed, blockers)
            c = (p["x"], p["y"])
            return math.dist(p1, c) < 6.0 and math.dist(p2, c) < 6.0
        return self.clear(p1, r1, p2, r2, destroyed, blockers)
