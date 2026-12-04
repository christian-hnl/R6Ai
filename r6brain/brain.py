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
from .personality import Personality, apply_personality, sample_personality
from .tempo import Tempo

# Team-Taktiken. Gewichte: (Copper-Team, Champion-Team); dazwischen wird interpoliert.
ATTACK_STRATS = {"rush": (0.45, 0.12), "default": (0.40, 0.33), "split": (0.08, 0.22),
                 "vertical": (0.04, 0.15), "fake": (0.03, 0.18)}
DEFEND_STRATS = {"default": (0.45, 0.40), "stack": (0.25, 0.15), "roam_heavy": (0.25, 0.20),
                 "retake": (0.05, 0.25)}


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
                 seed: int, team_seed: int, plan: dict | None = None,
                 personality: Personality | None = None):
        self.L = layout
        self.plan = plan or {}   # gelernter Team-Plan (r6brain.learn), leer = eigene Wahl
        self.team = team
        self.slot = slot
        self.rng = random.Random(seed)
        self.base = profile
        self.pers = personality or sample_personality(self.rng)
        self.p = apply_personality(profile, self.pers)
        self.skill = (1.2 - profile.temperature) / 0.95   # ~0 (Copper) .. ~1 (Champion)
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
        self.stance_choice: dict[str, str] = {}
        self.lean_side = self.rng.choice((-1, 1))
        self.next_gadget_t = 0.0
        self.idea = ""
        self.strat = ""
        self.idea_until = -1.0
        self.idea_goal: str | None = None
        self.roam_decided: bool | None = None      # kehrt der Roamer überhaupt zurück?
        self.wait_plant: bool | None = None        # wartet der Planter auf Deckung?
        self.tempo = Tempo(random.Random(seed ^ 0x5EED))   # eigener Zufall: verschiebt die anderen Entscheidungen nicht
        self.alive_seen, self.last_kill = 10, None
        self.droned_rooms: set[str] = set()        # Räume, die vor dem Betreten gedrohnt wurden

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
                self._posture(obs, fight, fighting=True)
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
        if a.gadget is None and not a.plant and not a.defuse:
            self._gadget(obs, a)
        self._posture(obs, a)
        self._human_tempo(obs, a)
        if a.hold and a.watch is None:
            a.watch = self._watch(obs)
        return a

    def _watch(self, obs: Observation) -> str | None:
        """Pre-Aim: auf welchen Durchgang zielt man beim Halten vor? Nur aus eigenem Wissen:
        zuletzt gesehene/gehörte Gegner, der einzige Zugang, sonst die Richtung, aus der
        der Gegner kommen muss. Schwache Spieler zielen öfter irgendwohin."""
        room = obs.me.room
        entries = [self.L.other(l, room) for l in self.L.adj[room] if l.kind != "hard_wall"]
        if not entries:
            return None
        if self.rng.random() < self.p.temperature * 0.35:
            return self.rng.choice(entries)
        fresh = [e for e in self.known.values() if obs.t - e.t < self.p.memory_s and e.room != room]
        if fresh:
            e = max(fresh, key=lambda x: x.t)
            hops = self.L.hops(e.room, 6)
            return min(entries, key=lambda r: hops.get(r, 9))
        if len(entries) == 1:
            return entries[0]
        if self.team == "defend":
            # von dort, wo die Angreifer herkommen müssen (Weg vom nächsten Spawn)
            best, cost = None, 99
            for sp in self.L.spawns():
                hops = self.L.hops(sp, 12)
                for r in entries:
                    c = hops.get(r, 99)
                    if c < cost:
                        best, cost = r, c
            return best
        if self.path and room in self.path:
            i = self.path.index(room)
            if i + 1 < len(self.path):
                return self.path[i + 1]
        tgt = getattr(self, "target", None)
        if tgt:
            hops = self.L.hops(tgt, 12)
            return min(entries, key=lambda r: hops.get(r, 99))
        return None

    # Hier zählt jede Sekunde: kein Trödeln, auch wenn Menschen sonst so laufen
    URGENT = ("verhindert Plant", "stoppt Defuse", "holt Defuser", "retake", "überpeekt", "Spawnpeek")

    def _human_tempo(self, obs: Observation, a: Action):
        """Unterwegs gilt der aus echten Runden gelernte Rhythmus aus Gehen, Schleichen, Rennen, Stehen."""
        alive = obs.enemies_alive + sum(m.alive for m in obs.teammates)
        if alive < self.alive_seen:
            self.last_kill = obs.t
        self.alive_seen = alive
        state = self.tempo.step(self.team, obs.t, None if self.last_kill is None else obs.t - self.last_kill)
        if (state is None or a.hold or a.plant or a.defuse or not a.path or obs.planted or obs.time_left < 35
                or a.note.startswith(self.URGENT)):
            return
        if state == "hold":
            a.hold = True
            a.note = (a.note + " | lauscht").strip(" |")
        else:
            a.speed = state
            a.stance = "crouch" if state == "sneak" else "stand"

    # ------------------------------------------------------------ Haltung & Bewegung
    def team_strat_weights(self, table: dict) -> tuple[list, list]:
        t = max(0.0, min(1.0, self.skill))
        names = list(table)
        return names, [table[n][0] + (table[n][1] - table[n][0]) * t for n in names]

    def _posture(self, obs: Observation, a: Action, fighting: bool = False):
        """Sprinten, gehen, schleichen, hocken, liegen, lehnen: je nach Lage, Rang und Typ."""
        pr = self.pers
        if a.plant or a.defuse:
            a.stance = "crouch"
            return
        if a.hold:
            room = obs.me.room
            if room not in self.stance_choice:
                r = self.rng.random()
                cov = self.L.props[a.cover].height if a.cover in self.L.props else None
                if cov == "low":
                    st = "crouch"
                elif r < pr.prone_habit * 0.35 and not fighting and self.team == "defend":
                    st = "prone"
                elif r < pr.prone_habit * 0.35 + pr.crouch_habit * 0.6:
                    st = "crouch"
                else:
                    st = "stand"
                self.stance_choice[room] = st
            a.stance = self.stance_choice[room]
            # Lehnen: beim Halten eines Winkels mit Gegnern in der Nähe oder im Duell
            near = self.L.neighbors(room)
            threat = fighting or any(e.room in near for e in self.known.values())
            if threat and a.stance != "prone":
                if self.rng.random() < pr.lean_habit * (0.4 + 0.6 * self.p.crosshair) or fighting and self.skill > 0.6:
                    a.lean = self.lean_side
            # Duell: Lean/Crouch-Spam je nach Rang
            if fighting and a.stance == "stand" and self.rng.random() < self.p.duel_lean_crouch:
                a.stance = "crouch"
                a.lean = self.lean_side
            return
        # in Bewegung
        if a.speed == "careful" and pr.sneaky > 0.45:
            a.speed = "sneak"
        elif a.speed == "run":
            near = self.L.hops(obs.me.room, 2)
            threat = any(e.room in near for e in self.known.values())
            if not threat and (self.L.rooms[obs.me.room].outside or self.rng.random() < 1 - pr.sneaky):
                a.speed = "sprint"
        if a.speed == "sneak":
            a.stance = "crouch"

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
            reinforced = set() if obs.gadgets.get("hard_breach") else obs.reinforced
            self.path = self.L.path(obs.me.room, goal, self.team, obs.destroyed, reinforced,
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

    # ------------------------------------------------------------- Gadgets
    def _gadget(self, obs: Observation, a: Action):
        if obs.t < self.next_gadget_t or self.team != "attack":
            return
        g = obs.gadgets
        me = obs.me
        # Drohne vor dem Push: gute Spieler droneN gezielt Richtung Site, schwache irgendwohin
        if a.hold and "droht" in a.note and g.get("drone", 0) > 0:
            path = self.L.path(me.room, self.target, "attack", obs.destroyed, obs.reinforced, can_breach=True)
            rooms = [r for r in path[1:6] if not self.L.rooms[r].outside]
            if rooms:
                room = rooms[-1] if self.rng.random() < self.p.intel else self.rng.choice(rooms)
                a.gadget = {"type": "drone", "room": room}
                self.next_gadget_t = obs.t + self.rng.uniform(6, 10)
                a.note += " | droht " + self.L.rooms[room].name
            return
        if not a.path or me.room not in a.path:
            return
        i = a.path.index(me.room)
        if i + 1 >= len(a.path):
            return
        nxt = a.path[i + 1]
        if self.L.rooms[nxt].outside:
            return
        known_in = any(e.room == nxt and obs.t - e.t < 5 for e in self.known.values())
        # Unbekannten Innenraum vor dem Betreten drohnen (Rang-abhängig)
        if (g.get("drone", 0) > 0 and nxt not in self.droned_rooms and not known_in
                and obs.time_left > 40 and not obs.planted):
            self.droned_rooms.add(nxt)
            if self.rng.random() < self.p.drone_before_enter:
                a.gadget = {"type": "drone", "room": nxt}
                a.hold = True
                self.pause_until = obs.t + self.rng.uniform(1.5, 3.5)
                self.next_gadget_t = obs.t + 3
                a.note += " | droht " + self.L.rooms[nxt].name + " vor dem Reingehen"
                return
        expect = nxt in self.site and self.skill > 0.5
        for typ in ("flash", "frag"):
            if not g.get(typ):
                continue
            good = known_in or expect
            chance = (0.45 if good else 0.015 * (1 - self.skill)) * self.p.gadget_use / 0.55   # schwache werfen auch mal ins Leere
            if self.rng.random() < chance:
                a.gadget = {"type": typ, "room": nxt}
                self.next_gadget_t = obs.t + 4
                if good and self.skill > 0.4:
                    # gute Spieler warten, bis der Flash platzt, und gehen dann sofort rein
                    self.pause_until = obs.t + 1.0
                a.note += f" | wirft {typ} in {self.L.rooms[nxt].name}"
                return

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
            # Verteidiger laufen selten nach draußen hinterher (dort sind sie offen für den ganzen Spawn)
            out = self.team == "defend" and self.L.rooms[tgt.room].outside
            self.contact[tgt.id] = self.rng.random() > self.p.overpeek * 0.8 * (0.25 if out else 1.0)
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
        names, weights = self.team_strat_weights(DEFEND_STRATS)
        self.strat = self.team_rng.choices(names, weights)[0]
        if "n_roam" in self.plan:
            n_roam = self.plan["n_roam"]
            self.strat = f"gelernt: {n_roam} Roamer"
        elif self.strat == "stack":
            n_roam = 0
        elif self.strat == "roam_heavy":
            n_roam = self.team_rng.choice([2, 3])
        elif self.strat == "retake":
            n_roam = 1
        elif hi > 0.5:
            n_roam = self.team_rng.choice([1, 1, 2])
        else:
            n_roam = self.team_rng.choice([0, 1, 2, 2, 3])
        self.role = "roam" if self.slot < n_roam else "anchor"
        # Wer gern roamt, roamt manchmal auch gegen den Plan
        if self.role == "anchor" and self.pers.role == "roamer" and n_roam > 0 \
                and self.rng.random() < 0.3 + 0.4 * self.pers.ego:
            self.role = "roam"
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
        if self.strat == "retake":
            outer = [r for r in order if r not in site_rooms] or order
            self.home = outer[self.slot % len(outer)]
        else:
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
        # Eigene Ideen: Spawnpeek oder ein ungewöhnlicher Winkel
        # Spawnpeek / Off-Angle sind Ausnahmen, nicht Standard: ~1 Spieler pro Team alle paar Runden
        if self.rng.random() < self.pers.creativity * 0.18 * (0.3 + self.skill):
            peek = [n for n in self.spawn_near if not self.L.rooms[n].outside]
            if peek and self.rng.random() < 0.5:
                self.idea = "Spawnpeek"
                self.idea_goal = min(peek, key=lambda r: self.L.dist(r, self.home))
                self.idea_until = self.rng.uniform(12, 20)
            else:
                odd = [r for r, h in self.L.hops(site_rooms[0], 2).items()
                       if h == 2 and not self.L.rooms[r].outside and r not in opts]
                if odd:
                    self.idea = "Off-Angle"
                    self.home = max(odd, key=lambda r: len(self.L.room_props.get(r, [])) + self.rng.random())
        # Gadgets in der Vorbereitung
        gadget, destroy = None, []
        fav = self.pers.fav_defend
        if fav == "wire":
            doors = [l.key for s in site_rooms for l in self.L.adj[s] if l.kind == "door"
                     and self.L.other(l, s) not in site_rooms]
            if self.skill < 0.3:   # schwache legen Draht auch mal irgendwohin
                doors += [l.key for l in self.L.adj[self.home] if l.kind == "door"]
            self.rng.shuffle(doors)
            gadget = {"type": "wire", "links": doors[:2]}
        elif fav == "shield":
            gadget = {"type": "shield", "room": self.home}
        elif fav == "impact":
            cands = []
            for s in site_rooms + [self.home]:
                for l in self.L.adj[s]:
                    if l.kind == "soft_wall" and l.key not in reinforce:
                        other = self.L.other(l, s)
                        useful = other in opts and not self.L.rooms[other].outside
                        cands.append((useful, l.key))
            if cands:
                # gute Spieler schießen Rotationslöcher zwischen Site und Ankerräumen,
                # schwache öffnen auch mal eine Wand, die dem Gegner hilft
                good = [k for u, k in cands if u]
                pick = (self.rng.choice(good) if good and self.rng.random() < 0.3 + 0.7 * self.skill
                        else self.rng.choice([k for _, k in cands]))
                destroy = [pick]
        start = self.home
        if self.role == "roam" and self.roam_opts:
            start = self.rng.choice(self.roam_opts)
        self.goal = start
        self.next_shift = self.rng.uniform(10, 30)
        return Action(move_to=start, reinforce=reinforce, gadget=gadget, destroy=destroy,
                      note=self.role + (f" | Idee: {self.idea}" if self.idea else ""))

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
        if self.idea == "Spawnpeek" and obs.t < self.idea_until and not obs.planted:
            self._go(obs, a, self.idea_goal, "sprint")
            a.note = "Spawnpeek"
            return
        if obs.plant_heard and not obs.planted:
            # Plant gehört: sofort hin und verhindern (schwache Spieler reagieren später)
            if self.rng.random() < 0.25 + 0.75 * self.skill or obs.me.room in self.L.neighbors(obs.plant_heard):
                self.pause_until = -1
                self._go(obs, a, obs.plant_heard, "run")
                a.note = "verhindert Plant"
                return
        if obs.planted and obs.plant_room:
            if obs.me.room == obs.plant_room and not obs.visible_enemies:
                near = self.L.hops(obs.plant_room, 1)
                threats = [e for e in self.known.values() if e.room in near and obs.t - e.t < 6]
                # gute Spieler defusen erst, wenn die Ecken sauber sind oder die Zeit drängt
                if not threats or obs.time_left < 14 or self.rng.random() > self.skill:
                    a.defuse = True
                    a.note = "defused"
                    return
                a.hold = True
                a.note = "cleart vor dem Defuse"
                return
            # Retake: gute Spieler warten kurz auf Mitspieler, statt einzeln reinzulaufen
            if (self.skill > 0.5 and obs.time_left > 22 and self.rng.random() < 0.6
                    and obs.me.room in self.L.neighbors(obs.plant_room)):
                mates_near = sum(1 for m in obs.teammates if m.alive and m.room in self.L.hops(obs.plant_room, 2))
                if mates_near == 0 and any(m.alive for m in obs.teammates):
                    a.hold = True
                    a.note = "wartet auf Retake-Partner"
                    return
            self._go(obs, a, obs.plant_room, "careful" if self.p.overpeek < 0.2 and obs.time_left > 20 else "run")
            a.note = "retake"
            return

        if self.role == "roam":
            back = (obs.time_left < self.p.roam_return_s or alive_mates <= 1
                    or self._threatened_site_room() is not None)
            if back and not self.pending_goal and self.roam_decided is None:
                self.roam_decided = self.rng.random() < self.p.roamer_returns
            back = back and bool(self.roam_decided)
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
            if self.rng.random() < self.p.rotate_on_commit:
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
                    and self.rng.random() < self.p.overpeek * 0.08
                    and not (obs.time_left < 20 and self.rng.random() < self.p.no_swing_end)):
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
        self.lone = self.rng.random() < (1 - self.p.teamplay) * 0.35 + self.pers.lurk * 0.1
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
        if "strat" in self.plan:
            self.strat = self.plan["strat"]
        elif "tempo" in self.plan or "split" in self.plan:
            self.strat = "rush" if self.plan.get("tempo") == "rush" else (
                "split" if self.plan.get("split") else "default")
        else:
            names, weights = self.team_strat_weights(ATTACK_STRATS)
            self.strat = self.team_rng.choices(names, weights)[0]
        split = self.plan.get("split", self.strat == "split" or (self.strat == "default" and self.p.teamplay > 0.5))
        if split and self.slot >= 3:
            spawn, self.target = pinch, pinch_room
        if self.lone:
            spawn = self.rng.choice(spawns)
            self.target = self.rng.choice(self.site)
        self.entry = self.slot in (0, 3)
        self.trader = self.rng.random() < self.p.teamplay
        # Wie lange am Anfang draußen droht/wartet (gute Teams spielen langsamer)
        # Droning-Phase zu Beginn der Action-Phase: gute Teams ~15-25 s, schwache kaum
        self.go_time = self.rng.uniform(0, 4) + self.p.first_fight_s * self.team_rng.uniform(0.6, 0.9)
        tempo = self.plan.get("tempo")
        if tempo == "rush":
            self.go_time = self.rng.uniform(2, 6)
        elif tempo == "slow":
            self.go_time = self.rng.uniform(25, 45)
        if self.strat == "rush" and "tempo" not in self.plan:
            self.go_time = self.rng.uniform(2, 6)
        self.go_time = min(75.0, self.go_time * (0.7 + 0.6 * self.pers.patience))
        self.drop_to = None
        self.fake_until = None
        self.real_target = self.target
        if self.strat == "vertical":
            # von oben: in den Raum über der Site, dann durch die Luke runter
            hatches = [(l.a, l.b) for l in self.L.links.values() if l.kind == "hatch" and l.b in self.site]
            if hatches and self.slot <= 2:
                upper, lower = self.team_rng.choice(hatches)
                self.target, self.drop_to = upper, lower
        elif self.strat == "fake" and self.slot <= 1:
            others = [s for s in self.L.sites if s["rooms"] != self.site]
            if others:
                self.target = self.team_rng.choice(others)["rooms"][0]
                self.fake_until = self.go_time + self.rng.uniform(15, 30)
        # Eigene Ideen
        if self.rng.random() < self.pers.creativity * 0.3 * (0.3 + self.skill) and not self.lone:
            path = self.L.path(spawn, self.real_target, "attack", set(), set(), can_breach=True)
            inner = [r for r in path if not self.L.rooms[r].outside]
            if self.pers.lurk > 0.45:
                between = [r for r, h in self.L.hops(self.real_target, 3).items()
                           if h == 2 and not self.L.rooms[r].outside and r not in path]
                if between:
                    self.idea, self.idea_goal = "Lurk", self.rng.choice(between)
                    self.idea_until = 999
            elif len(inner) >= 3:
                self.idea, self.idea_goal = "Flankenwache", inner[len(inner) // 3]
                self.idea_until = self.go_time + self.rng.uniform(25, 40)
        self.wait_budget = 6.0
        # Restzeit, ab der das Team auf die Site geht (Copper sofort, Champion ~1:05)
        self.exec_left = 175 - 95 * self.skill * self.team_rng.uniform(0.85, 1.1)
        if self.strat == "rush" or self.plan.get("tempo") == "rush":
            self.exec_left = 175
        self.clear_target: tuple[float, str] | None = None
        note = "lone wolf" if self.lone else "team"
        if self.idea:
            note += f" | Idee: {self.idea}"
        return Action(spawn=spawn, note=note)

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
        if self.drop_to and me.room == self.target:
            self.target, self.drop_to = self.drop_to, None
            a.note = "springt durch die Luke"
        if self.fake_until is not None and obs.t >= self.fake_until:
            self.target, self.fake_until = self.real_target, None
        if (self.idea and obs.t < self.idea_until and not me.has_defuser and not obs.planted
                and obs.time_left > 70 and obs.t >= self.go_time * 0.6):
            self._go(obs, a, self.idea_goal, "sneak" if self.pers.sneaky > 0.5 else "walk")
            a.note = self.idea
            return
        if obs.planted and obs.defuse_heard:
            # Defuse gehört: stoppen! Gute Spieler sofort, schwache manchmal gar nicht
            if self.rng.random() < self.p.defuse_deny:
                self.pause_until = -1
                self._go(obs, a, obs.defuse_heard, "run")
                a.note = "stoppt Defuse"
                return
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
                if obs.gadgets.get("smoke") and self.known and not obs.smoked:
                    a.gadget = {"type": "smoke", "room": me.room}
                    a.hold = True
                    a.note = "Rauch zum Planten"
                    return
                mates_close = any(m.alive and (m.room == me.room or m.room in self.L.neighbors(me.room))
                                  for m in obs.teammates)
                if (not mates_close and obs.time_left > 45 and any(m.alive for m in obs.teammates)
                        and self.wait_plant is None):
                    self.wait_plant = self.rng.random() < self.p.plant_with_cover
                if self.wait_plant and not mates_close and obs.time_left > 45:
                    a.hold = True
                    a.note = "wartet auf Deckung zum Planten"
                    return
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
            # Plant-Spot: gute Spieler planten im Site-Raum ohne bekannte Gegner
            def risk(r):
                return sum(1 for e in self.known.values() if e.room == r or e.room in self.L.neighbors(r))
            goal = min(self.site, key=lambda r: self.L.dist(me.room, r) / 10 + risk(r) * self.skill * 2)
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

        # Execute-Timing: gute Teams nehmen erst Map Control und gehen ~1:00 vor Schluss auf die Site,
        # schwache laufen sofort rein (Recherche 3.5 / 4: "spielen, als hätten sie 1 Minute statt 3")
        if (not self.lone and not obs.planted and goal in self.site and me.room not in self.site
                and obs.time_left > self.exec_left and self.L.hops(goal, 2).get(me.room, 9) <= 1):
            a.hold = True
            a.note = "Map Control, wartet auf Execute"
            return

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
               plan: dict | None = None, personality: Personality | None = None) -> Brain:
    return Brain(layout, team, slot, profile, seed, team_seed, plan, personality)
