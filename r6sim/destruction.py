"""Zerstörung wie im echten Spiel: weiche Wände, Luken und Böden bekommen echte Löcher.

Jedes Loch hat eine Lage auf der Wand (Mitte im Grundriss, Breite, Unter- und Oberkante in Metern
über dem Boden der Etage). Daraus folgt alles Weitere:

- Sicht und Schüsse gehen nur durch das Loch selbst (Linie von Auge zu Auge in 3D), nicht mehr
  durch die ganze Wand. Ein kleines Einschussloch auf Kopfhöhe gibt eine schmale Sichtlinie,
  ein liegender Gegner dahinter bleibt unsichtbar.
- Durchgehen kann man erst, wenn ein Loch groß genug ist (Durchsteigen/Durchkriechen). Dann
  zählt die Wand für die Wegfindung als offen, und der Weg führt genau durch das Loch.
- Drohnen passen durch Löcher, die bis zum Boden reichen.
- Verstärkte Wände halten Schüsse, Nahkampf und Granaten aus; nur ein Hard Breach öffnet sie.
- Böden: Explosionen und gezielte Schüsse von oben machen Löcher in weiche Böden. Durch sie sieht
  (und schießt) man zwischen den Etagen (Vertikalspiel).

Arten (für den Viewer): bullet (Einschüsse), melee (Nahkampf), blast (Granate/Impact),
full (Sprengladung/Hard Breach), rotation, murder, hatch, floor.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .geometry import FLOOR_H, segments_intersect

# Größen in Metern
BULLET_W, BULLET_H = 0.12, 0.12      # erstes Einschussloch
BULLET_MAX_W, BULLET_MAX_H = 0.7, 0.6
PASS_W, PASS_Z0, PASS_H = 0.75, 1.0, 0.85   # so groß muss ein Loch zum Durchsteigen sein
DRONE_Z0, DRONE_W = 0.15, 0.3

# Materialien, durch die Kugeln gehen. "thick" ist die Dicke im Vergleich zu einer weichen Wand:
# Schaden hinter der Fläche = Schaden * (Wandfaktor der Waffe) ** thick. Alles eigene Schätzwerte [S].
# Harte Wände, verstärkte Wände und verstärkte Luken halten jede Kugel auf.
MATERIALS = {
    "wall": 1.0,        # weiche Wand (Gips auf Holzständern)
    "barricade": 0.5,   # Holzbarrikade an Tür oder Fenster
    "hatch": 1.2,       # geschlossene, nicht verstärkte Luke
    "floor": 1.5,       # weicher Boden bzw. Decke (Dielen auf Balken)
}
BAR_PEEK_HITS = 5       # so viele Einschüsse, bis man durch eine Barrikade sehen kann
BAR_BREAK_HITS = 18     # so viele, bis sie zerfällt
HATCH_BREAK_HITS = 20   # so viele Einschüsse, bis eine weiche Luke aufbricht


@dataclass
class Surface:
    """Eine Fläche, die ein Schuss durchschlägt."""
    kind: str               # wall | barricade | hatch | floor
    key: tuple | str | None # Link-Key (wall, barricade, hatch) oder Raum mit dem Boden (floor)
    x: float
    y: float
    z: float                # Höhe über dem Boden der Etage (bei floor/hatch: 0)
    u: float | None = None  # Lage entlang der Wand (nur wall mit bekannter Geometrie)


def pierce_factor(surfaces, wall: float) -> float:
    """Schadensfaktor nach allen durchschlagenen Flächen (wall = Wandfaktor der Waffe)."""
    f = 1.0
    for s in surfaces:
        f *= wall ** MATERIALS[s.kind]
    return f


@dataclass
class Hole:
    hid: int
    key: tuple
    u: float          # Lage entlang der Wand, vom Wandanfang (m)
    z0: float         # Unterkante über dem Boden der Etage
    z1: float
    w: float
    kind: str

    def covers(self, u: float, z: float, pad: float = 0.0) -> bool:
        return abs(u - self.u) <= self.w / 2 + pad and self.z0 - pad <= z <= self.z1 + pad


@dataclass
class FloorHole:
    hid: int
    room: str         # Raum, in dessen Boden das Loch ist (oben)
    floor: int
    x: float
    y: float
    r: float
    kind: str = "floor"


class Destruction:
    def __init__(self, layout, geom):
        self.L, self.G = layout, geom
        self.walls: dict[tuple, tuple] = {}    # Link-Key -> (x0, y0, x1, y1, floor) der weichen Wand
        for rid, segs in geom.room_segs.items():
            for x0, y0, x1, y1, kind, lk, _ in segs:
                if kind == "soft_wall" and lk is not None and lk not in self.walls:
                    self.walls[tuple(lk)] = (x0, y0, x1, y1, layout.rooms[rid].floor)
        self.holes: dict[tuple, list[Hole]] = {}
        self.floor_holes: list[FloorHole] = []
        self.vert: set = set()                 # (oben, unten) Raumpaare mit Bodenloch dazwischen
        self._n = 0
        self._below: dict[str, list] = {}
        # alle Wandsegmente pro Etage (jede Wand einmal), für Schussbahnen quer durch mehrere Räume
        self.floor_segs: dict[int, list] = {}
        self.floor_rooms: dict[int, list] = {}
        seen = set()
        for rid, segs in geom.room_segs.items():
            fl = layout.rooms[rid].floor
            self.floor_rooms.setdefault(fl, []).append(rid)
            for sg in segs:
                if id(sg) not in seen:
                    seen.add(id(sg))
                    rs = [layout.rooms[r] for r in sg[6].split("|") if r in layout.rooms]
                    ins = [r.floor for r in rs if not r.outside]
                    self.floor_segs.setdefault(ins[0] if ins else fl, []).append(sg)
        self.hard_floor = {r["id"] for r in layout.raw.get("rooms", []) if r.get("hard_floor")}
        self.hatches = {l.key: geom.portals.get(l.key) for l in layout.links.values()
                        if l.kind == "hatch" and geom.portals.get(l.key) and "x" in geom.portals[l.key]}
        self.hatch_hits: dict[tuple, int] = {}

    # ------------------------------------------------------------ Geometrie der Wand
    def wall(self, key):
        return self.walls.get(tuple(key))

    def length(self, key) -> float:
        x0, y0, x1, y1, _ = self.walls[key]
        return math.hypot(x1 - x0, y1 - y0)

    def project(self, key, p) -> float:
        """Lage eines Punkts entlang der Wand (m vom Anfang), auf die Wand begrenzt."""
        x0, y0, x1, y1, _ = self.walls[key]
        L = math.hypot(x1 - x0, y1 - y0) or 1.0
        u = ((p[0] - x0) * (x1 - x0) + (p[1] - y0) * (y1 - y0)) / L
        return max(0.0, min(L, u))

    def point(self, key, u: float) -> tuple:
        x0, y0, x1, y1, _ = self.walls[key]
        L = math.hypot(x1 - x0, y1 - y0) or 1.0
        return x0 + (x1 - x0) * u / L, y0 + (y1 - y0) * u / L

    def orient(self, key) -> str:
        x0, y0, x1, y1, _ = self.walls[key]
        return "v" if abs(x1 - x0) < abs(y1 - y0) else "h"

    # ------------------------------------------------------------ Löcher machen
    def _clamp_u(self, key, u: float, w: float) -> float:
        L = self.length(key)
        w = min(w, L)
        return max(w / 2, min(L - w / 2, u))

    def add(self, key, u: float, z0: float, z1: float, w: float, kind: str) -> Hole:
        """Neues Loch; überlappt es ein bestehendes, wachsen beide zu einem zusammen."""
        key = tuple(key)
        L = self.length(key)
        w = min(w, L)
        u = self._clamp_u(key, u, w)
        z0, z1 = max(0.0, z0), min(3.2, z1)
        lst = self.holes.setdefault(key, [])
        for h in lst:
            if abs(u - h.u) <= (w + h.w) / 2 + 0.05 and z0 <= h.z1 + 0.05 and z1 >= h.z0 - 0.05:
                lo, hi = min(h.u - h.w / 2, u - w / 2), max(h.u + h.w / 2, u + w / 2)
                h.u, h.w = (lo + hi) / 2, min(L, hi - lo)
                h.z0, h.z1 = min(h.z0, z0), max(h.z1, z1)
                h.kind = _bigger(h.kind, kind)
                return h
        self._n += 1
        h = Hole(self._n, key, u, z0, z1, w, kind)
        lst.append(h)
        return h

    def bullet(self, key, u: float, z: float) -> Hole:
        """Einschuss: kleine Löcher, viele Schüsse an dieselbe Stelle machen ein größeres
        (aber nie eines zum Durchsteigen, dafür braucht es Nahkampf oder Sprengstoff)."""
        key = tuple(key)
        for h in self.holes.get(key, []):
            if h.covers(u, z, pad=0.15):
                if h.kind == "bullet":
                    grow = 0.05
                    h.w = min(BULLET_MAX_W, h.w + grow)
                    h.z0, h.z1 = h.z0 - grow / 2, h.z1 + grow / 2
                    if h.z1 - h.z0 > BULLET_MAX_H:
                        mid = (h.z0 + h.z1) / 2
                        h.z0, h.z1 = mid - BULLET_MAX_H / 2, mid + BULLET_MAX_H / 2
                return h
        z = max(BULLET_H / 2, min(3.2 - BULLET_H / 2, z))      # nie über der Decke oder unter dem Boden
        return self.add(key, u, z - BULLET_H / 2, z + BULLET_H / 2, BULLET_W, "bullet")

    def melee(self, key, u: float, hits: int) -> Hole:
        """Nahkampf: jeder Schlag reißt mehr Gips heraus; ab etwa 4 Schlägen kann man durchsteigen."""
        w = min(1.1, 0.35 + 0.18 * hits)
        z0 = max(0.35, 1.05 - 0.2 * hits)
        z1 = min(1.95, 1.4 + 0.15 * hits)
        return self.add(key, u, z0, z1, w, "melee")

    def blast(self, key, u: float, power: float = 1.0) -> Hole:
        """Granate/Impact an der Wand: großes Loch, untere Kante über dem Boden (Fußleiste hält)."""
        w = 0.6 + 0.5 * power
        return self.add(key, u, 0.25, min(2.0, 1.1 + 0.6 * power), w, "blast")

    def full(self, key, u: float | None = None) -> Hole:
        """Sprengladung / Hard Breach: fast die ganze Wand, vom Boden bis über Kopfhöhe."""
        L = self.length(key)
        return self.add(key, L / 2 if u is None else u, 0.0, 2.3, min(L, 2.0), "full")

    # ------------------------------------------------------------ Abfragen
    def passable(self, key) -> bool:
        return any(h.w >= PASS_W and h.z0 <= PASS_Z0 and h.z1 - h.z0 >= PASS_H
                   for h in self.holes.get(tuple(key), ()))

    def drone_ok(self, key) -> bool:
        return any(h.z0 <= DRONE_Z0 and h.w >= DRONE_W for h in self.holes.get(tuple(key), ()))

    def pass_point(self, key):
        """Mitte des größten Durchstiegs (dort laufen Bots durch)."""
        best = max((h for h in self.holes.get(tuple(key), ())
                    if h.w >= PASS_W and h.z0 <= PASS_Z0 and h.z1 - h.z0 >= PASS_H),
                   key=lambda h: h.w, default=None)
        return self.point(key, best.u) if best else None

    def cross(self, key, p1, p2):
        """Wo schneidet die Linie p1-p2 die Wand? (Lage u entlang der Wand, Anteil t der Linie)"""
        x0, y0, x1, y1, _ = self.walls[key]
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        ex, ey = x1 - x0, y1 - y0
        den = dx * ey - dy * ex
        if abs(den) < 1e-9:
            return None
        t = ((x0 - p1[0]) * ey - (y0 - p1[1]) * ex) / den
        t = max(0.0, min(1.0, t))
        L = math.hypot(ex, ey) or 1.0
        u = ((p1[0] + dx * t - x0) * ex + (p1[1] + dy * t - y0) * ey) / L
        return max(0.0, min(L, u)), t

    def see_through(self, key, p1, p2, z1: float, z2: float) -> bool:
        """Geht die Linie von p1 (Augenhöhe z1) nach p2 (z2) durch ein Loch dieser Wand?"""
        holes = self.holes.get(tuple(key))
        if not holes:
            return False
        c = self.cross(key, p1, p2)
        if c is None:
            return False
        u, t = c
        z = z1 + (z2 - z1) * t
        return any(h.covers(u, z, pad=0.04) for h in holes)

    def dist(self, key, p) -> float:
        u = self.project(key, p)
        q = self.point(key, u)
        return math.hypot(q[0] - p[0], q[1] - p[1])

    # ------------------------------------------------------------ Böden
    def rooms_below(self, room: str) -> list:
        """Innenräume direkt unter diesem Raum (eine Etage tiefer, Grundflächen überlappen)."""
        if room not in self._below:
            r = self.L.rooms[room]
            out = []
            if not r.outside:
                mine = self.G.area.get(room, set())
                for o in self.L.rooms.values():
                    if o.floor == r.floor - 1 and not o.outside and mine & self.G.area.get(o.id, set()):
                        out.append(o.id)
            self._below[room] = out
        return self._below[room]

    def room_below_at(self, room: str, x: float, y: float) -> str | None:
        for o in self.rooms_below(room):
            if self.G.inside(o, x, y):
                return o
        return None

    def floor_hole(self, room: str, x: float, y: float, r: float, kind: str = "floor") -> FloorHole | None:
        """Loch im Boden von room (nur über einem Innenraum: der Boden darunter ist weich)."""
        below = self.room_below_at(room, x, y)
        if below is None:
            return None
        fl = self.L.rooms[room].floor
        for h in self.floor_holes:
            if h.room == room and math.hypot(h.x - x, h.y - y) < h.r + r:
                h.r = min(1.0, max(h.r, r) + 0.05)
                return h
        self._n += 1
        h = FloorHole(self._n, room, fl, x, y, r, kind)
        self.floor_holes.append(h)
        self.vert.add((room, below))
        return h

    def see_floor(self, pu, zu: float, ru: str, pl, zl: float, fu: int) -> bool:
        """Sichtlinie vom oberen Punkt (Augenhöhe zu über Etage fu) zum unteren durch ein Bodenloch."""
        if not self.floor_holes:
            return False
        if zu <= zl:
            return False
        plane = 0.0      # Boden der oberen Etage (relativ)
        t = (zu - plane) / (zu - zl)
        x = pu[0] + (pl[0] - pu[0]) * t
        y = pu[1] + (pl[1] - pu[1]) * t
        return any(h.floor == fu and h.room == ru and math.hypot(h.x - x, h.y - y) <= h.r
                   for h in self.floor_holes)

    def floor_cross(self, pu, zu: float, pl, zl: float):
        t = zu / (zu - zl) if zu > zl else 0.0
        return pu[0] + (pl[0] - pu[0]) * t, pu[1] + (pl[1] - pu[1]) * t


    # ------------------------------------------------------------ Schussbahn durch Materialien
    def room_at(self, floor: int, x: float, y: float) -> str | None:
        for r in self.floor_rooms.get(floor, ()):
            if self.G.inside(r, x, y):
                return r
        return None

    def _flat(self, p1, z1, p2, z2, fl, reinforced, destroyed, barricades, out) -> bool:
        """Schussbahn auf einer Etage: sammelt durchschlagene Flächen in out; False = aufgehalten."""
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        if abs(dx) + abs(dy) < 1e-6:
            return True
        for x0, y0, x1, y1, kind, lk, _ in self.floor_segs.get(fl, ()):
            if not segments_intersect(p1, p2, (x0, y0), (x1, y1)):
                continue
            if kind != "soft_wall" or lk is None:
                return False                      # harte Wand
            lk = tuple(lk)
            if lk in reinforced:
                return False
            ex, ey = x1 - x0, y1 - y0
            den = dx * ey - dy * ex
            t = 0.5 if abs(den) < 1e-9 else max(0.0, min(1.0, ((x0 - p1[0]) * ey - (y0 - p1[1]) * ex) / den))
            x, y, z = p1[0] + dx * t, p1[1] + dy * t, z1 + (z2 - z1) * t
            w = self.walls.get(lk)
            if w is not None and (w[0], w[1], w[2], w[3]) == (x0, y0, x1, y1):
                u = self.project(lk, (x, y))
                if any(h.covers(u, z, pad=0.04) for h in self.holes.get(lk, ())):
                    continue                      # durch ein Loch: nichts hält die Kugel auf
                out.append(Surface("wall", lk, x, y, z, u))
            elif lk in destroyed:
                continue
            else:
                out.append(Surface("wall", lk, x, y, z))
        for key, sg in barricades.items():
            p = self.G.portals.get(key) or {}
            if p.get("floor", fl) == fl and segments_intersect(p1, p2, (sg[0], sg[1]), (sg[2], sg[3])):
                out.append(Surface("barricade", key, (sg[0] + sg[2]) / 2, (sg[1] + sg[3]) / 2, (z1 + z2) / 2))
        return True

    def trace(self, p1, f1: int, z1: float, p2, f2: int, z2: float, reinforced=(), destroyed=(),
              barricades=None, limit: int = 2):
        """Welche Flächen durchschlägt ein Schuss von p1 (Etage f1, Höhe z1 über deren Boden) nach p2?
        Rückgabe: Liste der Flächen in beliebiger Reihenfolge, oder None, wenn die Kugel nicht
        ankommt (harte oder verstärkte Fläche im Weg, zu viele Flächen, mehr als eine Etage)."""
        barricades = barricades or {}
        out: list[Surface] = []
        if f1 == f2:
            if not self._flat(p1, z1, p2, z2, f1, reinforced, destroyed, barricades, out):
                return None
        elif abs(f1 - f2) == 1:
            (pu, zu, pl, zl, fu) = (p1, z1, p2, z2, f1) if f1 > f2 else (p2, z2, p1, z1, f2)
            c = self.floor_cross(pu, zu, pl, zl - FLOOR_H)
            ru = self.room_at(fu, *c)
            if ru is None or self.L.rooms[ru].outside or ru in self.hard_floor:
                return None
            below = self.room_below_at(ru, *c)
            if below is None:
                return None
            surf = None
            for key, p in self.hatches.items():
                if ru in key[:2] and below in key[:2] and math.hypot(p["x"] - c[0], p["y"] - c[1]) < 0.8:
                    if key in destroyed:
                        surf = False
                    elif key in reinforced:
                        return None
                    else:
                        surf = Surface("hatch", key, c[0], c[1], 0.0)
            if surf is None and not any(h.room == ru and math.hypot(h.x - c[0], h.y - c[1]) <= h.r
                                        for h in self.floor_holes):
                surf = Surface("floor", ru, c[0], c[1], 0.0)
            if surf:
                out.append(surf)
            if not self._flat(pu, zu, c, 0.0, fu, reinforced, destroyed, barricades, out) or \
                    not self._flat(c, FLOOR_H, pl, zl, fu - 1, reinforced, destroyed, barricades, out):
                return None
        else:
            return None
        return out if len(out) <= limit else None


_RANK = {"bullet": 0, "murder": 1, "drone": 1, "melee": 2, "blast": 3, "rotation": 4, "full": 5}


def _bigger(a: str, b: str) -> str:
    return a if _RANK.get(a, 0) >= _RANK.get(b, 0) else b
