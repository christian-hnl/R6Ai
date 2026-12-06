"""Map als Graph aus Räumen und Verbindungen.

Engine-unabhängiges Format (JSON): rooms (id, floor, x, y, ...), links
(a, b, kind), sites. So lässt sich jede Map beschreiben, ohne Assets zu kopieren.
"""
from __future__ import annotations

import heapq
import zlib
import json
import math
import random
from dataclasses import dataclass, field

# Zeitkosten (Sekunden) zusätzlich zur Laufstrecke
CROSS_COST = {"door": 0.3, "window": 1.5, "stairs": 1.5, "ladder": 3.0, "hatch": 2.5,
              "overlook": 1.0, "soft_wall": 3.0, "hard_wall": 0.0, "open": 0.0}
RAPPEL_COST = 5.0   # Abseilen hoch zum Fenster, Fenster einschlagen, reinschwingen
# Durch welche Verbindungen man sehen kann (soft_wall erst nach Zerstörung)
LOS_KINDS = {"door", "window", "stairs", "overlook", "open"}
# Müssen erst geöffnet werden (Sprengladung, Schüsse); Luken sind zu Rundenbeginn geschlossen
BREAKABLE = {"soft_wall", "hatch"}


@dataclass
class Room:
    id: str
    name: str
    floor: int
    x: float
    y: float
    outside: bool = False
    spawn: str | None = None
    w: float = 8.0
    d: float = 8.0
    poly: list | None = None    # echter Umriss, wenn der Raum kein Rechteck ist


@dataclass
class Link:
    a: str
    b: str
    kind: str
    oneway: bool = False
    tag: str | None = None      # zweite Verbindung zwischen denselben Räumen (z. B. Tür UND weiche Wand)
    key: tuple = field(init=False)

    def __post_init__(self):
        self.key = tuple(sorted((self.a, self.b)))
        if self.tag:
            self.key += (str(self.tag),)


@dataclass
class Prop:
    """Objekt im Raum (Bett, Schneemobil, Theke ...), das Deckung gibt."""
    id: str
    name: str
    room: str
    x: float
    y: float
    w: float
    d: float
    height: str   # low | high


class Layout:
    def __init__(self, data: dict):
        self.raw = data
        self.name = data.get("name", "map")
        self.rooms: dict[str, Room] = {}
        for r in data["rooms"]:
            self.rooms[r["id"]] = Room(r["id"], r.get("name", r["id"]), r.get("floor", 0),
                                       r["x"], r["y"], r.get("outside", False), r.get("spawn"),
                                       r.get("w", 8.0), r.get("d", 8.0), r.get("poly"))
        self.links: dict[tuple, Link] = {}
        self.adj: dict[str, list[Link]] = {rid: [] for rid in self.rooms}
        for l in data["links"]:
            link = Link(l["a"], l["b"], l["kind"], l.get("oneway", False), l.get("tag"))
            if link.key in self.links:
                raise ValueError(f"Verbindung doppelt: {link.key} (zweite braucht ein 'tag')")
            self.links[link.key] = link
            self.adj[link.a].append(link)
            self.adj[link.b].append(link)
        self.sites: list[dict] = data["sites"]
        # Drohnenlöcher: kleine Durchlässe am Boden einer Wand, nur für Drohnen. Aus der Map-Datei
        # ("drone_holes": [[a, b], ...]) oder, wenn dort nichts steht, fest an etwa jeder zweiten Wand.
        if "drone_holes" in data:
            self.drone_holes = {tuple(sorted(k)) for k in data["drone_holes"]}
        else:
            self.drone_holes = {l.key for l in self.links.values()
                                if l.kind in ("soft_wall", "hard_wall")
                                and self.rooms[l.a].floor == self.rooms[l.b].floor
                                and zlib.crc32("|".join(l.key).encode()) % 2 == 0}
        # Feste Kameras der Verteidiger: aus der Map-Datei ("cameras": [Raum, ...]) oder, wenn dort
        # nichts steht, fest gewählt: zwei Außenbereiche und vier Innenräume mit den meisten Durchgängen
        # (Flure, Treppenhäuser). Positionen sind eigene Annahmen, nicht aus dem Vorbild übernommen.
        if "cameras" in data:
            self.cameras = [r for r in data["cameras"] if r in self.rooms]
        else:
            def score(rid):
                n = sum(1 for l in self.adj[rid] if l.kind in ("door", "open", "stairs"))
                return (-n, zlib.crc32(rid.encode()))
            site_rooms = {r for s in self.sites for r in s["rooms"]}
            outside = sorted((r for r in self.rooms if self.rooms[r].outside), key=score)[:2]
            inside = sorted((r for r in self.rooms if not self.rooms[r].outside and r not in site_rooms),
                            key=score)[:4]
            self.cameras = outside + inside
        self.props: dict[str, Prop] = {}
        self.room_props: dict[str, list[Prop]] = {rid: [] for rid in self.rooms}
        for p in data.get("props", []):
            pr = Prop(p["id"], p.get("name", p["id"]), p["room"], p["x"], p["y"], p["w"], p["d"],
                      p.get("height", "low"))
            self.props[pr.id] = pr
            self.room_props[pr.room].append(pr)

    @classmethod
    def load(cls, path: str) -> "Layout":
        with open(path, encoding="utf-8") as f:
            return cls(json.load(f))

    # --- Geometrie -----------------------------------------------------
    def dist(self, a: str, b: str) -> float:
        ra, rb = self.rooms[a], self.rooms[b]
        return math.hypot(ra.x - rb.x, ra.y - rb.y) + 4.0 * abs(ra.floor - rb.floor)

    def other(self, link: Link, room: str) -> str:
        return link.b if link.a == room else link.a

    def link(self, a: str, b: str) -> Link | None:
        return self.links.get(tuple(sorted((a, b))))

    def spawns(self) -> list[str]:
        return [r.id for r in self.rooms.values() if r.spawn == "attack"]

    # --- Durchgängigkeit & Sicht ----------------------------------------
    def rappel(self, link: Link) -> bool:
        """Fenster eine Etage über dem Außenbereich: nur per Abseilen erreichbar (dauert, ist laut)."""
        if link.kind != "window":
            return False
        ra, rb = self.rooms[link.a], self.rooms[link.b]
        if ra.outside == rb.outside:
            return False
        out, ins = (ra, rb) if ra.outside else (rb, ra)
        return ins.floor > out.floor

    def passable(self, link: Link, frm: str, destroyed: set, team: str) -> bool:
        if link.oneway and frm != link.a:
            return False
        if link.kind == "hard_wall":
            return False
        if link.kind in BREAKABLE:
            return link.key in destroyed
        return True

    def los(self, a: str, b: str, destroyed: set) -> bool:
        if a == b:
            return True
        link = self.link(a, b)
        if not link:
            return False
        if link.kind in LOS_KINDS:
            return True
        return link.kind in BREAKABLE and link.key in destroyed

    def neighbors(self, room: str) -> list[str]:
        cache = self.__dict__.setdefault("_nb_cache", {})
        if room not in cache:
            cache[room] = list(dict.fromkeys(self.other(l, room) for l in self.adj[room]))
        return cache[room]

    # --- Wegfindung -----------------------------------------------------
    def path(self, start: str, goal: str, team: str, destroyed: set, reinforced: set,
             speed: float = 4.0, can_breach: bool = False, danger: dict | None = None,
             noise: float = 0.0, rng: random.Random | None = None) -> list[str]:
        """Dijkstra über Zeitkosten. `danger` = Zusatzkosten je Raum (bekannte Gegner).
        `noise` > 0 macht die Route menschlich unperfekt."""
        rng = rng or random
        best = {start: 0.0}
        prev: dict[str, str] = {}
        pq = [(0.0, start)]
        while pq:
            c, room = heapq.heappop(pq)
            if room == goal:
                break
            if c > best.get(room, 1e18):
                continue
            for link in self.adj[room]:
                nxt = self.other(link, room)
                if link.oneway and room != link.a:
                    continue   # Einbahn (Luke von oben, Abseilen): auch mit Sprengladung nicht rückwärts
                if not self.passable(link, room, destroyed, team):
                    breachable = (can_breach and link.kind in BREAKABLE
                                  and link.key not in reinforced)
                    if not breachable:
                        continue
                step = self.dist(room, nxt) / speed + CROSS_COST.get(link.kind, 0.5)
                if self.rappel(link):
                    step += RAPPEL_COST
                if danger:
                    step += danger.get(nxt, 0.0)
                if noise > 0:
                    step *= 1.0 + rng.random() * noise
                nc = c + step
                if nc < best.get(nxt, 1e18):
                    best[nxt] = nc
                    prev[nxt] = room
                    heapq.heappush(pq, (nc, nxt))
        if goal not in best:
            return []
        out = [goal]
        while out[-1] != start:
            out.append(prev[out[-1]])
        return out[::-1]

    def hops(self, start: str, max_hops: int = 99) -> dict[str, int]:
        """Graph-Abstand in Räumen (ignoriert Wände nicht: für 'Nähe'). Gecacht, der Graph ist fest.
        Rückgabe nicht verändern."""
        cache = self.__dict__.setdefault("_hops_cache", {})
        key = (start, max_hops)
        if key not in cache:
            cache[key] = self._hops(start, max_hops)
        return cache[key]

    def _hops(self, start: str, max_hops: int) -> dict[str, int]:
        seen = {start: 0}
        frontier = [start]
        while frontier:
            nf = []
            for r in frontier:
                if seen[r] >= max_hops:
                    continue
                for n in self.neighbors(r):
                    if n not in seen:
                        seen[n] = seen[r] + 1
                        nf.append(n)
            frontier = nf
        return seen
