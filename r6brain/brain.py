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
from dataclasses import replace

from .interface import Action, EnemyInfo, Observation
from .layout import Layout
from .memory import Memory, is_entry, precision
from .profiles import RankProfile
from .personality import Personality, apply_personality, sample_personality
from .tempo import Tempo
from .motion import default_motion, features as motion_features, speed_class
from .policy import N_BASE, DecisionPolicy, default_policy
from .tactic import default_tactic
from . import teamplan

USE_MOTION = True    # Bewegungsnetz aus echten Runden nutzen (für Vergleiche abschaltbar)
USE_MOTION_LOOK = True   # Blick beim Laufen aus dem Netz (sonst regelbasiertes Umschauen der Engine)
USE_MOTION_HOLD = True   # auch am Ort bestimmt das Netz, ob der Bot still steht oder sich etwas bewegt
RULE_MS = {"sprint": 4.6, "run": 3.9, "walk": 2.8, "careful": 1.7, "sneak": 1.1}   # wie r6sim.sim.SPEED
ROUTE_AVOID = 25.0   # Zusatzkosten je Raum, um eine andere Route als die kürzeste zu erzwingen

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


STILL_BASE = 0.1  # Grundneigung, beim Halten bewusst stillzustehen
# Verteidiger halten ohnehin die meiste Zeit; stünden sie so oft bewusst still wie Angreifer, wären
# sie kaum noch zu hören oder zu sehen (Angriff gewinnt dann ~41 % statt ~47-50 %, Scorecard)
DEF_STILL = 0.5
CONTACT_SPEED = 2.0   # m/s: schneller geht niemand auf einen bekannten Gegner im Nachbarraum zu [B, eigene Replays]
WATCH_KEEP = (4.0, 9.0)   # s: so lange bleibt ein Haltewinkel ohne neue Info [S, an Replays geeicht]
WATCH_INFO_GAP = 4.0      # s: frühestens so lange nach der letzten Wahl dreht fremde Info den Haltewinkel [S]
OPEN_RUN = 0.9    # Anteil der Angreifer, die gleich zum Gebäude laufen statt am Spawn zu drohnen [S, an Replays geeicht]
SWAP_BACK = 2.5   # s: so lange nach dem letzten Sichtkontakt bleibt die Zweitwaffe in der Hand [S]
LISTEN_MAX = 4    # so oft pro Runde bleibt man höchstens stehen, um auf Schritte nebenan zu lauschen [S]
LISTEN_KINDS = ("step", "crawl", "climb", "rappel", "barricade", "hole", "breach", "wire")
PREP_LEAD = 4.0   # so viele Sekunden vor dem Reingehen am Eingang sein (Sichtloch, sammeln)


class Brain:
    def __init__(self, layout: Layout, team: str, slot: int, profile: RankProfile,
                 seed: int, team_seed: int, plan: dict | None = None,
                 personality: Personality | None = None, policy=None, explore: float = 0.0,
                 log: bool = False, squad: dict | None = None):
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
        self.team_seed = team_seed
        # Absprache im Team (ein Dict für alle fünf): wer zuerst plant (Platz 0, der Ansager), legt Site,
        # Taktik und Angriffsplan fest, die anderen übernehmen sie. Ohne Dict plant jeder für sich.
        self.squad = squad if squad is not None else {}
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
        self.lean_until = -1.0      # Lehnen hält ein paar Sekunden, statt jeden Tick neu gewürfelt
        self.lean_on = False
        self.speed_pick = (None, -1.0)   # gewähltes Lauftempo bleibt ein paar Sekunden gleich
        self.sprint_roll = self.rng.random()
        self.watch_pick = (None, -1.0, None, -1.0)
        self.watch_t = -1e9
        self.fight_seen = -1e9                   # zuletzt einen Gegner im Bild gehabt (Waffenwechsel)
        self.aim_choice: dict[int, str] = {}     # pro Gegner: auf Kopf oder Körper zielen
        self.hw_play: bool | None = None        # spielt diese Runde den harten Durchbruch im Team
        self.hw_wait = 25.0                      # so lange wartet man an der Wand aufeinander (s)
        self.hw_given_up: set = set()
        self.reinforce_plan: list = []
        self.breach_plan: list = []
        self.face_pick = (None, -1.0, None)        # (wohin schauen, bis wann, in welchem Raum entschieden)
        self.next_gadget_t = 0.0
        self.mined: set = set()              # Räume, in denen die Richtmine schon überlegt wurde
        self.idea = ""
        self.strat = ""
        self.idea_until = -1.0
        self.idea_goal: str | None = None
        self.roam_decided: bool | None = None      # kehrt der Roamer überhaupt zurück?
        self.wait_plant: bool | None = None        # wartet der Planter auf Deckung?
        self.tempo = Tempo(random.Random(seed ^ 0x5EED))
        self.motion_rng = random.Random(seed ^ 0x40710)   # eigener Zufall: verschiebt die anderen Entscheidungen nicht
        self.alive_seen, self.last_kill = None, None
        # Bewegungsnetz aus echten Runden (motion.py); None = Markov-Kette aus tempo.py
        self.motion = default_motion() if USE_MOTION else None
        self.motion_state = {"v": 2.8, "look": None, "sign": 1, "next": -1.0, "pos": None, "t": 0.0, "hist": [],
                             "travel": None, "forced": None, "turn": 0.0}
        self.droned_rooms: set[str] = set()        # Räume, die vor dem Betreten gedrohnt wurden
        # Gelernte Entscheidungen (policy.py): None = mitgelieferte Policy, False = nur Regeln
        self.policy = (default_tactic() or default_policy()) if policy is None else (policy or None)
        self.rational = (0.1 + 0.9 * max(0.0, min(1.0, self.skill))) * (1 - 0.4 * self.pers.tilt)
        self.explore, self.log = explore, log
        self.decisions: list[tuple] = []           # (Entscheidung, gewählte Option, Merkmale) fürs Training
        self.trace: list[tuple] = []               # dasselbe mit Optionen, Prior und Wahrscheinlichkeit (PPO)
        self.route_avoid: set[str] = set()         # gewählte Routen-Variante: diese Räume meiden
        self.dec_t: dict[str, float] = {}          # nächster Zeitpunkt je Entscheidung
        self.site: list[str] = []
        self.site_known = False
        self.searched = set()
        self._outside = [r.id for r in layout.rooms.values() if r.outside]
        self.dead_seen: set[int] = set()
        self.clear_target: tuple[float, str] | None = None
        self.gone = self.executed = False
        self.cover_plant: bool | None = None
        self.planting = False
        self.plant_through: bool | None = None
        self.back_until = -1.0
        self.cam_next, self.cam_until = self.rng.uniform(2.0, 8.0), -1.0   # Kameras schauen
        self.empty_swap: bool | None = None        # leeres Magazin im Duell: zur Pistole greifen?
        self.revive_pick: dict[int, bool] = {}     # je Mitspieler am Boden: helfe ich ihm auf?
        # Zeit nutzen statt warten (Spawn, Execute), Löcher, Stillstehen; eigener Zufall
        self.util_rng = random.Random(seed ^ 0x0BE1)
        self.tried_open: set = set()               # Wände/Böden, an denen man schon ein Loch versucht hat
        self.redrive_t = -1.0
        self.still_pick = (False, -1.0, None)      # (still?, bis wann, Raum)
        self.bar_start: set | None = None          # Barrikaden zu Rundenbeginn (Verteidiger)
        self.bar_tried: set = set()
        self.wb_last: tuple = (-1, -99.0)          # letzter Schuss durch die Wand: (Gegner, Zeit)
        self.bar_doing: tuple | None = None
        self.vertical_room: str | None = None      # Raum über der Site (Vertikalspiel von oben)
        self.vertical_below: str | None = None
        self.staged = False
        # Gedächtnis (memory.py) und Hören: eigener Zufall, damit die übrigen Entscheidungen gleich bleiben
        self.mem = Memory(layout, self.p.memory_s, self.p.sound)
        self.snd_rng = random.Random(seed ^ 0x50D4)
        self.heard_now: list[EnemyInfo] = []       # in diesem Tick gehört, so wie man es geortet hat
        self.listen: tuple = (None, -1.0, None, None)   # (hold|creep, bis wann, Raum des Geräuschs, eigener Raum)
        self.listen_n = 0
        self.loc: dict[int, tuple] = {}            # je Gegner: (echter Raum, georteter Raum, gilt bis)
        self.own_noise = (-1e9, 30, {})            # (wann zuletzt selbst geschossen/geworfen, Munition, Gadgets)
        self.open_run = None                       # läuft zu Rundenbeginn gleich zum Gebäude (sonst: drohnt am Spawn)
        # Angriffsplan des Teams (r6brain/teamplan.py): Gruppen, je Gruppe ein eigener Eingang in die Site
        self.lanes: list = []                      # je Gruppe: Lane (Bereitstellungsraum, Site-Raum, Durchgang)
        self.groups: list = []                     # je Gruppe: Plätze (slots) im Team
        self.lane = None                           # meine Lane
        self.stage_t: float | None = None          # seit wann ich an meinem Bereitstellungsraum stehe
        self.ready_t: float | None = None          # seit wann das Execute-Timing erreicht ist
        self.lane_droned = False
        self.lane_util = False
        self.pushing = False                       # gerade im Execute am eigenen Eingang (Engine: nicht umstellen)

    # ------------------------------------------------------- Gelernte Entscheidungen
    def _feats(self, obs: Observation | None, extra=()) -> list[float]:
        """Was der Bot für eine Entscheidung heranzieht: nur Observation und eigenes Gedächtnis."""
        x = [0.0] * N_BASE
        x[0] = 1.0
        if obs is not None:
            me, room = obs.me, obs.me.room
            mates = [m for m in obs.teammates if m.alive]
            near1, near2 = self.L.hops(room, 1), self.L.hops(room, 2)
            fresh = [e for e in self.known.values() if obs.t - e.t < 8]
            x[1] = obs.time_left / (45.0 if obs.planted else 180.0)
            x[2] = obs.t / 180.0
            x[3] = len(mates) / 4
            x[4] = obs.enemies_alive / 5
            x[5] = (len(mates) + 1 - obs.enemies_alive) / 5
            x[6] = me.hp / 100
            x[7] = min(1.0, sum(e.room in near2 for e in fresh) / 3)
            x[8] = min(1.0, len(fresh) / 5)
            x[9] = sum(m.room in near1 for m in mates) / 4
            x[10] = float(obs.planted)
            x[11] = float(me.has_defuser)
            if self.site:
                x[12] = min(self.L.hops(s, 6).get(room, 6) for s in self.site) / 6
        for i, v in enumerate(extra[:3]):
            x[13 + i] = float(v)
        s = max(0.0, min(1.0, self.skill))
        return x + [s * v for v in x]

    def _decide(self, name: str, options: list[str], priors: list[float], obs: Observation | None = None,
                extra=(), rng: random.Random | None = None, opt_feats=None) -> str:
        """Eine Entscheidung treffen: Prior aus den Rang-Regeln, verschoben um das Gelernte."""
        rng = rng or self.rng
        if self.policy is None and not self.log:
            return rng.choices(options, priors)[0]
        x = self._feats(obs, extra)
        p_opt = None
        if self.policy is None:
            opt = rng.choices(options, priors)[0]
        elif hasattr(self.policy, "choose_ex"):
            i, p_opt = self.policy.choose_ex(name, options, priors, x, self.rational, rng, self.explore, opt_feats)
            opt = options[i]
        else:
            opt = self.policy.choose(name, options, priors, x, self.rational, rng, self.explore)
        if self.log:
            self.decisions.append((name, opt, x))
            if p_opt is not None:
                self.trace.append((name, list(options), list(priors), x, opt_feats, options.index(opt), p_opt,
                                   self.rational))
        return opt

    def _every(self, key: str, t: float, dt: float) -> bool:
        if t < self.dec_t.get(key, -1.0):
            return False
        self.dec_t[key] = t + dt
        return True

    # ------------------------------------------------------------------ Setup
    def setup(self, site_rooms: list[str] | None = None, intel: list[EnemyInfo] | None = None,
              gadgets: dict | None = None) -> Action:
        if self.team == "defend":
            act = self._setup_defend(site_rooms)
            act.devices = self._setup_devices(site_rooms, gadgets or {})
            return act
        return self._setup_attack(intel or [], site_rooms)

    def prep_drone(self) -> dict:
        """Vorbereitungsphase der Angreifer: wohin die eigene Drohne fährt. Gute Teams teilen die
        möglichen Sites unter sich auf und fahren zügig, schwache fahren spät los, bleiben hängen
        und suchen öfter alle dasselbe ab. Gibt Start-Spawn, Räume in Suchreihenfolge, Verzögerung
        (s) und Tempo-Faktor zurück. [S]"""
        trng = random.Random(self.team_rng.random())     # gleicher Team-Plan, ohne den Team-Zufall zu verschieben
        sites = list(self.L.sites)
        trng.shuffle(sites)
        spawns = self.L.spawns()
        team_spawn = trng.choice(spawns)
        coordinated = self.rng.random() < 0.15 + self.p.teamplay
        start = self.slot % len(sites) if coordinated else self.rng.randrange(len(sites))
        order = sites[start:] + sites[:start]
        rooms = [r for s in order for r in s["rooms"]]
        q = self.p.intel
        return {"spawn": team_spawn if coordinated else self.rng.choice(spawns), "rooms": rooms,
                "wait": self.rng.uniform(0.0, 3.0) + self.rng.uniform(0.0, 40.0) * (1.0 - q) ** 1.5,
                "speed": 0.4 + 0.6 * q}

    # ------------------------------------------------------------------ Tick
    def act(self, obs: Observation) -> Action:
        a = Action()
        self._update_knowledge(obs, a)
        room = obs.me.room
        if room != self.last_room:
            self.prev_room = self.last_room
            self._on_enter_room(obs)
            self.last_room = room

        if self.planting and obs.visible_enemies and self.team == "attack" and obs.me.has_defuser \
                and not obs.planted and room in self.site:
            # beim Planten Gegner gesehen: weiterplanten und dem Team vertrauen oder abbrechen und kämpfen?
            if self.plant_through is None:
                mates = sum(m.alive and m.room in self.L.hops(room, 1) for m in obs.teammates)
                pk = (0.1 + 0.6 * self.p.teamplay) if mates else 0.04
                self.plant_through = self._decide("plant_contact", ["fight", "keep"], [1 - pk, pk], obs,
                                                  (min(1.0, mates / 2), min(1.0, len(obs.visible_enemies) / 2))) == "keep"
            if self.plant_through:
                a.plant = True
                a.stance = "crouch"
                a.note = "plantet weiter"
                return a
        self.planting = False
        if obs.me.downed:
            # am Boden: aus der Schusslinie kriechen, Richtung Mitspieler, und auf Hilfe hoffen
            a.stance = "prone"
            mates = [m for m in obs.teammates if m.alive and not m.downed]
            goal = self.prev_room
            if mates:
                hops = self.L.hops(room, 6)
                goal = min(mates, key=lambda m: hops.get(m.room, 9)).room
            if goal and goal != room and not any(e.room == goal for e in self.known.values()):
                self._go(obs, a, goal, "careful")
            else:
                a.hold = True
            a.note = "am Boden"
            return a
        self._weapon_choice(obs, a)
        if obs.visible_enemies or obs.damaged_by is not None:
            fight = self._fight(obs, a)
            if fight:
                if fight.hold:
                    fight.cover = self._cover(obs)
                self._posture(obs, fight, fighting=True)
                return fight
        if self._revive(obs, a):
            return a

        dead = {m.id: m.room for m in obs.teammates if not m.alive}
        new_dead = [r for i, r in dead.items() if i not in self.dead_seen]
        self.dead_seen = set(dead)
        if new_dead and self.team == "attack" and not obs.planted and obs.time_left > 50 and len(dead) < 4:
            near = self.L.hops(room, 1)
            if any(r in near for r in new_dead) and self.rng.random() < 0.2 + self.p.teamplay:
                # direkt daneben gefallen: sofort traden, solange der Gegner noch offen steht
                self.pause_until = -1.0
                self.clear_target = (obs.t, next(r for r in new_dead if r in near))
            elif self.rng.random() < 0.75:
                # sonst kurz sammeln, neu drohnen, Lage klären (schwache brauchen länger)
                self.pause_until = max(self.pause_until,
                                       obs.t + self.rng.uniform(2.0, 6.0) * (1.6 - 1.0 * self.skill))
        if self.team == "defend":
            self._act_defend(obs, a)
        else:
            self._act_attack(obs, a)

        self._listen(obs, a)
        if obs.t < self.pause_until and not a.plant and not a.defuse:
            a.hold = True
            a.note = (a.note + " | zögert").strip(" |")
        pushing = self.pushing = bool(self.lane and self.executed and obs.me.room == self.lane["stage"])
        if a.hold and not a.plant and not a.defuse and not pushing:
            # (im Execute am eigenen Eingang: kurz anhalten ja, aber nicht erst zur nächsten Deckung laufen)
            a.cover = self._cover(obs)
            if a.cover:
                a.note = (a.note + " | Deckung " + self.L.props[a.cover].name).strip(" |")
        if a.gadget is None and not a.plant and not a.defuse:
            self._gadget(obs, a)
        self._posture(obs, a)
        self._human_tempo(obs, a)
        self._cameras(obs, a)
        if a.hold and a.watch is None:
            # Pre-Aim-Winkel bleibt ein paar Sekunden, außer es kommt neue Info (sonst zuckt der Blick)
            newest = max((e.t for e in self.known.values()), default=-1.0)
            w, until, room, info_t = self.watch_pick
            # neue Info (Callout, Kamera, Geräusch eines Mitspielers) dreht den Blick nicht jedes Mal sofort
            # um: nach einer Wahl bleibt der Winkel mindestens WATCH_INFO_GAP s, außer man hört selbst etwas
            fresh = newest > info_t and (obs.t >= self.watch_t + WATCH_INFO_GAP or bool(self.heard_now))
            if room != obs.me.room or obs.t >= until or fresh:
                self.watch_t = obs.t
                w = self._watch(obs)
                # Menschen halten einen Winkel lange (im Stand 92 % der Bilder ohne jede Drehung): ohne neue
                # Info wird der Haltewinkel nur alle paar Sekunden neu überlegt (WATCH_KEEP)
                self.watch_pick = (w, obs.t + self.rng.uniform(*WATCH_KEEP) * (1.4 - 0.6 * self.skill),
                                   obs.me.room, newest)
            a.watch = w
        self._face(obs, a)
        if a.hold and not a.plant and not a.defuse:
            self._stillness(obs, a)
        self._rebarricade(obs, a)
        self._wallbang(obs, a)
        mode = self.listen[0]
        if mode == "hold" and a.hold:
            a.still, a.speed_ms = True, 0.0           # lauschen heißt: wirklich still stehen
        elif mode == "creep" and not a.hold and a.move_to:
            cap = RULE_MS[a.speed] if a.speed in ("sneak", "careful") else RULE_MS["careful"]
            if a.speed_ms is None or a.speed_ms > cap:
                a.speed_ms = cap
            a.speed = speed_class(a.speed_ms)
            a.look = None
        return a

    def _listen(self, obs: Observation, a: Action):
        """Schritte (oder jemand, der sich Zugang verschafft) gleich nebenan, während man unterwegs ist:
        stehen bleiben, still sein und auf den Durchgang vorzielen ("hold"), leise weitergehen, damit man
        selbst nicht gehört wird ("creep"), oder weiterlaufen ("keep"). Wer steht, hört auch besser. Gute
        Spieler reagieren darauf viel öfter; gelernte Entscheidung "listen". [S]"""
        room = obs.me.room
        mode, until, src, at = self.listen
        if mode is not None:
            if (obs.t >= until or (mode == "hold" and at != room) or obs.visible_enemies or obs.planted
                    or a.plant or a.defuse or a.note.startswith(self.URGENT)):
                self.listen = (None, -1.0, None, None)
                return
            if mode == "hold":
                a.hold, a.watch = True, src
                a.note = (a.note + " | lauscht: Geräusch in " + self.L.rooms[src].name).strip(" |")
            elif a.move_to and not a.hold:
                a.speed = "sneak" if self.pers.sneaky > 0.5 or self.p.sound > 0.6 else "careful"
                a.note = (a.note + " | schleicht (Geräusch gehört)").strip(" |")
            return
        if (a.hold or not a.move_to or a.plant or a.defuse or a.at_spawn or obs.planted or obs.time_left < 30
                or obs.visible_enemies or obs.blinded or a.note.startswith(self.URGENT)):
            return
        nb = self.L.neighbors(room)
        cues = [e for e in self.heard_now if e.source == "heard" and e.kind in LISTEN_KINDS and e.room in nb
                and e.room != room]
        if not cues or not self._every("listen", obs.t, 5.0):
            return
        e = max(cues, key=lambda x: (is_entry(x.kind), x.t))
        q = self.p.sound
        ph = (0.08 + 0.40 * q) * (1.25 - 0.6 * self.pers.aggression)
        pc = (0.06 + 0.22 * q) * (0.6 + 0.8 * self.pers.sneaky)
        on_way = bool(a.path) and e.room in a.path
        opts, pri = ["hold", "creep", "keep"], [ph, pc, max(0.05, 1.0 - ph - pc)]
        if self.listen_n >= LISTEN_MAX:
            opts, pri = opts[1:], pri[1:]       # genug gewartet: stehen bleiben steht nicht mehr zur Wahl
        pick = self._decide("listen", opts, pri, obs, (on_way, is_entry(e.kind), self.team == "defend"),
                            rng=self.snd_rng)
        if pick == "hold":
            self.listen_n += 1
            self.listen = ("hold", obs.t + self.snd_rng.uniform(1.5, 4.0), e.room, room)
        elif pick == "creep":
            self.listen = ("creep", obs.t + self.snd_rng.uniform(3.0, 6.0), e.room, room)
        if self.listen[0] is not None:
            self._listen(obs, a)

    # ------------------------------------------------------------ Zerstörung nutzen
    WB_SURE = {"seen": 0.9, "intel": 0.8, "hit": 0.5, "heard": 0.55, "callout": 0.3}

    def _wallbang(self, obs: Observation, a: Action):
        """Durch Wand, Boden oder Decke schießen, wenn man weiß, wo jemand steht, ihn aber nicht sieht.
        Drei Anlässe: der Gegner ist eben hinter einer weichen Wand verschwunden (nachziehen), man
        wird selbst durch die Wand getroffen (zurückschießen), oder frische Info von Drohne, Kamera,
        Schritten oder Ansage (selten, je nach Rang). Ob die Kugel durchkommt, entscheidet die Engine;
        hier zählt nur, was der Spieler sieht: weiche Wand, Barrikade, Raum darüber oder darunter."""
        if (a.engage is not None or obs.visible_enemies or obs.reloading or obs.ammo <= 0 or a.plant
                or a.defuse or a.open_wall or a.barricade or a.revive is not None or obs.blinded
                or obs.me.downed):
            return
        me = obs.me.room
        r0 = self.L.rooms[me]
        best = None
        for e in self.known.values():
            age = obs.t - e.t
            if age > 3.0 or e.room == me or e.room in obs.smoked:
                continue
            r = self.L.rooms[e.room]
            link = self.L.link(me, e.room)
            if link is not None:
                soft = link.kind == "soft_wall" and link.key not in obs.reinforced and link.key not in obs.destroyed
                if not (soft or link.key in obs.barricades or (link.kind == "hatch" and link.key not in obs.reinforced
                                                               and link.key not in obs.destroyed)):
                    continue
            elif abs(r.floor - r0.floor) == 1:
                if math.hypot(r.x - r0.x, r.y - r0.y) > 9.0 or r.outside or r0.outside:
                    continue
            elif r.floor != r0.floor or math.hypot(r.x - r0.x, r.y - r0.y) > 12.0 or self.L.hops(me, 2).get(e.room) != 2:
                continue
            if best is None or e.t > best.t:
                best = e
        if best is None:
            return
        age = obs.t - best.t
        if best.source == "seen" and age < 1.2:
            rate = 0.5 * self.p.wallbang          # nachziehen: der Gegner ist gerade erst hinter die Wand
        elif best.source == "hit":
            rate = 0.2 * self.p.wallbang
        elif best.source == "heard" and age < 1.0 and best.kind in ("step", "crawl", "barricade"):
            rate = (0.10 + 0.15 * self.p.sound) * self.p.wallbang    # Schritte direkt hinter der Wand: vorfeuern
        else:
            rate = 0.10 * self.p.wallbang
        if self.wb_last[0] == best.id and obs.t - self.wb_last[1] < 2.5:
            rate = max(rate, 0.5)                 # einmal angefangen, wird die Stelle weiter beharkt
        if self.util_rng.random() >= rate:
            return
        self.wb_last = (best.id, obs.t)
        sure = self.WB_SURE.get(best.source, 0.4) * max(0.3, 1.0 - age / 6.0)
        if best.source == "heard":
            sure *= 0.7 + 0.5 * self.p.sound      # wer genau hinhört, weiß besser, wo hinter der Wand er steht
        a.wallbang = {"id": best.id, "room": best.room, "sure": round(sure, 2)}
        a.note = (a.note + " | schießt durch die Wand nach " + self.L.rooms[best.room].name).strip(" |")

    def _rebarricade(self, obs: Observation, a: Action):
        """Verteidiger bauen eine eingeschlagene Barrikade am eigenen Raum wieder auf, wenn es ruhig ist
        (bremst den nächsten Angreifer und macht ihn hörbar). Schwache Spieler denken selten daran."""
        if self.team != "defend" or obs.planted:
            return
        if self.bar_start is None:
            self.bar_start = set(obs.barricades)
        if self.bar_doing and self.bar_doing in obs.barricades:
            self.bar_tried.add(self.bar_doing)    # steht wieder: fertig
        if not a.hold or a.engage is not None or a.open_wall or obs.t < 15:
            return
        me = obs.me.room
        gone = [k for k in self.bar_start if me in k[:2] and k not in obs.barricades and k not in self.bar_tried]
        if not gone:
            return
        near = self.L.hops(me, 1)
        if any(e.room in near and obs.t - e.t < 15 for e in self.known.values()):
            return
        key = gone[0]
        if self.bar_doing and key != self.bar_doing:
            return                                # eine pro Runde reicht, sonst baut man nur noch
        if key != self.bar_doing:
            if self.util_rng.random() > 0.05 + 0.3 * self.skill:
                self.bar_tried.add(key)
                return
            self.bar_doing = key
        a.barricade = key
        a.hold = True
        a.still = False
        a.note = "baut die Barrikade wieder auf"

    def _cameras(self, obs: Observation, a: Action):
        """Verteidiger schauen beim Halten zwischendurch auf die Kameras, solange es ruhig ist:
        Anker und gute Spieler öfter, Roamer selten. Wer schaut, ist dabei fast blind."""
        if self.team != "defend" or not a.hold or obs.cameras <= 0 or obs.planted or a.defuse:
            self.cam_until = -1.0
            return
        near = self.L.hops(obs.me.room, 1)
        if any(e.room in near and obs.t - e.t < 6 for e in self.known.values()):
            self.cam_until = -1.0      # Gegner nebenan: Waffe hoch
            return
        if obs.t >= self.cam_next:
            self.cam_next = obs.t + self.rng.uniform(5.0, 10.0)
            p = (0.1 + 0.5 * self.p.intel) * (0.4 if self.pers.role == "roamer" else 1.0)
            if self.rng.random() < p:
                self.cam_until = obs.t + self.rng.uniform(3.0, 7.0)
        if obs.t < self.cam_until:
            a.observe = True
            a.lean = 0
            a.note = (a.note + " | schaut Kameras").strip(" |")

    def _weapon_choice(self, obs: Observation, a: Action):
        """Nachladen und Waffenwechsel. Gute Spieler laden in Deckung nach und greifen im Duell
        mit leerem Magazin zur Pistole; schwache laden nach jedem Gefecht sofort nach, auch wenn
        nebenan noch jemand ist. Schrotflinte auf Distanz: Pistole."""
        tgt = min(obs.visible_enemies, key=lambda e: e.dist if e.dist is not None else 0.0, default=None)
        if tgt is not None:
            self.fight_seen = obs.t
            far = tgt.dist is not None and tgt.dist > 9.0
            # gewechselt wird nur auf eine Waffe mit Schuss im Magazin: sonst wechselten Schrotflinte (Gegner
            # weit weg) und leere Pistole im Kampf hin und her, und der Bot schoss gar nicht mehr
            if obs.weapon == "primary":
                if obs.ammo <= 0 and not obs.reloading:
                    if self.empty_swap is None:
                        self.empty_swap = self.rng.random() < 0.15 + 0.75 * self.skill
                    if self.empty_swap and obs.secondary_ammo > 0:
                        a.weapon = "secondary"
                elif (obs.weapon_class == "shotgun" and far and obs.secondary_ammo > 0
                      and self.rng.random() < 0.5 + 0.5 * self.skill):
                    a.weapon = "secondary"
            elif obs.ammo <= 0 and obs.primary_ammo > 0:
                a.weapon = "primary"
            return
        self.empty_swap = None
        if obs.weapon == "secondary":
            # zurück zur Hauptwaffe erst, wenn das Gefecht wirklich vorbei ist: wer den Gegner eben noch gesehen
            # hat (er ist nur kurz hinter eine Kante), behält die Waffe in der Hand, statt mitten im Duell zu wechseln
            if obs.reloading:
                return
            if obs.ammo < obs.mag:
                a.reload = True        # Pistole nach dem Gefecht nachladen, sonst bleibt sie leer
                return
            if obs.t - self.fight_seen >= SWAP_BACK:
                a.weapon = "primary"
            return
        if obs.reloading or obs.ammo >= obs.mag:
            return
        near = self.L.neighbors(obs.me.room)
        threat = any((e.room in near or e.room == obs.me.room) and obs.t - e.t < 4 for e in self.known.values())
        if obs.ammo <= 0:
            a.reload = True
        elif threat:
            # mit Gegner nebenan nachladen ist ein typischer Anfängerfehler
            a.reload = obs.ammo < obs.mag * 0.5 and self.rng.random() < 0.5 * (1 - self.skill)
        else:
            a.reload = obs.ammo < obs.mag * (0.9 - 0.3 * self.skill)

    def _revive(self, obs: Observation, a: Action) -> bool:
        """Mitspieler am Boden aufheben, wenn es die Lage erlaubt (Teamplay, keine Gegner im Blick)."""
        downed = [m for m in obs.teammates if m.alive and m.downed]
        if not downed:
            self.revive_pick.clear()
            return False
        if (obs.me.has_defuser and obs.time_left < 25) or (obs.planted and self.team == "defend"
                                                             and obs.time_left < 12):
            return False
        hops = self.L.hops(obs.me.room, 2)
        for m in sorted(downed, key=lambda m: hops.get(m.room, 9)):
            if m.room not in hops:
                continue
            if m.id not in self.revive_pick:
                d = hops[m.room]
                danger = any(e.room == m.room and obs.t - e.t < 4 for e in self.known.values())
                p = (0.15 + 0.8 * self.p.teamplay) * (1.0 if d == 0 else 0.7 if d == 1 else 0.4)
                self.revive_pick[m.id] = self.rng.random() < p * (0.35 if danger else 1.0)
            if not self.revive_pick[m.id]:
                continue
            a.revive = m.id
            if m.room != obs.me.room:
                self._go(obs, a, m.room, "run")
            a.note = f"hilft {m.id} auf"
            return True
        return False

    # ------------------------------------------------------------ Zeit nutzen, Löcher, Stillstehen
    def _stillness(self, obs: Observation, a: Action):
        """Bewusst stillstehen: beim Halten eines Winkels keine Korrekturschritte (die man hört).
        Gute und geduldige Spieler stehen öfter still, besonders wenn Gegner in der Nähe sein
        könnten oder man lauscht; im Duell bewegt man sich (Lehnen, Hocken)."""
        if a.engage is not None or a.open_wall:
            return
        if a.speed_ms is not None:
            # mit Bewegungsnetz entscheidet das Netz (aus echten Runden), wann der Bot wirklich still steht
            a.still = a.speed_ms < 0.15
            return
        still, until, room = self.still_pick
        near = self.L.hops(obs.me.room, 2)
        threat = any(e.room in near and obs.t - e.t < 10 for e in self.known.values())
        if room != obs.me.room or obs.t >= until or (threat and not still):
            # schwache Spieler zappeln und korrigieren ständig, gute halten still (Disziplin)
            p = STILL_BASE + 0.45 * self.skill + 0.2 * self.pers.patience
            if threat or "lauscht" in a.note or "Sichtloch" in a.note or "von oben" in a.note:
                p += 0.1 + 0.3 * self.skill
            if self.team == "defend":
                p *= DEF_STILL
            still = self.util_rng.random() < min(0.95, p)
            self.still_pick = (still, obs.t + self.util_rng.uniform(4.0, 9.0), obs.me.room)
        if still:
            a.still = True

    def _next_drone_room(self, obs: Observation) -> str | None:
        """Nächster Raum für die Drohne: noch nicht gesehene Innenräume rund um das Ziel."""
        here = obs.my_drones[0]
        hops = self.L.hops(self.target or here, 3)
        near = [r for r in self.L.hops(here, 2) if r != here and not self.L.rooms[r].outside and r in hops]
        cands = [r for r in near if r not in self.droned_rooms] or near   # alles gesehen: Runde neu drehen
        if not cands:
            return None
        if self.util_rng.random() < self.p.intel:
            cands.sort(key=lambda r: hops.get(r, 9))
            pick = cands[0]
        else:
            pick = self.util_rng.choice(cands)
        self.droned_rooms.add(pick)
        return pick

    def _entry(self, obs: Observation):
        """Außenraum direkt vor dem geplanten Eingang ins Gebäude (dort stellt man sich auf) und die
        Laufzeit dorthin in Sekunden."""
        path = self.L.path(obs.me.room, self.target, "attack", obs.destroyed, obs.reinforced, can_breach=True)
        for i in range(1, len(path)):
            if not self.L.rooms[path[i]].outside:
                travel = sum(self.L.dist(path[k], path[k + 1]) for k in range(i - 1)) / 2.8
                return path[i - 1], path[i], travel
        return None, None, 0.0

    def _prep_attack(self, obs: Observation, a: Action) -> bool:
        """Spawn-Phase ohne Leerlauf: Die Zeit bis zum Reingehen ist Drohnenzeit (die Drohne fährt
        laufend weiter und klärt Raum für Raum auf, statt geparkt zu stehen). So spät wie nötig zum
        Eingang vorrücken, dort noch Arbeit erledigen (Sichtloch in eine weiche Außenwand) und
        dann rein, ohne am Eingang herumzustehen."""
        if self.strat == "rush" or obs.planted:
            return False
        # Einzelgänger warten auch nicht am Spawn: sie laufen zu ihrem eigenen Eingang und drohnen dort
        stage, entry, travel = self._entry(obs)
        if stage is None or entry is None:
            return False
        early = obs.t < self.go_time - travel - PREP_LEAD
        if self.open_run is None:
            # Aus echten Runden: Angreifer rennen in den ersten 30 s 29 % der Zeit und stehen nur 29 %.
            # Die meisten laufen also erst zum Gebäude und drohnen dort weiter, statt am Spawn zu warten.
            self.open_run = self.util_rng.random() < OPEN_RUN
        if early and not self.open_run:
            return False                       # Drohnenphase am Spawn
        if obs.my_drones and obs.t >= self.redrive_t:
            self.redrive_t = obs.t + self.util_rng.uniform(5.0, 8.0)
            a.drone_to = self._next_drone_room(obs)
        if obs.me.room != stage:
            self._go(obs, a, stage, "sprint" if early else "walk")
            a.hold = False
            a.note = "läuft zum Gebäude" if early else "rückt zum Eingang vor"
            return True
        if early:
            # schon am Gebäude, aber noch nicht dran: hier in Deckung weiter drohnen
            a.hold = True
            a.note = "droht am Eingang"
            return True
        # am Eingang: Sichtloch in eine weiche Wand ins Gebäude, dann rein
        if self._open_sightline(obs, a, toward=[entry] + [n for n in self.L.neighbors(stage)
                                                          if not self.L.rooms[n].outside]):
            return True
        # nichts mehr zu tun: direkt rein, nicht am Eingang herumstehen (dort sieht man einen durchs Fenster)
        self.staged = True
        self.gone = True
        return False

    def _open_sightline(self, obs: Observation, a: Action, toward: list | None = None) -> bool:
        """Weiche Wand zu einem Zielraum aufschießen (Sichtloch), wie gute Spieler es vor dem
        Execute machen. Nur, wo die Wand nicht verstärkt und noch nicht offen ist."""
        if self.skill < 0.25 and self.util_rng.random() < 0.7:
            return False
        rooms = toward or [r for r in self.site if r != obs.me.room]
        for l in self.L.adj[obs.me.room]:
            o = self.L.other(l, obs.me.room)
            if (l.kind == "soft_wall" and o in rooms and l.key not in obs.reinforced
                    and l.key not in obs.opened and l.key not in obs.destroyed and l.key not in self.tried_open):
                if obs.me.room in self.L.spawns() or self.L.rooms[obs.me.room].outside and toward is None:
                    continue
                self.tried_open.add(l.key)
                a.open_wall = {"link": list(l.key), "how": "melee" if self.util_rng.random() < 0.3 else "shoot"}
                a.hold = True
                a.watch = o
                a.note = (a.note + " | öffnet Sichtloch nach " + self.L.rooms[o].name).strip(" |")
                return True
        return False

    def _vertical(self, obs: Observation, a: Action, goal: str) -> bool:
        """Vertikalspiel: über der Site ein Loch in den Boden schießen und von oben halten,
        bis das Team reingeht. Nur mit Zeit und wenn man ohnehin über der Site steht."""
        me = obs.me.room
        if obs.planted or obs.time_left < 50 or goal not in self.site or self.executed:
            return False
        below = self._above_site().get(me)
        if not below:
            return False
        key = ("floor", me)
        if key not in obs.opened and key not in self.tried_open:
            if self.util_rng.random() > 0.25 + 0.6 * self.skill:
                self.tried_open.add(key)
                return False
            self.tried_open.add(key)
            a.open_wall = {"floor": below, "how": "shoot"}
            a.hold = True
            a.note = "Vertikalspiel: schießt Loch in den Boden"
            return True
        if key in obs.opened and obs.time_left > self.exec_left and obs.t - self.dec_t.get("vert_t", obs.t) < 25:
            self.dec_t.setdefault("vert_t", obs.t)
            a.hold = True
            a.watch = below
            a.stance = "crouch"
            a.note = "Vertikalspiel: hält von oben"
            return True
        return False

    def _above_site(self) -> dict:
        """Räume eine Etage über einem Site-Raum (Grundflächen überlappen) -> Site-Raum darunter."""
        key = tuple(self.site)
        cache = self.__dict__.setdefault("_above_cache", {})
        if key not in cache:
            out = {}
            for sr in self.site:
                s = self.L.rooms[sr]
                for r in self.L.rooms.values():
                    if r.floor != s.floor + 1 or r.outside:
                        continue
                    if abs(r.x - s.x) < (r.w + s.w) / 2 - 0.5 and abs(r.y - s.y) < (r.d + s.d) / 2 - 0.5:
                        out.setdefault(r.id, sr)
            cache[key] = out
        return cache[key]

    def _face(self, obs: Observation, a: Action):
        """Sichtfeld bewusst führen: Man sieht nur, was vor einem liegt. Auf ein nahes Geräusch
        dreht man sich um (oder eben nicht: schwache Spieler ignorieren es öfter). Das ist eine
        gelernte Entscheidung; während man hinschaut, ist der eigentliche Winkel unbewacht."""
        room = obs.me.room
        if a.plant or a.defuse or obs.blinded:
            return
        nb = self.L.neighbors(room)
        near = [e for e in self.heard_now if e.source in ("heard", "hit") and (e.room == room or e.room in nb)]
        target = None
        if near:
            e = max(near, key=lambda x: (is_entry(x.kind), x.t))
            target = e.room
            p = min(0.97, 0.45 + 0.6 * self.p.sound + (0.1 if is_entry(e.kind) or e.source == "hit" else 0.0))
        else:
            # zwei Räume weiter: nur was nach "da kommt jemand rein" klingt (Sprengung, Barrikade, Abseilen),
            # und nur wer auf so etwas achtet. Geschaut wird auf den Durchgang in diese Richtung.
            far = [e for e in self.heard_now if e.source == "heard" and is_entry(e.kind)
                   and self.L.hops(room, 2).get(e.room) == 2]
            if far and nb:
                e = max(far, key=lambda x: x.t)
                hops = self.L.hops(e.room, 3)
                target = min(nb, key=lambda r: hops.get(r, 9))
                p = 0.75 * self.p.sound
        if target is not None:
            cur, until, at = self.face_pick
            if not (cur == target and at == room and obs.t < until):
                if self._decide("face_sound", ["turn", "ignore"], [p, 1 - p], obs,
                                (e.room == room, a.hold, e.source == "hit")) == "turn":
                    self.face_pick = (target, obs.t + self.rng.uniform(1.0, 2.5) * (1.0 + 0.5 * self.p.sound), room)
        cur, until, at = self.face_pick
        if cur is not None and at == room and obs.t < until:
            a.face = cur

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
        # Gedächtnis: durch welchen Durchgang käme die größte vermutete Gefahr? (Sichtungen, Geräusche,
        # neue Löcher; verblasst mit der Zeit, selbst geprüfte Räume zählen kaum)
        th = self.mem.threat(obs.t)
        if th:
            best, score = None, 0.08
            for r in entries:
                hops = self.L.hops(r, 2)
                sc = sum(v * (1.0, 0.5, 0.25)[hops[q]] for q, v in th.items() if q != room and q in hops)
                if sc > score:
                    best, score = r, sc
            if best is not None:
                return best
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
    URGENT = ("deckt Plant", "verhindert Plant", "stoppt Defuse", "holt Defuser", "retake", "überpeekt", "Spawnpeek")

    def _human_tempo(self, obs: Observation, a: Action):
        """Bewegung wie ein Mensch: Tempo (stufenlos), Stehenbleiben und Blick kommen aus dem Netz, das aus
        echten Runden gelernt hat. Die Regeln sagen nur noch, **wohin** es geht und wann es eilt."""
        alive = obs.enemies_alive + sum(m.alive for m in obs.teammates)
        if self.alive_seen is not None and alive < self.alive_seen:
            self.last_kill = obs.t
        self.alive_seen = alive
        since = None if self.last_kill is None else obs.t - self.last_kill
        if a.plant or a.defuse:
            return
        urgent = obs.planted or obs.time_left < 35 or a.note.startswith(self.URGENT)
        if self.motion is None:
            state = self.tempo.step(self.team, obs.t, since)     # alte Markov-Kette (nur zum Vergleich)
            if state is None or a.hold or not a.path or urgent:
                return
            if state == "hold":
                a.hold = True
                a.note = (a.note + " | lauscht").strip(" |")
            else:
                a.speed = state
                a.stance = "crouch" if state == "sneak" else "stand"
            return
        travel = bool(a.path) and not a.hold
        forced = RULE_MS.get(a.speed, 2.8) if travel and urgent else None    # wenn es eilt, gilt das Tempo der Regeln
        st = self._motion_step(obs, since, travel, forced)
        v = st["v"]
        if travel:
            if forced is None:
                if v < 0.15:
                    a.hold = True
                    a.speed_ms = 0.0
                    a.note = (a.note + " | lauscht").strip(" |")
                    return
                if v > CONTACT_SPEED:
                    # Gegner gleich nebenan bekannt: nicht hineinrennen, sondern mit der Waffe im Anschlag gehen
                    # (echte Runden: nur 13 % der Killer liefen in der Sekunde vor dem Kill schneller als 2 m/s)
                    near = self.L.hops(obs.me.room, 1)
                    if any(obs.t - e.t < 8 and e.room in near for e in self.known.values()):
                        v = CONTACT_SPEED
                a.speed_ms = v
                a.speed = speed_class(v)
                a.stance = "crouch" if a.speed == "sneak" else "stand"
            if USE_MOTION_LOOK and st["look"] is not None:
                a.look = st["look"]
        elif USE_MOTION_HOLD and not obs.visible_enemies:
            a.speed_ms = v
            if USE_MOTION_LOOK and st["look"] is not None:
                a.look = st["look"]

    def _motion_step(self, obs: Observation, since: float | None, travel: bool, forced: float | None) -> dict:
        """Einmal pro Sekunde (oder wenn sich die Absicht ändert): Tempo und Blick für diese Lage ziehen."""
        st = self.motion_state
        if obs.t < st["next"] and st["travel"] == travel and st["forced"] == forced:
            return st
        me = obs.me.pos
        if obs.t >= st["next"]:
            if me is not None and st["pos"] is not None:
                # eigenes Tempo der letzten Sekunde: was das Netz gewählt hat; nur wenn die Regeln dazwischen
                # kamen (Gefecht, Eile, Warten), das tatsächlich Gelaufene. Sonst bremst jede kleine Stockung
                # des Simulators die nächste Sekunde mit und die Bots werden immer langsamer.
                moved = math.dist(me, st["pos"]) / max(0.25, obs.t - st["t"])
                own = st["travel"] is not None and st["forced"] is None and moved > 0.5 * st["v"]
                st["hist"].insert(0, st["v"] if own else moved)
                del st["hist"][3:]
            st["pos"], st["t"] = me, obs.t
        mates = [m for m in obs.teammates if m.alive]
        d = [math.dist(me, m.pos) for m in mates if me is not None and m.pos is not None]
        # Abstand zum nächsten Gegner, von dem der Bot weiß (frische Info, Raum-Mitte): nie die echte Position
        foe = None
        if me is not None:
            for e in self.known.values():
                if obs.t - e.t < 10 and e.room in self.L.rooms:
                    r = self.L.rooms[e.room]
                    dist = math.dist(me, (r.x, r.y)) if e.room != obs.me.room else 4.0
                    foe = dist if foe is None else min(foe, dist)
        x = motion_features(self.team == "attack", obs.t, since, travel, st["hist"], st["look"], st["turn"],
                            len(mates), obs.enemies_alive, min(d) if d else None, sum(u < 8.0 for u in d),
                            foe if foe is not None else 40.0)
        v, look, turn = self.motion.sample(x, self.motion_rng, forced)
        if self.motion_rng.random() >= self.motion.sign_keep:
            st["sign"] = -st["sign"]
        st.update(v=v, look=st["sign"] * look if v > 0.6 else None, turn=turn, next=obs.t + 1.0, travel=travel,
                  forced=forced)
        return st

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
            if obs.t >= self.lean_until:
                # neu entscheiden alle 1,5-4 s: lehnen ja/nein, selten die Seite wechseln
                want = threat and a.stance != "prone" and (
                    self.rng.random() < pr.lean_habit * (0.4 + 0.6 * self.p.crosshair) * 2.5
                    or fighting and self.skill > 0.6)
                if want and self.rng.random() < 0.15:
                    self.lean_side = -self.lean_side
                self.lean_on = bool(want)
                self.lean_until = obs.t + self.rng.uniform(1.5, 4.0)
            if self.lean_on and a.stance != "prone":
                a.lean = self.lean_side
            # Duell: Lean/Crouch-Spam je nach Rang (schnelles Wechseln ist hier gewollt)
            if fighting and a.stance == "stand" and self.rng.random() < self.p.duel_lean_crouch:
                a.stance = "crouch"
                a.lean = self.lean_side
            return
        self.lean_on = False
        self.lean_until = -1.0
        # in Bewegung
        if a.speed == "careful" and pr.sneaky > 0.45:
            a.speed = "sneak"
        elif a.speed == "run":
            near = self.L.hops(obs.me.room, 2)
            threat = any(e.room in near for e in self.known.values())
            if not threat and (self.L.rooms[obs.me.room].outside or self.sprint_roll < 1 - pr.sneaky):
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
    def _locate(self, obs: Observation, e: EnemyInfo) -> EnemyInfo:
        """Woher kam das Geräusch? Laute, klare Geräusche (Sprengung, Schüsse) ortet jeder; bei Schritten
        hinter der Wand tippen schwache Spieler öfter auf den falschen Nachbarraum. [S]"""
        if e.source != "heard":
            return e
        # wer einmal eine Richtung im Ohr hat, bleibt ein paar Sekunden dabei (kein Springen von Tick zu Tick)
        old = self.loc.get(e.id)
        if old and old[0] == e.room and obs.t < old[2] and precision(e.kind) < 0.9:
            return e if old[1] == e.room else replace(e, room=old[1])
        room = e.room
        wrong = 0.9 * (1.0 - self.p.sound) * (1.0 - precision(e.kind))
        if self.snd_rng.random() < wrong:
            opts = [n for n in self.L.neighbors(e.room) if n != obs.me.room]
            if opts:
                room = self.snd_rng.choice(opts)
        self.loc[e.id] = (e.room, room, obs.t + self.snd_rng.uniform(2.0, 4.0))
        return e if room == e.room else replace(e, room=room)

    def _update_knowledge(self, obs: Observation, a: Action):
        for eid in obs.dead_enemies:
            # Killfeed: wer tot ist, vor dem muss man keinen Winkel mehr halten
            if eid in self.known or eid in self.mem.tracks:
                self.known.pop(eid, None)
                self.mem.drop(eid)
        self.heard_now = [self._locate(obs, e) for e in obs.heard if e.id not in obs.dead_enemies]
        own = [(e, True) for e in obs.visible_enemies] + [(e, True) for e in self.heard_now]
        own += [(e, False) for e in obs.callouts if e.id not in obs.dead_enemies]
        for e, mine in own:
            old = self.known.get(e.id)
            fresh = old is None or old.room != e.room or obs.t - old.t > 3
            if old is None or e.t >= old.t:
                self.known[e.id] = e
            self.mem.note(e)
            if mine and fresh and self.rng.random() < self.p.callout_rate:
                delay = self.p.callout_delay_s * math.exp(self.rng.gauss(0, 0.35))
                self.pending_callouts.append((obs.t + delay, EnemyInfo(e.id, e.room, e.t, "callout")))
        # Vergessen: Menschen behalten Info nur begrenzt. "known" ist das, worauf man sich noch verlässt;
        # das Gedächtnis (self.mem) behält die verblassende Spur länger und weiß, was man selbst geprüft hat.
        for eid in list(self.known):
            if obs.t - self.known[eid].t > self.p.memory_s:
                del self.known[eid]
        me = obs.me.room
        if not obs.blinded and not obs.me.downed and not any(e.room == me for e in obs.visible_enemies):
            self.mem.look(me, obs.t)
        else:
            self.mem.unsure()
        # eigener Lärm: wer gerade geschossen oder etwas geworfen hat, macht die Löcher am eigenen Raum selbst
        last, ammo, gad = self.own_noise
        if obs.ammo < ammo or any(obs.gadgets.get(k, 0) < v for k, v in gad.items()):
            last = obs.t
        self.own_noise = (last, obs.ammo, dict(obs.gadgets))
        changed = self.mem.changes(me, obs.opened | obs.destroyed, obs.barricades, self.team == "defend")
        if changed:
            mates = {r for m in obs.teammates if m.alive for r in (m.room, *self.L.neighbors(m.room))}
            mine_keys = set(self.tried_open)
            mine_keys |= {l.key for x, y in zip(self.path, self.path[1:]) for l in self.L.adj[x]
                          if self.L.other(l, x) == y}
            own = obs.t - last < 1.5
            for key in changed:
                rooms = [key[1]] if key[0] == "floor" else [r for r in key[:2] if r in self.L.rooms]
                if key in mine_keys or any(r in mates for r in rooms) or (own and me in rooms):
                    continue        # das war man selbst oder ein Mitspieler in der Nähe
                for r in rooms:
                    if r != me or len(rooms) == 1:
                        self.mem.mark(r, obs.t)
        self.mem.forget(obs.t)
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
        # aus dem Gedächtnis: frische Sichtungen und Geräusche zählen voll, alte Spuren verblassen und
        # verteilen sich auf die Nachbarräume; selbst geprüfte Räume gelten als sauber
        d: dict[str, float] = {r: w * min(v, 2.0) for r, v in self.mem.threat(now).items()}
        if self.team == "defend":
            # Verteidiger rotieren durchs Haus, nicht außen herum (draußen sind sie für jeden Spawn offen)
            for r in self._outside:
                d[r] = d.get(r, 0) + 40.0
        return d

    def _go(self, obs: Observation, a: Action, goal: str, speed: str | None = None, avoid=()):
        replan = (goal != self.goal or obs.t - self.path_t > 4.0 or not self.path
                  or obs.me.room not in self.path)
        if replan:
            # mit hartem Durchbruch zählen verstärkte Wände als Weg, außer dort, wo er gerade scheitert
            reinforced = set(obs.denied) if obs.gadgets.get("hard_breach") else obs.reinforced
            danger = self._danger(obs.t)
            if goal != self.goal:
                self.route_avoid = self._pick_route(obs, goal, reinforced, danger)
            for r in self.route_avoid:
                if r != goal and r != obs.me.room:
                    danger[r] = danger.get(r, 0) + ROUTE_AVOID
            for r in avoid:
                if r != goal and r != obs.me.room:
                    danger[r] = danger.get(r, 0) + 3 * ROUTE_AVOID
            self.goal = goal
            self.path_t = obs.t
            self.path = self.L.path(obs.me.room, goal, self.team, obs.destroyed, reinforced,
                                    can_breach=(self.team == "attack"),
                                    danger=danger, noise=self.p.wander, rng=self.rng)
        a.move_to = goal
        a.path = self.path
        a.speed = speed or self._speed(obs)
        if obs.me.room == goal:
            a.hold = True

    def _pick_route(self, obs: Observation, goal: str, reinforced: set, danger: dict) -> set:
        """Flexible Wege: bis zu drei verschiedene Routen zum Ziel, eine davon wählen (gelernt, Entscheidung
        "route"). Gewohnheit: meist der kürzeste Weg, schwache Spieler fast immer, gute variieren mehr.
        Merkmale je Route: Umweg, Anteil draußen, bekannte Gefahr auf dem Weg."""
        room = obs.me.room
        if room == goal or obs.planted or obs.time_left < 45 or obs.visible_enemies:
            return set()
        can = self.team == "attack"
        base = self.L.path(room, goal, self.team, obs.destroyed, reinforced, can_breach=can, danger=danger)
        if not base or len(base) < 3:
            return set()
        routes, avoids = [base], [set()]
        for _ in range(2):
            av = {r for p in routes for r in p[1:-1]}
            d = dict(danger)
            for r in av:
                d[r] = d.get(r, 0) + ROUTE_AVOID
            p = self.L.path(room, goal, self.team, obs.destroyed, reinforced, can_breach=can, danger=d)
            if not p or p in routes or len(p) > len(base) + 3:
                break
            routes.append(p)
            avoids.append(av)
        if len(routes) < 2:
            return set()
        feats = [[len(p) / len(base) - 1.0,
                  sum(self.L.rooms[r].outside for r in p) / len(p),
                  min(1.0, sum(danger.get(r, 0) for r in p) / 20.0)] for p in routes]
        first = 0.55 + 0.35 * (1 - self.skill)
        rest = (1 - first) / (len(routes) - 1)
        names = ["r0", "r1", "r2"][:len(routes)]
        pick = self._decide("route", names, [first] + [rest] * (len(routes) - 1), obs, opt_feats=feats)
        return avoids[names.index(pick)]

    def _speed(self, obs: Observation) -> str:
        if obs.time_left < 40:
            return "run"
        near = self.L.hops(obs.me.room, 2)
        threat = any(e.room in near for e in self.known.values())
        if threat:
            return "run" if self.rng.random() < self.p.overpeek else "careful"
        if self.L.rooms[obs.me.room].outside:
            return "run"
        # Gehen oder Laufen: einmal wählen und ein paar Sekunden dabei bleiben (kein Tick-Flackern)
        pick, until = self.speed_pick
        if pick is None or obs.t >= until:
            pick = "walk" if self.rng.random() < 0.5 + 0.4 * self.p.teamplay else "run"
            self.speed_pick = (pick, obs.t + self.rng.uniform(2.0, 5.0))
            self.sprint_roll = self.rng.random()
        return pick

    # ------------------------------------------------------------- Gadgets
    def _c4(self, obs: Observation, a: Action):
        """Wurfladung der Verteidiger: in den Nachbarraum, wenn dort geplantet wird oder Gegner sicher
        drin sind. Nie in den eigenen Raum und nie auf Mitspieler. Wann genau, ist eine gelernte
        Entscheidung; die Gewohnheit: beim Plant fast immer, bei zwei Gegnern oft, bei einem selten. [S]"""
        if not obs.gadgets.get("c4") or obs.me.downed:
            return
        me = obs.me
        nb = set(self.L.neighbors(me.room))
        mates = {m.room for m in obs.teammates if m.alive}
        cnt: dict[str, int] = {}
        for e in self.known.values():
            if e.room in nb and e.room not in mates and not e.downed and obs.t - e.t <= 2.0:
                cnt[e.room] = cnt.get(e.room, 0) + 1
        plant = obs.plant_heard if obs.plant_heard in nb and obs.plant_heard not in mates else None
        room = plant or (max(sorted(cnt), key=cnt.get) if cnt else None)
        if room is None or not self._every("c4", obs.t, 1.5 if plant else 6.0):
            return
        n = cnt.get(room, 0)
        p = (0.9 if plant else 0.4 if n >= 2 else 0.04) * min(1.0, self.p.gadget_use / 0.55)
        if self._decide("c4", ["throw", "keep"], [p, 1 - p], obs,
                        (bool(plant), min(1.0, n / 3), obs.planted)) == "throw":
            a.gadget = {"type": "c4", "room": room}
            self.next_gadget_t = obs.t + 3
            a.note = (a.note + " | Wurfladung nach " + self.L.rooms[room].name).strip(" |")

    def _mine(self, obs: Observation, a: Action) -> bool:
        """Richtmine der Angreifer: schützt den Rücken gegen Roamer. Gelegt wird an eine Innentür des
        eigenen Raums, durch die man selbst nicht weitergeht, sobald man im Gebäude Stellung bezieht
        (vor dem Execute, beim Decken des Plants). Pro Raum einmal überlegt, gelernte Entscheidung. [S]"""
        me = obs.me
        if not a.hold or me.room in self.mined or me.downed or self.L.rooms[me.room].outside \
                or obs.visible_enemies:
            return False
        self.mined.add(me.room)
        ahead = set(a.path[a.path.index(me.room) + 1:]) if a.path and me.room in a.path else set()
        mates = {m.room for m in obs.teammates if m.alive}
        site = set(obs.site_rooms or self.site or ())
        cands = []
        for l in self.L.adj[me.room]:
            o = self.L.other(l, me.room)
            if l.kind in ("door", "open", "stairs") and not self.L.rooms[o].outside and o not in ahead \
                    and o not in mates and o != a.watch and (o not in site or me.room in site):
                cands.append((o, l.key))
        if not cands:
            return False
        p = 0.55 * min(1.0, self.p.gadget_use / 0.55) * (0.4 + 0.6 * self.skill)
        alive = sum(1 for m in obs.teammates if m.alive)
        if self._decide("claymore", ["place", "keep"], [p, 1 - p], obs,
                        (obs.planted, min(1.0, len(cands) / 4), alive / 4)) != "place":
            return False
        o, key = self.rng.choice(sorted(cands))
        a.gadget = {"type": "claymore", "room": o, "link": list(key)}
        a.hold = True
        self.next_gadget_t = obs.t + 4
        a.note = (a.note + " | legt Richtmine Richtung " + self.L.rooms[o].name).strip(" |")
        return True

    def _gadget(self, obs: Observation, a: Action):
        if obs.t < self.next_gadget_t:
            return
        if self.team != "attack":
            self._c4(obs, a)
            return
        g = obs.gadgets
        me = obs.me
        if g.get("claymore") and self._mine(obs, a):
            return
        # Drohne vor dem Push: gute Spieler droneN gezielt Richtung Site, schwache irgendwohin
        if a.hold and "droht" in a.note and g.get("drone", 0) > 0:
            target = self.target
            if not obs.site_rooms and not self.site_known and self.rng.random() < 0.3 + 0.6 * self.p.intel:
                # Objective noch nicht gefunden: gute Spieler suchen mit der Drohne die anderen Sites ab
                cands = [s["rooms"][0] for s in self.L.sites
                         if s["rooms"][0] not in self.searched and s["rooms"] != self.site]
                if cands:
                    hops = self.L.hops(me.room, 12)
                    target = min(cands, key=lambda r: hops.get(r, 12) + self.rng.random() * 2)
                    self.searched.add(target)
                    a.gadget = {"type": "drone", "room": target}
                    self.next_gadget_t = obs.t + self.rng.uniform(6, 10)
                    a.note += " | sucht das Objective mit der Drohne"
                    return
            path = self.L.path(me.room, target, "attack", obs.destroyed, obs.reinforced, can_breach=True)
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
                self.pause_until = obs.t + self.rng.uniform(2.5, 4.5)   # bis die Drohne drin ist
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
        # erst die, die noch schießen können; wer am Boden liegt, kommt danach dran. Sonst der, der dem
        # Fadenkreuz am nächsten ist (nah und im selben Raum zählt mit): niemand dreht sich von einem Gegner
        # vor der Nase weg zu einem anderen im Rücken
        tgt = min(targets, key=lambda e: (e.downed, (e.off or 0.0) / 30.0 + (e.dist or 0.0) / 15.0
                                          + (0.0 if e.room == obs.me.room else 0.5)))
        a.engage = tgt.id
        if tgt.dist is not None and tgt.dist <= 1.5 and not tgt.downed and (obs.ammo <= 0 or obs.reloading):
            a.melee = tgt.id          # auf Armlänge mit leerer Waffe: zuschlagen statt nachladen
        if tgt.id not in self.aim_choice:
            # Kopf oder Körper: pro Gegner einmal entschieden. Gute Spieler zielen öfter auf den Kopf,
            # auf Distanz oder mit wenig Munition lohnt eher der Körper. Gelernt wird die Tendenz.
            ph = max(0.03, min(0.9, 1.8 * (self.p.crosshair - 0.15)))
            far = (tgt.dist or 0.0) > 14.0
            self.aim_choice[tgt.id] = self._decide("aim", ["head", "body"], [ph, 1 - ph], obs,
                                                   (far, tgt.room == obs.me.room, obs.ammo / max(1, obs.mag)))
        a.aim = self.aim_choice[tgt.id]
        if tgt.id not in self.contact:
            # Pro Kontakt einmal entscheiden: stehen und schießen oder weiterlaufen/chasen
            # Verteidiger laufen selten nach draußen hinterher (dort sind sie offen für den ganzen Spawn)
            out = self.team == "defend" and self.L.rooms[tgt.room].outside
            p_chase = self.p.overpeek * 0.8 * (0.06 if out else 1.0)
            # Sichtlinie brechen und neu peeken: eher gute Spieler, eher wenn angeschlagen
            p_back = (0.03 + 0.10 * self.p.teamplay) * (2.0 if obs.me.hp < 50 else 1.0) if self.prev_room else 0.0
            self.contact[tgt.id] = self._decide(
                "fight", ["duel", "chase", "back"], [max(0.02, 1 - p_chase - p_back), p_chase, p_back], obs,
                (tgt.room == obs.me.room, out, min(1.0, len(targets) / 3)))
            if self.contact[tgt.id] == "back":
                self.back_until = obs.t + self.rng.uniform(1.2, 3.0)
        if self.contact[tgt.id] == "back":
            if obs.t < self.back_until and self.prev_room:
                self._go(obs, a, self.prev_room, "run")
                a.note = "bricht Sichtlinie"
                return a
            self.contact[tgt.id] = "duel"
        if obs.me.hp < 35 and self.p.teamplay > 0.55 and self.prev_room and self.rng.random() < 0.15:
            self._go(obs, a, self.prev_room, "run")
            a.note = "wenig HP, bricht Sichtlinie"
            return a
        if self.contact[tgt.id] == "duel":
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
        self.strat = self._decide("def_plan", names, weights, rng=self.team_rng)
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
        # Verstärken: das Team hat zusammen 10 Verstärkungen (2 pro Spieler) und teilt sie auf.
        # Reihenfolge wie im echten Spiel: Site-Wände nach außen bzw. zu Nicht-Site-Räumen, Luken
        # über der Site, dann Wände der Ankerräume. Wände zwischen zwei Site-Räumen bleiben offen
        # (Rotation). Schwache Teams lassen Verstärkungen liegen oder setzen sie planlos.
        reinforce = []
        prio = []
        for s in site_rooms:
            for l in self.L.adj[s]:
                if l.kind == "soft_wall" and self.L.other(l, s) not in site_rooms:
                    prio.append((0, self.team_rng.random(), l.key))
        for l in self.L.links.values():
            if l.kind == "hatch" and l.b in site_rooms:
                prio.append((1, self.team_rng.random(), l.key))
        for r in opts:
            if r in site_rooms:
                continue
            for l in self.L.adj[r]:
                o = self.L.other(l, r)
                if l.kind == "soft_wall" and o not in site_rooms and o not in opts:
                    prio.append((2, self.team_rng.random(), l.key))
        seen, plan = set(), []
        for _, _, k in sorted(prio):
            if k not in seen:
                seen.add(k)
                plan.append(k)
        if self.skill < 0.35 and plan:
            self.team_rng.shuffle(plan)            # schwache Teams verstärken irgendwas
        self.reinforce_plan = plan
        mine = plan[2 * self.slot: 2 * self.slot + 2]
        use = 0.55 + 0.45 * self.p.intel            # Copper lässt öfter eine liegen, Champion nie
        reinforce = [k for k in mine if self.rng.random() < use]
        # Eigene Ideen: Spawnpeek oder ein ungewöhnlicher Winkel
        # Spawnpeek / Off-Angle sind Ausnahmen, nicht Standard: ~1 Spieler pro Team alle paar Runden
        if self.rng.random() < self.pers.creativity * 0.18 * (0.3 + self.skill):
            peek = [n for n in sorted(self.spawn_near) if not self.L.rooms[n].outside]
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
        # Rotationsloch per Nahkampf/Schrotflinte (kann jeder): Anker öffnen eine weiche Wand zwischen
        # Site und eigenem Ankerraum bzw. zwischen zwei Site-Räumen. Gute Spieler fast immer eines pro
        # Team-Hälfte, schwache selten.
        if not destroy and self.role == "anchor" and self.rng.random() < 0.1 + 0.45 * self.skill:
            cands = []
            for l in self.L.adj[self.home]:
                o = self.L.other(l, self.home)
                if (l.kind == "soft_wall" and l.key not in reinforce and l.key not in plan
                        and (o in site_rooms or o in opts) and not self.L.rooms[o].outside):
                    cands.append(l.key)
            if cands:
                destroy = [self.rng.choice(cands)]
        # Schussloch ("Murder Hole") in einer weichen Wand des eigenen Raums: Sicht auf den Nachbarraum,
        # ohne dass jemand durchlaufen kann. Eher erfahrene, kreative Spieler.
        peek = []
        if self.role == "anchor" and self.rng.random() < (0.05 + 0.35 * self.skill) * (0.5 + self.pers.creativity):
            walls = [l.key for l in self.L.adj[self.home] if l.kind == "soft_wall" and l.key not in reinforce
                     and l.key not in destroy and not self.L.rooms[self.L.other(l, self.home)].outside]
            if walls:
                peek = [self.rng.choice(walls)]
        start = self.home
        if self.role == "roam" and self.roam_opts:
            start = self.rng.choice(self.roam_opts)
        self.goal = start
        self.next_shift = self.rng.uniform(10, 30)
        return Action(move_to=start, reinforce=reinforce, gadget=gadget, destroy=destroy, peek=peek,
                      note=self.role + (f" | Idee: {self.idea}" if self.idea else ""))

    def _hard_wall(self, obs: Observation):
        """Die verstärkte Site-Wand, die das Team mit dem harten Durchbruch öffnet: für alle im Team
        dieselbe (feste Reihenfolge), lieber von einem Innenraum aus als von draußen."""
        best = None
        for sr in self.site:
            for l in self.L.adj[sr]:
                o = self.L.other(l, sr)
                if (l.kind == "soft_wall" and o not in self.site and l.key in obs.reinforced
                        and l.key not in obs.destroyed and l.key not in self.hw_given_up):
                    c = (self.L.rooms[o].outside, l.key, o, sr)
                    if best is None or c < best:
                        best = c
        return (best[2], best[3], best[1]) if best else None

    def _hard_breach_play(self, obs: Observation, a: Action, goal: str) -> bool:
        """Harter Durchbruch als Teamspiel: Platz 2 trägt die Ladung, Platz 3 das EMP. Scheitert die
        Ladung an Störsender oder Strom (oder hat die Drohne das Gerät gesehen), wartet der Breacher an
        der Wand, der EMP-Spieler kommt dazu und legt die Abwehr lahm, dann geht die Wand auf. Schwache
        Teams spielen das selten zusammen."""
        if self.slot not in (2, 3) or self.strat == "rush" or obs.planted or obs.time_left < 30 \
                or goal not in self.site or obs.me.room in self.site:
            return False
        if self.hw_play is None:
            self.hw_play = self.rng.random() < (0.35 + 0.65 * self.skill if self.slot == 2
                                                else 0.1 + 0.9 * self.p.teamplay)
        if not self.hw_play:
            return False
        hw = self._hard_wall(obs)
        if hw is None:
            return False
        outer, sr, key = hw
        me = obs.me
        if self.L.hops(me.room, 8).get(outer, 99) > 8:
            return False
        mate = {m.slot: m for m in obs.teammates if m.alive and not m.downed}
        if self.slot == 2:
            if not obs.gadgets.get("hard_breach"):
                return False
            if key in obs.denied:
                if 3 not in mate or self.hw_wait <= 0:
                    self.hw_given_up.add(key)       # niemand da, der die Abwehr ausschaltet: andere Wand oder Tür
                    return False
                if me.room != outer:
                    self._go(obs, a, outer)
                    a.note = "geht zur verstärkten Wand"
                    return True
                self.hw_wait -= 0.25
                a.hold, a.watch = True, sr
                a.note = "wartet an der Wand auf das EMP"
                return True
            if me.room == outer:
                self.path, self.goal = [outer, sr], sr
                a.move_to, a.path, a.speed, a.via = sr, self.path, "walk", key
                a.note = "öffnet die verstärkte Wand"
                return True
            self._go(obs, a, outer)
            a.note = "geht zur verstärkten Wand"
            return True
        # Platz 3: EMP
        if not obs.gadgets.get("emp") or 2 not in mate or self.hw_wait <= 0:
            return False
        if me.room != outer:
            self._go(obs, a, outer)
            a.note = "bringt das EMP zur Wand"
            return True
        self.hw_wait -= 0.25
        a.hold, a.watch = True, sr
        a.note = "deckt den Breacher"
        if key in obs.denied and mate[2].room == outer and obs.t >= self.next_gadget_t:
            if self._decide("emp", ["throw", "keep"], [0.95, 0.05], obs, (obs.gadgets["emp"] / 2,)) == "throw":
                a.gadget = {"type": "emp", "room": sr}
                self.next_gadget_t = obs.t + 6
                a.note = "EMP auf die Wand"
        return True

    def _setup_devices(self, site_rooms: list[str], gadgets: dict) -> list:
        """Wohin die eigenen Geräte kommen. Störsender und Strom schützen die verstärkten Site-Wände
        gegen den harten Durchbruch (gute Spieler setzen sie genau dorthin, schwache irgendwo an eine
        Tür); Fallen kommen an Türen und Fenster, durch die Angreifer in die Site müssen. [S]"""
        out = []
        smart = self.rng.random() < 0.25 + 0.75 * self.skill
        walls = list(self.reinforce_plan)
        doors = [l.key for s in site_rooms for l in self.L.adj[s] if l.kind in ("door", "window")
                 and self.L.other(l, s) not in site_rooms]
        outer = [l.key for s in site_rooms for n in self.L.neighbors(s) if n not in site_rooms
                 and not self.L.rooms[n].outside for l in self.L.adj[n]
                 if l.kind in ("door", "window") and self.L.other(l, n) not in site_rooms]
        any_door = [l.key for l in self.L.adj[self.home] if l.kind in ("door", "window")] or doors
        for typ, offset in (("jammer", 0), ("shock", 1)):
            n = gadgets.get(typ, 0)
            if n:
                # die zwei Abwehr-Spieler teilen sich die wichtigsten Wände (jede zweite)
                picks = walls[offset::2][:n] if smart else self.rng.sample(any_door, min(n, len(any_door)))
                out += [{"type": typ, "link": list(k)} for k in picks]
        for typ, pool in (("trap", doors), ("stun_trap", outer or doors)):
            n = gadgets.get(typ, 0)
            if n and pool:
                pool = list(dict.fromkeys(pool))
                self.rng.shuffle(pool)
                if not smart:
                    pool = list(dict.fromkeys(any_door + pool))
                out += [{"type": typ, "link": list(k)} for k in pool[:n]]
        # Annäherungsmelder: gute Spieler einen Raum vor der Site (frühe Warnung), schwache an irgendeine Tür
        n = gadgets.get("alarm", 0)
        if n:
            pool = list(dict.fromkeys(outer if smart and outer else any_door + doors))
            self.rng.shuffle(pool)
            out += [{"type": "alarm", "link": list(k)} for k in pool[:n]]
        # Panzerkamera: an eine Site-Tür, sie zeigt den Raum davor (gute Spieler einen Innenraum, kein Fenster)
        if gadgets.get("armor_cam"):
            pool = list(dict.fromkeys(doors)) or list(any_door)
            self.rng.shuffle(pool)
            if smart:
                pool.sort(key=lambda k: any(self.L.rooms[r].outside for r in k[:2]))
            if pool:
                out.append({"type": "armor_cam", "link": list(pool[0])})
        return out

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
                if threats and obs.time_left >= 14 and self._every("defuse", obs.t, 1.5):
                    pr = min(0.95, max(0.05, self.skill)) * 0.8
                    self.clearing = self._decide("defuse", ["defuse", "clear"], [1 - pr, pr], obs,
                                                 (min(1.0, len(threats) / 3),)) == "clear"
                if not threats or obs.time_left < 14 or not getattr(self, "clearing", False):
                    a.defuse = True
                    a.note = "defused"
                    return
                a.hold = True
                a.note = "cleart vor dem Defuse"
                return
            # Retake: gute Spieler warten kurz auf Mitspieler, statt einzeln reinzulaufen
            if obs.time_left > 22 and obs.me.room in self.L.neighbors(obs.plant_room):
                mates_near = sum(1 for m in obs.teammates if m.alive and m.room in self.L.hops(obs.plant_room, 2))
                alone = mates_near == 0 and any(m.alive for m in obs.teammates)
                if alone and self._every("retake", obs.t, 2.0):
                    pr = 0.6 if self.skill > 0.5 else 0.12
                    self.retake_wait = self._decide("retake", ["go", "wait"], [1 - pr, pr], obs) == "wait"
                if alone and getattr(self, "retake_wait", False):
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
                pr = self.p.roamer_returns
                self.roam_decided = self._decide(
                    "roam_return", ["stay", "return"], [1 - pr, pr], obs,
                    (obs.time_left < self.p.roam_return_s, alive_mates <= 1)) == "return"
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
                hot = self.mem.hottest(obs.t)
                if hot and self.rng.random() < self.p.intel:
                    near = self.L.hops(hot, 2)
                    opts = [r for r in self.roam_opts if r in near] or self.roam_opts
                else:
                    opts = self.roam_opts
                self.goal = self.rng.choice(opts)
            self._go(obs, a, self.goal, "walk" if self.known else None)
            a.note = "roamt"
            return

        # Anker: auf Info reagieren (mit Verzögerung), gelegentlich Winkel wechseln, manchmal überpeeken
        threat = self._threatened_site_room()
        if threat and threat != self.goal and not self.pending_goal and self._every("rot", obs.t, 4.0):
            taken = sum(1 for m in obs.teammates if m.alive and m.room == threat)
            pr = self.p.rotate_on_commit * (1.0 if taken < 2 else 1 - self.p.teamplay)
            if self._decide("def_rotate", ["stay", "rotate"], [1 - pr, pr], obs,
                            (taken / 4, obs.me.room in self.site)) == "rotate":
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
            if not (obs.t - e.t < 2.5 and e.room in self.L.neighbors(obs.me.room) and self.rng.random() < 0.2) \
                    or self.L.rooms[e.room].outside:
                continue
            late = obs.time_left < 20
            pr = self.p.overpeek * 0.4 * ((1 - self.p.no_swing_end) if late else 1.0)
            if self._decide("def_swing", ["hold", "swing"], [1 - pr, pr], obs, (late, e.source == "seen")) == "swing":
                self.pause_until = -1
                self._go(obs, a, e.room, "run")
                a.note = "überpeekt"
                return
        self._go(obs, a, self.goal or self.home)
        a.note = a.note or "hält"

    # ------------------------------------------------------------- Angreifer
    def _setup_attack(self, intel: list[EnemyInfo], found: list[str] | None = None) -> Action:
        """found: Site-Räume, wenn die Drohnenphase das Objective gefunden hat (wie im echten Spiel
        sieht man es dann auf der Drohne). Sonst schließt das Team aus den gesehenen Verteidigern."""
        for e in intel:
            self.known[e.id] = e
            self.mem.note(e)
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
        if found:
            site = next((s for s in self.L.sites if set(s["rooms"]) == set(found)), site)
        site = self.squad.setdefault("site", site)      # die Ansage gilt fürs ganze Team
        self.site_known = bool(found)
        self.searched = set()
        self.lone = self.rng.random() < (1 - self.p.teamplay) * 0.35 + self.pers.lurk * 0.1
        if self.lone and not (found and self.rng.random() < 0.5):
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
            if "atk_strat" in self.squad:
                self.strat = self.squad["atk_strat"]
            else:
                names, weights = self.team_strat_weights(ATTACK_STRATS)
                self.strat = self._decide("atk_plan", names, weights, extra=(len(intel) / 5,), rng=self.team_rng)
                self.squad["atk_strat"] = self.strat
        split = self.plan.get("split", self.strat == "split" or (self.strat == "default" and self.p.teamplay > 0.5))
        if split and self.slot >= 3:
            spawn, self.target = pinch, pinch_room
        # Angriffsplan: Gruppen und je Gruppe ein eigener Eingang (teamplan.py). Ganzes Team gleicher Zufall.
        key = "lanes/" + "/".join(self.site)
        if key not in self.squad:
            prng = random.Random(f"lanes-{self.team_seed}-{'/'.join(self.site)}")
            n = teamplan.n_groups(self.strat, self.skill, self.base.teamplay,
                                  bool(self.plan.get("split", self.strat == "split")), prng.random())
            self.squad[key] = teamplan.pick_lanes(self.L, self.site, n, self.skill, prng)
        self.lanes = self.squad[key]
        self.groups = teamplan.groups_for(len(self.lanes))
        self.lane = None
        if self.lanes and not self.lone:
            g = next(i for i, grp in enumerate(self.groups) if self.slot in grp)
            self.lane = self.lanes[g]
            self.target = self.lane["room"]
            stage = self.lane["stage"]
            grng = random.Random(f"spawn-{self.team_seed}-{g}")
            spawn = min(spawns, key=lambda sp: spawn_cost(sp, stage) + grng.random() * 2)
        if self.lone:
            spawn = self.rng.choice(spawns)
            self.target = self.rng.choice(self.site)
        self.entry = self.slot in (0, 3)
        if self.lane:
            self.entry = self.slot == min(next(g for g in self.groups if self.slot in g))
        self.trader = self.rng.random() < self.p.teamplay
        # Wie lange am Anfang draußen droht/wartet (gute Teams spielen langsamer)
        # Droning-Phase zu Beginn der Action-Phase: gute Teams ~15-25 s, schwache kaum
        self.go_time = self.rng.uniform(-2, 5) + self.base.first_fight_s * self.team_rng.uniform(0.75, 1.05)
        tempo = self.plan.get("tempo")
        if tempo == "rush":
            self.go_time = self.rng.uniform(2, 6)
        elif tempo == "slow":
            self.go_time = self.rng.uniform(25, 45)
        if self.strat == "rush" and "tempo" not in self.plan:
            self.go_time = self.rng.uniform(2, 6)
        self.go_time = max(2.0, min(105.0, self.go_time * (0.85 + 0.3 * self.pers.patience)))
        # Gelernt wird nur die Tendenz (früher / normal / später), in einem menschlichen Rahmen:
        # das Timing selbst bleibt beim Rang und der Geduld des Spielers
        tempo_opts, tempo_pr = ["frueh", "normal", "spaet"], [0.2, 0.6, 0.2]
        go = self._decide("atk_go", tempo_opts, tempo_pr, extra=(len(intel) / 5, self.strat == "rush"))
        self.go_time *= {"frueh": 0.75, "normal": 1.0, "spaet": 1.25}[go]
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
        # Breacher planen einen eigenen Eingang durch eine Site-Wand (Sprengladung, bei verstärkter
        # Wand Hard Breach). Gute Teams öffnen die Site fast immer, schwache laufen durch die Tür.
        self.breach_plan = []
        # der Spieler mit dem harten Durchbruch (Platz 2) ist genau dafür da und plant ihn fast immer
        if (self.slot in (0, 2, 3) and (not self.lone or self.slot == 2) and self.strat != "rush"
                and self.rng.random() < (0.45 + 0.55 * self.skill if self.slot == 2 else 0.1 + 0.75 * self.skill)):
            for sr in self.site:
                for l in self.L.adj[sr]:
                    o = self.L.other(l, sr)
                    if l.kind == "soft_wall" and o not in self.site:
                        self.breach_plan.append((o, sr, l.key))
            self.rng.shuffle(self.breach_plan)
        # Restzeit, ab der das Team auf die Site geht (Copper sofort, Champion ~1:05)
        self.exec_left = 175 - 95 * self.skill * self.team_rng.uniform(0.85, 1.1)
        ex = self._decide("atk_execute", tempo_opts, tempo_pr, extra=(len(intel) / 5, self.strat == "rush"),
                          rng=self.team_rng)
        self.exec_left += {"frueh": 20.0, "normal": 0.0, "spaet": -15.0}[ex]
        if self.strat == "rush" or self.plan.get("tempo") == "rush":
            self.exec_left = 175
        self.clear_target: tuple[float, str] | None = None
        note = "lone wolf" if self.lone else "team"
        if self.idea:
            note += f" | Idee: {self.idea}"
        return Action(spawn=spawn, note=note)

    def _group_ready(self, obs: Observation) -> tuple[int, int]:
        """Wie viele Gruppen (mit Lebenden) stehen an ihrem Eingang bereit oder sind schon drin?
        Das sieht man über die Ansagen im Team (Positionen der Mitspieler)."""
        ready = total = 0
        mates = [m for m in obs.teammates if m.alive and not m.downed] + [obs.me]
        for lane, grp in zip(self.lanes, self.groups):
            ms = [m for m in mates if m.slot in grp]
            if not ms:
                continue
            total += 1
            if any(m.room == lane["stage"] or m.room in self.site for m in ms):
                ready += 1
        return ready, total

    def _lane_play(self, obs: Observation, a: Action, goal: str) -> bool:
        """Push von mehreren Seiten (teamplan.py): jede Gruppe geht zu ihrem Eingang, hält dort den
        Winkel, drohnt den Raum dahinter und wartet, bis die anderen Gruppen auch bereit sind. Auf das
        gemeinsame Kommando gehen alle gleichzeitig rein, der Entry-Spieler mit Flash vorweg, die
        anderen ein, zwei Sekunden dahinter (Trade-Abstand). Gute Teams warten länger aufeinander,
        schwache gehen los, sobald sie selbst da sind."""
        lane = self.lane
        me = obs.me
        if (not lane or self.lone or obs.planted or goal not in self.site or me.room in self.site
                or obs.time_left < 25):
            return False
        stage, room = lane["stage"], lane["room"]
        if self.executed:
            if me.room != stage:
                return False
            # durch den eigenen Eingang rein (eine Sprengwand von hier übernimmt der Breacher-Code)
            if any(b[0] == stage and b[2] not in obs.destroyed for b in self.breach_plan) \
                    and obs.gadgets.get("breach", 0) + obs.gadgets.get("hard_breach", 0) > 0:
                return False
            self.path, self.goal = [stage, room], room
            a.move_to, a.path, a.via = room, self.path, lane["link"]
            a.speed = "run" if obs.time_left < 40 else ("walk" if self.skill > 0.5 else "run")
            a.note = "Execute von " + self.L.rooms[stage].name
            return True
        hops = self.L.hops(me.room, 12)
        if hops.get(stage, 99) > 1 and me.room != stage:
            # Weg zum eigenen Eingang, nicht quer durch die Site
            self._go(obs, a, stage, None, avoid=self.site)
            a.note = "geht in Position: " + self.L.rooms[stage].name
            return True
        if me.room != stage:
            self._go(obs, a, stage, "walk", avoid=self.site)
            a.note = "geht in Position: " + self.L.rooms[stage].name
            return True
        if self.stage_t is None:
            self.stage_t = obs.t
        ready, total = self._group_ready(obs)
        time_ok = obs.time_left <= self.exec_left
        if time_ok and self.ready_t is None:
            self.ready_t = obs.t
        if self._every("exec", obs.t, 1.0):
            # wer sieht, dass das Team schon drin ist, geht mit
            follow = any(m.alive and m.room in self.site for m in obs.teammates) \
                and self.rng.random() < 0.3 + 0.7 * self.p.teamplay
            sync = (2.0 + 4.0 * self.base.teamplay) if self.strat == "rush" else (4.0 + 14.0 * self.base.teamplay)
            waited = obs.t - self.ready_t if self.ready_t is not None else 0.0
            go = follow or obs.time_left <= 45 or (time_ok and (ready >= total or waited >= sync))
            if go:
                self.executed = True
                if not self.entry:
                    # Trade-Abstand: hinter dem Entry-Spieler der Gruppe
                    self.pause_until = max(self.pause_until, obs.t + self.rng.uniform(0.6, 1.8))
                if self.entry and not self.lane_util and room not in obs.smoked:
                    self.lane_util = True
                    for typ in ("flash", "frag"):
                        chance = (0.25 + 0.6 * self.skill) * self.p.gadget_use / 0.55
                        if obs.gadgets.get(typ) and self.rng.random() < chance:
                            a.gadget = {"type": typ, "room": room}
                            self.next_gadget_t = obs.t + 4
                            self.pause_until = max(self.pause_until, obs.t + 1.0)   # erst platzen lassen
                            a.hold = True
                            a.watch = room
                            a.note = f"Execute: wirft {typ} in {self.L.rooms[room].name}"
                            return True
                return self._lane_play(obs, a, goal)
        # bereitstehen: Winkel auf den Eingang halten, vorher den Raum dahinter drohnen
        a.hold = True
        a.watch = room
        a.note = f"wartet am Eingang auf Execute ({ready}/{total} Seiten bereit)"
        if (not self.lane_droned and obs.gadgets.get("drone", 0) > 0 and obs.t >= self.next_gadget_t
                and room not in self.droned_rooms):
            self.lane_droned = True
            if self.util_rng.random() < 0.25 + 0.7 * self.p.intel:
                self.droned_rooms.add(room)
                a.gadget = {"type": "drone", "room": room}
                self.next_gadget_t = obs.t + self.rng.uniform(5, 8)
                a.note += " | droht " + self.L.rooms[room].name + " vor dem Push"
                return True
        self._open_sightline(obs, a, toward=[room])
        return True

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
                and obs.time_left > 70 and obs.t >= self.go_time * 0.85):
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
        if obs.mate_planting and not me.has_defuser and not obs.planted:
            # ein Mitspieler plantet gerade: Winkel auf den Planter decken statt weiterzuziehen
            if self.cover_plant is None:
                self.cover_plant = self.rng.random() < 0.25 + 0.75 * self.p.teamplay
            if self.cover_plant:
                spots = [obs.mate_planting] + [n for n in self.L.neighbors(obs.mate_planting)
                                               if self.L.los(n, obs.mate_planting, obs.destroyed)
                                               and not self.L.rooms[n].outside]
                if self.goal not in spots:
                    hops = self.L.hops(me.room, 6)
                    # Kreuzfeuer: lieber ein Winkel, den noch kein Mitspieler hält
                    taken = {m.room for m in obs.teammates if m.alive and m.room != obs.mate_planting}
                    self.goal = min(spots, key=lambda r: hops.get(r, 9) + self.rng.random()
                                    + 3 * self.p.teamplay * (r in taken))
                self._go(obs, a, self.goal, "run" if me.room not in spots else "walk")
                a.note = "deckt Plant"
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
                # Kreuzfeuer auf den Defuser: verschiedene Räume/Winkel statt alle im selben Raum
                taken = {m.room for m in obs.teammates if m.alive}
                free = [r for r in spots if r not in taken]
                self.goal = self.rng.choice(free if free and self.rng.random() < 0.3 + 0.7 * self.p.teamplay
                                            else spots)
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
                near = self.L.hops(me.room, 2)
                mates_close = any(m.alive and m.room in near for m in obs.teammates)
                can_wait = not mates_close and obs.time_left > 45 and any(m.alive for m in obs.teammates)
                if self.wait_plant != "plant" and self._every("plant", obs.t, 60.0 if self.wait_plant == "hunt" else 8.0):
                    pw = self.p.plant_with_cover * 0.15 if can_wait else 0.03
                    # schwache Spieler denken oft gar nicht ans Planten und suchen lieber das Gefecht;
                    # in der Endphase hat der Plant bei guten Spielern Vorrang (Recherche, Regel 5)
                    ph = (1 - self.p.plant_focus) * (1.0 if obs.time_left > 45 else 1 - self.skill)
                    threats = sum(1 for e in self.known.values()
                                  if obs.t - e.t < 6 and e.room in self.L.hops(me.room, 1))
                    self.wait_plant = self._decide(
                        "plant", ["plant", "wait", "hunt"], [max(0.02, (1 - pw) * (1 - ph)), pw * (1 - ph), ph],
                        obs, (mates_close, min(1.0, threats / 3)))
                if self.wait_plant == "hunt":
                    pass
                elif self.wait_plant == "wait" and obs.time_left > 25:
                    a.hold = True
                    a.note = "wartet auf Deckung zum Planten"
                    return
                else:
                    a.plant = True
                    self.planting = True
                    self.plant_through = None
                    a.note = "plantet"
                    return
        elif obs.defuser_room:
            mates = [m for m in obs.teammates if m.alive]
            mine = self.L.dist(me.room, obs.defuser_room)
            if all(self.L.dist(m.room, obs.defuser_room) >= mine for m in mates):
                self._go(obs, a, obs.defuser_room, "run")
                a.note = "holt Defuser"
                return

        if not self.gone:
            if obs.time_left <= 60:
                self.gone = True
            else:
                self.gone = obs.t >= self.go_time
            if not self.gone:
                if self._prep_attack(obs, a):
                    return
                a.hold = True
                a.at_spawn = True
                a.note = "droht draußen"
                if obs.my_drones and not obs.gadgets.get("drone") and obs.t >= self.redrive_t:
                    # die Drohne steht: weiterfahren und den nächsten Raum aufklären
                    self.redrive_t = obs.t + self.util_rng.uniform(5.0, 8.0)
                    nxt = self._next_drone_room(obs)
                    if nxt:
                        a.drone_to = nxt
                        a.note += " | fährt Drohne nach " + self.L.rooms[nxt].name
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
            th = self.mem.threat(obs.t)
            cands.sort(key=lambda e: -th.get(e.room, 0.0))      # zuerst dort, wo man ihn am ehesten noch vermutet
            if cands and cands[0].room not in self.L.spawns():
                self.clear_target = (obs.t, cands[0].room)
        if self.clear_target:
            goal = self.clear_target[1]

        if self._vertical(obs, a, goal):
            return
        if self._lane_play(obs, a, goal):
            return
        # Execute-Timing: gute Teams nehmen erst Map Control und gehen ~1:00 vor Schluss auf die Site,
        # schwache laufen sofort rein (Recherche 3.5 / 4: "spielen, als hätten sie 1 Minute statt 3")
        if (not self.lone and not self.executed and not obs.planted and goal in self.site
                and me.room not in self.site and self.L.hops(goal, 2).get(me.room, 9) <= 1):
            if self._every("exec", obs.t, 3.0):
                # wer sieht, dass das Team schon reingeht, geht mit
                follow = any(m.alive and m.room in self.site for m in obs.teammates) \
                    and self.rng.random() < self.p.teamplay
                self.executed = follow or obs.time_left <= self.exec_left
            if not self.executed:
                a.hold = True
                a.note = "Map Control, wartet auf Execute"
                self._open_sightline(obs, a)
                return

        if self._hard_breach_play(obs, a, goal):
            return
        # Trade-Abstand: Nicht-Entry-Spieler laufen nicht vor den anderen her
        speed = None
        carrier = me.has_defuser and self.p.teamplay > 0.3   # der Defuser-Träger läuft nicht vorneweg
        if (carrier or self.trader and not self.entry) and obs.time_left > 50 and self.wait_budget > 0:
            hops = self.L.hops(goal, 12)
            mine = hops.get(me.room, 12)
            mates = [hops.get(m.room, 12) for m in obs.teammates if m.alive]
            if mates and mine < min(mates):
                self.wait_budget -= 0.25
                a.hold = True
                a.note = "wartet auf Team (Trade)"
                return
            speed = "walk"
        if me.room in self.site or any(b[2] in obs.destroyed for b in self.breach_plan):
            self.breach_plan = []          # Eingang ist offen (oder schon drin): kein zweites Loch
        if self.breach_plan and goal in self.site and not obs.planted and obs.time_left > 25:
            hard = obs.gadgets.get("hard_breach", 0) > 0
            soft = obs.gadgets.get("breach", 0) > 0
            ok = [b for b in self.breach_plan if b[2] not in obs.destroyed and b[2] not in obs.denied
                  and ((b[2] in obs.reinforced and hard) or (b[2] not in obs.reinforced and (soft or hard)))]
            # Hard Breacher nehmen zuerst die verstärkte Wand, die kein anderer aufbekommt
            ok.sort(key=lambda b: (0 if hard and b[2] in obs.reinforced else 1))
            hops = self.L.hops(me.room, 4)
            ok = [b for b in ok if hops.get(b[0], 9) <= 3 or me.room == b[0]]
            if not ok:
                self.breach_plan = []
            else:
                outer, sr, wall = ok[0]
                if me.room == outer:
                    self.path = [outer, sr]
                    self.goal = sr
                    a.move_to, a.path, a.speed, a.via = sr, self.path, speed or "walk", wall
                    a.note = "sprengt Site-Wand auf"
                    return
                self._go(obs, a, outer, speed)
                a.note = "geht zur Sprengwand"
                return
        self._go(obs, a, goal, speed)
        a.note = "lone wolf push" if self.lone else ("cleart" if self.clear_target else "push")


def make_brain(layout: Layout, team: str, slot: int, profile: RankProfile, seed: int, team_seed: int,
               plan: dict | None = None, personality: Personality | None = None, policy=None,
               explore: float = 0.0, log: bool = False, squad: dict | None = None) -> Brain:
    return Brain(layout, team, slot, profile, seed, team_seed, plan, personality, policy, explore, log, squad)
