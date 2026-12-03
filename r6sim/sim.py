from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from r6brain import (Action, AgentView, EnemyInfo, Layout, Observation, individual_profile,
                     make_brain, rank_profile)
from r6brain.layout import CROSS_COST

DT = 0.25
ROUND_TIME = 180.0
PLANT_TIME = 7.0
DEFUSE_TIME = 7.0
FUSE_TIME = 45.0
SPEED = {"run": 4.5, "walk": 2.8, "careful": 1.6}
LOUD = {"run": 2.2, "walk": 0.7, "careful": 0.12}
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
    breaching: tuple | None = None
    channel: float = 0.0
    contacts: dict = field(default_factory=dict)   # enemy_id -> {"react": t, "shots": n, "expected": bool}
    damaged_by: int | None = None
    heard: list = field(default_factory=list)
    inbox: list = field(default_factory=list)
    note: str = ""
    cover: str | None = None        # Prop-ID, hinter dem der Agent gerade in Deckung ist
    kills: int = 0
    hs_kills: int = 0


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


class Round:
    def __init__(self, layout: Layout, atk_rank: str, def_rank: str, seed: int,
                 site_index: int | None = None, record: bool = False, plans: dict | None = None):
        self.L = layout
        self.rng = random.Random(seed)
        self.t = 0.0
        self.destroyed: set = set()
        self.reinforced: set = set()
        self.planted = False
        self.plant_room: str | None = None
        self.plant_t = 0.0
        self.defuser_room: str | None = None
        self.site_found = False   # Angreifer haben die echte Site gefunden
        self.kills: list = []
        self.events: list = []
        self.frames: list = []
        self.record = record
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
                brain = make_brain(layout, team, slot, prof, self.rng.randrange(1 << 30), tseed[team],
                                   (plans or {}).get(team))
                off = (self.rng.uniform(-3, 3), self.rng.uniform(-3, 3))
                self.agents.append(Agent(aid, team, slot, brain, "", 0, 0, 0, off))
        self._setup()

    # ---------------------------------------------------------------- Setup
    def _place(self, ag: Agent, room: str):
        r = self.L.rooms[room]
        ag.room, ag.x, ag.y, ag.floor = room, r.x + ag.offset[0], r.y + ag.offset[1], r.floor

    def _setup(self):
        defs = [a for a in self.agents if a.team == "defend"]
        atks = [a for a in self.agents if a.team == "attack"]
        reinf = []
        for d in defs:
            act = d.brain.setup(site_rooms=self.site["rooms"])
            self._place(d, act.move_to)
            reinf += act.reinforce
        self.rng.shuffle(reinf)
        self.reinforced = set(reinf[:10])
        # Drohnenphase: je besser das Team, desto mehr Verteidiger werden gefunden
        intel_q = sum(a.brain.p.intel for a in atks) / len(atks)
        intel = [EnemyInfo(d.id, d.room, 0.0, "intel") for d in defs if self.rng.random() < intel_q * 0.75]
        # gutes Droning findet die Site schon in der Vorbereitung
        self.site_found = self.rng.random() < intel_q * 0.7
        for a in atks:
            act = a.brain.setup(intel=list(intel))
            self._place(a, act.spawn)
        self.rng.choice(atks).has_defuser = True
        self.events.append({"t": 0, "type": "setup", "site": self.site["name"],
                            "intel": [i.id for i in intel], "reinforced": [list(k) for k in self.reinforced]})

    # ---------------------------------------------------------------- Helpers
    def enemies(self, ag: Agent):
        return [o for o in self.agents if o.team != ag.team and o.alive]

    def mates(self, ag: Agent):
        return [o for o in self.agents if o.team == ag.team and o.id != ag.id]

    def view(self, ag: Agent) -> AgentView:
        return AgentView(ag.id, ag.room, ag.hp, ag.alive, ag.moving, ag.has_defuser)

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
    def step(self):
        alive = [a for a in self.agents if a.alive]
        # 1) Wahrnehmung
        for a in alive:
            for e in self.enemies(a):
                if self.L.los(a.room, e.room, self.destroyed):
                    if e.id not in a.contacts:
                        known = a.brain.known.get(e.id)
                        expected = bool(known and known.room in (e.room, *self.L.neighbors(e.room))
                                        and a.holding)
                        if self.rng.random() < a.brain.human.spot_chance(DT, a.room == e.room, e.moving, expected,
                                                                         self._cover_h(e)):
                            a.contacts[e.id] = {"react": self.t + a.brain.human.reaction_time(expected),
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
                enemies_alive=len(self.enemies(a)))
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
                                              if self.L.los(n, r, self.destroyed)}
            if any(a.team == "attack" and a.room in near for a in alive):
                self.site_found = True
                self.events.append({"t": self.t, "type": "site_found"})
        # 3) Bewegung, Plant, Defuse
        for a in alive:
            self._move(a, actions[a.id])
        # 4) Kampf (gleichzeitig: Trades sind möglich)
        self._combat(alive, actions)
        # 5) Geräusche
        for a in alive:
            if a.alive and a.moving:
                for e in self.enemies(a):
                    if e.room in self._near_rooms(a.room) and e.id not in [c for c in e.contacts]:
                        if self.rng.random() < e.brain.human.hear_chance(DT, LOUD[getattr(a, "_speed", "walk")]):
                            e.heard.append(EnemyInfo(a.id, a.room, self.t, "heard"))
        if self.record and abs(self.t * 2 - round(self.t * 2)) < 1e-6:
            self.frames.append({"t": round(self.t, 2), "agents": [
                [g.id, g.team, round(g.x, 1), round(g.y, 1), g.floor, g.room, g.hp, int(g.alive),
                 int(g.has_defuser), g.note, g.cover] for g in self.agents],
                "aim": {g.id: actions[g.id].engage for g in self.agents
                        if g.id in actions and actions[g.id].engage is not None}})
        self.t += DT

    def _move(self, a: Agent, act: Action):
        a.moving = False
        a.holding = act.hold
        a._speed = act.speed
        if a.breaching:
            if self.t >= a.busy_until:
                self.destroyed.add(a.breaching)
                self.events.append({"t": self.t, "type": "breach", "by": a.id, "wall": list(a.breaching)})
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
            if a.channel >= PLANT_TIME:
                self.planted, self.plant_room, self.plant_t = True, a.room, self.t
                self.events.append({"t": self.t, "type": "plant", "by": a.id, "room": a.room})
            return
        if act.defuse and self.planted and a.room == self.plant_room:
            a.channel += DT
            if a.channel >= DEFUSE_TIME:
                self.events.append({"t": self.t, "type": "defuse", "by": a.id})
                self.defused = True
            return
        a.channel = 0.0
        if act.hold or not act.path or a.room not in act.path:
            self._drift(a, act.cover if act.hold else None)
            return
        i = act.path.index(a.room)
        if i + 1 >= len(act.path):
            self._drift(a)
            return
        nxt = act.path[i + 1]
        link = self.L.link(a.room, nxt)
        if link is None:
            return
        if not self.L.passable(link, a.room, self.destroyed, a.team):
            if a.team == "attack" and link.kind == "soft_wall" and link.key not in self.reinforced:
                a.breaching = link.key
                a.busy_until = self.t + 3.0
            return
        r0, r1 = self.L.rooms[a.room], self.L.rooms[nxt]
        tx, ty = r1.x + a.offset[0], r1.y + a.offset[1]
        dx, dy = tx - a.x, ty - a.y
        d = math.hypot(dx, dy)
        step = SPEED.get(act.speed, 2.8) * DT
        if d > 1e-6:
            f = min(1.0, step / d)
            a.x += dx * f
            a.y += dy * f
        a.moving = True
        a.cover = None
        # Raumwechsel, sobald man näher am nächsten Raum ist (oder gleiche Koordinaten = Treppe)
        d0 = math.hypot(a.x - r0.x, a.y - r0.y)
        d1 = math.hypot(a.x - r1.x, a.y - r1.y)
        if d1 <= d0 or d < 0.5:
            a.room, a.floor = nxt, r1.floor
            a.busy_until = self.t + CROSS_COST.get(link.kind, 0.3) * 0.6
            if a.team == "attack" and self.defuser_room == nxt:
                a.has_defuser, self.defuser_room = True, None

    def _cover_h(self, ag: Agent):
        return self.L.props[ag.cover].height if ag.cover and not ag.moving else None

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

    def _drift(self, a: Agent, cover: str | None = None):
        """Menschen stehen nie ganz still: kleine Bewegungen im Raum. Mit Deckung: hinters Objekt gehen."""
        r = self.L.rooms[a.room]
        prop = self.L.props.get(cover) if cover else None
        if prop and prop.room == a.room:
            tx, ty = self._cover_spot(a, prop)
            d = math.hypot(tx - a.x, ty - a.y)
            step = SPEED["walk"] * DT
            if d > 0.4:
                f = min(1.0, step / d)
                a.x += (tx - a.x) * f
                a.y += (ty - a.y) * f
                a.moving = True
                a.cover = None
            else:
                a.cover = prop.id
                a.x += self.rng.gauss(0, 0.03)
                a.y += self.rng.gauss(0, 0.03)
        else:
            a.cover = None
            tx, ty = r.x + a.offset[0], r.y + a.offset[1]
            a.x += (tx - a.x) * 0.3 + self.rng.gauss(0, 0.05)
            a.y += (ty - a.y) * 0.3 + self.rng.gauss(0, 0.05)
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
                                         a.holding and c["expected"], c["shots"], self._cover_h(e))
                c["shots"] += 1
                if res != "miss":
                    dmg.append((a, e, res))
            # Schüsse sind laut
            for o in self.enemies(a):
                if o.room in self.L.hops(a.room, 2) and a.id not in o.contacts:
                    o.heard.append(EnemyInfo(a.id, a.room, self.t, "heard"))
        for a, e, res in dmg:
            if not e.alive and getattr(e, "_died_at", -1) != self.t:
                continue
            if e.alive:
                e.hp = 0 if res == "hs" else e.hp - BODY_DMG
                e.damaged_by = a.id
                if a.id not in e.contacts:
                    e.contacts[a.id] = {"react": self.t + e.brain.human.reaction_time() + 0.1,
                                        "shots": 0, "expected": False}
                if e.hp <= 0:
                    self._kill(a, e, res == "hs")

    def _kill(self, killer: Agent, victim: Agent, hs: bool):
        victim.alive, victim.hp, victim._died_at = False, 0, self.t
        victim.moving = False
        killer.kills += 1
        killer.hs_kills += int(hs)
        self.kills.append((round(self.t, 2), killer.id, killer.team, victim.id, hs))
        self.events.append({"t": self.t, "type": "kill", "by": killer.id, "victim": victim.id,
                            "hs": hs, "room": victim.room, "victim_cover": victim.cover,
                            "killer_cover": killer.cover})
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
                      "props": [vars(p) for p in self.L.props.values()],
                      "frames": self.frames, "events": self.events}
        return RoundResult(winner, reason, round(self.t, 2), self.site["name"], self.planted, self.kills,
                           [(a.id, a.team, self.ranks[a.team], a.kills, a.alive) for a in self.agents],
                           replay)


def simulate_round(layout: Layout, atk_rank: str, def_rank: str, seed: int, record: bool = False,
                   site_index: int | None = None, plans: dict | None = None) -> RoundResult:
    return Round(layout, atk_rank, def_rank, seed, site_index, record, plans).run()


class Match:
    """Mehrere Runden, Statistiken für Kalibrierung und Plausibilitätschecks."""

    def __init__(self, layout: Layout, atk_rank: str, def_rank: str, seed: int = 0):
        self.L, self.atk, self.dfn, self.seed = layout, atk_rank, def_rank, seed

    def play(self, rounds: int) -> dict:
        res = [simulate_round(self.L, self.atk, self.dfn, self.seed * 100003 + i) for i in range(rounds)]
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
