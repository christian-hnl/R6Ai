from __future__ import annotations

import math
import zlib
import random
from dataclasses import dataclass, field

from r6brain import (Action, AgentView, EnemyInfo, Layout, Observation, individual_profile,
                     make_brain, rank_profile)
from r6brain.personality import Personality, sample_personality
from r6brain.layout import CROSS_COST
from r6sim.geometry import MapGeometry
from r6sim.blockout import FLOOR_H

DT = 0.25
ROUND_TIME = 180.0
PLANT_TIME = 7.0
DEFUSE_TIME = 7.0
FUSE_TIME = 45.0
# Tempo je Stufe in m/s, an echten Runden geeicht (eigene Replays: Sprint liegt bei 4,2-4,7 m/s, schneller ist
# dort niemand; vorher 5,6/4,5, effektiv kamen die Bots aber nur auf rund 70 % davon, siehe _walk)
SPEED = {"sprint": 4.6, "run": 3.9, "walk": 2.8, "careful": 1.7, "sneak": 1.1}
LOUD = {"sprint": 3.2, "run": 2.2, "walk": 0.7, "careful": 0.12, "sneak": 0.05}
PRONE_SPEED = 0.7
FLASH_DELAY, FLASH_TIME = 1.0, 2.5
FRAG_DELAY = 1.6
SMOKE_TIME = 12.0
DRONE_TIME = 3.0
DRONE_SPEED = 5.0
PEEK_ADV = 0.08
DRONE_SCAN = 2.0
BODY_DMG = 34
RPS = 9.0


@dataclass
class Agent:
    id: int
    team: str
    slot: int
    brain: object
    room: str
    x: float
    y: float
    floor: int
    offset: tuple
    hp: int = 100
    alive: bool = True
    has_defuser: bool = False
    moving: bool = False
    holding: bool = False
    busy_until: float = 0.0
    at_spawn: bool = False      # drohnt noch abseits am Spawn: von drinnen nicht zu sehen
    watch: str | None = None    # Raum/Durchgang, auf den vorgezielt wird (Pre-Aim)
    route: list = field(default_factory=list)   # Zwischenpunkte im Raum (um Ecken, nie durch Wände)
    route_key: tuple | None = None
    stair: tuple | None = None  # ((x, y, Etage) unten/oben) solange man auf der Treppe ist
    wp_switch: int = 2          # bei wie vielen restlichen Wegpunkten der Raum wechselt
    prev_room: str | None = None
    arrive_at: float = 0.0      # Angreifer: Anmarsch vom (weiter entfernten) Spawn
    breaching: tuple | None = None
    channel: float = 0.0
    contacts: dict = field(default_factory=dict)   # enemy_id -> {"react": t, "shots": n, "expected": bool}
    damaged_by: int | None = None
    heard: list = field(default_factory=list)
    inbox: list = field(default_factory=list)
    note: str = ""
    cover: str | None = None        # Prop-ID, hinter dem der Agent gerade in Deckung ist
    stance: str = "stand"
    lean: int = 0
    move: str = "hold"
    gadget_hand: str | None = None
    gadgets: dict = field(default_factory=dict)
    blinded_until: float = -1.0
    shield_room: str | None = None
    wp: list = field(default_factory=list)          # Wegpunkte zum nächsten Raum (Tür, Treppe ...)
    wp_room: str | None = None
    hold_spot: tuple | None = None
    relocating: bool = False           # läuft gerade zu seinem Platz/zur Deckung (schaut dabei, wohin er läuft)
    hold_home: tuple | None = None     # Platz, um den herum sich der Bot am Ort bewegt
    hold_room: str | None = None
    next_reposition: float = 0.0
    next_micro: float = 0.0
    kills: int = 0
    hs_kills: int = 0
    look_pt: tuple | None = None     # Umschauen beim Laufen: Punkt, den man gerade checkt
    look_until: float = -1.0
    next_look: float = 0.0
    look_room: str | None = None
    yaw: float = 0.0            # Blickrichtung (Radiant, atan2(dy, dx) im Grundriss)


@dataclass
class Drone:
    """Fahrende Drohne: rollt vom Besitzer Raum für Raum zum Ziel (durch Türen, unter Barrikaden,
    durch Drohnenlöcher und offene Wände), meldet, was sie sieht, und kann abgeschossen werden."""
    id: int
    owner: Agent
    room: str
    x: float
    y: float
    floor: int
    rooms: list                 # restliche Räume bis zum Ziel
    pts: list = field(default_factory=list)
    alive: bool = True
    scan_until: float | None = None
    parked: bool = False
    seen: dict = field(default_factory=dict)   # Gegner-ID -> zuletzt gemeldet


@dataclass
class RoundResult:
    winner: str
    reason: str
    duration: float
    site: str
    planted: bool
    kills: list           # (t, killer_id, killer_team, victim_id, headshot)
    agents: list          # (id, team, rank, kills, alive)
    replay: dict | None = None
    plant_possible: bool = False   # Defuser-Träger stand ohne Gegner im Blick in der Site
    plant_tried: bool = False      # und hat zum Planten angesetzt


class Round:
    def __init__(self, layout: Layout, atk_rank: str, def_rank: str, seed: int,
                 site_index: int | None = None, record: bool = False, plans: dict | None = None,
                 personalities: dict | None = None, policies: dict | None = None,
                 explore: float = 0.0, log: bool = False):
        self.L = layout
        self.G = MapGeometry.for_layout(layout)
        self.rng = random.Random(seed)
        self.t = 0.0
        self.destroyed: set = set()
        self.reinforced: set = set()
        self.barricades: dict = {}      # Link-Key -> Segment (Holzbarrikade an Tür/Fenster)
        self.peek: set = set()          # Schusslöcher: Sicht ja, Durchgang nein
        self.drones: list[Drone] = []
        self.planted = False
        self.plant_room: str | None = None
        self.plant_t = 0.0
        self.defuser_room: str | None = None
        self.site_found = False   # Angreifer haben die echte Site gefunden
        self.kills: list = []
        self.events: list = []
        self.frames: list = []
        self.record = record
        self.smoke: dict[str, float] = {}      # Raum -> Rauch bis
        self.wires: set = set()                # Link-Keys mit Stacheldraht
        self.pending: list[tuple] = []         # (Zeitpunkt, Art, Werfer, Raum)
        self.planting_room: str | None = None  # wird gerade geplantet (hörbar)
        self.plant_possible = self.plant_tried = False   # Träger stand ungestört in der Site / hat angesetzt
        self.defusing_room: str | None = None
        pers_rng = random.Random(seed * 7919 + 17)
        si = site_index if site_index is not None else self.rng.randrange(len(layout.sites))
        self.site = layout.sites[si]
        self.agents: list[Agent] = []
        self.ranks = {"attack": atk_rank, "defend": def_rank}
        tseed = {"attack": self.rng.randrange(1 << 30), "defend": self.rng.randrange(1 << 30)}
        for team in ("defend", "attack"):
            base = rank_profile(self.ranks[team])
            for slot in range(5):
                prof = individual_profile(base, self.rng)
                aid = len(self.agents)
                pers = (personalities or {}).get(aid) or sample_personality(pers_rng)
                brain = make_brain(layout, team, slot, prof, self.rng.randrange(1 << 30), tseed[team],
                                   (plans or {}).get(team), pers, (policies or {}).get(team), explore, log)
                off = (self.rng.uniform(-3, 3), self.rng.uniform(-3, 3))
                ag = Agent(aid, team, slot, brain, "", 0, 0, 0, off)
                ag.gadgets = self._loadout(team, slot, pers)
                ag.weapon = self._weapon(team, slot, pers)
                self.agents.append(ag)
        self._setup()

    # ---------------------------------------------------------------- Setup
    @staticmethod
    def _loadout(team: str, slot: int, pers: Personality) -> dict:
        """Generische Gadgets (keine Operator-Kopien)."""
        if team == "attack":
            g = {"drone": 2}
            g[pers.fav_attack] = 1 if pers.fav_attack == "frag" else 2
            if slot in (0, 3):
                g["breach"] = 2
            if slot == 2:
                g["hard_breach"] = 1
            return g
        return {pers.fav_defend: 1 if pers.fav_defend == "shield" else 2}

    @staticmethod
    def _weapon(team: str, slot: int, pers: Personality) -> str:
        """Generische Hauptwaffe, nur für die Anzeige (Ego-Sicht im Dashboard); die Treffer-Mechanik
        hängt am Rang, nicht an der Waffe. Feste Wahl aus Persönlichkeit und Rolle, ohne Zufall."""
        if team == "attack":
            if slot in (0, 3) and pers.aggression > 0.55:
                return "smg"
            return "assault_rifle"
        if pers.role == "roamer" or pers.aggression > 0.6:
            return "smg"
        return "shotgun" if slot % 3 == 1 else "smg"

    def _probes(self, room: str):
        cache = self.__dict__.setdefault("_probe_cache", {})
        if room not in cache:
            # fester Seed aus dem Namen (hash() ist pro Python-Prozess zufällig: sonst wäre eine
            # Runde mit gleichem Seed in einem anderen Prozess, z. B. im Dashboard, eine andere)
            prng = random.Random(zlib.crc32(room.encode()) & 0xFFFF)
            cache[room] = [self.G.spot(room, prng) for _ in range(4)]
        return cache[room]

    def _probes_from(self, room: str, o: str):
        """Punkte im Nachbarraum o, von denen aus man durch den Durchgang nach room schaut."""
        cache = self.__dict__.setdefault("_probe_cache2", {})
        key = (room, o)
        if key not in cache:
            pts = list(self._probes(o))
            p = self.G.portals.get(tuple(sorted((room, o))))
            if p and "x" in p and p.get("kind") in ("door", "window", "soft_wall", "open"):
                r = self.L.rooms[room]
                dx, dy = p["x"] - r.x, p["y"] - r.y
                n = math.hypot(dx, dy) or 1.0
                dx, dy = dx / n, dy / n
                for dist in (3.0, 8.0, 15.0):
                    for lat in (-3.0, 0.0, 3.0):
                        q = (p["x"] + dx * dist - dy * lat, p["y"] + dy * dist + dx * lat)
                        if self.G.inside(o, *q):
                            pts.append(q)
            cache[key] = pts
        return cache[key]

    def _exposure(self, pt, room: str, floor: int, avoid) -> int:
        n = 0
        for o in avoid:
            of = self.L.rooms[o].floor
            for q in self._probes_from(room, o):
                if self.G.los(pt, room, floor, q, o, of, self._open(), self.barricades.values()):
                    n += 1
        return n

    def _covered_spot(self, room: str, avoid, cands):
        """Platz wählen, der möglichst keine Sichtlinie zu gefährlichen Nachbarräumen hat
        (nicht im offenen Fenster stehen, nicht vor der Tür droneN)."""
        if not avoid:
            return cands[0]
        fl = self.L.rooms[room].floor
        return min(cands, key=lambda c: self._exposure(c, room, fl, avoid) + self.rng.random() * 0.5)

    def _place(self, ag: Agent, room: str):
        r = self.L.rooms[room]
        x, y = self.G.spot(room, self.rng)
        if ag.team == "attack" and r.outside:
            # Spawn liegt abseits vom Gebäude, nicht direkt vor einer Tür
            doors = [self.G.waypoints(room, n)[0] for n in self.L.neighbors(room)
                     if not self.L.rooms[n].outside]
            if doors:
                cands = [self.G.spot(room, self.rng) for _ in range(8)]
                x, y = max(cands, key=lambda c: min(math.dist(c, d) for d in doors))
        elif ag.team == "defend":
            avoid = [n for n in self.L.neighbors(room) if self.L.rooms[n].outside]
            if avoid and self.rng.random() < 0.6 + 0.4 * ag.brain.skill:
                x, y = self._covered_spot(room, avoid, [self.G.spot(room, self.rng) for _ in range(8)])
        ag.room, ag.x, ag.y, ag.floor = room, x, y, r.floor

    def _setup(self):
        defs = [a for a in self.agents if a.team == "defend"]
        atks = [a for a in self.agents if a.team == "attack"]
        reinf = []
        destroy = []
        peeks = []
        for d in defs:
            act = d.brain.setup(site_rooms=self.site["rooms"])
            self._place(d, act.move_to)
            reinf += act.reinforce
            g = act.gadget or {}
            if g.get("type") == "wire" and d.gadgets.get("wire"):
                for key in g.get("links", [])[: d.gadgets["wire"]]:
                    self.wires.add(tuple(key))
                    d.gadgets["wire"] -= 1
            elif g.get("type") == "shield" and d.gadgets.get("shield"):
                d.shield_room = g["room"]
                d.gadgets["shield"] -= 1
            for key in act.destroy[:1]:
                # mit Impact-Granate oder per Nahkampf/Schrotflinte (dauert in der Vorbereitung nur länger)
                if d.gadgets.get("impact"):
                    d.gadgets["impact"] -= 1
                destroy.append(tuple(key))
            peeks += [(tuple(k), d.id) for k in act.peek]
        self.rng.shuffle(reinf)
        self.reinforced = set(reinf[:10])
        self._barricade(defs)
        for key in destroy:
            if key not in self.reinforced:
                self.destroyed.add(key)
                self._hole("rotation", key)
        for key, by in peeks:
            if key not in self.reinforced and key not in self.destroyed:
                self.peek.add(key)
                self._hole("murder", key, by)
        for key in sorted(self.L.drone_holes):
            self._hole("drone", key)
        prep = ({"t": 0, "type": "prep", "wires": [list(k) for k in sorted(self.wires)],
                            "barricades": [list(k) for k in self.barricades],
                            "holes": [list(k) for k in destroy],
                            "shields": {d.id: d.shield_room for d in defs if d.shield_room}})
        # Drohnenphase: je besser das Team, desto mehr Verteidiger werden gefunden
        intel_q = sum(a.brain.p.intel for a in atks) / len(atks)
        intel = [EnemyInfo(d.id, d.room, 0.0, "intel") for d in defs if self.rng.random() < intel_q * 0.75]
        # gutes Droning findet die Site schon in der Vorbereitung
        # (Vorbereitungsphase: 45 s Drohnen; ab Silber findet man das Objective fast immer, Copper oft nicht) [S]
        self.site_found = self.rng.random() < min(0.95, 0.35 + 0.75 * intel_q)
        found = list(self.site["rooms"]) if self.site_found else None
        for a in atks:
            act = a.brain.setup(intel=list(intel), site_rooms=found)
            self._place(a, act.spawn)
            # Der echte Spawn liegt weiter weg als unser Außenbereich: Anmarsch 6-12 s,
            # in der Zeit ist der Angreifer noch nicht am Gebäude (Drohnen fahren schon)
            a.arrive_at = a.busy_until = self.rng.uniform(6, 12)
        self.rng.choice(atks).has_defuser = True
        self.events.append({"t": 0, "type": "setup", "site": self.site["name"],
                            "intel": [i.id for i in intel], "reinforced": [list(k) for k in sorted(self.reinforced)]})
        self.events.append(prep)
        self.events.sort(key=lambda e: e["type"] == "hole")   # setup und prep bleiben vorn

    # ---------------------------------------------------------------- Helpers
    def enemies(self, ag: Agent):
        return [o for o in self.agents if o.team != ag.team and o.alive]

    def mates(self, ag: Agent):
        return [o for o in self.agents if o.team == ag.team and o.id != ag.id]

    def view(self, ag: Agent) -> AgentView:
        return AgentView(ag.id, ag.room, ag.hp, ag.alive, ag.moving, ag.has_defuser, (ag.x, ag.y))

    def _near_rooms(self, room: str) -> set:
        """Räume, aus denen man Schritte hört: direkt verbunden (auch durch Wände/Böden)
        plus übereinander liegende Räume."""
        r0 = self.L.rooms[room]
        out = set(self.L.neighbors(room)) | {room}
        for r in self.L.rooms.values():
            if abs(r.floor - r0.floor) == 1 and math.hypot(r.x - r0.x, r.y - r0.y) < 10:
                out.add(r.id)
        return out

    # ---------------------------------------------------------------- Tick
    def _los(self, ra: str, rb: str) -> bool:
        if ra != rb and (ra in self.smoke or rb in self.smoke):
            return False
        return self.L.los(ra, rb, self._open())

    def _open(self) -> set:
        """Alles, wodurch man sehen kann: zerstörte Wände, offene Luken und Schusslöcher."""
        return self.destroyed | self.peek if self.peek else self.destroyed

    def _hole(self, kind: str, key, by=None):
        """Loch-Ereignis mit Weltkoordinaten (Meter) für den Viewer."""
        key = tuple(key)
        p = self.G.portals.get(key)
        ev = {"t": round(self.t, 2), "type": "hole", "by": by, "link": list(key), "kind": kind}
        if p and "x" in p:
            z = p.get("floor", 0) * FLOOR_H
            z0, z1, w = {"full": (0.0, 2.3, 1.8), "rotation": (0.0, 1.9, 1.2), "murder": (1.2, 1.7, 0.5),
                         "drone": (0.0, 0.25, 0.35), "hatch": (0.0, 0.0, 1.5)}[kind]
            ev.update(x=round(p["x"], 2), y=round(p["y"], 2), z0=round(z + z0, 2), z1=round(z + z1, 2), w=w,
                      orient=p.get("orient"))
        self.events.append(ev)

    def _hidden(self, a: Agent, e: Agent) -> bool:
        """Wer noch am Spawn drohnt, steht abseits vom Gebäude in Deckung: von drinnen sieht man
        ihn nicht (und er nicht hinein). Ausnahme: ein Verteidiger, der gezielt den Spawn peekt."""
        for x, y in ((a, e), (e, a)):
            if x.at_spawn and not self.L.rooms[y.room].outside and not y.note.startswith("Spawnpeek"):
                return True
        return False

    def _effects(self):
        """Gadget-Wirkungen, die zeitverzögert eintreten (Drohne, Flash, Frag, Rauch)."""
        self.smoke = {r: t for r, t in self.smoke.items() if t > self.t}
        due = [p for p in self.pending if p[0] <= self.t]
        self.pending = [p for p in self.pending if p[0] > self.t]
        for _, kind, thrower, room in due:
            if kind == "drone":
                found = [e for e in self.enemies(thrower) if e.room == room]
                for e in found:
                    if self.rng.random() < 0.45 + 0.5 * thrower.brain.p.intel:
                        info = EnemyInfo(e.id, room, self.t, "intel")
                        thrower.heard.append(info)
                        for m in self.mates(thrower):
                            if m.alive:
                                m.inbox.append(info)
                if any(r == room for r in self.site["rooms"]):
                    self.site_found = True
            elif kind == "flash":
                for g in self.agents:
                    if g.alive and g.room == room and self._cover_h(g) != "high":
                        if self.rng.random() < 0.8:
                            g.blinded_until = self.t + FLASH_TIME * self.rng.uniform(0.6, 1.0)
            elif kind == "frag":
                for g in [g for g in self.agents if g.alive and g.room == room]:
                    if self.rng.random() < 0.75:
                        dmg = self.rng.uniform(30, 110) * (0.4 if self._cover_h(g) else 1.0)
                        if g.stance == "prone":
                            dmg *= 0.7
                        g.hp -= int(dmg)
                        g.damaged_by = thrower.id if g.team != thrower.team else None
                        if g.hp <= 0:
                            self._kill(thrower, g, False, weapon="frag")

    # ---------------------------------------------------------------- Drohnen
    def _drone_pass(self, link, frm: str) -> bool:
        if link.oneway and frm != link.a:
            return False
        if link.kind in ("soft_wall", "hard_wall", "hatch"):
            return link.key in self.destroyed or (link.kind != "hatch" and link.key in self.L.drone_holes)
        if link.kind == "window":
            return link.key not in self.barricades      # unter Tür-Barrikaden passt sie durch, Fenster nicht
        return link.kind != "ladder"

    def _drone_route(self, start: str, goal: str) -> list | None:
        prev = {start: None}
        frontier = [start]
        while frontier and goal not in prev:
            nf = []
            for r in frontier:
                for l in self.L.adj[r]:
                    n = self.L.other(l, r)
                    if n not in prev and self._drone_pass(l, r):
                        prev[n] = r
                        nf.append(n)
            frontier = nf
        if goal not in prev:
            return None
        out = [goal]
        while prev[out[-1]] is not None:
            out.append(prev[out[-1]])
        return out[::-1]

    def _drones_step(self):
        for d in self.drones:
            if not d.alive:
                continue
            if not d.owner.alive:
                d.parked = True
            if not d.parked:
                if d.scan_until is not None:
                    d.parked = self.t >= d.scan_until
                else:
                    if not d.pts:
                        if d.rooms:
                            wp = self.G.waypoints(d.room, d.rooms[0])
                            d.pts = self.G.route(d.room, (d.x, d.y), wp[0]) + list(wp[1:])
                        else:
                            r = self.L.rooms[d.room]
                            d.pts = self.G.route(d.room, (d.x, d.y), self.G.nearest_cell(d.room, (r.x, r.y)))
                            d.scan_until = -1.0      # Marker: letzter Abschnitt
                    step = DRONE_SPEED * DT
                    while d.pts and step > 0:
                        px, py = d.pts[0]
                        dist = math.hypot(px - d.x, py - d.y)
                        if dist <= step:
                            d.x, d.y = px, py
                            step -= dist
                            d.pts.pop(0)
                        else:
                            d.x += (px - d.x) * step / dist
                            d.y += (py - d.y) * step / dist
                            step = 0
                    if not d.pts:
                        if d.scan_until == -1.0:
                            d.scan_until = self.t + DRONE_SCAN
                        elif d.rooms:
                            d.room = d.rooms.pop(0)
                            d.floor = self.L.rooms[d.room].floor
                    elif d.scan_until == -1.0:
                        d.scan_until = None
            # Sehen: Gegner im selben Raum werden nach kurzer Zeit erkannt und ans Team gemeldet
            if not d.parked:
                p_see = 1 - (1 - (0.45 + 0.5 * d.owner.brain.p.intel)) ** (DT / 1.5)
                for e in self.enemies(d.owner):
                    if e.room == d.room and self.t - d.seen.get(e.id, -9) > 4 and self.rng.random() < p_see:
                        d.seen[e.id] = self.t
                        info = EnemyInfo(e.id, d.room, self.t, "intel")
                        d.owner.heard.append(info)
                        for m in self.mates(d.owner):
                            if m.alive:
                                m.inbox.append(info)
                if d.room in self.site["rooms"]:
                    self.site_found = True
            # Abschießen: Verteidiger im Raum bemerken die Drohne (gute schneller) und zerstören sie
            for g in self.enemies(d.owner):
                if g.room == d.room and not g.contacts and self.t >= g.blinded_until \
                        and self.rng.random() < (0.08 if d.parked else 0.28) * g.brain.p.spot * DT:
                    d.alive = False
                    self.events.append({"t": round(self.t, 2), "type": "drone_destroyed", "by": g.id,
                                        "drone": d.id, "owner": d.owner.id, "room": d.room})
                    for o in self.enemies(g):
                        if o.room in self.L.hops(g.room, 1):
                            o.heard.append(EnemyInfo(g.id, g.room, self.t, "heard"))
                    break

    def _aim_yaw(self, a: Agent, act: Action, px: float, py: float):
        tx = ty = None
        if act.engage is not None and act.engage in a.contacts:
            e = self.agents[act.engage]
            tx, ty = e.x, e.y
        elif a.holding and a.watch and not a.relocating:
            tx, ty = self.G.waypoints(a.room, a.watch)[0]
        elif a.moving and math.hypot(a.x - px, a.y - py) > 0.15:
            # Blick in Laufrichtung, aber nur bei echtem Laufen: das Zappeln beim Stehen (_jitter)
            # ließ den Blick sonst ständig in zufällige Richtungen drehen
            tx, ty = a.x + (a.x - px), a.y + (a.y - py)
            heading = math.atan2(a.y - py, a.x - px)
            if act.look is not None:
                # gelernter Blick (aus echten Runden): so weit neben der Laufrichtung; liegt ein Durchgang
                # in der Nähe dieses Winkels, wird genau der gecheckt
                tx, ty = self._look_dir(a, heading + math.radians(act.look))
            else:
                look = self._look_around(a, heading)
                if look:
                    tx, ty = look
        if tx is not None and (abs(tx - a.x) > 1e-6 or abs(ty - a.y) > 1e-6):
            want = math.atan2(ty - a.y, tx - a.x)
            diff = (want - a.yaw + math.pi) % (2 * math.pi) - math.pi
            if act.engage is not None:
                # Flick aufs Ziel: schnell, gute Spieler fast ohne Nachkorrektur
                lim = 9.0 * DT
                step = diff
            else:
                # sonst weich: höchstens ~270 Grad pro Sekunde und zum Ende hin langsamer (kein Ruck)
                lim = 4.7 * DT
                step = diff * 0.6 if abs(diff) > 0.05 else diff
            a.yaw = (a.yaw + max(-lim, min(lim, step)) + math.pi) % (2 * math.pi) - math.pi

    def step(self):
        alive = [a for a in self.agents if a.alive]
        self._effects()
        self._drones_step()
        perc = {}
        pos0 = {a.id: (a.x, a.y) for a in alive}
        alive = [a for a in alive if a.alive]
        # 1) Wahrnehmung
        for a in alive:
            if self.t < a.arrive_at:
                continue
            for e in self.enemies(a):
                if self.t < e.arrive_at:
                    continue
                if not self._hidden(a, e) and self._los(a.room, e.room) and self.G.los((a.x, a.y), a.room, a.floor, (e.x, e.y), e.room,
                                                            e.floor, self._open(), self.barricades.values()):
                    if e.id not in a.contacts:
                        known = a.brain.known.get(e.id)
                        # Pre-Aim: wer den Winkel hält, aus dem der Gegner kommt, ist schneller
                        expected = bool(a.holding and (
                            (known and known.room in (e.room, *self.L.neighbors(e.room)))
                            or (a.watch is not None and e.room in (a.watch, a.room)
                                and (e.room != a.room or e.prev_room == a.watch))))
                        # Prefire: wer den Raum gerade gedrohnt/gecallt bekommen hat, geht mit dem
                        # Fadenkreuz schon auf der Position rein (je besser, desto verlässlicher)
                        if (not expected and not a.holding and known and known.room == e.room
                                and self.t - known.t < 6 and self.rng.random() < 0.25 + a.brain.p.crosshair):
                            expected = True
                        # Angreifer gehen mit vorgezielten Standard-Winkeln auf die Site (sie wissen, dass dort wer sitzt)
                        if (not expected and a.team == "attack" and e.room in a.brain.site
                                and self.rng.random() < 0.15 + 0.9 * a.brain.p.crosshair):
                            expected = True
                        # auf Distanz (z. B. durchs Fenster ins dunkle Haus) sieht man schlechter
                        dist = math.dist((a.x, a.y), (e.x, e.y))
                        far = min(1.0, max(0.2, 1.3 - dist / 20.0))
                        if self.L.rooms[a.room].outside != self.L.rooms[e.room].outside:
                            far *= 0.5   # Hell/Dunkel-Kontrast und kleine Fensteröffnung [S]
                        if self.rng.random() < far * a.brain.human.spot_chance(
                                DT, a.room == e.room, e.moving, expected, self._cover_h(e), e.stance, e.lean,
                                self.t < a.blinded_until, e.room in self.smoke):
                            # Peeker's Advantage: wer in den Winkel schwingt, ist einen Moment früher dran
                            peek = PEEK_ADV if e.moving and not a.moving else 0.0
                            a.contacts[e.id] = {"react": self.t + a.brain.human.reaction_time(expected) + peek,
                                                "shots": 0, "expected": expected}
                else:
                    a.contacts.pop(e.id, None)
            for cid in list(a.contacts):
                if not self.agents[cid].alive:
                    a.contacts.pop(cid)

        # 2) Entscheidungen
        actions: dict[int, Action] = {}
        tl = ROUND_TIME - self.t if not self.planted else FUSE_TIME - (self.t - self.plant_t)
        for a in alive:
            obs = Observation(
                t=self.t, time_left=tl, team=a.team, slot=a.slot, me=self.view(a),
                teammates=[self.view(m) for m in self.mates(a)],
                visible_enemies=[EnemyInfo(cid, self.agents[cid].room, self.t, "seen") for cid in a.contacts],
                heard=a.heard, callouts=a.inbox, damaged_by=a.damaged_by,
                destroyed=self.destroyed, reinforced=self.reinforced, planted=self.planted,
                plant_room=self.plant_room,
                defuser_room=self.defuser_room if a.team == "attack" else None,
                site_rooms=self.site["rooms"] if (a.team == "defend" or self.site_found) else None,
                enemies_alive=len(self.enemies(a)), gadgets=dict(a.gadgets),
                blinded=self.t < a.blinded_until, smoked=set(self.smoke),
                wires=self.wires if a.team == "defend" else set(),
                plant_heard=self.planting_room if a.team == "defend" and self.planting_room
                and a.room in self.L.hops(self.planting_room, 3) else None,
                defuse_heard=self.defusing_room if a.team == "attack" else None,
                mate_planting=self.planting_room if a.team == "attack" else None)
            if self.record and (a.contacts or a.heard):
                perc[a.id] = {"seen": list(a.contacts), "heard": sorted({i.id for i in a.heard})}
            a.heard, a.inbox, a.damaged_by = [], [], None
            act = a.brain.act(obs)
            actions[a.id] = act
            a.note = act.note
            for c in act.callouts:
                for m in self.mates(a):
                    if m.alive:
                        m.inbox.append(c)

        # Angreifer erkennen die Site, sobald einer drin oder direkt daneben ist (Defuser-Objekt sichtbar)
        if not self.site_found:
            near = set(self.site["rooms"]) | {n for r in self.site["rooms"] for n in self.L.neighbors(r)
                                              if self._los(n, r)}
            if any(a.team == "attack" and a.room in near for a in alive):
                self.site_found = True
                self.events.append({"t": self.t, "type": "site_found"})
        # 3) Bewegung, Plant, Defuse
        self.planting_room = self.defusing_room = None
        for a in alive:
            self._move(a, actions[a.id])
        if not self.planted:
            if self.planting_room:
                self.plant_possible = self.plant_tried = True
            elif any(a.has_defuser and a.room in self.site["rooms"] and not a.contacts for a in alive):
                self.plant_possible = True
        # 4) Kampf (gleichzeitig: Trades sind möglich)
        self._combat(alive, actions)
        # 5) Geräusche
        for a in alive:
            if a.alive and a.moving:
                for e in self.enemies(a):
                    if e.room in self._near_rooms(a.room) and e.id not in [c for c in e.contacts]:
                        if self.rng.random() < e.brain.human.hear_chance(DT, LOUD.get(getattr(a, "_speed", "walk"), 0.7)
                                                                         * (0.3 if a.stance == "prone" else 1.0)):
                            e.heard.append(EnemyInfo(a.id, a.room, self.t, "heard"))
        for a in alive:
            if a.alive:
                self._aim_yaw(a, actions[a.id], *pos0[a.id])
        if self.record:
            # jeder Tick: zwischen zwei Frames läuft der Viewer gerade, also müssen die Ecken
            # (Türen, Treppen) als eigene Frames drin sein, sonst schneidet die Linie durch die Wand
            self.frames.append({"t": round(self.t, 2), "agents": [
                [g.id, g.team, round(g.x, 2), round(g.y, 2), self._floor_z(g), g.room, g.hp, int(g.alive),
                 int(g.has_defuser), g.note, g.cover, g.stance, g.lean, g.move, g.gadget_hand]
                for g in self.agents],
                "aim": {g.id: actions[g.id].engage for g in self.agents
                        if g.id in actions and actions[g.id].engage is not None},
                "yaw": {g.id: round(g.yaw, 2) for g in self.agents if g.alive},
                "drones": [[d.id, d.owner.id, round(d.x, 2), round(d.y, 2), d.floor, int(d.alive)]
                           for d in self.drones],
                "perc": perc})
        self.t += DT

    def _use_gadget(self, a: Agent, g: dict):
        typ, room = g.get("type"), g.get("room")
        if not a.gadgets.get(typ) or not room:
            return
        if typ in ("flash", "frag") and room != a.room and room not in self.L.neighbors(a.room):
            return
        a.gadgets[typ] -= 1
        a.gadget_hand = typ
        if typ == "smoke":
            self.smoke[room] = self.t + SMOKE_TIME
        elif typ == "drone":
            route = self._drone_route(a.room, room) or [a.room]
            self.drones.append(Drone(len(self.drones), a, a.room, a.x, a.y, a.floor, route[1:]))
        else:
            delay = {"flash": FLASH_DELAY, "frag": FRAG_DELAY}[typ]
            self.pending.append((self.t + delay, typ, a, room))
        self.events.append({"t": self.t, "type": "gadget", "by": a.id, "gadget": typ, "room": room,
                            "target": room})

    def _move(self, a: Agent, act: Action):
        a.moving = False
        a.relocating = False
        a.holding = act.hold
        a.watch = act.watch if act.hold else None
        a.at_spawn = act.at_spawn and self.L.rooms[a.room].outside
        a._speed = act.speed
        a.stance, a.lean = act.stance, act.lean
        a.gadget_hand = None
        a.move = "hold" if act.hold or act.plant or act.defuse else act.speed
        if act.gadget:
            self._use_gadget(a, act.gadget)
        if a.breaching:
            if self.t >= a.busy_until:
                self.destroyed.add(a.breaching)
                self.peek.discard(a.breaching)
                self.events.append({"t": self.t, "type": "breach", "by": a.id, "wall": list(a.breaching)})
                self._hole("hatch" if self.L.links[a.breaching].kind == "hatch" else "full", a.breaching, a.id)
                for e in self.enemies(a):
                    if e.room in self.L.hops(a.room, 2):
                        e.heard.append(EnemyInfo(a.id, a.room, self.t, "heard"))
                a.breaching = None
            return
        if self.t < a.busy_until:
            return
        # Plant / Defuse
        if act.plant and a.has_defuser and a.room in self.site["rooms"] and not self.planted:
            a.channel += DT
            self.planting_room = a.room
            if a.channel >= PLANT_TIME:
                self.planted, self.plant_room, self.plant_t = True, a.room, self.t
                self.events.append({"t": self.t, "type": "plant", "by": a.id, "room": a.room})
            return
        if act.defuse and self.planted and a.room == self.plant_room:
            a.channel += DT
            self.defusing_room = a.room
            if a.channel >= DEFUSE_TIME:
                self.events.append({"t": self.t, "type": "defuse", "by": a.id})
                self.defused = True
            return
        a.channel = 0.0
        if act.hold or not act.path or a.room not in act.path:
            self._drift(a, act.cover if act.hold else None, act.speed_ms, act.look)
            return
        i = act.path.index(a.room)
        if i + 1 >= len(act.path):
            self._drift(a, None, act.speed_ms, act.look)
            return
        nxt = act.path[i + 1]
        link = self.L.link(a.room, nxt)
        if link is None:
            return
        if a.wp_room != nxt:
            pts = self.G.waypoints(a.room, nxt)
            if len(pts) == 2:
                # Treppe: Raumwechsel auf halber Höhe, dann weiter bis zum Treppenende
                mid = ((pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2)
                a.wp = [pts[0], mid, pts[1], self.G.spot(nxt, self.rng)]
                a.wp_switch = 3
                a.stair = ((pts[0][0], pts[0][1], a.floor), (pts[1][0], pts[1][1], self.L.rooms[nxt].floor))
            else:
                a.wp = self._approach(a, nxt, link, pts[0]) + pts + [self._entry_spot(a, nxt, pts[0])]
                a.wp_switch = 2
                a.stair = None
            a.wp_room = nxt
        speed = SPEED.get(act.speed, 2.8) if act.speed_ms is None else min(act.speed_ms, SPEED["sprint"] + 0.3)
        speed = (PRONE_SPEED if act.stance == "prone" else speed) * DT
        # Ziel: nächster Wegpunkt; im Raum über die begehbaren Zellen, um Ecken herum
        tx, ty = a.wp[0]
        # auf der Treppe selbst geradeaus (der Lauf liegt in beiden Räumen)
        crossing = a.wp_switch == 3 and len(a.wp) in (2, 3)
        if not self._walk(a, tx, ty, speed, direct=crossing):
            a.cover = None
            return
        # Wegpunkt erreicht
        if len(a.wp) == a.wp_switch and a.room != nxt:
            # am Durchgang: Wand/Treppe/Luke passieren
            if not self.L.passable(link, a.room, self.destroyed, a.team):
                self._try_breach(a, link, nxt)
                return
            if link.key in self.barricades:
                # Barrikade einschlagen: dauert und ist laut
                del self.barricades[link.key]
                a.busy_until = self.t + 1.2
                self.events.append({"t": self.t, "type": "barricade", "by": a.id, "target": list(link.key)})
                for e in self.enemies(a):
                    if e.room in self.L.hops(nxt, 2):
                        e.heard.append(EnemyInfo(a.id, a.room, self.t, "heard"))
                return
            a.prev_room = a.room
            a.room, a.floor = nxt, self.L.rooms[nxt].floor
            # einen Schritt in den neuen Raum hinein, nicht auf der Wandlinie stehen bleiben
            if a.wp_switch == 2:
                a.x, a.y = self.G.nearest_cell(nxt, (a.x, a.y))
            a.route_key = None
            a.busy_until = self.t + CROSS_COST.get(link.kind, 0.3) * 0.6
            if self.L.rappel(link):
                # Abseilen: dauert und ist zu hören (Seil, Fenster)
                a.busy_until += 3.5
                for e in self.enemies(a):
                    if e.room in self.L.hops(nxt, 1):
                        e.heard.append(EnemyInfo(a.id, nxt, self.t, "heard"))
            if a.team == "attack" and link.key in self.wires:
                # Stacheldraht: bremst und macht Lärm
                a.busy_until += 1.5
                for e in self.enemies(a):
                    if e.room in self.L.hops(nxt, 2) and self.rng.random() < 0.7:
                        e.heard.append(EnemyInfo(a.id, nxt, self.t, "heard"))
            if a.team == "attack" and self.defuser_room == nxt:
                a.has_defuser, self.defuser_room = True, None
        a.wp.pop(0)
        a.moving = True
        if len(a.wp) <= 1:
            a.stair = None
        if not a.wp:
            a.wp_room = None
        elif self.t >= a.busy_until:
            # Wegpunkt erreicht kostet keinen Tick: gleich weiter zum nächsten (sonst stockt der Lauf an jedem Punkt)
            self._walk(a, a.wp[0][0], a.wp[0][1], speed, direct=a.wp_switch == 3 and len(a.wp) in (2, 3))

    def _look_around(self, a: Agent, heading: float):
        """Umschauen beim Laufen: Türen, Fenster und Treppen des Raums kurz checken, besonders
        direkt nach dem Betreten (Ecken clearen). Gute Spieler öfter und gezielter, nur aus der
        Geometrie, nie aus dem Wissen, wo ein Gegner wirklich ist."""
        skill = getattr(a.brain, "skill", 0.5)
        if a.look_pt is not None and self.t < a.look_until:
            return a.look_pt
        a.look_pt = None
        entered = a.look_room != a.room
        if not entered and self.t < a.next_look:
            return None
        a.look_room = a.room
        a.next_look = self.t + self.rng.uniform(1.0, 3.0) * (1.3 - 0.6 * skill)
        if self.rng.random() >= (0.55 + 0.4 * skill if entered else 0.25 + 0.5 * skill):
            return None
        heading_to = a.wp[0] if a.wp else None
        cands = []
        for n in self.L.neighbors(a.room):
            link = self.L.link(a.room, n)
            if not link or link.kind not in ("door", "window", "stairs", "open", "overlook"):
                continue
            q = self.G.waypoints(a.room, n)[0]
            d = math.hypot(q[0] - a.x, q[1] - a.y)
            if d < 1.0 or d > 15.0 or (heading_to and math.dist(q, heading_to) < 1.0):
                continue
            off = abs((math.atan2(q[1] - a.y, q[0] - a.x) - heading + math.pi) % (2 * math.pi) - math.pi)
            if off > 2.2 and self.rng.random() > 0.15:
                continue            # über die Schulter nach hinten schauen nur selten
            cands.append(q)
        if not cands:
            return None
        a.look_pt = self.rng.choice(cands)
        a.look_until = self.t + self.rng.uniform(0.5, 1.1)
        return a.look_pt

    def _look_dir(self, a: Agent, want: float) -> tuple:
        best, off = None, math.radians(25)
        for n in self.L.neighbors(a.room):
            link = self.L.link(a.room, n)
            if not link or link.kind not in ("door", "window", "stairs", "open", "overlook"):
                continue
            q = self.G.waypoints(a.room, n)[0]
            d = math.hypot(q[0] - a.x, q[1] - a.y)
            if d < 1.0 or d > 15.0:
                continue
            o = abs((math.atan2(q[1] - a.y, q[0] - a.x) - want + math.pi) % (2 * math.pi) - math.pi)
            if o < off:
                best, off = q, o
        return best or (a.x + math.cos(want), a.y + math.sin(want))

    def _door_normal(self, a: Agent, door) -> tuple | None:
        """Einheitsvektor von der Tür in den aktuellen Raum hinein (senkrecht zur Wand)."""
        p = self.G.portals.get(tuple(sorted((a.room, a.wp_room or ""))))
        orient = p.get("orient") if p else None
        if orient is None:
            dx, dy = a.x - door[0], a.y - door[1]
            n = math.hypot(dx, dy)
            return (dx / n, dy / n) if n > 1e-6 else None
        if orient == "v":
            return (1.0 if a.x > door[0] else -1.0, 0.0)
        return (0.0, 1.0 if a.y > door[1] else -1.0)

    def _approach(self, a: Agent, nxt: str, link, door) -> list:
        """Keine starre Bahn: vor einem Durchgang in einen Innenraum einen eigenen Anlaufpunkt
        wählen. Gute Spieler gehen weit seitlich an die Tür heran und clearen den Winkel Stück für
        Stück (Slice the Pie), schwache laufen eher gerade drauf zu. Jeder Bot variiert anders."""
        if link.kind not in ("door", "open", "soft_wall") or self.L.rooms[nxt].outside:
            return []
        if math.hypot(a.x - door[0], a.y - door[1]) < 2.2:
            return []
        a.wp_room = nxt
        nrm = self._door_normal(a, door)
        if nrm is None:
            return []
        skill = getattr(a.brain, "skill", 0.5)
        tx, ty = -nrm[1], nrm[0]
        # Seite: die, von der man ohnehin kommt (natürlicher Bogen), manchmal die andere
        side = 1.0 if (a.x - door[0]) * tx + (a.y - door[1]) * ty >= 0 else -1.0
        if self.rng.random() < 0.25:
            side = -side
        depth = self.rng.uniform(1.0, 1.8)
        lat = side * self.rng.uniform(0.3, 0.7 + 1.0 * skill)
        for f in (1.0, 0.6, 0.3):
            px, py = door[0] + nrm[0] * depth + tx * lat * f, door[1] + nrm[1] * depth + ty * lat * f
            if self.G.inside_inner(a.room, px, py) and self.G._clear_body((px, py), door, a.room, 0.2):
                return [(px, py)]
        return []

    def _entry_spot(self, a: Agent, nxt: str, door):
        """Nach dem Durchgang nicht in der Tür stehen bleiben: ein Stück in den Raum, mit Variation."""
        cands = [self.G.spot(nxt, self.rng) for _ in range(3)]
        # meist nicht ans andere Ende des Raums, sondern in den vorderen Teil (wie echte Spieler)
        return min(cands, key=lambda c: math.dist(c, door) * self.rng.uniform(0.6, 1.4))

    def _floor_z(self, a: Agent):
        """Etage für die Darstellung; auf der Treppe anteilig zwischen den Etagen."""
        st = a.stair
        # nur auf dem Lauf selbst (zwischen unterem und oberem Ende), nicht schon auf dem Weg dorthin:
        # sonst schwebte ein Bot, der hinter dem Treppenende steht, eine Etage zu hoch
        if not st or not a.alive or not (a.wp_switch == 3 and len(a.wp) in (2, 3)):
            return a.floor
        (x0, y0, f0), (x1, y1, f1) = st
        L2 = (x1 - x0) ** 2 + (y1 - y0) ** 2 or 1.0
        u = max(0.0, min(1.0, ((a.x - x0) * (x1 - x0) + (a.y - y0) * (y1 - y0)) / L2))
        return round(f0 + (f1 - f0) * u, 2)

    def _jitter(self, a: Agent):
        """Kleine Körperbewegung beim Stehen, aber nie in die Wand hinein."""
        nx, ny = a.x + self.rng.gauss(0, 0.03), a.y + self.rng.gauss(0, 0.03)
        if self.G.inside_inner(a.room, nx, ny) or not self.G.inside_inner(a.room, a.x, a.y) \
                and self.G.inside(a.room, nx, ny):
            a.x, a.y = nx, ny

    def _walk(self, a: Agent, tx: float, ty: float, step: float, direct: bool = False) -> bool:
        """Einen Schritt Richtung (tx, ty) gehen. Innerhalb des Raums wird um Wände herum
        gelaufen (Zellen-Weg), nie geradeaus durch eine Wand. True = angekommen."""
        if direct:
            pts = [(tx, ty)]
        else:
            key = (a.room, round(tx, 2), round(ty, 2))
            if a.route_key != key:
                a.route = self.G.route(a.room, (a.x, a.y), (tx, ty))
                a.route_key = key
            pts = a.route
        while True:
            while len(pts) > 1 and math.hypot(pts[0][0] - a.x, pts[0][1] - a.y) <= 0.3:
                pts.pop(0)
            px, py = pts[0]
            d = math.hypot(px - a.x, py - a.y)
            if d <= 0.3 and len(pts) == 1:
                return True
            if d < step and len(pts) > 1:
                # Zwischenpunkt erreicht: den Rest des Schritts weiterlaufen (sonst kostet jede Ecke Tempo
                # und die Bots sind effektiv rund 30 % langsamer als ihr Soll-Tempo)
                a.x, a.y = px, py
                step -= d
                pts.pop(0)
                a.moving = True
                continue
            f = min(1.0, step / d) if d > 0 else 1.0
            a.x += (px - a.x) * f
            a.y += (py - a.y) * f
            a.moving = True
            return False

    def _barricade(self, defs):
        """Jeder Verteidiger hat 2 Barrikaden. Gute Teams verbarrikadieren die Türen und Fenster
        der Site zuerst, schwache vergessen welche."""
        site = set(self.site["rooms"])
        near = set(site)
        for r in site:
            near |= set(self.L.neighbors(r))
        cands = []
        for l in self.L.links.values():
            if l.kind not in ("door", "window") or not (l.a in near or l.b in near):
                continue
            seg = self.G.barricade_seg(l.key)
            if seg is None:
                continue
            outside = self.L.rooms[l.a].outside or self.L.rooms[l.b].outside
            prio = (2 if (l.a in site or l.b in site) else 0) + (1 if outside else 0)
            cands.append((prio + self.rng.random() * 0.5, l.key, seg))
        cands.sort(reverse=True)
        skill = sum(d.brain.skill for d in defs) / max(1, len(defs))
        for _, key, seg in cands[: 2 * len(defs)]:
            if self.rng.random() < 0.55 + 0.45 * skill:
                self.barricades[key] = seg

    def _try_breach(self, a: Agent, link, nxt: str):
        if a.team != "attack" or link.kind not in ("soft_wall", "hatch"):
            return
        if link.key not in self.reinforced:
            a.breaching = link.key
            if a.gadgets.get("breach"):
                # Sprengladung: schneller und gefährlich für Gegner direkt dahinter
                a.gadgets["breach"] -= 1
                a.gadget_hand = "breach"
                a.busy_until = self.t + 1.5
                for e in self.enemies(a):
                    if e.room == nxt and self.rng.random() < 0.3:
                        e.hp -= 50
                        e.damaged_by = a.id
                        if e.hp <= 0:
                            self._kill(a, e, False, weapon="breach")
                self.events.append({"t": self.t, "type": "gadget", "by": a.id, "gadget": "breach",
                                    "room": nxt, "target": list(link.key)})
            else:
                a.busy_until = self.t + 3.0
        elif a.gadgets.get("hard_breach"):
            a.gadgets["hard_breach"] -= 1
            a.gadget_hand = "hard_breach"
            a.breaching = link.key
            a.busy_until = self.t + 3.5
            self.events.append({"t": self.t, "type": "gadget", "by": a.id, "gadget": "hard_breach",
                                "room": nxt, "target": list(link.key)})

    def _cover_h(self, ag: Agent):
        if ag.moving:
            return None
        if ag.shield_room and ag.room == ag.shield_room:
            return "high"
        return self.L.props[ag.cover].height if ag.cover else None

    def _cover_spot(self, a: Agent, prop) -> tuple:
        """Position hinter dem Objekt, abgewandt von der wahrscheinlichsten Gefahr."""
        threat = None
        for e in a.brain.known.values():
            if e.room in self.L.neighbors(a.room) or e.room == a.room:
                threat = self.L.rooms[e.room]
                break
        if threat is None:
            doors = [self.L.other(l, a.room) for l in self.L.adj[a.room] if l.kind in ("door", "stairs")]
            threat = self.L.rooms[doors[0]] if doors else self.L.rooms[a.room]
        dx, dy = prop.x - threat.x, prop.y - threat.y
        n = math.hypot(dx, dy) or 1.0
        off = max(prop.w, prop.d) / 2 + 0.6
        return prop.x + dx / n * off, prop.y + dy / n * off

    def _micro_spot(self, a: Agent, home: tuple, v: float, look: float | None, reach: float) -> tuple:
        """Wohin am Ort ein Stück gehen? Mit gelerntem Blick (look, Grad): so, dass der Blick so weit von der
        Laufrichtung abweicht wie bei Menschen (meist seitlich am Winkel entlang, selten rückwärts).
        Bleibt in der Nähe von home."""
        step = max(0.6, min(2.0, v))
        cands = []
        if look is not None:
            for sg in (1.0, -1.0):
                th = a.yaw - sg * math.radians(look)
                cands.append((a.x + step * math.cos(th), a.y + step * math.sin(th)))
        for c in cands:
            if math.dist(c, home) <= reach and self.G.inside_inner(a.room, *c):
                return c
        # sonst ein Platz nahe home, dessen Richtung am besten zum gelernten Blick passt
        best, err = home, 1e9
        for _ in range(8):
            c = (home[0] + self.rng.uniform(-1.5, 1.5), home[1] + self.rng.uniform(-1.5, 1.5))
            d = math.dist(c, (a.x, a.y))
            if d < 0.5 or not self.G.inside_inner(a.room, *c):
                continue
            off = abs((math.atan2(c[1] - a.y, c[0] - a.x) - a.yaw + math.pi) % (2 * math.pi) - math.pi)
            e = abs(math.degrees(off) - abs(look)) if look is not None else self.rng.random()
            if e < err:
                best, err = c, e
        return best

    def _drift(self, a: Agent, cover: str | None = None, v: float | None = None, look: float | None = None):
        """Am Ort: Platz im Raum bzw. hinter der Deckung einnehmen und kleine Bewegungen machen.
        v = Tempo aus dem Bewegungsnetz (m/s): 0 heißt wirklich still stehen, sonst bewegt sich der Bot in
        diesem Tempo ein Stück (Winkel wechseln). Ohne v: festes Gehtempo und ständiges leichtes Zappeln."""
        r = self.L.rooms[a.room]
        a.relocating = False
        prop = self.L.props.get(cover) if cover else None
        if prop and prop.room == a.room:
            tx, ty = self._cover_spot(a, prop)
            if not self.G.inside_inner(a.room, tx, ty):
                inner = self.G._inner.get(a.room) or [self.G.nearest_cell(a.room, (tx, ty))]
                tx, ty = min(inner, key=lambda c: (c[0] - tx) ** 2 + (c[1] - ty) ** 2)
            d = math.hypot(tx - a.x, ty - a.y)
            if d > 0.4:
                a.relocating = v is not None and d > 1.0
                if v is None or v >= 0.15 or d > 2.0:
                    self._walk(a, tx, ty, (SPEED["walk"] if v is None else max(v, 2.6 if d > 2.0 else 0.0)) * DT)
                a.cover = None
            else:
                a.cover = prop.id
                if v is None:
                    self._jitter(a)
                elif v >= 0.15:
                    # das Netz will Bewegung: kurz neben die Deckung (rausschauen), danach wieder dahinter
                    nx, ny = self._micro_spot(a, (tx, ty), v, look, 1.2)
                    self._walk(a, nx, ny, v * DT)
        else:
            a.cover = None
            # eigener Platz im Raum; gute Spieler wechseln öfter den Winkel
            # mit Bewegungsnetz (v) gibt es keinen Zeitplan fürs Umstellen: wann und wie viel sich der Bot am
            # Ort bewegt, kommt aus dem Netz (unten); ohne Netz alle paar Sekunden ein neuer Platz
            if a.hold_room != a.room or a.hold_spot is None or (v is None and self.t >= a.next_reposition):
                a.hold_room = a.room
                skill = getattr(a.brain, "skill", 0.5)
                cands = [self.G.spot(a.room, self.rng) for _ in range(6)]
                avoid = []
                target = getattr(a.brain, "target", None)
                if a.at_spawn:
                    doors = [self.G.waypoints(a.room, n)[0] for n in self.L.neighbors(a.room)
                             if not self.L.rooms[n].outside]
                    if doors:
                        cands = [max(cands, key=lambda c: min(math.dist(c, d) for d in doors))]
                elif a.team == "attack" and r.outside and target:
                    # Angreifer droneN nah am geplanten Eingang, aber nicht vor offenen Fenstern/Türen
                    path = self.L.path(a.room, target, "attack", self.destroyed, self.reinforced, can_breach=True)
                    if len(path) > 1:
                        wx, wy = self.G.waypoints(a.room, path[1])[0]
                        cands = [(wx + (r.x - wx) * f + self.rng.uniform(-3, 3),
                                  wy + (r.y - wy) * f + self.rng.uniform(-3, 3))
                                 for f in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7)]
                        cands = [c for c in cands if self.G.inside_inner(a.room, *c)] or [self.G.spot(a.room, self.rng)]
                    if self.rng.random() < 0.3 + 0.7 * skill:
                        avoid = [n for n in self.L.neighbors(a.room) if not self.L.rooms[n].outside]
                elif a.team == "defend" and getattr(a.brain, "idea", "") != "Spawnpeek":
                    # Verteidiger halten Winkel nicht mitten im Fenster zum Spawn (außer beim Spawnpeek)
                    if self.rng.random() < 0.6 + 0.4 * skill:
                        avoid = [n for n in self.L.neighbors(a.room) if self.L.rooms[n].outside]
                if v is not None and not a.at_spawn and not (a.team == "attack" and r.outside):
                    # wer stehen bleibt, bleibt in der Nähe stehen (nächste Deckung), statt quer durch den Raum
                    # zu einem zufälligen Platz zu laufen
                    here = [(a.x, a.y)] if self.G.inside_inner(a.room, a.x, a.y) else []
                    near = [c for c in cands if math.dist(c, (a.x, a.y)) < 3.5]
                    cands = (near + here) or [min(cands, key=lambda c: math.dist(c, (a.x, a.y)))]
                a.hold_spot = self._covered_spot(a.room, avoid, cands)
                a.hold_home = a.hold_spot
                a.next_reposition = self.t + self.rng.uniform(4, 10) * (1.6 - skill)
            elif v is None and self.t >= a.next_micro:
                # Mikrobewegung beim Halten: alle 2-6 s ein kleiner Schritt (Recherche §8)
                a.next_micro = self.t + self.rng.uniform(2, 6)
                hx, hy = a.hold_spot
                nx, ny = hx + self.rng.uniform(-0.8, 0.8), hy + self.rng.uniform(-0.8, 0.8)
                if self.G.inside_inner(a.room, nx, ny):
                    a.hold_spot = (nx, ny)
            tx, ty = a.hold_spot
            d = math.hypot(tx - a.x, ty - a.y)
            if v is None:
                if d > 0.3:
                    self._walk(a, tx, ty, SPEED["walk"] * DT)
                else:
                    self._jitter(a)
            elif d > 2.0:
                a.relocating = True
                self._walk(a, tx, ty, max(v, 2.6) * DT)        # Platz zügig einnehmen (zielgerichteter Weg)
            elif v >= 0.15:
                if d <= 0.3:
                    # das Netz will Bewegung: ein Stück neben dem Platz einen neuen Winkel nehmen
                    tx, ty = a.hold_spot = self._micro_spot(a, a.hold_home or a.hold_spot, v, look, 2.5)
                self._walk(a, tx, ty, v * DT)
        if a.team == "attack" and self.defuser_room == a.room and not a.has_defuser:
            a.has_defuser, self.defuser_room = True, None

    def _combat(self, alive, actions):
        dmg: list[tuple] = []
        for a in alive:
            if not a.alive:
                continue
            tid = actions[a.id].engage
            c = a.contacts.get(tid) if tid is not None else None
            if not c or self.t < c["react"]:
                continue
            e = self.agents[tid]
            n = int(RPS * DT) + (1 if self.rng.random() < (RPS * DT) % 1 else 0)
            for _ in range(n):
                res = a.brain.human.shot(a.moving, a.room == e.room,
                                         a.holding and c["expected"], c["shots"], self._cover_h(e),
                                         a.stance, e.stance, e.lean, self.t < a.blinded_until,
                                         a.moving and a._speed == "sprint")
                c["shots"] += 1
                if res != "miss":
                    dmg.append((a, e, res))
            # Schüsse sind laut
            for o in self.enemies(a):
                if o.room in self.L.hops(a.room, 2) and a.id not in o.contacts:
                    o.heard.append(EnemyInfo(a.id, a.room, self.t, "heard"))
        self._wallbangs(alive, actions, dmg)
        for a, e, res in dmg:
            if not e.alive and getattr(e, "_died_at", -1) != self.t:
                continue
            if e.alive:
                e.hp = 0 if res == "hs" else e.hp - BODY_DMG
                e.damaged_by = a.id
                if a.id not in e.contacts:
                    if self.G.los((e.x, e.y), e.room, e.floor, (a.x, a.y), a.room, a.floor,
                                  self._open(), self.barricades.values()):
                        e.contacts[a.id] = {"react": self.t + e.brain.human.reaction_time() + 0.1,
                                            "shots": 0, "expected": False}
                    else:
                        # getroffen ohne Sicht (Wallbang): nur Richtung/Raum, wie die Trefferanzeige
                        e.heard.append(EnemyInfo(a.id, a.room, self.t, "hit"))
                if e.hp <= 0:
                    self._kill(a, e, res == "hs")

    def _wallbangs(self, alive, actions, dmg):
        """Durch weiche, intakte, nicht verstärkte Wände schießen, aber nur mit frischer Info
        (Drohne, Callout, Geräusch, höchstens 3 s alt). Nie durch harte oder verstärkte Wände."""
        for a in alive:
            if not a.alive or actions[a.id].engage is not None or a.contacts:
                continue
            p = a.brain.p
            # selten: nur wenn sich wirklich eine Gelegenheit ergibt (pro Sekunde höchstens ~5 %)
            if self.rng.random() >= p.wallbang * 0.08 * DT:
                continue
            # Entscheidung nur aus dem, was der Spieler weiß (gesehen, gehört, Drohne, Callout),
            # nie aus der echten Position des Gegners
            for info in sorted(a.brain.known.values(), key=lambda i: -i.t):
                if self.t - info.t > 3.0 or info.room == a.room:
                    continue
                ri = self.L.rooms[info.room]
                if ri.floor != a.floor or math.dist((a.x, a.y), (ri.x, ri.y)) > 12.0:
                    continue
                link = self.L.link(a.room, info.room)
                soft = link and link.kind == "soft_wall" and link.key not in self.destroyed \
                    and link.key not in self.reinforced
                barr = link and link.key in self.barricades
                if not (soft or barr):
                    continue
                n = 3 + int(self.rng.random() * 4)
                self.events.append({"t": self.t, "type": "wallbang", "by": a.id, "target": info.id,
                                    "room": info.room})
                e = self.agents[info.id]
                # trifft nur, wenn der Gegner wirklich noch dort ist; wer läuft, ist schwer zu treffen
                if e.alive and e.room == info.room:
                    for _ in range(n):
                        if self.rng.random() < p.accuracy * 0.25 * (0.35 if e.moving else 1.0):
                            dmg.append((a, e, "body"))
                for o in self.enemies(a):
                    if o.room in self.L.hops(a.room, 2):
                        o.heard.append(EnemyInfo(a.id, a.room, self.t, "heard"))
                break

    def _kill(self, killer: Agent, victim: Agent, hs: bool, weapon: str = "gun"):
        if not victim.alive:
            return
        victim.alive, victim.hp, victim._died_at = False, 0, self.t
        victim.moving = False
        teamkill = killer.team == victim.team
        if not teamkill:
            killer.kills += 1
            killer.hs_kills += int(hs)
            self.kills.append((round(self.t, 2), killer.id, killer.team, victim.id, hs))
        self.events.append({"t": self.t, "type": "kill", "by": killer.id, "victim": victim.id,
                            "hs": hs, "room": victim.room, "victim_cover": victim.cover,
                            "killer_cover": killer.cover, "weapon": weapon, "teamkill": teamkill,
                            "victim_stance": victim.stance})
        if victim.has_defuser:
            victim.has_defuser = False
            self.defuser_room = victim.room

    # ---------------------------------------------------------------- Ende
    def outcome(self):
        atk = [a for a in self.agents if a.team == "attack" and a.alive]
        dfn = [a for a in self.agents if a.team == "defend" and a.alive]
        if getattr(self, "defused", False):
            return "defend", "defused"
        if self.planted:
            if self.t - self.plant_t >= FUSE_TIME:
                return "attack", "detonated"
            if not dfn:
                return "attack", "eliminated"
            return None
        if not atk:
            return "defend", "eliminated"
        if not dfn:
            return "attack", "eliminated"
        if self.t >= ROUND_TIME:
            return "defend", "time"
        return None

    def run(self) -> RoundResult:
        while True:
            res = self.outcome()
            if res:
                break
            self.step()
        winner, reason = res
        replay = None
        if self.record:
            replay = {"map": self.L.name, "site": self.site["name"], "site_rooms": list(self.site["rooms"]),
                      "winner": winner, "reason": reason,
                      "ranks": self.ranks,
                      "rooms": [vars(r) for r in self.L.rooms.values()],
                      "links": [{"a": l.a, "b": l.b, "kind": l.kind} for l in self.L.links.values()],
                      "personalities": {a.id: dict(a.brain.pers.to_dict(), idea=a.brain.idea)
                                        for a in self.agents},
                      # Hauptwaffe und Gadgets je Spieler (Ego-Sicht im Dashboard); Lehnen steht pro Frame
                      # in agents[i][12] (-1 links, 0, 1 rechts), Gadget in der Hand in agents[i][14]
                      "loadouts": {a.id: {"weapon": getattr(a, "weapon", "assault_rifle"),
                                          "gadgets": dict(self._loadout(a.team, a.slot, a.brain.pers))}
                                   for a in self.agents},
                      "strats": {t: next(a.brain.strat for a in self.agents if a.team == t)
                                 for t in ("attack", "defend")},
                      "props": [vars(p) for p in self.L.props.values()],
                      "drone_holes": [list(k) for k in sorted(self.L.drone_holes)],
                      "frames": self.frames, "events": self.events}
        return RoundResult(winner, reason, round(self.t, 2), self.site["name"], self.planted, self.kills,
                           [(a.id, a.team, self.ranks[a.team], a.kills, a.alive) for a in self.agents],
                           replay, plant_possible=self.plant_possible, plant_tried=self.plant_tried)


def simulate_round(layout: Layout, atk_rank: str, def_rank: str, seed: int, record: bool = False,
                   site_index: int | None = None, plans: dict | None = None,
                   personalities: dict | None = None, policies: dict | None = None) -> RoundResult:
    return Round(layout, atk_rank, def_rank, seed, site_index, record, plans, personalities, policies).run()


class Match:
    """Mehrere Runden, Statistiken für Kalibrierung und Plausibilitätschecks."""

    def __init__(self, layout: Layout, atk_rank: str, def_rank: str, seed: int = 0):
        self.L, self.atk, self.dfn, self.seed = layout, atk_rank, def_rank, seed

    def play(self, rounds: int) -> dict:
        """Gleiche 10 Spieler über alle Runden: Persönlichkeit bleibt, Tilt baut sich auf und ab."""
        prng = random.Random(self.seed * 31 + 7)
        pers = {aid: sample_personality(prng) for aid in range(10)}
        res = []
        for i in range(rounds):
            r = simulate_round(self.L, self.atk, self.dfn, self.seed * 100003 + i, personalities=pers)
            res.append(r)
            first_dead = {k[3] for k in r.kills[:1]}
            for aid, team, _, kills, alive in r.agents:
                p = pers[aid]
                if r.winner == team:
                    p.tilt *= 0.5
                else:
                    p.tilt = min(1.0, p.tilt + 0.12 * p.tilt_sensitivity)
                if aid in first_dead:
                    p.tilt = min(1.0, p.tilt + 0.15 * p.tilt_sensitivity)
                if kills >= 2:
                    p.tilt *= 0.6
        kills = [k for r in res for k in r.kills]
        def side(team):
            ks = [k for k in kills if k[2] == team]
            deaths = sum(1 for r in res for a in r.agents if a[1] == team and not a[4])
            return {"kills": len(ks), "deaths": deaths,
                    "kd": round(len(ks) / max(deaths, 1), 2),
                    "hs_rate": round(sum(1 for k in ks if k[4]) / max(len(ks), 1), 2)}
        return {
            "rounds": rounds,
            "attack_winrate": round(sum(r.winner == "attack" for r in res) / rounds, 3),
            "plant_rate": round(sum(r.planted for r in res) / rounds, 3),
            "avg_round_s": round(sum(r.duration for r in res) / rounds, 1),
            "reasons": {k: sum(1 for r in res if r.reason == k) for k in {r.reason for r in res}},
            "attack": side("attack"), "defend": side("defend"),
        }
