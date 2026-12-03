"""Entscheidungslogik eines Bots.

Ziel ist nicht 'optimal', sondern 'wie ein Mensch dieses Rangs': mit
Reaktionsverzögerung, vergessener Info, späten Rotationen, Überpeeks,
Zögern, unperfekten Wegen und unterschiedlichem Teamplay.

Diese regelbasierte Version ist die Grundlage (und der Lehrer) für das
spätere Imitation Learning aus echten Replays.
"""
from __future__ import annotations

import math
import random

from .human import HumanModel
from .interface import Action, EnemyInfo, Observation
from .layout import Layout
from .profiles import RankProfile


def softmax_pick(rng: random.Random, options: list, utils: list[float], temperature: float):
    if not options:
        return None
    t = max(temperature, 1e-3)
    m = max(utils)
    w = [math.exp((u - m) / t) for u in utils]
    r = rng.random() * sum(w)
    for o, wi in zip(options, w):
        r -= wi
        if r <= 0:
            return o
    return options[-1]


class Brain:
    def __init__(self, layout: Layout, team: str, slot: int, profile: RankProfile,
                 seed: int, team_seed: int, plan: dict | None = None):
        self.L = layout
        self.plan = plan or {}   # gelernter Team-Plan (r6brain.learn), leer = eigene Wahl
        self.team = team
        self.slot = slot
        self.p = profile
        self.rng = random.Random(seed)
        self.team_rng = random.Random(team_seed)   # gleiche Zahlen fürs ganze Team = gemeinsamer Plan
        self.human = HumanModel(profile, self.rng)
        self.known: dict[int, EnemyInfo] = {}
        self.pending_callouts: list[tuple[float, EnemyInfo]] = []
        self.contact: dict[int, bool] = {}          # pro Gegner: stehen bleiben (True) oder weiterlaufen
        self.pause_until = -1.0
        self.last_room: str | None = None
        self.prev_room: str | None = None
        self.goal: str | None = None
        self.path: list[str] = []
        self.path_t = -99.0
        self.note = ""
        # Rotation mit menschlicher Verzögerung
        self.pending_goal: tuple[float, str, str] | None = None  # (ab wann, Ziel, Grund)
        self.cover_choice: dict[str, str | None] = {}

    # ------------------------------------------------------------------ Setup
    def setup(self, site_rooms: list[str] | None = None, intel: list[EnemyInfo] | None = None) -> Action:
        if self.team == "defend":
            return self._setup_defend(site_rooms)
        return self._setup_attack(intel or [])

    # ------------------------------------------------------------------ Tick
    def act(self, obs: Observation) -> Action:
        a = Action()
        self._update_knowledge(obs, a)
        room = obs.me.room
        if room != self.last_room:
            self.prev_room = self.last_room
            self._on_enter_room(obs)
            self.last_room = room

        if obs.visible_enemies or obs.damaged_by is not None:
            fight = self._fight(obs, a)
            if fight:
                if fight.hold:
                    fight.cover = self._cover(obs)
                return fight

        if self.team == "defend":
            self._act_defend(obs, a)
        else:
            self._act_attack(obs, a)

        if obs.t < self.pause_until and not a.plant and not a.defuse:
            a.hold = True
            a.note = (a.note + " | zögert").strip(" |")
        if a.hold and not a.plant and not a.defuse:
            a.cover = self._cover(obs)
            if a.cover:
                a.note = (a.note + " | Deckung " + self.L.props[a.cover].name).strip(" |")
        return a

    def _cover(self, obs: Observation) -> str | None:
        """Hinter Objekten Deckung nehmen. Gute Spieler machen das fast immer und
        wählen hohe Deckung zum Halten; schwache stehen oft einfach offen im Raum."""
        room = obs.me.room
        props = self.L.room_props.get(room, [])
        if not props:
            return None
        if room not in self.cover_choice:
            use = self.rng.random() < 0.15 + 0.8 * self.p.crosshair + 0.2 * self.p.teamplay
            if not use:
                self.cover_choice[room] = None
            else:
                utils = [(1.0 if pr.height == "high" else 0.6) * (0.5 + self.p.crosshair) for pr in props]
                pick = softmax_pick(self.rng, props, utils, self.p.temperature)
                self.cover_choice[room] = pick.id
        return self.cover_choice[room]

    # ------------------------------------------------------------ Wissen
    def _update_knowledge(self, obs: Observation, a: Action):
        own = [(e, True) for e in obs.visible_enemies] + [(e, True) for e in obs.heard]
        own += [(e, False) for e in obs.callouts]
        for e, mine in own:
            old = self.known.get(e.id)
            fresh = old is None or old.room != e.room or obs.t - old.t > 3
            if old is None or e.t >= old.t:
                self.known[e.id] = e
            if mine and fresh and self.rng.random() < self.p.callout_rate:
                delay = self.p.callout_delay_s * math.exp(self.rng.gauss(0, 0.35))
                self.pending_callouts.append((obs.t + delay, EnemyInfo(e.id, e.room, e.t, "callout")))
        # Vergessen: Menschen behalten Info nur begrenzt
        for eid in list(self.known):
            if obs.t - self.known[eid].t > self.p.memory_s:
                del self.known[eid]
        due = [c for c in self.pending_callouts if c[0] <= obs.t]
        self.pending_callouts = [c for c in self.pending_callouts if c[0] > obs.t]
        a.callouts = [c[1] for c in due]

    def _on_enter_room(self, obs: Observation):
        self.cover_choice.pop(obs.me.room, None)
        r = self.L.rooms[obs.me.room]
        if self.rng.random() < self.p.hesitation:
            self.pause_until = obs.t + self.rng.uniform(0.4, 2.2)
        elif not r.outside and self.p.crosshair > 0.35 and self.known:
            # gute Spieler "clearen" kurz Ecken, wenn Gegner in der Nähe sein könnten
            self.pause_until = obs.t + self.rng.uniform(0.3, 0.8)

    def _danger(self, now: float) -> dict[str, float]:
        """Wie sehr meidet man Räume mit bekannten Gegnern. Schlechte Spieler kaum."""
        w = 8.0 * (1.0 - self.p.overpeek) * (0.3 + self.p.teamplay)
        d: dict[str, float] = {}
        for e in self.known.values():
            age = now - e.t
            fade = max(0.0, 1.0 - age / max(self.p.memory_s, 1))
            d[e.room] = d.get(e.room, 0) + w * fade
            for n in self.L.neighbors(e.room):
                d[n] = d.get(n, 0) + 0.3 * w * fade
        return d

    def _go(self, obs: Observation, a: Action, goal: str, speed: str | None = None):
        replan = (goal != self.goal or obs.t - self.path_t > 4.0 or not self.path
                  or obs.me.room not in self.path)
        if replan:
            self.goal = goal
            self.path_t = obs.t
            self.path = self.L.path(obs.me.room, goal, self.team, obs.destroyed, obs.reinforced,
                                    can_breach=(self.team == "attack"),
                                    danger=self._danger(obs.t), noise=self.p.wander, rng=self.rng)
        a.move_to = goal
        a.path = self.path
        a.speed = speed or self._speed(obs)
        if obs.me.room == goal:
            a.hold = True

    def _speed(self, obs: Observation) -> str:
        if obs.time_left < 40:
            return "run"
        near = self.L.hops(obs.me.room, 2)
        threat = any(e.room in near for e in self.known.values())
        if threat:
            return "run" if self.rng.random() < self.p.overpeek else "careful"
        if self.L.rooms[obs.me.room].outside:
            return "run"
        return "walk" if self.rng.random() < 0.5 + 0.4 * self.p.teamplay else "run"

    # ------------------------------------------------------------- Kampf
    def _fight(self, obs: Observation, a: Action) -> Action | None:
        targets = obs.visible_enemies
        if not targets:
            if obs.damaged_by is not None and obs.damaged_by in self.known:
                # getroffen, Schütze unbekannt sichtbar: drehen / zurückweichen
                if self.p.teamplay > 0.5 and obs.me.hp < 50 and self.prev_room:
                    self._go(obs, a, self.prev_room, "run")
                    a.note = "zieht sich zurück"
                    return a
            return None
        tgt = min(targets, key=lambda e: 0 if e.room == obs.me.room else 1)
        a.engage = tgt.id
        if tgt.id not in self.contact:
            # Pro Kontakt einmal entscheiden: stehen und schießen oder weiterlaufen/chasen
            self.contact[tgt.id] = self.rng.random() > self.p.overpeek * 0.8
        if obs.me.hp < 35 and self.p.teamplay > 0.55 and self.prev_room and self.rng.random() < 0.15:
            self._go(obs, a, self.prev_room, "run")
            a.note = "wenig HP, bricht Sichtlinie"
            return a
        if self.contact[tgt.id]:
            a.hold = True
            a.note = f"duelliert {tgt.id}"
        else:
            self._go(obs, a, tgt.room, "run")
            a.note = f"chased {tgt.id}"
        return a

    # ------------------------------------------------------------ Verteidiger
    def _setup_defend(self, site_rooms: list[str]) -> Action:
        self.site = site_rooms
        hi = self.p.teamplay
        if "n_roam" in self.plan:
            n_roam = self.plan["n_roam"]
        elif hi > 0.5:
            n_roam = self.team_rng.choice([1, 1, 2])
        else:
            n_roam = self.team_rng.choice([0, 1, 2, 2, 3])
        self.role = "roam" if self.slot < n_roam else "anchor"
        # Anker-Positionen: Site-Räume und direkt angrenzende Innenräume
        opts = list(site_rooms)
        for s in site_rooms:
            for n in self.L.neighbors(s):
                if n not in opts and not self.L.rooms[n].outside:
                    opts.append(n)
        self.anchor_opts = opts
        order = opts[:]
        self.team_rng.shuffle(order)
        order.sort(key=lambda r: (0 if r in site_rooms else 1)
                   - (0.5 * self.p.crosshair if self.L.room_props.get(r) else 0))
        self.home = order[(self.slot) % len(order)]
        far = self.L.hops(site_rooms[0], 4)
        spawn_near = {n for sp in self.L.spawns() for n in self.L.neighbors(sp)}
        self.roam_opts = [r for r, h in far.items() if 2 <= h <= 4 and not self.L.rooms[r].outside
                          and r not in opts and r not in spawn_near]
        self.spawn_near = spawn_near
        reinforce = []
        for s in site_rooms:
            for l in self.L.adj[s]:
                if l.kind == "soft_wall" and self.rng.random() < 0.45 + 0.5 * self.p.intel:
                    reinforce.append(l.key)
        start = self.home
        if self.role == "roam" and self.roam_opts:
            start = self.rng.choice(self.roam_opts)
        self.goal = start
        self.next_shift = self.rng.uniform(10, 30)
        return Action(move_to=start, reinforce=reinforce, note=self.role)

    def _threatened_site_room(self) -> str | None:
        best, bd = None, 99
        for e in self.known.values():
            for s in self.site:
                d = self.L.hops(e.room, 3).get(s, 99)
                if d < bd:
                    best, bd = s, d
        return best if bd <= 2 else None

    def _act_defend(self, obs: Observation, a: Action):
        alive_mates = sum(1 for m in obs.teammates if m.alive)
        if obs.planted and obs.plant_room:
            if obs.me.room == obs.plant_room and not obs.visible_enemies:
                a.defuse = True
                a.note = "defused"
                return
            self._go(obs, a, obs.plant_room, "careful" if self.p.overpeek < 0.2 and obs.time_left > 20 else "run")
            a.note = "retake"
            return

        if self.role == "roam":
            back = (obs.time_left < self.p.roam_return_s or alive_mates <= 1
                    or self._threatened_site_room() is not None)
            if back and not self.pending_goal:
                self.pending_goal = (obs.t + self.p.rotation_delay_s * self.rng.uniform(0.5, 1.5),
                                     self.home, "rotiert zurück")
            if self.pending_goal and obs.t >= self.pending_goal[0]:
                self.role = "anchor"
                self.goal = self.pending_goal[1]
                self.pending_goal = None
            elif obs.t >= self.next_shift and self.roam_opts:
                self.next_shift = obs.t + self.rng.uniform(10, 28)
                # gute Roamer gehen Richtung bekannter Gegner, schlechte irgendwohin
                if self.known and self.rng.random() < self.p.intel:
                    e = max(self.known.values(), key=lambda x: x.t)
                    near = self.L.hops(e.room, 2)
                    opts = [r for r in self.roam_opts if r in near] or self.roam_opts
                else:
                    opts = self.roam_opts
                self.goal = self.rng.choice(opts)
            self._go(obs, a, self.goal, "walk" if self.known else None)
            a.note = "roamt"
            return

        # Anker: auf Info reagieren (mit Verzögerung), gelegentlich Winkel wechseln, manchmal überpeeken
        threat = self._threatened_site_room()
        if threat and threat != self.goal and not self.pending_goal:
            if self.rng.random() < 0.3 + 0.7 * self.p.teamplay:
                taken = sum(1 for m in obs.teammates if m.alive and m.room == threat)
                if taken < 2 or self.rng.random() > self.p.teamplay:
                    self.pending_goal = (obs.t + self.p.rotation_delay_s * self.rng.uniform(0.4, 1.3),
                                         threat, "rotiert")
        if self.pending_goal and obs.t >= self.pending_goal[0]:
            self.goal = self.pending_goal[1]
            a.note = self.pending_goal[2]
            self.pending_goal = None
        if obs.t >= self.next_shift:
            self.next_shift = obs.t + self.rng.uniform(15, 40)
            if not threat:
                # gute Teams verteilen sich, schlechte stacken gern im selben Raum
                taken = [m.room for m in obs.teammates if m.alive]
                utils = [-(taken.count(r)) * 2 * self.p.teamplay + self.rng.random() * 0.3
                         for r in self.anchor_opts]
                self.goal = softmax_pick(self.rng, self.anchor_opts, utils, self.p.temperature)
        for e in self.known.values():
            if (obs.t - e.t < 2.5 and e.room in self.L.neighbors(obs.me.room)
                    and self.rng.random() < self.p.overpeek * 0.08):
                self.pause_until = -1
                self._go(obs, a, e.room, "run")
                a.note = "überpeekt"
                return
        self._go(obs, a, self.goal or self.home)
        a.note = a.note or "hält"

    # ------------------------------------------------------------- Angreifer
    def _setup_attack(self, intel: list[EnemyInfo]) -> Action:
        for e in intel:
            self.known[e.id] = e
        scores = []
        for site in self.L.sites:
            s = 0.0
            for e in intel:
                h = min(self.L.hops(e.room, 4).get(r, 9) for r in site["rooms"])
                s += 1.0 / (1 + h)
            scores.append(s)
        # Team einigt sich auf eine Site (gleicher team_rng); ohne Info wird geraten
        temp = 0.15 + self.p.temperature * (0.5 if intel else 3.0)
        site = softmax_pick(self.team_rng, self.L.sites, [x * 3 for x in scores], temp)
        self.lone = self.rng.random() < (1 - self.p.teamplay) * 0.35
        if self.lone:
            site = self.rng.choice(self.L.sites)
        self.site = site["rooms"]
        spawns = self.L.spawns()
        def spawn_cost(sp, room):
            return len(self.L.path(sp, room, "attack", set(), set(), can_breach=True)) or 99
        main_room, pinch_room = self.site[0], self.site[-1]
        main = min(spawns, key=lambda sp: spawn_cost(sp, main_room) + self.team_rng.random() * 3)
        pinch = min(spawns, key=lambda sp: spawn_cost(sp, pinch_room) + self.team_rng.random() * 3)
        self.target = main_room
        spawn = main
        split = self.plan.get("split", self.p.teamplay > 0.5)
        if split and self.slot >= 3:
            spawn, self.target = pinch, pinch_room
        if self.lone:
            spawn = self.rng.choice(spawns)
            self.target = self.rng.choice(self.site)
        self.entry = self.slot in (0, 3)
        self.trader = self.rng.random() < self.p.teamplay
        # Wie lange am Anfang draußen droht/wartet (gute Teams spielen langsamer)
        self.go_time = self.rng.uniform(3, 10) + 30 * self.p.teamplay * self.team_rng.uniform(0.4, 1.0)
        tempo = self.plan.get("tempo")
        if tempo == "rush":
            self.go_time = self.rng.uniform(2, 6)
        elif tempo == "slow":
            self.go_time = self.rng.uniform(25, 45)
        self.wait_budget = 6.0
        self.clear_target: tuple[float, str] | None = None
        return Action(spawn=spawn, note="lone wolf" if self.lone else "team")

    def _act_attack(self, obs: Observation, a: Action):
        me = obs.me
        if obs.site_rooms and set(obs.site_rooms) != set(self.site):
            # Info "Site ist woanders" kommt an: mit menschlicher Verzögerung umplanen
            if not self.pending_goal:
                self.pending_goal = (obs.t + self.p.rotation_delay_s * self.rng.uniform(0.3, 1.0),
                                     obs.site_rooms[0], "rotiert zur echten Site")
            if obs.t >= self.pending_goal[0]:
                self.site = list(obs.site_rooms)
                self.target = self.rng.choice(self.site)
                self.pending_goal = None
        if obs.planted:
            # Post-Plant: Sichtlinie auf den Defuser halten
            spots = [obs.plant_room] + [n for n in self.L.neighbors(obs.plant_room)
                                        if self.L.los(n, obs.plant_room, obs.destroyed)]
            if self.known and self.rng.random() < self.p.overpeek * 0.05:
                e = max(self.known.values(), key=lambda x: x.t)
                self._go(obs, a, e.room, "run")
                a.note = "jagt nach dem Plant"
                return
            if self.goal not in spots:
                self.goal = self.rng.choice(spots)
            self._go(obs, a, self.goal, "walk")
            a.note = "post-plant"
            return

        if me.has_defuser:
            if me.room in self.site and not obs.visible_enemies:
                a.plant = True
                a.note = "plantet"
                return
        elif obs.defuser_room:
            mates = [m for m in obs.teammates if m.alive]
            mine = self.L.dist(me.room, obs.defuser_room)
            if all(self.L.dist(m.room, obs.defuser_room) >= mine for m in mates):
                self._go(obs, a, obs.defuser_room, "run")
                a.note = "holt Defuser"
                return

        if obs.t < self.go_time and obs.time_left > 60:
            a.hold = True
            a.note = "droht draußen"
            return

        goal = self.target
        if me.has_defuser:
            goal = min(self.site, key=lambda r: self.L.dist(me.room, r))
        # Gute Spieler clearen bekannte Gegner auf dem Weg, statt vorbeizulaufen
        if self.clear_target and (obs.t - self.clear_target[0] > 10
                                  or (me.room == self.clear_target[1] and not obs.visible_enemies)):
            self.clear_target = None
        if (not self.clear_target and self.known and obs.time_left > 45
                and self.rng.random() < (1 - self.p.temperature * 0.6) * 0.1):
            near = self.L.hops(me.room, 2)
            cands = [e for e in self.known.values() if e.room in near and e.room != me.room]
            if cands and cands[0].room not in self.L.spawns():
                self.clear_target = (obs.t, cands[0].room)
        if self.clear_target:
            goal = self.clear_target[1]

        # Trade-Abstand: Nicht-Entry-Spieler laufen nicht vor den anderen her
        speed = None
        if self.trader and not self.entry and obs.time_left > 50 and self.wait_budget > 0:
            hops = self.L.hops(goal, 12)
            mine = hops.get(me.room, 12)
            mates = [hops.get(m.room, 12) for m in obs.teammates if m.alive]
            if mates and mine < min(mates):
                self.wait_budget -= 0.25
                a.hold = True
                a.note = "wartet auf Team (Trade)"
                return
            speed = "walk"
        self._go(obs, a, goal, speed)
        a.note = "lone wolf push" if self.lone else ("cleart" if self.clear_target else "push")


def make_brain(layout: Layout, team: str, slot: int, profile: RankProfile, seed: int, team_seed: int,
               plan: dict | None = None) -> Brain:
    return Brain(layout, team, slot, profile, seed, team_seed, plan)
