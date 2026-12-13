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
from r6sim.blockout import FLOOR_H, WIN_SILL, Builder
from r6sim import crosshair as xh
from r6sim.aim import BODY_AIM, SHOT_CONE, TRADE_WINDOW, Aim, aim_point, hit_zone, zones
from r6sim.weapons import (BUILDS, LIMB_FACTOR, RESERVE_MAGS, SPRINT_OUT, SUPPRESSOR_BLIND, SUPPRESSOR_LOUD,
                           SWAP_TIME, WEAPONS, build_for, primary_for, suppressed_for)
from r6sim.destruction import (BAR_BREAK_HITS, BAR_PEEK_HITS, HATCH_BREAK_HITS, Destruction, pierce_factor)
from r6sim.weapons import PENETRATION

DT = 0.25
ROUND_TIME = 180.0
PREP_TIME = 45.0           # Vorbereitungsphase [B]
REINFORCE_TIME = 5.0       # eine Wand oder Luke verstärken [P]
PREP_WORK = {"reinforce": REINFORCE_TIME, "hole": 3.0, "peek": 1.5, "wire": 2.0, "shield": 2.0, "bar": 2.5}  # [S]
DEVICE_TIME = 2.0          # Gerät in der Vorbereitung anbringen [S]
EMP_TIME = 15.0            # so lange legt ein EMP Elektronik lahm [P]
SHOCK_DMG = 10             # Strom auf der Wand: Schaden beim Ansetzen der Ladung [S]
TRAP_DMG = 50              # Sprengfalle am Durchgang [S]
STUN_TIME, STUN_SLOW = 2.5, 1.2   # Betäubungsfalle: so lange benommen, so lange aufgehalten [S]
DEVICE_DEFEND = {0: ("jammer", 2), 1: ("shock", 2), 2: ("trap", 2), 3: ("stun_trap", 2)}   # Platz im Team -> Gerät [S]
GADGET_COUNT = {"frag": 1, "shield": 1, "c4": 1, "armor_cam": 1}     # Stückzahl des Zweit-Gadgets, sonst 2 [S]
C4_DELAY = 1.6             # Wurfladung: werfen und zünden [S]
C4_DMG, C4_FULL, C4_REACH, C4_COVER = 150, 1.3, 4.2, 0.5   # voller Schaden bis 1,3 m, nichts mehr ab 4,2 m; Deckung halbiert [S]
C4_MISS = (1.0, 3.2)       # Wurffehler in Metern: bester und schlechtester Werfer [S]
C4_DODGE = 2.5             # wer das Piepen bemerkt, ist so viele Meter weiter weg [S]
MINE_ARM = 1.5             # Richtmine: so lange nach dem Legen noch nicht scharf [P]
MINE_DMG = (70, 140)       # [S]
ALARM_RANGE = 3            # Annäherungsmelder: so weit (Räume) ist er zu hören [S]
ARMOR_CAM_SHOT = 0.04      # Panzerkamera: nur von der Seite zu treffen (normale Kamera 0,22) [S]
MELEE_RANGE, MELEE_TIME = 1.6, 0.4     # Nahkampf: Reichweite und Dauer des Schlags [S]
PREP_BAR_FROM = -32.0      # Barrikaden kommen spät, wenn die Roamer draußen sind (Sekunden vor Aktionsstart) [S]
PLANT_TIME = 7.0
DEFUSE_TIME = 7.0
FUSE_TIME = 45.0
# Tempo je Stufe in m/s, an echten Runden geeicht (eigene Replays: Sprint liegt bei 4,2-4,7 m/s, schneller ist
# dort niemand; vorher 5,6/4,5, effektiv kamen die Bots aber nur auf rund 70 % davon, siehe _walk)
SPEED = {"sprint": 4.6, "run": 3.9, "walk": 2.8, "careful": 1.7, "sneak": 1.1}
LOUD = {"sprint": 3.2, "run": 2.2, "walk": 0.7, "careful": 0.12, "sneak": 0.05}
PRONE_LOUD = 0.06          # Kriechen im Liegen: leise, aber nicht lautlos
STEP_FAR = {"sprint": 2.0, "run": 1.6}    # Schallweg (in Räumen), über den Rennen noch zu hören ist [S]
STEP_FAR_LOUD = 0.3        # so viel leiser kommen Schritte von dort an [S]
# Lauschen: Faktor auf die Chance, Schritte zu hören, je nach eigenem Tempo (eigener Lärm überdeckt) [S]
LISTEN = {"sprint": 0.5, "run": 0.7, "walk": 1.0, "careful": 1.1, "sneak": 1.15}
LISTEN_STILL = 1.3         # wer steht, hört am meisten
LISTEN_FIGHT = 0.5         # im Feuergefecht geht vieles unter
HOLD_LOUD = 0.12           # kleine Korrekturen beim Halten (langsam, wie careful)
PRONE_SPEED = 0.7
WALLBANG_RANGE = 16.0      # weiter schießt niemand blind durch Wände [S]
WB_BODY = 0.38             # so nah muss die Kugel an der Körpermitte vorbei, um zu treffen (m) [S]
WB_HEAD = 0.07             # Anteil der Treffer durch die Wand, die den Kopf erwischen [S]
BREACH_DMG, BREACH_REACH = 90, 3.0   # Sprengladung: Schaden direkt an der Wand, Reichweite dahinter [S]
HARD_DMG, HARD_REACH = 45, 1.5       # Hard Breach brennt sich durch: wenig Druck [S]
BARRICADE_TIME = 2.5       # Barrikade aufbauen [S]
EYE = {"stand": 1.6, "crouch": 1.1, "prone": 0.35}   # Augenhöhe über dem Boden (Sichtlinien durch Löcher)
FLASH_DELAY, FLASH_TIME = 1.0, 2.5
FRAG_DELAY = 1.6
SMOKE_TIME = 12.0
DRONE_TIME = 3.0
DRONE_SPEED = 5.0
PEEK_ADV = 0.08
DRONE_SCAN = 2.0
DOWN_HP = 20            # so viel bleibt am Boden und nach dem Wiederbeleben [P]
BLEED_TIME = 25.0       # am Boden bis zum Verbluten [S]
REVIVE_TIME = 3.0       # Wiederbeleben dauert so lange, der Helfer ist dabei wehrlos [S]
DOWN_SPEED = 0.5        # Kriechen am Boden [S]
CAM_SWITCH = 3.0        # so lange bleibt ein Beobachter auf einer Kamera [S]
CAM_AWAY = 0.5          # vom Kamerabild zurück zur Waffe: so viel später schussbereit [S]
DOWN_OVERKILL = 30      # so viel Schaden über null hinaus: sofort tot statt am Boden [S]
# Sichtfeld: volle Wahrnehmung bis FOV_FULL Grad neben der Blickrichtung, danach fällt sie bis FOV_EDGE
# auf FOV_RIM ab, dahinter sieht man nichts (Bildschirm rund 100 Grad breit, Rand nur beiläufig) [S]
FOV_FULL, FOV_EDGE, FOV_RIM = 50.0, 80.0, 0.25
FOCUS_DEG = 25.0        # bis so weit neben der Blickrichtung zählt ein Gegner als "mitten im Bild" (zentrales Sehen) [S]
TRACK_KEEP = 1.5        # s: so lange nach einer kurzen Verdeckung hat man denselben Gegner sofort wieder [S]
REACQUIRE = 0.1         # s: Nachziehen aufs wieder sichtbare Ziel, das man verfolgt hat [S]
FOV_KEEP = 1.0          # so lange bleibt ein Kontakt bestehen, nachdem er aus dem Bild gewandert ist [S]
TRANSIT_SPEED = 3.0     # so schnell geht es höchstens über Leiter, Seil oder Stufe (m/s im Grundriss) [S]
WIN_STAND = 0.55        # so weit vor der Wand bleibt man am Fenster stehen (Brüstung, Seil hängt bei 0,4 m)
TRANSIT_FLOOR = 1.2     # und so lange dauert jede Etage Höhenunterschied mindestens (s) [S]
# Leiter: hoch mit beiden Händen an den Sprossen (~1 m/s), runter schneller (rutschen/greifen).
# Auf der Leiter kann man nicht schießen und ist gut zu hören. [S]
CLIMB_UP = 1.0          # m/s senkrecht
CLIMB_DOWN = 1.7        # m/s senkrecht
CLIMB_ON = 0.5          # s zum Auf- bzw. Absteigen (Waffe weg, Griff, oben drübersteigen)
TURN_FLICK = 9.0        # schnelle Drehung aufs Ziel (rad/s) [S]
TURN_SCAN = 2.2         # ruhiges Umsehen im eigenen Raum (rad/s) [S]
# Aus 73 echten Runden gemessen (docs/R6_VERHALTEN_RECHERCHE.md, Abschnitt 10) [B]:
SPRINT_LOOK = 3.6       # m/s: ab diesem Tempo geht der Blick nur noch nach vorn (Sprinten geht nur vorwärts)
HOLD_DEADBAND = 0.10    # rad: wer steht, zieht das Fadenkreuz erst nach, wenn das Ziel so weit daneben liegt
HOLD_XH_KEEP = 20.0     # s: wer steht, setzt seinen Haltepunkt im Mittel so selten neu (92 % der Bilder im Stand ohne Drehung)
AIM_WOBBLE = (0.012, 0.05)   # rad: Restfehler beim Nachführen aufs Ziel, Champion .. Copper (Mensch: Median ~2 Grad)
CORNER_PAUSE = 0.45     # Anteil der Wegpunkte (Tür, Ecke), an denen kurz angehalten wird, wenn es nicht eilt [S]
WALK_PAUSE = 0.05       # je Tick: kurzer Halt mitten im langsamen Gehen (Menschen wechseln 32-mal pro Minute zwischen Stehen und Laufen)
TAP_SPEED = 1.4         # m/s: kleine Bewegungen am Ort sind kurze Schritte in diesem Tempo, kein Dauerkriechen
OUT_MOVE = (2.5, 7.0)   # s: so oft wechseln Angreifer draußen am Gebäude den Platz [S]
MATE_GAP = 4.0          # m: so viel Abstand suchen Spieler beim Aufstellen zum nächsten Mitspieler [S, an Replays geeicht]
ACCEL = 9.0             # m/s²: aus dem Stand braucht es einen Moment bis zum Sprint (Mensch: 99 % der Bilder unter ~11 m/s²)
TURN_STEP = 0.5         # rad: wer im Stand weiter als ~30 Grad umschwenkt, macht dabei einen kleinen Schritt
                        # (Menschen drehen im Stand fast nie: 95 % der Bilder unter 5 Grad/s; sie wechseln den
                        # Winkel mit einem Schritt zur Seite) [S, an Replays geeicht]
SIDE_SPEED = 3.4        # m/s: schneller geht es nicht, solange die Laufrichtung weit neben dem Blick liegt [S]
SIDE_OFF = 1.0          # rad (~57 Grad): ab hier gilt die Bewegung als seitlich (Menschen: 0,1 % seitwärts im Sprint)
HOLD_DEEP = 5.0         # m: so weit weg vom bewachten Durchgang suchen Halter ihren Platz, wenn der Raum es hergibt [S]
SWING = 0.15            # Grundanteil der Duelle, in die offensiv hineingelaufen wird (dazu 0,4 x overpeek) [S]
FIGHT_SPEED = 1.9       # m/s: mit angelegter Waffe im Gefecht läuft niemand schneller (87 % der Killer stehen oder gehen langsam)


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
    pause_until: float = 0.0                    # kurzer Halt im Laufen (Ecke prüfen, Stop and Go)
    shift_until: float = -1e9                   # neuer Winkel im Stand: bis dahin ein kleiner Schritt dabei
    shift_aim: tuple | None = None              # der neue Winkel (Punkt x, y, z), auf den beim Schritt geschaut wird
    fight_cap: float | None = None              # im Duell (hält und schießt): höchstens so schnell (m/s)
    swing: tuple = (None, False)                # (Gegner, swingt offensiv statt langsam mit angelegter Waffe)
    vel: float = 0.0                            # tatsächliches Tempo im letzten Tick (m/s), für das Anlaufen
    route_key: tuple | None = None
    stair: tuple | None = None  # ((x, y, Etage) unten/oben) solange man auf der Treppe ist
    tz: float | None = None     # Höhe auf dem Übergang (Etagen), zusammen mit x, y gesetzt
    arc: tuple | None = None    # Fenster: (Brüstungshöhe in Etagen, Anteil hoch, Anteil hoch + hinüber) des Übergangs
    ramp: tuple | None = None   # Schlüssel der Verbindung, solange man auf deren Rampe läuft (Tür höher/tiefer als draußen)
    wp_switch: int = 2          # bei wie vielen restlichen Wegpunkten der Raum wechselt
    prev_room: str | None = None
    arrive_at: float = 0.0      # Angreifer: Anmarsch vom (weiter entfernten) Spawn
    breaching: tuple | None = None
    breach_how: str = ""        # charge | hard | melee
    still: bool = False         # steht bewusst still (Winkel halten, lauschen): keine Schritte, lautlos
    channel: float = 0.0
    lost: dict = field(default_factory=dict)       # enemy_id -> (t, Kontakt): eben aus der Sichtlinie verschwunden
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
    blinded_until: float = -1e9
    shield_room: str | None = None
    wp: list = field(default_factory=list)          # Wegpunkte zum nächsten Raum (Tür, Treppe ...)
    wp_room: str | None = None
    wp_via: tuple | None = None     # über welche Verbindung die Wegpunkte führen
    hold_spot: tuple | None = None
    relocating: bool = False           # läuft gerade zu seinem Platz/zur Deckung (schaut dabei, wohin er läuft)
    hold_home: tuple | None = None     # Platz, um den herum sich der Bot am Ort bewegt
    hold_room: str | None = None
    next_reposition: float = 0.0
    next_micro: float = 0.0
    kills: int = 0
    hs_kills: int = 0
    look_pt: tuple | None = None     # Umschauen beim Laufen: Punkt, den man gerade checkt
    look_until: float = -1e9
    next_look: float = 0.0
    look_room: str | None = None
    yaw: float = 0.0            # Blickrichtung (Radiant, atan2(dy, dx) im Grundriss)
    pitch: float = 0.0          # Blickhöhe (Radiant, + nach oben): Kopfhöhe, Treppen, Luken
    xh: object = None           # Crosshair-Placement-Zustand (r6sim/crosshair.Placement)
    # Waffen: Hauptwaffe und Pistole, je eigenes Magazin (r6sim/weapons.py)
    weapon: str = "assault_rifle"
    build: str = "medium"
    max_hp: int = 100
    hand: str = "primary"
    ammo: dict = field(default_factory=dict)       # primary/secondary -> Schuss im Magazin
    reserve: int = 0                               # Ersatzmagazine der Hauptwaffe
    fire_ready: float = 0.0                        # Waffenwechsel läuft bis
    next_shot: float = -1e9                        # frühester Zeitpunkt des nächsten Schusses (Feuerrate)
    suppressed: bool = False                       # Schalldämpfer auf der Hauptwaffe
    melee_at: tuple | None = None                  # (Gegner, Zeitpunkt): der Schlag ist unterwegs
    reload_until: float | None = None
    shots_total: int = 0
    # Am Boden (DBNO): einmal pro Runde, verblutet ohne Hilfe
    down: bool = False
    was_down: bool = False
    downed_by: int | None = None
    downed_at: float = -1.0
    bleed_until: float = 0.0
    revive_t: float = 0.0
    reviving: int | None = None
    look_at: int | None = None  # Gegner, auf den der Blick gerade geht (Replay-Ziellinie)
    observing: bool = False     # schaut gerade auf die Kameras
    tasks: list = field(default_factory=list)   # Vorbereitungsphase: (Art, Schlüssel/Raum) der Reihe nach
    prep_goal: str | None = None
    prep_wait: float = 0.0
    transit: tuple | None = None   # (t0, t1, (x, y, Etage) von, (x, y, Etage) nach, Zielraum, Link): Leiter, Seil, Stufe
    face: str | None = None     # dorthin schaut der Agent bewusst (Action.face)
    scan_dir: int = 1

    def gun(self):
        return WEAPONS[self.weapon if self.hand == "primary" else "pistol"]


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
    last_leg: bool = False      # fährt gerade das letzte Stück zur Raummitte
    start: float = -1e9         # fährt erst ab dann los (Vorbereitungsphase)
    speed: float = 1.0          # Tempo-Faktor (wie sauber der Besitzer fährt)
    plan: list = field(default_factory=list)   # Vorbereitungsphase: weitere Räume, die abgesucht werden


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
    first_contact: float | None = None   # erstes entschiedenes Gefecht: erster Spieler am Boden oder tot
    look_stats: dict | None = None       # je Team [Ticks ohne Gegner, davon Blick in eine Wand, Summe Höhenfehler]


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
        self.look_stats = {"attack": [0, 0, 0.0], "defend": [0, 0, 0.0]}   # Blicke ohne Gegner: n, in die Wand, Höhenfehler
        self.reinforced: set = set()
        self.barricades: dict = {}      # Link-Key -> Segment (Holzbarrikade an Tür/Fenster)
        self.peek: set = set()          # Wände mit Löchern, durch die man nur sieht (kein Durchgang)
        self._open_pairs = self.G.open_floor_pairs()
        self.D = Destruction(layout, self.G)   # echte Löcher in weichen Wänden und Böden
        self.bar_hits: dict = {}        # Barrikade -> Einschüsse
        self.bar_open: set = set()      # Barrikaden mit so vielen Einschüssen, dass man durchsieht
        self.shot_hits: dict = {}       # weiche Wand -> Treffer mit der Schrotflinte
        self.drones: list[Drone] = []
        self.cams: list[dict] = []      # feste Kameras der Verteidiger
        self.devices: list[dict] = []   # Geräte der Verteidiger: Störsender, Strom, Fallen
        self._c4_at: dict = {}          # Wurfladung unterwegs: Werfer -> Einschlagpunkt
        self.dev_known: set = set()     # Geräte, die die Angreifer kennen (Drohne, gescheiterter Durchbruch)
        self.planted = False
        self.plant_room: str | None = None
        self.plant_t = 0.0
        self.defuser_room: str | None = None
        self.site_found = False   # Angreifer haben die echte Site gefunden
        self.kills: list = []
        self.first_contact: float | None = None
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
        squads = {"attack": {}, "defend": {}}    # Absprache je Team (Site, Taktik, Angriffsplan)
        for team in ("defend", "attack"):
            base = rank_profile(self.ranks[team])
            for slot in range(5):
                prof = individual_profile(base, self.rng)
                aid = len(self.agents)
                pers = (personalities or {}).get(aid) or sample_personality(pers_rng)
                brain = make_brain(layout, team, slot, prof, self.rng.randrange(1 << 30), tseed[team],
                                   (plans or {}).get(team), pers, (policies or {}).get(team), explore, log,
                                   squads[team])
                off = (self.rng.uniform(-3, 3), self.rng.uniform(-3, 3))
                ag = Agent(aid, team, slot, brain, "", 0, 0, 0, off)
                ag.gadgets = self._loadout(team, slot, pers)
                ag.weapon = self._weapon(team, slot, pers)
                ag.suppressed = suppressed_for(WEAPONS[ag.weapon].klass, pers.sneaky)
                b = build_for(pers.role)
                ag.build, ag.hp, ag.max_hp = b.id, b.hp, b.hp
                ag.ammo = {"primary": WEAPONS[ag.weapon].mag, "secondary": WEAPONS["pistol"].mag}
                ag.reserve = RESERVE_MAGS
                self.agents.append(ag)
        self._setup()

    # ---------------------------------------------------------------- Setup
    @staticmethod
    def _loadout(team: str, slot: int, pers: Personality) -> dict:
        """Generische Gadgets (keine Operator-Kopien)."""
        if team == "attack":
            g = {"drone": 2}
            g[pers.fav_attack] = GADGET_COUNT.get(pers.fav_attack, 2)
            if slot in (0, 3):
                g["breach"] = 2
            if slot == 2:
                g["hard_breach"] = 2
            if slot == 3:
                g["emp"] = 2
            return g
        g = {pers.fav_defend: GADGET_COUNT.get(pers.fav_defend, 2)}
        if slot in DEVICE_DEFEND:
            typ, n = DEVICE_DEFEND[slot]
            g[typ] = n
        return g

    @staticmethod
    def _weapon(team: str, slot: int, pers: Personality) -> str:
        """Hauptwaffe (eigene, generische Waffen aus r6sim/weapons.py). Feste Wahl aus
        Persönlichkeit und Rolle, ohne Zufall."""
        return primary_for(team, slot, pers.role, pers.aggression, pers.patience)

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
                if self.G.los(pt, room, floor, q, o, of, self._open(), self._bars(), self.D):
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
        """Vorbereitungsphase, wirklich gespielt: Die Verteidiger starten in der Site und arbeiten ihre
        Aufgaben ab (verstärken, Löcher, Gadgets, Barrikaden), jede kostet Laufweg und Zeit; was bis
        zum Start nicht fertig ist, fehlt. Die Angreifer fahren mit echten Drohnen durchs Gebäude:
        Was die Drohne sieht, ist ihre Info; findet sie die Site nicht, wissen sie sie nicht."""
        defs = [a for a in self.agents if a.team == "defend"]
        atks = [a for a in self.agents if a.team == "attack"]
        site = self.site["rooms"]
        planned = []
        self._prep_holes: list = []
        for d in defs:
            act = d.brain.setup(site_rooms=site, gadgets=dict(d.gadgets))
            self._place(d, site[d.slot % len(site)])
            d.prep_goal = act.move_to
            d.busy_until = -PREP_TIME
            d.prep_wait = -PREP_TIME + self.rng.uniform(0.0, 2.0) \
                + self.rng.uniform(0.0, 14.0) * (1.0 - min(1.0, max(0.0, d.brain.skill)))
            d.tasks = [("reinforce", tuple(k)) for k in act.reinforce[:2]]
            planned += [tuple(k) for k in act.reinforce[:2]]
            for key in act.destroy[:1]:
                # mit Impact-Granate (schnell) oder per Nahkampf/Schrotflinte
                d.tasks.append(("hole", tuple(key), 1.0 if d.gadgets.get("impact") else PREP_WORK["hole"]))
                if d.gadgets.get("impact"):
                    d.gadgets["impact"] -= 1
            d.tasks += [("peek", tuple(k)) for k in act.peek]
            d.tasks += [("dev:" + v["type"], tuple(v["link"])) for v in act.devices if d.gadgets.get(v["type"])]
            g = act.gadget or {}
            if g.get("type") == "wire" and d.gadgets.get("wire"):
                d.tasks += [("wire", tuple(k)) for k in g.get("links", [])[: d.gadgets["wire"]]]
            elif g.get("type") == "shield" and d.gadgets.get("shield"):
                d.tasks.append(("shield", g["room"]))
        # Barrikaden: jeder hat zwei. Wer mit dem Eigenen fertig ist, nimmt sich die nächste offene
        # aus der Team-Liste (Anker eher als Roamer), und zwar spät, wenn die Roamer draußen sind
        self._bar_pool = [key for key, _seg in self._barricade(defs)]
        self._bar_count = {d.id: 0 for d in defs}
        self._bar_near = set(site) | {n for r in site for n in self.L.neighbors(r)}
        for key in sorted(self.L.drone_holes):
            self._hole("drone", key)
        for i, room in enumerate(self.L.cameras):
            r = self.L.rooms[room]
            x, y = self.G.nearest_cell(room, (r.x, r.y))
            self.cams.append({"id": i, "room": room, "x": round(x, 2), "y": round(y, 2), "floor": r.floor,
                              "alive": True, "seen": {}, "armored": False, "off_until": -1e9})
        # Drohnen der Angreifer: eine von zweien fährt in der Vorbereitung
        for a in atks:
            plan = a.brain.prep_drone()
            if not a.gadgets.get("drone") or not plan["rooms"]:
                continue
            a.gadgets["drone"] -= 1
            sp = plan["spawn"]
            x, y = self.G.spot(sp, self.rng)
            route = self._drone_route(sp, plan["rooms"][0]) or [sp]
            self.drones.append(Drone(len(self.drones), a, sp, x, y, self.L.rooms[sp].floor, route[1:],
                                     start=-PREP_TIME + plan["wait"], speed=plan["speed"],
                                     plan=list(plan["rooms"][1:])))
        self.prep_frames: list = []
        self.t = -PREP_TIME
        while self.t < -1e-9:
            for d in defs:
                self._prep_step(d)
                self._off_walls(d)
            self._drones_step()
            if self.record:
                self.prep_frames.append({"t": round(self.t, 2), "agents": [
                    [g.id, round(g.x, 2), round(g.y, 2), self._floor_z(g), g.room, g.move] for g in defs],
                    "drones": [[d.id, d.owner.id, round(d.x, 2), round(d.y, 2), d.floor, int(d.alive)]
                               for d in self.drones if self.t >= d.start]})
            self.t += DT
        self.t = 0.0
        for d in defs:
            d.busy_until = 0.0
            d.channel = 0.0
            d.heard, d.inbox = [], []
            d.left_undone = len(d.tasks)
            d.tasks = []
        for dr in self.drones:
            if dr.alive:
                # überlebt: bleibt geparkt liegen und ist später Kamera (oder wird weitergefahren)
                dr.parked, dr.pts, dr.rooms, dr.plan, dr.scan_until = True, [], [], [], None
        for e in self.events:
            if e["t"] < 0:              # Ereignisse der Vorbereitung: im Replay bei 0, echte Zeit in prep_t
                e["prep_t"] = round(e["t"] + PREP_TIME, 2)
                e["t"] = 0
        prep = {"t": 0, "type": "prep", "wires": [list(k) for k in sorted(self.wires)],
                "barricades": [list(k) for k in self.barricades],
                "holes": [list(k) for k in self._prep_holes],
                "shields": {d.id: d.shield_room for d in defs if d.shield_room},
                "undone": sum(d.left_undone for d in defs) + len(self._bar_pool),
                "devices": [dev["id"] for dev in self.devices],
                "drones_lost": sum(not dr.alive for dr in self.drones)}
        # Info der Angreifer: genau das, was ihre Drohnen gesehen und gemeldet haben
        seen: dict = {}
        for a in atks:
            for i in a.heard + a.inbox:
                if i.source == "intel" and (i.id not in seen or i.t > seen[i.id].t):
                    seen[i.id] = i
            a.heard, a.inbox = [], []
        intel = [EnemyInfo(i.id, i.room, 0.0, "intel") for _, i in sorted(seen.items())]
        found = list(site) if self.site_found else None
        for a in atks:
            act = a.brain.setup(intel=list(intel), site_rooms=found)
            self._place(a, act.spawn)
            # Der echte Spawn liegt weiter weg als unser Außenbereich: Anmarsch 6-12 s,
            # in der Zeit ist der Angreifer noch nicht am Gebäude (Drohnen fahren schon)
            a.arrive_at = a.busy_until = self.rng.uniform(6, 12)
        self.rng.choice(atks).has_defuser = True
        self.events.append({"t": 0, "type": "setup", "site": self.site["name"], "site_found": self.site_found,
                            "intel": [i.id for i in intel], "reinforced": [list(k) for k in sorted(self.reinforced)]})
        self.events.append(prep)
        self.events.sort(key=lambda e: (e["type"] not in ("setup", "prep"), e["type"] == "hole"))

    def _prep_room(self, d: Agent, key, inner: bool = False) -> str | None:
        """Von welchem Raum aus man an dieser Wand/Tür arbeitet: der nähere der beiden, nie von draußen.
        inner: Geräte kommen auf die Seite der Verteidiger (Site-Raum, sonst der sitenähere)."""
        rooms = [r for r in key[:2] if not self.L.rooms[r].outside]
        if not rooms:
            return None
        if inner:
            site = [r for r in rooms if r in self.site["rooms"]]
            if site:
                return site[0]
            hops = self.L.hops(self.site["rooms"][0], 12)
            return min(rooms, key=lambda r: hops.get(r, 99))
        if d.room in rooms:
            return d.room
        hops = self.L.hops(d.room, 12)
        return min(rooms, key=lambda r: hops.get(r, 99))

    def _prep_go(self, d: Agent, goal: str) -> bool:
        path = self.L.path(d.room, goal, "defend", self.destroyed, self.reinforced)
        if not path or path[-1] != goal:
            return False
        self._move(d, Action(move_to=goal, path=path, speed="run"))
        return True

    def _prep_step(self, d: Agent):
        """Ein Tick Vorbereitung für einen Verteidiger: zur nächsten Aufgabe laufen, arbeiten, weiter."""
        d.moving = False
        if self.t < d.prep_wait or self.t < d.busy_until:
            d.move = "hold"
            return
        while d.tasks:
            kind, key = d.tasks[0][0], d.tasks[0][1]
            dur = d.tasks[0][2] if len(d.tasks[0]) > 2 else PREP_WORK.get(kind, DEVICE_TIME)
            room = key if kind == "shield" else self._prep_room(d, key, kind.startswith("dev:"))
            stale = (room is None or (kind == "reinforce" and (len(self.reinforced) >= 10 or key in self.destroyed))
                     or (kind in ("hole", "peek") and (key in self.reinforced or key in self.destroyed)))
            if stale:
                d.tasks.pop(0)
                continue
            if d.room != room:
                if not self._prep_go(d, room):
                    d.tasks.pop(0)
                    continue
                return
            if kind != "shield" and d.channel == 0.0:
                other = key[1] if key[0] == room else key[0]
                wx, wy = self.G.nearest_cell(room, self.G.waypoints(room, other)[0])
                if math.hypot(wx - d.x, wy - d.y) > 1.5 and not self._walk(
                        d, wx, wy, SPEED["run"] * BUILDS[d.build].speed * DT):
                    d.move = "run"
                    return
            d.channel += DT
            d.move = "open"
            if d.channel >= dur:
                d.channel = 0.0
                d.tasks.pop(0)
                self._prep_done(d, kind, key)
            return
        if self._bar_pool and self._bar_count[d.id] < 2 and PREP_BAR_FROM <= self.t < -7.0:
            hops = self.L.hops(d.room, 3)
            reach = 3 if d.prep_goal in self._bar_near else 1
            key = min(self._bar_pool, key=lambda k: min(hops.get(r, 9) for r in k[:2]))
            if min(hops.get(r, 9) for r in key[:2]) <= reach:
                self._bar_pool.remove(key)
                self._bar_count[d.id] += 1
                d.tasks.append(("bar", key))
                return
        if d.prep_goal and d.room != d.prep_goal:
            self._prep_go(d, d.prep_goal)
        else:
            d.move = "hold"

    def _prep_done(self, d: Agent, kind: str, key):
        if kind == "reinforce":
            self.reinforced.add(key)
        elif kind == "hole":
            self._prep_holes.append(key)
            if key in self.D.walls:
                # Rotationsloch: ein Durchgang zum Durchkriechen, nicht die ganze Wand
                self._wall_hole(self.D.add(key, self._rand_u(key, 1.2), 0.0, 1.9, 1.2, "rotation"))
            else:
                self.destroyed.add(key)
                self._hole("rotation", key)
        elif kind == "peek":
            if key in self.D.walls:
                # Schussloch auf Kopfhöhe: schmale Sichtlinie
                self._wall_hole(self.D.add(key, self._rand_u(key, 0.5), 1.2, 1.7, 0.5, "murder"), d.id)
            else:
                self.peek.add(key)
                self._hole("murder", key, d.id)
        elif kind == "wire" and d.gadgets.get("wire"):
            self.wires.add(key)
            d.gadgets["wire"] -= 1
        elif kind == "shield" and d.gadgets.get("shield"):
            d.shield_room = key
            d.gadgets["shield"] -= 1
        elif kind.startswith("dev:"):
            typ = kind[4:]
            if d.gadgets.get(typ):
                d.gadgets[typ] -= 1
                other = key[1] if key[0] == d.room else key[0]
                x, y = self.G.waypoints(d.room, other)[0]
                if typ == "armor_cam":
                    # steht am Durchgang und schaut hinaus: sie zeigt den Raum dahinter
                    cam = {"id": len(self.cams), "room": other, "x": round(x, 2), "y": round(y, 2), "floor": d.floor,
                           "alive": True, "seen": {}, "armored": True, "owner": d.id, "at": d.room,
                           "off_until": -1e9}
                    self.cams.append(cam)
                    self.events.append({"t": round(self.t, 2), "type": "device", "kind": typ, "id": cam["id"],
                                        "room": d.room, "x": cam["x"], "y": cam["y"], "floor": d.floor, "by": d.id,
                                        "link": list(key), "watch": other})
                    return
                dev = {"id": len(self.devices), "type": typ, "owner": d.id, "room": d.room, "link": key,
                       "x": round(x, 2), "y": round(y, 2), "floor": d.floor, "alive": True, "off_until": -1e9}
                self.devices.append(dev)
                self.events.append({"t": round(self.t, 2), "type": "device", "kind": typ, **{k: dev[k] for k in
                                    ("id", "room", "x", "y", "floor")}, "by": d.id, "link": list(key)})
        elif kind == "bar":
            seg = self.G.barricade_seg(key)
            if seg is not None:
                self.barricades[key] = seg

    # ---------------------------------------------------------------- Helpers
    def enemies(self, ag: Agent):
        return [o for o in self.agents if o.team != ag.team and o.alive]

    def mates(self, ag: Agent):
        return [o for o in self.agents if o.team == ag.team and o.id != ag.id]

    def view(self, ag: Agent) -> AgentView:
        return AgentView(ag.id, ag.room, ag.hp, ag.alive, ag.moving, ag.has_defuser, (ag.x, ag.y),
                         ag.down, ag.max_hp, ag.slot)

    def standing(self, team: str):
        return [a for a in self.agents if a.team == team and a.alive and not a.down]

    def _near_rooms(self, room: str) -> set:
        """Räume, aus denen man Schritte hört: direkt verbunden (auch durch Wände/Böden)
        plus übereinander liegende Räume."""
        r0 = self.L.rooms[room]
        out = set(self.L.neighbors(room)) | {room}
        for r in self.L.rooms.values():
            if abs(r.floor - r0.floor) == 1 and math.hypot(r.x - r0.x, r.y - r0.y) < 10:
                out.add(r.id)
        return out

    def _muffle(self, src: str, dst: str) -> float:
        """Wie viel von Schritten nebenan ankommt: durch offene Durchgänge und Löcher alles, durch eine
        geschlossene weiche Fläche etwas weniger, durch verstärkte oder harte Wände deutlich weniger [S]."""
        if src == dst:
            return 1.0
        d = self._hear(src, 1.5).get(dst)
        if d is None:
            return 0.85
        return 1.0 if d <= self.SND_OPEN + 1e-6 else (0.85 if d <= self.SND_SOFT + 1e-6 else 0.6)

    # ---------------------------------------------------------------- Tick
    def _los(self, ra: str, rb: str) -> bool:
        if ra != rb and (ra in self.smoke or rb in self.smoke):
            return False
        if self.D.vert and ((ra, rb) in self.D.vert or (rb, ra) in self.D.vert):
            return True
        if (ra, rb) in self._open_pairs:
            return True   # durch ein Treppenloch: die Geometrie (G.los) entscheidet
        return self.L.los(ra, rb, self._open())

    def _bars(self) -> list:
        """Barrikaden, die die Sicht versperren (zerschossene lassen Blicke durch)."""
        if not self.bar_open:
            return list(self.barricades.values())
        return [sg for k, sg in self.barricades.items() if k not in self.bar_open]

    # Schall: offene Durchgänge und Löcher tragen weiter, verstärkte und harte Wände dämpfen stark [S]
    SND_OPEN, SND_SOFT, SND_HARD = 0.8, 1.0, 1.5

    def _link_sound(self, l) -> float:
        k = l.key
        if l.kind == "hard_wall" or k in self.reinforced:
            return self.SND_HARD
        if l.kind in ("soft_wall", "hatch"):
            return self.SND_OPEN if (k in self.destroyed or k in self.peek) else self.SND_SOFT
        if k in self.barricades or l.kind == "window":
            return self.SND_SOFT
        return self.SND_OPEN

    def _hear(self, src: str, rng: float) -> dict:
        """Räume, in denen ein Geräusch aus src mit Reichweite rng (in Räumen) ankommt, mit Schallweg.
        Der Schall nimmt den leichtesten Weg: durch offene Türen und Löcher weiter als durch Wände,
        auch nach oben und unten (durch ein Bodenloch besser als durch den Boden)."""
        state = (len(self.destroyed), len(self.peek), len(self.barricades), len(self.reinforced),
                 len(self.D.floor_holes))
        cache = self.__dict__.setdefault("_hear_cache", {})
        if cache.get("state") != state:
            cache.clear()
            cache["state"] = state
        key = (src, rng)
        if key in cache:
            return cache[key]
        if "vert" not in self.__dict__:
            v = {}
            for r in self.L.rooms:
                for b in self.D.rooms_below(r):
                    v.setdefault(r, []).append((b, r))
                    v.setdefault(b, []).append((r, r))
            self.vert = v
        dist = {src: 0.0}
        todo = [src]
        while todo:
            r = todo.pop()
            d0 = dist[r]
            nxt = [(self.L.other(l, r), self._link_sound(l)) for l in self.L.adj[r]]
            nxt += [(o, self.SND_OPEN if (up, o if o != up else r) in self.D.vert else self.SND_SOFT)
                    for o, up in self.vert.get(r, ())]
            for o, c in nxt:
                d = d0 + c
                if d <= rng + 1e-6 and d < dist.get(o, 9e9):
                    dist[o] = d
                    todo.append(o)
        cache[key] = dist
        return dist

    def _noise(self, a: Agent, src: str, rng: float, chance: float = 1.0, skip_contacts: bool = False,
               kind: str = "noise"):
        """Lautes Ereignis von a im Raum src: jeder Gegner in Hörweite bekommt die Richtung (den Raum)
        und die Art des Geräuschs (kind, siehe r6brain/memory.py)."""
        near = self._hear(src, rng)
        for e in self.enemies(a):
            if e.room in near and (not skip_contacts or a.id not in e.contacts) \
                    and (chance >= 1.0 or self.rng.random() < chance):
                e.heard.append(EnemyInfo(a.id, src, self.t, "heard", kind=kind))

    def _listening(self, e: Agent) -> float:
        """Wie gut e gerade hört: der eigene Lärm (Schritte, Schüsse) überdeckt leise Geräusche."""
        if not e.moving:
            f = LISTEN_STILL
        elif e.holding:
            f = LISTEN["careful"]       # kleine Korrekturschritte beim Halten, kein Lauftempo
        else:
            f = LISTEN.get(getattr(e, "_speed", "walk"), 1.0)
        return f * LISTEN_FIGHT if e.contacts else f

    def _opened(self) -> set:
        cache = getattr(self, "_opened_cache", None)
        n = (len(self.events), self.t)
        if cache is None or cache[0] != n:
            out = set(self.D.holes) | {("floor", h.room) for h in self.D.floor_holes}
            self._opened_cache = cache = (n, out)
        return cache[1]

    def _open(self) -> set:
        """Alles, wodurch man sehen kann: zerstörte Wände, offene Luken und Schusslöcher."""
        return self.destroyed | self.peek if self.peek else self.destroyed

    def _rand_u(self, key, w: float) -> float:
        L = self.D.length(key)
        return L / 2 + self.rng.uniform(-1, 1) * max(0.0, (L - w) / 2 - 0.2)

    def _wall_hole(self, h, by=None, t=None):
        """Loch in einer weichen Wand eintragen: Wege und Sicht aktualisieren, Ereignis für den Viewer."""
        key = h.key
        if self.D.passable(key):
            self.destroyed.add(key)
            self.peek.discard(key)
        elif key not in self.destroyed:
            self.peek.add(key)
        x, y = self.D.point(key, h.u)
        z = self.D.walls[key][4] * FLOOR_H
        self.events.append({"t": round(self.t if t is None else t, 2), "type": "hole", "by": by, "link": list(key),
                            "kind": h.kind, "hid": h.hid, "x": round(x, 2), "y": round(y, 2),
                            "z0": round(z + h.z0, 2), "z1": round(z + h.z1, 2), "w": round(h.w, 2),
                            "orient": self.D.orient(key), "pass": int(key in self.destroyed)})

    def _floor_hole(self, room: str, x: float, y: float, r: float, kind: str = "floor", by=None):
        h = self.D.floor_hole(room, x, y, r, kind)
        if h is None:
            return None
        z = self.L.rooms[room].floor * FLOOR_H
        self.events.append({"t": round(self.t, 2), "type": "hole", "by": by, "kind": "floor", "cause": kind,
                            "hid": h.hid, "room": room, "x": round(h.x, 2), "y": round(h.y, 2),
                            "z0": round(z, 2), "z1": round(z, 2), "w": round(2 * h.r, 2), "d": round(2 * h.r, 2),
                            "orient": "f"})
        return h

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
                self._blast_room(room, thrower.id)
            elif kind == "c4":
                if not thrower.alive or thrower.down:
                    continue            # die Wurfladung zündet nur, wer sie geworfen hat [P]
                x, y = self._c4_at.pop(thrower.id, None) or self.G.spot(room, self.rng)
                self.events.append({"t": round(self.t, 2), "type": "blast", "kind": "c4", "by": thrower.id,
                                    "room": room, "x": round(x, 2), "y": round(y, 2)})
                for g in [g for g in self.agents if g.alive and g.room == room]:
                    d = math.hypot(g.x - x, g.y - y)
                    if g.team != thrower.team and not g.down \
                            and self.rng.random() < 0.3 + 0.6 * g.brain.p.spot:
                        d += C4_DODGE       # hat das Piepen gehört und ist weggesprungen
                    if d >= C4_REACH:
                        continue
                    dmg = C4_DMG * min(1.0, (C4_REACH - d) / (C4_REACH - C4_FULL))
                    dmg *= C4_COVER if self._cover_h(g) else 1.0
                    g.hp -= int(dmg)
                    g.damaged_by = thrower.id if g.team != thrower.team else None
                    if g.hp <= 0:
                        self._kill(thrower, g, False, weapon="c4")
                self._blast_room(room, thrower.id, 1.4)

    def _blast_room(self, room: str, by=None, power: float = 1.0):
        """Granate im Raum: reißt Löcher in nahe weiche Wände, öffnet Luken im Boden und
        beschädigt weiche Böden. Verstärkte Wände und Luken halten."""
        occ = [g for g in self.agents if g.alive and g.room == room]
        x, y = (occ[0].x, occ[0].y) if occ else self.G.spot(room, self.rng)
        for l in self.L.adj[room]:
            if l.key in self.reinforced:
                continue
            if l.kind == "soft_wall" and l.key in self.D.walls:
                d = self.D.dist(l.key, (x, y))
                if d < 2.5:
                    self._wall_hole(self.D.blast(l.key, self.D.project(l.key, (x, y)), power * (1 - d / 3.5)), by)
            elif l.kind == "hatch" and l.key not in self.destroyed:
                p = self.G.portals.get(l.key)
                upper = max((l.a, l.b), key=lambda r: self.L.rooms[r].floor)
                if p and upper == room and math.hypot(p["x"] - x, p["y"] - y) < 2.5:
                    self.destroyed.add(l.key)
                    self._hole("hatch", l.key, by)
        for key in [k for k in self.barricades if room in k[:2]]:
            p = self.G.portals.get(key)
            if p and math.hypot(p["x"] - x, p["y"] - y) < 2.5:
                self._bar_break(key, by, "blast")
        if self.D.rooms_below(room) and self.rng.random() < 0.5 * power:
            self._floor_hole(room, x + self.rng.uniform(-0.5, 0.5), y + self.rng.uniform(-0.5, 0.5), 0.3, "blast", by)

    def _bar_break(self, key, by=None, how: str = "melee"):
        if self.barricades.pop(key, None) is not None:
            self.bar_hits.pop(key, None)
            self.bar_open.discard(key)
            self.events.append({"t": self.t, "type": "barricade", "by": by, "target": list(key), "how": how})

    def _pierce(self, a: Agent, surfaces, n: int):
        """n Kugeln von a haben diese Flächen durchschlagen: Einschusslöcher in Wand und Boden,
        Barrikaden und Luken nehmen Schaden."""
        holes = {}
        for s in surfaces:
            if s.kind == "wall" and s.u is not None:
                for _ in range(n):
                    h = self.D.bullet(s.key, s.u + self.rng.gauss(0, 0.12), s.z + self.rng.gauss(0, 0.12))
                    holes[h.hid] = h
            elif s.kind == "floor":
                for _ in range(min(n, 3)):
                    self._floor_hole(s.key, s.x + self.rng.gauss(0, 0.1), s.y + self.rng.gauss(0, 0.1), 0.07,
                                     "bullet", a.id)
            elif s.kind == "barricade" and s.key in self.barricades:
                was = self.bar_hits.get(s.key, 0)
                self.bar_hits[s.key] = was + n
                if was + n >= BAR_BREAK_HITS:
                    self._bar_break(s.key, a.id, "shot")
                elif was < BAR_PEEK_HITS <= was + n:
                    self.bar_open.add(s.key)
                    self.events.append({"t": self.t, "type": "barricade_hole", "by": a.id, "target": list(s.key)})
            elif s.kind == "hatch" and s.key not in self.destroyed:
                self.D.hatch_hits[s.key] = self.D.hatch_hits.get(s.key, 0) + n
                if self.D.hatch_hits[s.key] >= HATCH_BREAK_HITS:
                    self.destroyed.add(s.key)
                    self._hole("hatch", s.key, a.id)
        for h in holes.values():
            self._wall_hole(h, a.id)

    def _build_barricade(self, a: Agent, key) -> bool:
        """Barrikade an einer Tür/einem Fenster des eigenen Raums neu aufbauen (dauert, ist zu hören)."""
        key = tuple(key)
        link = self.L.links.get(key)
        seg = self.G.barricade_seg(key) if link else None
        if (not link or link.kind not in ("door", "window") or key in self.barricades or seg is None
                or a.room not in (link.a, link.b)):
            return False
        p = self.G.portals[key]
        if math.hypot(p["x"] - a.x, p["y"] - a.y) > 1.6:
            tx, ty = self.G.nearest_cell(a.room, (p["x"], p["y"]))
            if math.hypot(tx - a.x, ty - a.y) < 0.3:
                return False
            self._walk(a, tx, ty, SPEED["walk"] * DT)
            a._speed = "walk"
            return True
        self.barricades[key] = seg
        self.bar_hits.pop(key, None)
        self.bar_open.discard(key)
        a.busy_until = self.t + BARRICADE_TIME
        self.events.append({"t": self.t, "type": "barricade_up", "by": a.id, "target": list(key)})
        self._noise(a, a.room, 1, kind="build")
        return True

    def _open_wall(self, a: Agent, spec: dict) -> bool:
        """Selbst ein Loch machen: in eine weiche Wand (Schüsse oder Nahkampf, für eine Sichtlinie)
        oder von oben in den Boden (Vertikalspiel). True = der Agent ist damit beschäftigt."""
        how = spec.get("how", "shoot")
        if spec.get("floor"):
            below = spec["floor"]
            if (a.room, below) in self.D.vert or below not in self.D.rooms_below(a.room):
                return False
            cands = [q for q in (self.G.spot(a.room, self.rng) for _ in range(8))
                     if self.D.room_below_at(a.room, *q) == below and math.dist(q, (a.x, a.y)) < 4.0]
            if not cands:
                return False
            q = min(cands, key=lambda c: math.dist(c, (a.x, a.y)))
            self._floor_hole(a.room, q[0], q[1], 0.3, "bullet" if how == "shoot" else "melee", a.id)
            a.busy_until = self.t + 1.5
            self.events.append({"t": self.t, "type": "open_wall", "by": a.id, "room": a.room, "below": below,
                                "how": how})
            self._noise(a, a.room, 1, kind="hole")
            return True
        key = tuple(spec.get("link") or ())
        link = self.L.links.get(key)
        if (not link or link.kind != "soft_wall" or key in self.reinforced or key not in self.D.walls
                or a.room not in (link.a, link.b)):
            return False
        if self.D.dist(key, (a.x, a.y)) > 1.6:
            # erst an die Wand herangehen
            wx, wy = self.D.point(key, self.D.project(key, (a.x, a.y)))
            tx, ty = self.G.nearest_cell(a.room, (wx, wy))
            self._walk(a, tx, ty, SPEED["careful"] * DT)
            a._speed = "careful"
            return True
        u = self.D.project(key, (a.x, a.y))
        L = self.D.length(key)
        u = max(0.4, min(L - 0.4, u))
        if how == "melee":
            h = self.D.melee(key, u, int(spec.get("hits", 2)))
            a.busy_until = self.t + 0.55 * int(spec.get("hits", 2))
            self._wall_hole(h, a.id)
        else:
            if a.reload_until is not None:
                return True
            if a.ammo[a.hand] <= 0:
                self._reload(a)
                return True
            gun = a.gun()
            if gun.pellets > 1:
                # Schrot reißt große Stücke heraus: nach wenigen Schüssen kann man durchsteigen
                n = min(2, a.ammo[a.hand])
                self.shot_hits[key] = self.shot_hits.get(key, 0) + 2 * n
                self._wall_hole(self.D.melee(key, u, min(6, self.shot_hits[key])), a.id)
                a.busy_until = self.t + n * 60.0 / gun.rpm
                how = "shotgun"
            else:
                n = min(8, a.ammo[a.hand])
                z = EYE.get(a.stance, 1.6)
                seen = {}
                for _ in range(n):
                    h = self.D.bullet(key, u + self.rng.gauss(0, 0.06), z + self.rng.gauss(0, 0.05))
                    seen[h.hid] = h
                for h in seen.values():
                    self._wall_hole(h, a.id)
                a.busy_until = self.t + 1.0
            a.ammo[a.hand] -= n
            a.shots_total += n
        self.events.append({"t": self.t, "type": "open_wall", "by": a.id, "link": list(key), "how": how})
        self._noise(a, a.room, 2, kind="hole")
        return True

    def _redrive(self, a: Agent, room: str):
        """Eigene geparkte Drohne weiterfahren (statt nur am Spawn zu stehen)."""
        for d in self.drones:
            if d.alive and d.owner is a and d.parked and d.room != room:
                route = self._drone_route(d.room, room)
                if not route:
                    return
                d.rooms, d.pts, d.parked, d.scan_until = route[1:], [], False, None
                self.events.append({"t": self.t, "type": "drone_move", "by": a.id, "drone": d.id, "room": room})
                return

    # ---------------------------------------------------------------- Drohnen
    def _drone_pass(self, link, frm: str) -> bool:
        if link.oneway and frm != link.a:
            return False
        if link.kind in ("soft_wall", "hard_wall", "hatch"):
            return link.key in self.destroyed or (link.kind != "hatch" and (
                link.key in self.L.drone_holes or self.D.drone_ok(link.key)))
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
            if not d.alive or self.t < d.start:
                continue
            if not d.owner.alive:
                d.parked = True
            if d.plan and d.room in self.site["rooms"]:
                # Site gefunden: nur noch die Site selbst zu Ende anschauen
                d.plan = [r for r in d.plan if r in self.site["rooms"] and r != d.room]
            if not d.parked and d.scan_until is not None and self.t >= d.scan_until:
                nxt = None
                while d.plan and self.t < 0 and nxt is None:
                    goal = d.plan.pop(0)
                    nxt = self._drone_route(d.room, goal) if goal != d.room else None
                if nxt:
                    d.rooms, d.pts, d.scan_until, d.last_leg = nxt[1:], [], None, False
                else:
                    d.parked = True
            if not d.parked:
                if d.scan_until is not None:
                    pass
                else:
                    if not d.pts:
                        if d.rooms:
                            wp = self.G.waypoints(d.room, d.rooms[0])
                            d.pts = self.G.route(d.room, (d.x, d.y), wp[0]) + list(wp[1:])
                        else:
                            r = self.L.rooms[d.room]
                            d.pts = self.G.route(d.room, (d.x, d.y), self.G.nearest_cell(d.room, (r.x, r.y)))
                            d.last_leg = True
                    step = DRONE_SPEED * d.speed * DT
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
                        if d.last_leg:
                            d.scan_until = self.t + DRONE_SCAN
                        elif d.rooms:
                            d.room = d.rooms.pop(0)
                            d.floor = self.L.rooms[d.room].floor
            # Sehen: Gegner im selben Raum werden nach kurzer Zeit erkannt und ans Team gemeldet.
            # Geparkte Drohnen sind Kameras für tote Mitspieler (jeder schaut auf eine, sagt je nach Rang an).
            watcher = None
            if d.parked:
                dead = [m for m in self.agents if m.team == d.owner.team and not m.alive]
                parked = [x for x in self.drones if x.alive and x.parked]
                slot = int(self.t // CAM_SWITCH)
                watcher = next((m for m in dead if parked[(slot + m.id) % len(parked)] is d), None)
            if not d.parked or watcher is not None:
                src = watcher or d.owner
                p_see = 1 - (1 - (0.45 + 0.5 * src.brain.p.intel)) ** (DT / 1.5)
                if watcher is not None:
                    p_see *= watcher.brain.p.callout_rate
                for e in self.enemies(d.owner):
                    if e.room == d.room and self.t - d.seen.get(e.id, -1e9) > 4 and self.rng.random() < p_see:
                        d.seen[e.id] = self.t
                        info = EnemyInfo(e.id, d.room, self.t, "intel")
                        if d.owner.alive:
                            d.owner.heard.append(info)
                        for m in self.mates(d.owner):
                            if m.alive:
                                m.inbox.append(info)
                for dev in self.devices:
                    if dev["alive"] and dev["room"] == d.room and dev["id"] not in self.dev_known \
                            and self.rng.random() < p_see:
                        self.dev_known.add(dev["id"])       # Drohne sieht das Gerät: das Team weiß Bescheid
                if d.room in self.site["rooms"]:
                    self.site_found = True
            # Abschießen: Verteidiger im Raum bemerken die Drohne (gute schneller) und zerstören sie
            for g in self.enemies(d.owner):
                if g.room == d.room and not g.contacts and not g.down and self.t >= g.blinded_until \
                        and g.channel == 0.0 and self.t >= g.prep_wait \
                        and self.rng.random() < (0.08 if d.parked else 0.14 if self.t < 0 else 0.28) * g.brain.p.spot * DT:
                    d.alive = False
                    self.events.append({"t": round(self.t, 2), "type": "drone_destroyed", "by": g.id,
                                        "drone": d.id, "owner": d.owner.id, "room": d.room})
                    for o in self.enemies(g):
                        if o.room in self.L.hops(g.room, 1):
                            o.heard.append(EnemyInfo(g.id, g.room, self.t, "heard", kind="shot"))
                    break

    # ---------------------------------------------------------------- Geräte
    def _device_at(self, key, types) -> dict | None:
        """Aktives Gerät (nicht zerstört, nicht per EMP lahmgelegt) an dieser Wand/Tür."""
        for dev in self.devices:
            if dev["alive"] and dev["link"] == key and dev["type"] in types and self.t >= dev["off_until"]:
                return dev
        return None

    def _denied(self) -> set:
        """Wände, an denen ein harter Durchbruch gerade scheitert, soweit die Angreifer es wissen."""
        return {dev["link"] for dev in self.devices if dev["id"] in self.dev_known and dev["alive"]
                and dev["type"] in ("jammer", "shock") and self.t >= dev["off_until"]}

    def _device_kill(self, dev: dict, by: Agent | None, how: str):
        dev["alive"] = False
        self.events.append({"t": round(self.t, 2), "type": "device_destroyed", "id": dev["id"],
                            "kind": dev["type"], "by": by.id if by else None, "how": how, "room": dev["room"]})

    def _emp(self, a: Agent, room: str):
        """EMP: legt alle Geräte im Raum und an seinen Wänden für eine Weile lahm (zerstört sie nicht)."""
        for dev in self.devices:
            if dev["alive"] and dev.get("team", "defend") != a.team \
                    and (dev["room"] == room or room in dev["link"][:2]):
                dev["off_until"] = self.t + EMP_TIME
        for cam in self.cams:
            if cam["alive"] and room in (cam["room"], cam.get("at")):
                cam["off_until"] = self.t + EMP_TIME      # auch Kameras sind Elektronik
        self._noise(a, room, 1, kind="gadget")

    def _devices_step(self):
        """Angreifer, die im Raum eines Geräts stehen und es bemerken, schießen es ab (hörbar)."""
        live = [d for d in self.devices if d["alive"] and d.get("team", "defend") == "defend"]
        if not live or self.t < 0:
            return
        for dev in live:
            for g in self.agents:
                if g.team != "attack" or not g.alive or g.down or g.room != dev["room"] or g.contacts \
                        or self.t < g.busy_until or self.t < g.blinded_until or g.reload_until is not None \
                        or g.ammo[g.hand] <= 0:
                    continue
                p = (0.6 if dev["id"] in self.dev_known else 0.2) * g.brain.p.spot * DT
                if self.rng.random() < p:
                    g.ammo[g.hand] -= 1
                    self._device_kill(dev, g, "shot")
                    self._noise(g, g.room, 2, kind="shot")
                    break

    def _trap(self, a: Agent, link) -> bool:
        """Falle am Durchgang: wer sie bemerkt, schießt sie weg (kostet einen Moment und ist zu hören),
        sonst löst sie aus. True = der Agent ist dadurch aufgehalten."""
        dev = self._device_at(link.key, ("trap", "stun_trap"))
        if dev is None or a.team != "attack" or a.down:
            return False
        owner = self.agents[dev["owner"]]
        notice = 0.92 if dev["id"] in self.dev_known else 0.1 + 0.75 * a.brain.p.spot
        if getattr(a, "_speed", "walk") in ("sprint", "run"):
            notice *= 0.6           # wer rennt, übersieht sie eher
        if self.rng.random() < notice:
            self._device_kill(dev, a, "shot")
            a.busy_until = self.t + 0.6
            self._noise(a, a.room, 2, kind="shot")
            return True
        dev["alive"] = False
        self.events.append({"t": round(self.t, 2), "type": "trap", "id": dev["id"], "kind": dev["type"],
                            "victim": a.id, "room": a.room, "by": owner.id})
        self._noise(a, a.room, 3, kind="trap")
        if owner.alive:
            owner.heard.append(EnemyInfo(a.id, a.room, self.t, "heard", kind="trap"))    # der Besitzer merkt, dass sie ausgelöst hat
        if dev["type"] == "trap":
            a.hp -= TRAP_DMG
            a.damaged_by = owner.id
            if a.hp <= 0:
                if not a.was_down and len(self.standing(a.team)) > 1:
                    self._down(owner, a)
                else:
                    self._kill(owner, a, False, "trap")
            a.busy_until = self.t + 0.5
        else:
            a.blinded_until = max(a.blinded_until, self.t + STUN_TIME)
            a.busy_until = self.t + STUN_SLOW
        return True

    def _alarm(self, a: Agent, link, nxt: str) -> bool:
        """Annäherungsmelder am Durchgang: Wer ihn bemerkt, schießt ihn weg. Sonst piept er, und jeder
        Verteidiger in Hörweite weiß, dass dort jemand reinkommt. True = der Agent ist aufgehalten."""
        dev = self._device_at(link.key, ("alarm",))
        if dev is None or a.team != "attack" or a.down:
            return False
        # klein und meist hinter dem Türrahmen versteckt: schwerer zu sehen als eine Falle [S]
        notice = 0.9 if dev["id"] in self.dev_known else 0.05 + 0.45 * a.brain.p.spot
        if getattr(a, "_speed", "walk") in ("sprint", "run"):
            notice *= 0.6
        if self.rng.random() < notice:
            self._device_kill(dev, a, "shot")
            a.busy_until = self.t + 0.6
            self._noise(a, a.room, 2, kind="shot")
            return True
        self.dev_known.add(dev["id"])           # jetzt hört ihn auch der Angreifer
        if self.t >= dev.get("quiet_until", -1e9):
            dev["quiet_until"] = self.t + 3.0
            self.events.append({"t": round(self.t, 2), "type": "alarm", "id": dev["id"], "victim": a.id,
                                "room": dev["room"]})
            near = self._hear(dev["room"], ALARM_RANGE)
            for d in self.enemies(a):
                if d.room in near and not d.down:
                    d.heard.append(EnemyInfo(a.id, nxt, self.t, "heard", kind="alarm"))
        return False

    def _mine(self, a: Agent, g: dict) -> bool:
        """Richtmine legen: an einen Durchgang des eigenen Raums, als Schutz für den Rücken."""
        room = g.get("room")
        key = tuple(g["link"]) if g.get("link") else None
        link = next((l for l in self.L.adj[a.room] if (l.key == key if key else self.L.other(l, a.room) == room)
                     and l.kind in ("door", "window", "open", "stairs")), None)
        if link is None or a.down or any(d["alive"] and d["type"] == "claymore" and d["link"] == link.key
                                         for d in self.devices):
            return False
        other = self.L.other(link, a.room)
        x, y = self.G.waypoints(a.room, other)[0]
        dev = {"id": len(self.devices), "type": "claymore", "team": "attack", "owner": a.id, "room": a.room,
               "link": link.key, "x": round(x, 2), "y": round(y, 2), "floor": a.floor, "alive": True,
               "off_until": self.t + DEVICE_TIME + MINE_ARM}
        self.devices.append(dev)
        a.busy_until = max(a.busy_until, self.t + DEVICE_TIME)
        self.events.append({"t": round(self.t, 2), "type": "device", "kind": "claymore", **{k: dev[k] for k in
                            ("id", "room", "x", "y", "floor")}, "by": a.id, "link": list(link.key)})
        return True

    def _mine_trip(self, a: Agent, link) -> bool:
        """Verteidiger am Durchgang mit Richtmine: Wer den Laser sieht, schießt sie weg (der Besitzer hört
        das und weiß, dass jemand kommt), sonst geht sie hoch. True = der Agent ist aufgehalten."""
        dev = self._device_at(link.key, ("claymore",))
        if dev is None or a.team != "defend" or a.down:
            return False
        owner = self.agents[dev["owner"]]
        notice = 0.2 + 0.7 * a.brain.p.spot
        if getattr(a, "_speed", "walk") in ("sprint", "run"):
            notice *= 0.6
        if owner.alive and not owner.down:
            owner.heard.append(EnemyInfo(a.id, a.room, self.t, "heard", kind="trap"))
        if self.rng.random() < notice:
            self._device_kill(dev, a, "shot")
            a.busy_until = self.t + 0.6
            self._noise(a, a.room, 2, kind="shot")
            return True
        dev["alive"] = False
        self.events.append({"t": round(self.t, 2), "type": "trap", "id": dev["id"], "kind": "claymore",
                            "victim": a.id, "room": a.room, "by": owner.id})
        self._noise(a, a.room, 3, kind="trap")
        a.hp -= int(self.rng.uniform(*MINE_DMG) * (0.7 if a.stance == "prone" else 1.0))
        a.damaged_by = owner.id
        if a.hp <= 0:
            if not a.was_down and len(self.standing(a.team)) > 1:
                self._down(owner, a)
            else:
                self._kill(owner, a, False, "claymore")
        a.busy_until = self.t + 0.5
        return True

    # ---------------------------------------------------------------- Kameras
    def _cams_step(self):
        """Feste Kameras der Verteidiger. Es schaut, wer tot ist (gibt Calls durch) oder wer lebt und
        gerade bewusst aufs Kamerabild schaut. Jeder sieht nur eine Kamera gleichzeitig. Wer einen
        Gegner markiert, zeigt ihn dem ganzen Team. Angreifer schießen Kameras ab, wenn sie sie bemerken."""
        live = [c for c in self.cams if c["alive"] and self.t >= c["off_until"]]
        if not live:
            return
        defs = [a for a in self.agents if a.team == "defend"]
        atks = [a for a in self.agents if a.team == "attack" and a.alive and self.t >= a.arrive_at
                and not a.at_spawn]
        slot = int(self.t // CAM_SWITCH)
        for o in defs:
            if o.down or (o.alive and not o.observing):
                continue
            cam = live[(slot + o.id) % len(live)]
            p = o.brain.p
            p_see = 1 - math.exp(-(0.8 + 1.2 * p.spot) * DT)
            for e in atks:
                if e.room != cam["room"] or self.t - cam["seen"].get(e.id, -1e9) < 4 \
                        or (e.room in self.smoke and not cam["armored"]) or self.rng.random() >= p_see:
                    continue
                cam["seen"][e.id] = self.t
                # Tote müssen es ansagen (je nach Rang), Lebende markieren direkt
                if not o.alive and self.rng.random() >= p.callout_rate:
                    continue
                info = EnemyInfo(e.id, e.room, self.t, "intel")
                for m in defs:
                    if m.alive and not m.down:
                        (m.heard if m is o else m.inbox).append(info)
                self.events.append({"t": round(self.t, 2), "type": "cam_spot", "cam": cam["id"], "by": o.id,
                                    "enemy": e.id, "room": e.room})
        for c in live:
            for g in atks:
                if g.room == c["room"] and not g.contacts and not g.down and self.t >= g.blinded_until \
                        and g.reload_until is None and g.ammo[g.hand] > 0 \
                        and self.rng.random() < (ARMOR_CAM_SHOT if c["armored"] else 0.22) * g.brain.p.spot * DT:
                    c["alive"] = False
                    g.ammo[g.hand] -= 1
                    self.events.append({"t": round(self.t, 2), "type": "camera_destroyed", "by": g.id,
                                        "cam": c["id"], "room": c["room"]})
                    for o in self.enemies(g):
                        if o.room in self.L.hops(g.room, 1):
                            o.heard.append(EnemyInfo(g.id, g.room, self.t, "heard", kind="shot"))
                    break

    def _off_axis(self, a: Agent, x: float, y: float) -> float:
        """Winkel (Grad) zwischen der Blickrichtung und dem Punkt."""
        if abs(x - a.x) < 1e-6 and abs(y - a.y) < 1e-6:
            return 0.0
        d = (math.atan2(y - a.y, x - a.x) - a.yaw + math.pi) % (2 * math.pi) - math.pi
        return abs(math.degrees(d))

    def _fov(self, a: Agent, e: Agent) -> float:
        """Sichtfeld: 1 in der Bildmitte, zum Rand hin weniger, hinter dem Rücken 0."""
        off = self._off_axis(a, e.x, e.y)
        if off <= FOV_FULL:
            return 1.0
        if off >= FOV_EDGE:
            return 0.0
        return 1.0 - (1.0 - FOV_RIM) * (off - FOV_FULL) / (FOV_EDGE - FOV_FULL)

    def _openings(self, room: str) -> list:
        """Nachbarräume, aus denen ein Gegner in diesen Raum kommen bzw. gesehen werden kann."""
        cache = self.__dict__.setdefault("_open_cache", {})
        if room not in cache:
            out = []
            for n in self.L.neighbors(room):
                link = self.L.link(room, n)
                if link and link.kind in ("door", "window", "stairs", "open", "overlook", "hatch"):
                    out.append(n)
            cache[room] = out
        return cache[room]

    def _eye_z(self, a: Agent) -> float:
        return self._floor_z(a) * FLOOR_H + EYE.get(a.stance, 1.6)

    def _place_opening(self, a: Agent, pl, heading: float | None, eye) -> tuple | None:
        """Bester Durchgang zum Vorzielen: nahe der Blick-/Laufrichtung, nicht direkt neben einem."""
        best, score = None, -1e9
        for n in self._openings(a.room):
            x, y, z = xh.portal_point(self.G, a.room, n, eye, pl.edge, pl.side)
            d = math.hypot(x - a.x, y - a.y)
            if d < 0.8 or d > 25.0:
                continue
            off = 0.0 if heading is None else abs(
                (math.atan2(y - a.y, x - a.x) - heading + math.pi) % (2 * math.pi) - math.pi)
            if off > 1.9:
                continue        # hinter einem: dafür dreht sich keiner um
            sc = -off - 0.02 * d
            if sc > score:
                best, score = (x, y, z), sc
        return best

    def _aim_yaw(self, a: Agent, act: Action, px: float, py: float):
        """Blick (yaw) und Zielhöhe (pitch). Ohne Gegner im Bild: Crosshair-Placement nach Rang
        (r6sim/crosshair.py): auf Kopfhöhe an Durchgänge und Kanten vorzielen statt in Wände."""
        tx = ty = tz = None
        scan = False
        engaged = False
        pl = a.xh
        if pl is None:
            pl = a.xh = xh.Placement()
        q = xh.quality(a.brain.p.crosshair)
        moved = math.hypot(a.x - px, a.y - py)
        moving = a.moving and moved > 0.15
        standing = moved < 0.3 * DT        # unter 0,3 m/s: steht
        # Sprint (oder gleich Sprint: das gewollte Tempo zählt schon beim Anlaufen): Blick nach vorn
        want_v = (act.speed_ms if act.speed_ms is not None else SPEED.get(act.speed, 2.8)) * BUILDS[a.build].speed
        sprinting = a.moving and (moved >= SPRINT_LOOK * DT or (want_v >= SPRINT_LOOK and (a.relocating or not a.holding)))
        if standing and pl.until > -1e8:
            # wer steht, hält seinen Winkel: der Haltepunkt wird nur selten neu gesetzt (im Mittel alle HOLD_XH_KEEP s)
            pl.until = -1e8 + 1.0 if self.rng.random() < DT / HOLD_XH_KEEP else max(pl.until, self.t + DT)
        pl.update(self.rng, self.t, q)
        eye = (a.x, a.y)
        ez = self._eye_z(a)
        heading = a.yaw
        # wer gerade zu seinem Platz läuft, schaut dabei, wohin er läuft (nicht schon auf den Haltewinkel)
        face = act.face if act.face is not None else (a.watch if a.holding and not a.relocating else None)
        target = act.engage if act.engage is not None and act.engage in a.contacts else None
        if target is None and a.contacts and not (act.plant or act.defuse or a.observing):
            # sichtbarer Gegner geht immer vor (Geräusch, Gedächtnis, Laufrichtung): auch wenn er erst in
            # diesem Tick dazukam (z. B. hat gerade geschossen), wird der nächste am Fadenkreuz angeschaut
            live = [c for c in a.contacts if self.agents[c].alive]
            if live:
                target = min(live, key=lambda c: (self.agents[c].down,
                                                  self._off_axis(a, self.agents[c].x, self.agents[c].y)))
        a.look_at = target
        if target is not None:
            e = self.agents[target]
            tx, ty = e.x, e.y
            # auf den Gegner: Kopf bzw. Brust je nach Haltung, mit der Höhe seines Bodens
            tz = self._floor_z(e) * FLOOR_H + EYE.get(e.stance, 1.6) - 0.2
            engaged = True
        elif sprinting:
            # Sprint geht nur vorwärts: Blick in Laufrichtung, egal welcher Winkel sonst gehalten würde
            tx, ty = self._ahead(a, px, py)
            heading = math.atan2(ty - a.y, tx - a.x)
        elif face is not None and face == a.room:
            # Geräusch im eigenen Raum, Richtung unklar: schwache Spieler drehen sich im Kreis,
            # gute checken der Reihe nach die Durchgänge des Raums
            outs = self._openings(a.room)
            if pl.fix_wall and outs:
                n = outs[int(self.t / 1.5 + a.id) % len(outs)]
                tx, ty, tz = xh.portal_point(self.G, a.room, n, eye, pl.edge, pl.side)
            else:
                scan = True
        elif face is not None and face in self.L.rooms:
            tx, ty, tz = xh.portal_point(self.G, a.room, face, eye, pl.edge, pl.side)
        elif moving:
            # Blick in Laufrichtung, aber nur bei echtem Laufen: das Zappeln beim Stehen (_jitter)
            # ließ den Blick sonst ständig in zufällige Richtungen drehen
            tx, ty = self._ahead(a, px, py)
            heading = math.atan2(ty - a.y, tx - a.x)
            look = None
            if act.look is not None:
                # gelernter Blick (aus echten Runden): so weit neben der Laufrichtung; liegt ein Durchgang
                # in der Nähe dieses Winkels, wird genau der gecheckt
                look = self._look_dir(a, heading + math.radians(act.look))
            else:
                look = self._look_around(a, heading)
            if look:
                tx, ty = look
            elif a.wp_room and a.wp_room != a.room and pl.fix_wall:
                # auf dem Weg in den nächsten Raum: dessen Eingang auf Kopfhöhe vorzielen (Treppe hoch: nach oben)
                p = self.G.portals.get(tuple(sorted((a.room, a.wp_room))))
                if p is not None and math.hypot(p.get("x", a.x) - a.x, p.get("y", a.y) - a.y) < 12.0:
                    tx, ty, tz = xh.portal_point(self.G, a.room, a.wp_room, eye, pl.edge, pl.side)
        if not engaged and not scan:
            segs = self.G.room_segs.get(a.room, ())
            ang = math.atan2(ty - a.y, tx - a.x) if tx is not None and (
                abs(tx - a.x) > 1e-6 or abs(ty - a.y) > 1e-6) else a.yaw
            if pl.fix_wall and xh.ray_free(segs, eye, ang, xh.WALL_NEAR + 0.1) < xh.WALL_NEAR:
                # der Blick ginge direkt in eine Wand: lieber einen Durchgang in der Nähe vorzielen
                alt = self._place_opening(a, pl, heading if moving else ang, eye)
                if alt is not None:
                    tx, ty, tz = alt
                else:
                    # sonst die offenste Richtung nahe der gewünschten
                    best, bd = ang, -1.0
                    for k in (-3, -2, -1, 1, 2, 3):
                        th = ang + k * 0.35
                        fr = xh.ray_free(segs, eye, th, 8.0) - 0.4 * abs(k)
                        if fr > bd:
                            best, bd = th, fr
                    tx, ty = a.x + math.cos(best), a.y + math.sin(best)
                    tz = None
        if not engaged and not scan and self.t < a.shift_until and a.shift_aim is not None:
            # Schritt zur Seite für einen neuen Winkel: dabei auf den neuen Winkel schauen, nicht in Schrittrichtung
            tx, ty, tz = a.shift_aim
        a.face = face
        # Zielhöhe: ohne Ziel waagrecht auf Kopfhöhe im eigenen Raum
        if tz is None:
            tz = self.L.rooms[a.room].floor * FLOOR_H + xh.HEAD_Z
        if scan:
            a.yaw = (a.yaw + a.scan_dir * TURN_SCAN * DT + math.pi) % (2 * math.pi) - math.pi
            want_p = xh.pitch_to((a.x, a.y, ez), (a.x + 6 * math.cos(a.yaw), a.y + 6 * math.sin(a.yaw), tz))
        elif tx is not None and (abs(tx - a.x) > 1e-6 or abs(ty - a.y) > 1e-6):
            want = math.atan2(ty - a.y, tx - a.x)
            if not engaged:
                want += pl.yaw_err
            else:
                # Nachführen ist nie exakt: kleiner Restfehler, der bei guten Spielern kleiner ist
                want += self.rng.gauss(0.0, AIM_WOBBLE[0] + (AIM_WOBBLE[1] - AIM_WOBBLE[0]) * (1.0 - q))
            if not engaged and moving and moved > 1.5 * DT:
                # je schneller, desto mehr zeigt der Blick nach vorn: rückwärts geht nur langsam
                # (Menschen: rückwärts 12 % bei 1 bis 2 m/s, 3 % bei 3 bis 4 m/s, 0 % im Sprint)
                ax, ay = self._ahead(a, px, py)
                hd = math.atan2(ay - a.y, ax - a.x)
                cap = math.radians(180.0 - 85.0 * min(1.0, (moved / DT - 1.5) / 1.0))
                off = (want - hd + math.pi) % (2 * math.pi) - math.pi
                if abs(off) > cap:
                    want = hd + math.copysign(cap, off)
            diff = (want - a.yaw + math.pi) % (2 * math.pi) - math.pi
            if standing and not engaged and abs(diff) < HOLD_DEADBAND:
                diff = 0.0      # Winkel halten: das Fadenkreuz bleibt ruhig, solange das Ziel nicht wandert
            elif (standing and not engaged and not scan and abs(diff) > TURN_STEP and not a.observing
                  and not act.plant and not act.defuse and not a.down and self.t >= a.shift_until + DT):
                # großer Winkelwechsel im Stand: erst ein Schritt (nächster Tick), gedreht wird dabei
                a.shift_until = self.t + 2 * DT
                a.shift_aim = (tx, ty, tz)
                diff = 0.0
            if engaged or sprinting or ((standing or self.t < a.shift_until) and not scan):
                # Flick aufs Ziel: schnell, gute Spieler fast ohne Nachkorrektur.
                # Im Sprint führt der Blick die Bewegung (man läuft dorthin, wohin man schaut).
                # Im Stand genauso: Menschen schwenken in einem Zug auf den neuen Winkel und halten dann
                # still (95 % der Bilder im Stand unter 5 Grad/s), statt langsam hinüberzugleiten.
                lim = TURN_FLICK * DT
                step = diff
            else:
                # sonst weich: höchstens ~270 Grad pro Sekunde und zum Ende hin langsamer (kein Ruck)
                lim = 4.7 * DT
                step = diff * 0.6 if abs(diff) > 0.05 else diff
            a.yaw = (a.yaw + max(-lim, min(lim, step)) + math.pi) % (2 * math.pi) - math.pi
            want_p = xh.pitch_to((a.x, a.y, ez), (tx, ty, tz))
        else:
            want_p = xh.pitch_to((a.x, a.y, ez), (a.x + 6 * math.cos(a.yaw), a.y + 6 * math.sin(a.yaw), tz))
        if not engaged:
            want_p += pl.pitch_err
        lim = (TURN_FLICK if engaged else xh.TURN_PITCH) * DT
        dp = want_p - a.pitch
        a.pitch = max(-xh.PITCH_MAX, min(xh.PITCH_MAX, a.pitch + max(-lim, min(lim, dp if engaged else dp * 0.7))))
        # Statistik: wie oft schaut jemand ohne Gegner im Bild aus nächster Nähe in eine Wand
        if not engaged and not a.transit and not a.observing:
            st = self.look_stats[a.team]
            st[0] += 1
            if xh.ray_free(self.G.room_segs.get(a.room, ()), eye, a.yaw, 1.7) < 1.6:
                st[1] += 1
            st[2] += abs(a.pitch - xh.pitch_to((a.x, a.y, ez), (a.x + 6 * math.cos(a.yaw), a.y + 6 * math.sin(a.yaw),
                                                                self.L.rooms[a.room].floor * FLOOR_H + xh.HEAD_Z)))

    def step(self):
        alive = [a for a in self.agents if a.alive]
        self._effects()
        self._drones_step()
        self._cams_step()
        self._devices_step()
        self._bleed()
        perc = {}
        pos0 = {a.id: (a.x, a.y) for a in alive}
        alive = [a for a in alive if a.alive]
        # 1) Wahrnehmung
        for a in alive:
            if self.t < a.arrive_at:
                continue
            if a.down:
                a.contacts.clear()
                a.lost.clear()
                continue
            for e in self.enemies(a):
                if self.t < e.arrive_at:
                    continue
                if not self._hidden(a, e) and self._los(a.room, e.room) and self.G.los(
                        (a.x, a.y), a.room, a.floor, (e.x, e.y), e.room, e.floor, self._open(),
                        self._bars(), self.D, EYE.get(a.stance, 1.6), EYE.get(e.stance, 1.6)):
                    fov = self._fov(a, e)
                    if e.id in a.contacts:
                        # wer aus dem Bild wandert (man dreht sich weg, er läuft hinter einen), ist bald weg
                        c = a.contacts[e.id]
                        if fov > 0.0:
                            c["seen"] = self.t
                        elif self.t - c.get("seen", self.t) > FOV_KEEP:
                            a.contacts.pop(e.id)
                    elif fov <= 0.0:
                        pass        # freie Sichtlinie, aber hinter dem Rücken: nur noch zu hören
                    elif (e.id in a.lost and self.t - a.lost[e.id][0] <= TRACK_KEEP and self.t >= a.blinded_until
                          and e.room not in self.smoke and not a.observing):
                        # eben erst kurz verdeckt (Säule, Kante, Lehnen): wer ihn verfolgt, hat ihn sofort
                        # wieder und schießt nach kurzem Nachziehen weiter, ohne neu zu bemerken und zu reagieren
                        lost_t, c = a.lost.pop(e.id)
                        c.pop("aim", None)
                        off = self._off_axis(a, e.x, e.y)
                        # war die erste Reaktion noch nicht durch, läuft sie weiter (kein Abkürzen)
                        reacted = c["react"] <= lost_t
                        c.update(react=max(c["react"], self.t + self.rng.uniform(0.0, DT) + REACQUIRE
                                           + math.radians(off) / TURN_FLICK),
                                 expected=c["expected"] or reacted, seen=self.t,
                                 flick=math.radians(off), pitch_off=0.0)
                        a.contacts[e.id] = c
                    else:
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
                            if self.L.rooms[a.room].outside and not self.L.rooms[e.room].outside:
                                # von draußen ins dunkle Haus: Kontrast und kleine Fensteröffnung [S]. Umgekehrt
                                # (von drinnen nach draußen) steht der Gegner hell vor dem Himmel und fällt auf
                                far *= 0.5
                            cam = 0.3 if a.observing else 1.0      # Blick auf dem Kamerabild
                            # wer genau hinschaut, wo er steht, sieht ihn schnell; aus dem Augenwinkel dauert es
                            # (auf dem Kamerabild zählt der Körperblick nicht). Entfernung und Licht machen das
                            # Bemerken langsamer (Rate), deckeln es aber nicht: ein Gegner mitten im Bild fällt
                            # auch auf 15 m nach kurzer Zeit auf
                            focus = 0.0 if a.observing else max(0.0, 1.0 - self._off_axis(a, e.x, e.y) / FOCUS_DEG)
                            if self.rng.random() < cam * fov * a.brain.human.spot_chance(
                                    DT, a.room == e.room, e.moving, expected, self._cover_h(e), e.stance, e.lean,
                                    self.t < a.blinded_until, e.room in self.smoke, focus, scale=far):
                                # Crosshair-Placement: stand das Fadenkreuz schon fast auf ihm (Kopfhöhe, Winkel),
                                # ist das wie Vorzielen; zu tief/daneben kostet die Korrektur Zeit und Genauigkeit
                                pitch_off = a.pitch - xh.pitch_to((a.x, a.y, self._eye_z(a)),
                                                                  (e.x, e.y, self._eye_z(e) - 0.05))
                                if not expected and self._off_axis(a, e.x, e.y) < 7.0 and abs(pitch_off) < 0.09:
                                    expected = True
                                # Peeker's Advantage: wer in den Winkel schwingt, ist einen Moment früher dran
                                peek = PEEK_ADV if e.moving and not a.moving else 0.0
                                # bemerkt wird irgendwann in diesem Tick, nicht genau an seinem Anfang: sonst
                                # sähen sich zwei Gegner immer exakt gleichzeitig
                                seen_at = self.t + self.rng.uniform(0.0, DT)
                                a.contacts[e.id] = {"react": seen_at + a.brain.human.reaction_time(expected) + peek
                                                    + self._ads(a) + (CAM_AWAY if a.observing else 0.0),
                                                    "shots": 0, "expected": expected, "seen": self.t,
                                                    "flick": math.radians(self._off_axis(a, e.x, e.y)),
                                                    "pitch_off": pitch_off}
                else:
                    c = a.contacts.pop(e.id, None)
                    if c is not None:
                        a.lost[e.id] = (self.t, c)      # Sicht kurz weg: für TRACK_KEEP s gilt er als verfolgt
            for cid in list(a.contacts):
                if not self.agents[cid].alive:
                    a.contacts.pop(cid)

        # 2) Entscheidungen
        actions: dict[int, Action] = {}
        tl = ROUND_TIME - self.t if not self.planted else FUSE_TIME - (self.t - self.plant_t)
        bar_all = set(self.barricades)
        denied = self._denied()
        dead = {t: {o.id for o in self.agents if o.team != t and not o.alive} for t in ("attack", "defend")}
        for a in alive:
            obs = Observation(
                t=self.t, time_left=tl, team=a.team, slot=a.slot, me=self.view(a),
                teammates=[self.view(m) for m in self.mates(a)],
                visible_enemies=[EnemyInfo(cid, self.agents[cid].room, self.t, "seen", self.agents[cid].down,
                                           round(math.dist((a.x, a.y), (self.agents[cid].x, self.agents[cid].y)), 1),
                                           off=round(self._off_axis(a, self.agents[cid].x, self.agents[cid].y)))
                                 for cid in a.contacts],
                heard=a.heard, callouts=a.inbox, damaged_by=a.damaged_by,
                destroyed=self.destroyed, reinforced=self.reinforced, planted=self.planted,
                plant_room=self.plant_room,
                defuser_room=self.defuser_room if a.team == "attack" else None,
                site_rooms=self.site["rooms"] if (a.team == "defend" or self.site_found) else None,
                enemies_alive=len(self.enemies(a)), gadgets=dict(a.gadgets),
                blinded=self.t < a.blinded_until, smoked=set(self.smoke),
                wires=self.wires if a.team == "defend" else set(),
                plant_heard=self.planting_room if a.team == "defend" and self.planting_room
                and a.room in self._hear(self.planting_room, 3) else None,
                defuse_heard=self.defusing_room if a.team == "attack" else None,
                mate_planting=self.planting_room if a.team == "attack" else None,
                weapon=a.hand, weapon_class=a.gun().klass, ammo=a.ammo[a.hand], mag=a.gun().mag,
                primary_ammo=a.ammo["primary"], secondary_ammo=a.ammo["secondary"], reloading=a.reload_until is not None,
                cameras=sum(c["alive"] for c in self.cams) if a.team == "defend" else 0,
                opened=self._opened(),
                barricades=bar_all if a.team == "defend" else {k for k in bar_all if a.room in k[:2]},
                my_drones=[d.room for d in self.drones if d.alive and d.owner is a],
                denied=denied if a.team == "attack" else set(),
                dead_enemies=dead[a.team])
            if self.record and (a.contacts or a.heard):
                perc[a.id] = {"seen": list(a.contacts), "heard": sorted({i.id for i in a.heard})}
                kinds = sorted({i.kind for i in a.heard if i.kind})
                if kinds:
                    perc[a.id]["snd"] = kinds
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
            self._hands(a, actions[a.id])
            high = self._ramp_high(a)
            self._move(a, actions[a.id])
            self._ramp_keep(a, high)
            self._off_walls(a)
        if not self.planted:
            if self.planting_room:
                self.plant_possible = self.plant_tried = True
            elif any(a.has_defuser and a.room in self.site["rooms"] and not a.contacts for a in alive):
                self.plant_possible = True
        # 4) Kampf (gleichzeitig: Trades sind möglich)
        self._combat(alive, actions)
        # 5) Geräusche: Schritte. Wer selbst rennt, hört weniger; wer still steht, hört am meisten. Rennen und
        # Sprinten trägt einen Raum weiter als Gehen (dort leiser und nur mit Schallweg, nicht durch harte Wände).
        for a in alive:
            if a.alive and a.moving:
                kind = "crawl" if a.stance == "prone" else "step"
                speed = getattr(a, "_speed", "walk")
                base = (PRONE_LOUD if a.stance == "prone" else (HOLD_LOUD if a.holding and HOLD_LOUD is not None
                        else LOUD.get(speed, 0.7))) * BUILDS[a.build].loud
                near = self._near_rooms(a.room)
                far = self._hear(a.room, STEP_FAR[speed]) if speed in STEP_FAR and not a.holding \
                    and a.stance != "prone" else {}
                for e in self.enemies(a):
                    if a.id in e.contacts or e.down:
                        continue
                    if e.room in near:
                        loud = base * self._muffle(a.room, e.room)
                    elif e.room in far:
                        loud = base * STEP_FAR_LOUD
                    else:
                        continue
                    if self.rng.random() < e.brain.human.hear_chance(DT, loud * self._listening(e)):
                        e.heard.append(EnemyInfo(a.id, a.room, self.t, "heard", kind=kind))
        for a in alive:
            if a.alive:
                a.vel = math.hypot(a.x - pos0[a.id][0], a.y - pos0[a.id][1]) / DT
                self._aim_yaw(a, actions[a.id], *pos0[a.id])
        self._bleed()
        if self.record:
            # jeder Tick: zwischen zwei Frames läuft der Viewer gerade, also müssen die Ecken
            # (Türen, Treppen) als eigene Frames drin sein, sonst schneidet die Linie durch die Wand
            self.frames.append({"t": round(self.t, 2), "agents": [
                [g.id, g.team, round(g.x, 2), round(g.y, 2), self._floor_z(g), g.room, g.hp, int(g.alive),
                 int(g.has_defuser), g.note, g.cover, g.stance, g.lean, g.move, g.gadget_hand]
                for g in self.agents],
                "aim": {g.id: g.look_at for g in self.agents
                        if g.id in actions and g.alive and g.look_at is not None},
                "yaw": {g.id: round(g.yaw, 2) for g in self.agents if g.alive},
                "pitch": {g.id: round(g.pitch, 2) for g in self.agents if g.alive},
                "drones": [[d.id, d.owner.id, round(d.x, 2), round(d.y, 2), d.floor, int(d.alive)]
                           for d in self.drones],
                "down": [g.id for g in self.agents if g.alive and g.down],
                "observing": [g.id for g in self.agents if g.alive and g.observing],
                "climb": {g.id: [g.transit[5].a, g.transit[5].b, "up" if g.transit[3][2] > g.transit[2][2] else "down"]
                          for g in self.agents if g.alive and self.climbing(g)},
                "ammo": {g.id: [g.hand, g.ammo[g.hand], int(g.reload_until is not None)]
                         for g in self.agents if g.alive},
                "perc": perc})
        self.t += DT

    def _use_gadget(self, a: Agent, g: dict):
        typ, room = g.get("type"), g.get("room")
        if not a.gadgets.get(typ) or not room:
            return
        if typ in ("flash", "frag", "emp", "c4", "claymore") and room != a.room \
                and room not in self.L.neighbors(a.room):
            return
        if typ == "claymore":
            if not self._mine(a, g):
                return
            a.gadgets[typ] -= 1
            a.gadget_hand = typ
            return
        a.gadgets[typ] -= 1
        a.gadget_hand = typ
        if typ == "c4":
            # geworfen wird dorthin, wo man den Gegner vermutet; je schwächer der Werfer, desto weiter daneben
            tgt = [e for e in self.enemies(a) if e.room == room]
            x, y = (lambda e: (e.x, e.y))(self.rng.choice(tgt)) if tgt else self.G.spot(room, self.rng)
            miss = C4_MISS[1] - (C4_MISS[1] - C4_MISS[0]) * max(0.0, min(1.0, a.brain.skill))
            a.fire_ready = max(a.fire_ready, self.t + 1.0)     # Werfen und Zünder in der Hand: so lange kein Schuss [S]
            self._c4_at[a.id] = (x + self.rng.gauss(0, miss), y + self.rng.gauss(0, miss))
        if typ == "smoke":
            self.smoke[room] = self.t + SMOKE_TIME
        elif typ == "emp":
            self._emp(a, room)
        elif typ == "drone":
            route = self._drone_route(a.room, room) or [a.room]
            self.drones.append(Drone(len(self.drones), a, a.room, a.x, a.y, a.floor, route[1:]))
        else:
            delay = {"flash": FLASH_DELAY, "frag": FRAG_DELAY, "c4": C4_DELAY}[typ]
            self.pending.append((self.t + delay, typ, a, room))
        self.events.append({"t": self.t, "type": "gadget", "by": a.id, "gadget": typ, "room": room,
                            "target": room})

    def _ads(self, a: Agent) -> float:
        """Zeit bis die Waffe im Anschlag ist: wer hält oder langsam geht, hat sie schon oben;
        aus dem Laufen muss man anlegen, aus dem Sprint dauert es noch länger."""
        if a.holding or not a.moving:
            return 0.0
        sp = getattr(a, "_speed", "walk")
        if sp == "run":
            return a.gun().ads_s
        if sp == "sprint":
            return a.gun().ads_s + SPRINT_OUT
        return 0.0

    def _hands(self, a: Agent, act: Action):
        """Waffe wechseln und nachladen."""
        if a.down:
            a.reload_until = None
            return
        if act.weapon in ("primary", "secondary") and act.weapon != a.hand:
            a.hand = act.weapon
            a.reload_until = None            # Wechsel bricht das Nachladen ab
            a.fire_ready = self.t + SWAP_TIME
        if a.reload_until is not None:
            if self.t >= a.reload_until:
                a.reload_until = None
                a.ammo[a.hand] = a.gun().mag
                if a.hand == "primary":
                    a.reserve -= 1
            return
        if act.reload and a.ammo[a.hand] < a.gun().mag:
            self._reload(a)

    def _reload(self, a: Agent):
        if a.reload_until is not None or (a.hand == "primary" and a.reserve <= 0):
            return
        a.reload_until = max(self.t, a.fire_ready) + a.gun().reload_s
        self.events.append({"t": self.t, "type": "reload", "by": a.id, "weapon": a.gun().klass})

    def _bleed(self):
        """Am Boden: verblutet ohne Hilfe. Steht im Team keiner mehr, sind auch die am Boden raus."""
        for a in self.agents:
            if a.alive and a.down and (self.t >= a.bleed_until or not self.standing(a.team)):
                by = self.agents[a.downed_by] if a.downed_by is not None else a
                self._kill(by, a, False, weapon="bleed")

    FALL_TIME = 0.6

    def _fall(self, a: Agent, dead: bool = False):
        """Wer an der Leiter (oder am Seil) zu Boden geht oder stirbt, fällt ans untere Ende:
        kein Weiterklettern am Boden, keine Leiche in der Luft. Lebend als kurzer Sturz (Übergang),
        damit die Position nicht springt."""
        if not a.transit or a.transit[2][2] == a.transit[3][2]:
            return      # ebener Übergang (Stufe, Hinübersteigen): wie bisher zu Ende führen
        t0, t1, p0, p1, nxt, link = a.transit
        a.wp, a.wp_room, a.stair = [], None, None
        bottom, room = (p1, nxt) if p1[2] < p0[2] else (p0, a.room)
        if dead:
            a.transit = a.arc = a.tz = None
            if room != a.room:
                self._enter(a, room, link, (bottom[0], bottom[1]), 0.0)
            a.x, a.y = bottom[0], bottom[1]
            return
        z = a.tz if a.tz is not None else self._transit_at(a)[2]
        a.arc = None
        dur = max(self.FALL_TIME, math.hypot(bottom[0] - a.x, bottom[1] - a.y) / TRANSIT_SPEED)
        a.transit = (self.t, self.t + dur, (a.x, a.y, z), bottom, room, link)
        a.tz = z
        a.busy_until = a.transit[1]

    def _down(self, by: Agent, e: Agent):
        self._fall(e)
        e.down, e.was_down, e.downed_by, e.downed_at = True, True, by.id, self.t
        if self.first_contact is None:
            self.first_contact = round(self.t, 2)
        e.hp = DOWN_HP
        e.bleed_until = self.t + BLEED_TIME
        e.contacts.clear()
        e.lost.clear()
        e.reload_until = None
        e.breaching = None
        e.channel = 0.0
        e.stance, e.lean = "prone", 0
        self.events.append({"t": self.t, "type": "down", "by": by.id, "victim": e.id, "room": e.room})
        if e.has_defuser:
            # der Defuser bleibt liegen, damit ihn ein Mitspieler aufnehmen kann [S]
            e.has_defuser = False
            self.defuser_room = e.room

    def _revive(self, a: Agent, m: Agent) -> bool:
        """Mitspieler am Boden aufheben: hingehen, dann REVIVE_TIME daneben knien. True = beschäftigt."""
        if not (m.alive and m.down and m.team == a.team and m.room == a.room):
            return False
        a.stance, a.lean = "crouch", 0
        if math.hypot(m.x - a.x, m.y - a.y) > 1.2:
            a.revive_t = 0.0
            self._walk(a, m.x, m.y, SPEED["run"] * BUILDS[a.build].speed * DT)
            return True
        a.reviving = m.id
        a.revive_t += DT
        a.move = "hold"
        if a.revive_t >= REVIVE_TIME:
            m.down, m.hp, m.downed_by = False, DOWN_HP, None
            m.stance = "crouch"
            a.revive_t, a.reviving = 0.0, None
            self.events.append({"t": self.t, "type": "revive", "by": a.id, "target": m.id, "room": a.room})
        return True

    def _move(self, a: Agent, act: Action):
        a.moving = False
        a.relocating = False
        if a.transit:
            # auf der Leiter, am Seil oder über eine Stufe: Position wandert stetig zum Einstieg,
            # statt am Durchgang zu springen
            t0, t1, p0, p1, nxt, link = a.transit
            u = min(1.0, max(0.0, (self.t - t0) / max(t1 - t0, DT)))
            a.x, a.y, a.tz = self._transit_at(a)
            a.moving = True
            if u >= 1.0:
                a.transit = a.arc = a.tz = None
                self._enter(a, nxt, link, (p1[0], p1[1]), 0.0)
                if a.wp:
                    a.wp.pop(0)
                if a.ramp is not None and a.ramp == getattr(link, "key", None) and nxt == self.G.ramps[a.ramp]["room"]:
                    a.wp.insert(0, self.G.ramps[a.ramp]["outer"])
                if len(a.wp) <= 1:
                    a.stair = None
                if not a.wp:
                    a.wp_room = None
            return
        if a.down:
            # am Boden: nur kriechen, sonst nichts
            act.hold = act.plant = act.defuse = False
            act.gadget = act.revive = act.cover = None
            act.stance, act.lean, act.speed, act.speed_ms, act.look = "prone", 0, "careful", None, None
        a.holding = act.hold
        a.observing = bool(act.observe and act.hold and a.team == "defend" and act.engage is None)
        a.watch = act.watch if act.hold else None
        a.at_spawn = act.at_spawn and self.L.rooms[a.room].outside
        a._speed = act.speed
        a.stance, a.lean = act.stance, act.lean
        a.gadget_hand = None
        a.still = bool(act.still and act.hold)
        a.move = ("still" if a.still else "hold") if act.hold or act.plant or act.defuse else act.speed
        if act.gadget:
            self._use_gadget(a, act.gadget)
        if act.drone_to:
            self._redrive(a, act.drone_to)
        if a.breaching:
            if self.t >= a.busy_until:
                key = a.breaching
                self.events.append({"t": self.t, "type": "breach", "by": a.id, "wall": list(key),
                                    "how": a.breach_how})
                at = None
                if key in self.D.walls:
                    u = self.D.project(key, (a.x, a.y))
                    h = self.D.full(key, u) if a.breach_how in ("charge", "hard") else self.D.melee(key, u, 5)
                    self._wall_hole(h, a.id)
                    self.destroyed.add(key)
                    self.peek.discard(key)
                    at = self.D.point(key, h.u)
                else:
                    self.destroyed.add(key)
                    self.peek.discard(key)
                    self._hole("hatch" if self.L.links[key].kind == "hatch" else "full", key, a.id)
                    p = self.G.portals.get(key)
                    at = (p["x"], p["y"]) if p and "x" in p else None
                if a.breach_how in ("charge", "hard"):
                    self._breach_blast(a, key, at)
                self._noise(a, a.room, 2, kind="breach")
                a.breaching = None
            return
        if self.t < a.busy_until:
            return
        a.reviving = None
        # mitten auf der Treppe: erst die Treppe zu Ende gehen (unten), dann aufheben, verbarrikadieren oder
        # die Wand öffnen. Sonst lief man von der halben Treppe seitlich hinunter und die Höhe sprang.
        mid = bool(a.stair and a.wp_switch == 3 and a.wp_room and len(a.wp) in (2, 3) and self._on_stair(a))
        if not mid and act.revive is not None and act.engage is None and self._revive(a, self.agents[act.revive]):
            return
        a.revive_t = 0.0
        if not mid and act.barricade and not act.plant and not act.defuse and act.engage is None \
                and self._build_barricade(a, act.barricade):
            a.move = "open"
            return
        if not mid and act.open_wall and not act.plant and not act.defuse and self._open_wall(a, act.open_wall):
            a.move = "open"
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
        if mid:
            # mitten auf der Treppe: wer hält, bleibt auf den Stufen stehen; wer woandershin will, geht die
            # Treppe erst zu Ende (vorher lief man von der halben Treppe quer in den Raum und die Höhe sprang)
            if act.hold:
                return
            i = act.path.index(a.room) if act.path and a.room in act.path else -1
            onward = len(a.wp) == 3 and i >= 0 and i + 1 < len(act.path) and act.path[i + 1] == a.wp_room
            if not onward:
                step = SPEED.get(act.speed, 2.8) * BUILDS[a.build].speed * DT
                if self._walk(a, a.wp[0][0], a.wp[0][1], step, direct=True):
                    if len(a.wp) == 3 and a.room != a.wp_room:
                        link = self.L.link(a.room, a.wp_room)
                        self._enter(a, a.wp_room, link, (a.x, a.y), CROSS_COST.get(link.kind, 0.3) * 0.6)
                    a.wp.pop(0)
                    a.moving = True
                    if len(a.wp) <= 1:
                        a.stair = None
                return
        if a.ramp is not None and a.wp and a.wp[0] == self.G.ramps[a.ramp]["outer"] and self._ramp_on(a) is not None:
            # auf der Rampe nach draußen (oder umentschieden): erst bis zu ihrem freien Ende, nicht seitlich
            # hinunter; wer hält, bleibt auf der Rampe stehen
            if act.hold:
                return
            step = SPEED.get(act.speed, 2.8) * BUILDS[a.build].speed * DT
            if self._walk(a, a.wp[0][0], a.wp[0][1], step, direct=True):
                a.wp.pop(0)
                a.ramp = None
                if not a.wp:
                    a.wp_room = None
            a.moving = True
            return
        if act.hold or not act.path or a.room not in act.path:
            # im Duell (Gegner im Bild, man hält): Deckung oder Platz nur langsam mit angelegter Waffe
            # einnehmen, nicht hinlaufen (Menschen: 87 % der Killer standen oder gingen langsam)
            a.fight_cap = None
            if act.hold and act.engage is not None and act.engage in a.contacts:
                if a.swing[0] != act.engage:
                    # pro Gegner einmal: läuft man offensiv in den Winkel (Swing), oder nimmt man ihn mit
                    # angelegter Waffe? Aggressive Spieler swingen öfter (Menschen: 13 % der Killer liefen schnell)
                    a.swing = (act.engage, self.rng.random() < SWING + 0.4 * a.brain.p.overpeek)
                a.fight_cap = None if a.swing[1] else FIGHT_SPEED
            self._drift(a, act.cover if act.hold else None, act.speed_ms, act.look)
            a.fight_cap = None
            return
        i = act.path.index(a.room)
        if i + 1 >= len(act.path):
            self._drift(a, None, act.speed_ms, act.look)
            return
        nxt = act.path[i + 1]
        link = self.L.link(a.room, nxt)
        via = self.L.links.get(tuple(act.via)) if act.via else None
        if via is not None and {via.a, via.b} == {a.room, nxt}:
            link = via          # die KI will genau hier durch (z. B. die Wand neben der Tür aufsprengen)
        if link is None:
            return
        if a.wp_room == nxt and a.wp_via != link.key and a.wp_switch == 2:
            a.wp_room = None    # andere Verbindung in denselben Raum gewählt: Weg neu ansetzen
        if a.wp_room == nxt and a.stair and a.wp_switch == 3 and len(a.wp) in (2, 3) and not self._on_stair(a):
            a.wp_room = None    # zwischendurch von der Treppe weggegangen: Weg neu ansetzen, nicht quer zurück auf die Stufen
            a.stair = None
        if a.wp_room != nxt:
            pts = self.G.waypoints(a.room, nxt)
            if link.kind == "soft_wall" and link.key in self.destroyed:
                hp = self.D.pass_point(link.key)
                if hp:
                    pts = [hp]      # genau durch das Loch, nicht durch die Wandmitte
            elif link.kind == "soft_wall" and link.key in self.D.walls:
                x0, y0, x1, y1, _ = self.D.walls[link.key]
                pts = [((x0 + x1) / 2, (y0 + y1) / 2)]      # an die Wand selbst, nicht zur Tür daneben
            own = self.G.portals.get(link.key)
            if own and len(link.key) > 2 and own.get("kind") != "stairs" and "x" in own and len(pts) == 1 \
                    and not (link.kind == "soft_wall" and link.key in self.D.walls):
                pts = [(own["x"], own["y"])]    # zweite Tür/zweites Fenster zwischen denselben Räumen: die eigene Stelle
            if link.kind == "window" and len(pts) == 1:
                pts = [self._window_stand(a, link, nxt, pts[0])]
            a.wp_via = link.key
            if len(pts) == 2:
                # Treppe: Raumwechsel auf halber Höhe, dann weiter bis zum Treppenende
                mid = ((pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2)
                a.wp = [pts[0], mid, pts[1], self.G.spot(nxt, self.rng)]
                a.wp_switch = 3
                a.stair = ((pts[0][0], pts[0][1], a.floor), (pts[1][0], pts[1][1], self.L.rooms[nxt].floor))
            else:
                rp = self.G.ramps.get(link.key)
                on = self._ramp_on(a)
                if rp and a.room == rp["room"]:
                    # Tür liegt höher oder tiefer als das Gelände: erst ans freie Ende der Rampe, dann
                    # die Rampe entlang zur Tür (nicht von der Seite durch den Graben oder unter der Rampe).
                    # Wer schon auf dieser Rampe steht, geht gleich weiter zur Tür.
                    here = on is not None and on[0] == link.key
                    a.wp = ([] if here else [rp["outer"]]) + pts + [self._entry_spot(a, nxt, pts[0])]
                    a.ramp = link.key if here else None
                else:
                    a.wp = self._approach(a, nxt, link, pts[0]) + pts + [self._entry_spot(a, nxt, pts[0])]
                    a.ramp = None
                a.wp_switch = 2
                a.stair = None
                if on is not None and a.ramp != on[0]:
                    # mitten auf einer Rampe umentschieden: erst zu ihrem freien Ende, nicht seitlich hinunter
                    a.ramp = on[0]
                    if a.wp[0] != self.G.ramps[on[0]]["outer"]:
                        a.wp.insert(0, self.G.ramps[on[0]]["outer"])
            a.wp_room = nxt
        speed = SPEED.get(act.speed, 2.8) if act.speed_ms is None else min(act.speed_ms, SPEED["sprint"] + 0.3)
        if act.engage is not None and act.engage in a.contacts and act.path[-1] == self.agents[act.engage].room:
            # auf den Gegner zu und dabei schießen: mit angelegter Waffe geht das nur langsam
            speed = min(speed, FIGHT_SPEED)
        speed = (DOWN_SPEED if a.down else PRONE_SPEED if act.stance == "prone"
                 else speed * BUILDS[a.build].speed) * DT
        # Stop and Go: wer nicht in Eile ist (Tempo vom Bewegungsnetz), hält an Ecken und Türen kurz an
        calm = act.speed_ms is not None and speed < SPRINT_LOOK * DT and act.engage is None
        if calm and self.t < a.pause_until:
            return
        if calm and speed < 2.6 * DT and self.rng.random() < WALK_PAUSE:
            a.pause_until = self.t + DT * self.rng.choice((1, 1, 2))
            return
        # Ziel: nächster Wegpunkt; im Raum über die begehbaren Zellen, um Ecken herum
        tx, ty = a.wp[0]
        # auf der Treppe selbst geradeaus (der Lauf liegt in beiden Räumen)
        crossing = a.wp_switch == 3 and len(a.wp) in (2, 3)
        rp = self.G.ramps.get(link.key) if self.G.ramps else None
        x0, y0 = a.x, a.y
        if not self._walk(a, tx, ty, speed, direct=crossing or self._ramp_on(a) is not None):
            a.cover = None
            return
        # Wegpunkt erreicht
        if rp and a.room == rp["room"] and len(a.wp) == a.wp_switch + 1 \
                and math.hypot(tx - rp["outer"][0], ty - rp["outer"][1]) < 0.05:
            a.ramp = link.key       # am freien Ende der Rampe angekommen: ab hier auf ihr entlang zur Tür
        if len(a.wp) == a.wp_switch and a.room != nxt:
            # am Durchgang: Wand/Treppe/Luke passieren
            if link.kind == "soft_wall" and link.key in self.destroyed:
                hp = self.D.pass_point(link.key)
                if hp and math.hypot(hp[0] - a.x, hp[1] - a.y) > 0.8:
                    a.wp[0] = hp     # Loch liegt woanders als geplant: dorthin, nicht durch die Wand
                    a.route_key = None
                    return
            if not self.L.passable(link, a.room, self.destroyed, a.team):
                self._try_breach(a, link, nxt)
                return
            if link.key in self.barricades:
                # Barrikade einschlagen: dauert und ist laut
                self._bar_break(link.key, a.id, "melee")
                a.busy_until = self.t + 1.2
                self._noise(a, a.room, 2, kind="barricade")
                return
            if self._trap(a, link) or self._alarm(a, link, nxt) or self._mine_trip(a, link):
                return
            nf = self.L.rooms[nxt].floor
            # einen Schritt in den neuen Raum hinein, nicht auf der Wandlinie stehen bleiben
            into = self.G.nearest_cell(nxt, (a.x, a.y)) if a.wp_switch == 2 else (a.x, a.y)
            ladder = self.G.ladder_end(a.room, nxt) if a.wp_switch == 2 else None
            if ladder:
                into = ladder[1]    # auf der Leiter bis zum anderen Ende, nicht zur nächsten Zelle
            cross = CROSS_COST.get(link.kind, 0.3) * 0.6
            if rp and a.wp_switch == 2:
                # Rampe: der Höhenunterschied wird auf der Rampe gelaufen, an der Tür selbst nur der Schritt
                # durch die Öffnung (kein Schweben an der Wand, keine doppelte Zeit). Nach draußen geht es
                # von der Tür auf das Rampenende und von dort die Rampe entlang.
                door_f = self.L.rooms[nxt if a.room == rp["room"] else a.room].floor
                if nxt == rp["room"]:
                    into = rp["door"]
                dur = max(cross, math.hypot(into[0] - a.x, into[1] - a.y) / TRANSIT_SPEED)
                a.busy_until = self.t + dur
                a.transit = (self.t, a.busy_until, (a.x, a.y, door_f), (into[0], into[1], door_f), nxt, link)
                a.arc, a.tz = None, door_f
                a.ramp = link.key if nxt == rp["room"] else None
                a.moving = True
                return
            gap = math.hypot(into[0] - a.x, into[1] - a.y)
            # mit vollem Sprintschritt plus Einstieg wäre man in einem Tick weiter als ein Mensch laufen kann:
            # dann zählt auch der kurze Einstieg als Hinübersteigen (kein Sprung im Replay)
            room_left = SPEED["sprint"] * 1.15 * DT + 0.1 - math.hypot(a.x - x0, a.y - y0)
            if a.wp_switch == 2 and (gap > min(0.8, max(0.05, room_left)) or nf != a.floor or link.kind == "window"):
                # der Einstieg liegt nicht direkt hier (Leiter, Abseilen, Geländestufe): hinübersteigen.
                # Bis man drüben ankommt, ist man noch im alten Raum (am Seil hängt man draußen).
                dur = cross
                if self.L.rappel(link):
                    # Abseilen: dauert und ist zu hören (Seil, Fenster)
                    dur += 3.5
                    for e in self.enemies(a):
                        if e.room in self.L.hops(nxt, 1):
                            e.heard.append(EnemyInfo(a.id, nxt, self.t, "heard", kind="rappel"))
                dur = max(dur, gap / TRANSIT_SPEED + abs(nf - a.floor) * TRANSIT_FLOOR)
                if link.kind == "ladder" and (a.down or any(self.agents[c].alive for c in a.contacts)):
                    # niemand steigt auf die Leiter, während er einen Gegner vor sich hat (wehrlos) oder am Boden liegt
                    a.moving = False
                    return
                if link.kind == "ladder":
                    # Klettern: Dauer aus der Höhe, Waffe weg, für Gegner in der Nähe zu hören
                    up = nf > a.floor
                    dz = abs(nf - a.floor) * FLOOR_H
                    dur = max(dur, 2 * CLIMB_ON + dz / (CLIMB_UP if up else CLIMB_DOWN))
                    self._noise(a, a.room, 1, kind="climb")
                    self.events.append({"t": round(self.t, 2), "type": "climb", "by": a.id, "dir": "up" if up else "down",
                                        "link": [link.a, link.b], "t1": round(self.t + dur, 2)})
                a.busy_until = self.t + dur
                a.transit = (self.t, a.busy_until, (a.x, a.y, a.floor), (into[0], into[1], nf), nxt, link)
                a.arc, a.tz = None, a.floor
                if link.kind == "window":
                    # durchs Fenster: vor der Wand hoch auf Brüstungshöhe (am Seil oder als Schwung), hinüber,
                    # drinnen hinunter. Nicht schräg durch Brüstung und Decke.
                    ins = [self.L.rooms[r].floor for r in (a.room, nxt) if not self.L.rooms[r].outside]
                    fs = max(ins) if ins else max(a.floor, nf)
                    zs = fs + WIN_SILL / FLOOR_H
                    qa, qb = self._window_cross(a, link, fs, into)
                    la = math.hypot(abs(zs - a.floor) * FLOOR_H, math.dist(qa, (a.x, a.y)))
                    lb = math.dist(qa, qb)
                    lc = math.hypot(abs(zs - nf) * FLOOR_H, math.dist(qb, into))
                    a.arc = (zs, la / (la + lb + lc), (la + lb) / (la + lb + lc), qa, qb)
                a.moving = True
                return
            self._enter(a, nxt, link, into, cross)
        a.wp.pop(0)
        a.moving = True
        if len(a.wp) <= 1:
            a.stair = None
        if not a.wp:
            a.wp_room = None
        elif calm and self.t >= a.busy_until and self.rng.random() < CORNER_PAUSE:
            a.pause_until = self.t + DT * self.rng.choice((1, 2, 2, 3))      # an der Ecke kurz schauen
        elif self.t >= a.busy_until:
            # Wegpunkt erreicht kostet keinen Tick: gleich weiter zum nächsten (sonst stockt der Lauf an jedem Punkt)
            # aber nur mit dem Rest des Schritts, sonst wäre man an jedem Wegpunkt doppelt so schnell
            rest = speed - math.hypot(a.x - x0, a.y - y0)
            if rest > 0.05:
                self._walk(a, a.wp[0][0], a.wp[0][1], rest,
                           direct=(a.wp_switch == 3 and len(a.wp) in (2, 3)) or self._ramp_on(a) is not None)

    def climbing(self, a: Agent) -> bool:
        """Hängt a gerade an einer Leiter?"""
        return bool(a.transit) and a.transit[5] is not None and a.transit[5].kind == "ladder"

    def _enter(self, a: Agent, nxt: str, link, into, busy: float):
        """Raumwechsel: ab jetzt steht der Agent im neuen Raum."""
        a.prev_room = a.room
        a.room, a.floor = nxt, self.L.rooms[nxt].floor
        a.x, a.y = into
        a.route_key = None
        a.busy_until = self.t + busy
        if a.team == "attack" and link.key in self.wires:
            # Stacheldraht: bremst und macht Lärm
            a.busy_until += 1.5
            self._noise(a, nxt, 2, 0.7, kind="wire")
        if a.team == "attack" and self.defuser_room == nxt and not a.down:
            a.has_defuser, self.defuser_room = True, None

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
        if entered and not self.L.rooms[a.room].outside and self.rng.random() < 0.3 + 0.6 * skill:
            # Ecken checken: beim Reinkommen kurz in die Raumteile neben der Laufrichtung schauen,
            # die man sonst im Rücken ließe
            for q in self._probes(a.room):
                off = abs((math.atan2(q[1] - a.y, q[0] - a.x) - heading + math.pi) % (2 * math.pi) - math.pi)
                if math.hypot(q[0] - a.x, q[1] - a.y) > 1.5 and math.radians(FOV_FULL) < off < 2.4:
                    cands.append(q)
        if not cands:
            return None
        a.look_pt = self.rng.choice(cands)
        a.look_until = self.t + self.rng.uniform(0.5, 1.1)
        return a.look_pt

    def _ahead(self, a: Agent, px: float, py: float) -> tuple:
        """Punkt, auf den der Agent als Nächstes zuläuft (nächster Wegpunkt, der nicht schon erreicht ist).
        Menschen drehen den Blick zuerst und laufen dann dorthin; der Blick hinkt der Bewegung nicht hinterher.
        Schaut so weit voraus, wie der Agent im nächsten Tick kommt (der Weg entlang, auch um die Ecke): sonst
        zeigte der Blick an jeder Ecke noch auf den alten Wegpunkt, während er schon seitlich weiterläuft."""
        lead = max(0.6, math.hypot(a.x - px, a.y - py) * 1.2)
        pts = [q for q in list(a.route or ()) + list(a.wp or ())]
        cx, cy, left = a.x, a.y, lead
        for q in pts:
            d = math.hypot(q[0] - cx, q[1] - cy)
            if d >= left:
                u = left / d
                return cx + (q[0] - cx) * u, cy + (q[1] - cy) * u
            if d > 1e-6:
                cx, cy, left = q[0], q[1], left - d
        if pts and math.hypot(cx - a.x, cy - a.y) > 0.6:
            return cx, cy
        return a.x + (a.x - px), a.y + (a.y - py)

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
        if a.transit and a.alive:
            # die Höhe gehört zur Position desselben Ticks (am Fenster sonst schon im Abstieg, während man
            # im Grundriss noch in der Öffnung ist)
            return round(a.tz if a.tz is not None else self._transit_at(a)[2], 2)
        on = self._ramp_on(a)
        if on is not None:
            return on[1]
        st = a.stair
        # nur auf dem Lauf selbst (zwischen unterem und oberem Ende), nicht schon auf dem Weg dorthin:
        # sonst schwebte ein Bot, der hinter dem Treppenende steht, eine Etage zu hoch
        if not st or not a.alive or not (a.wp_switch == 3 and len(a.wp) in (2, 3)):
            return self._stand_z(a)
        if not self._on_stair(a):
            return self._stand_z(a)     # von der Treppe weggegangen (z. B. ins Gefecht): steht auf seiner Etage
        (x0, y0, f0), (x1, y1, f1) = st
        L2 = (x1 - x0) ** 2 + (y1 - y0) ** 2 or 1.0
        u = max(0.0, min(1.0, ((a.x - x0) * (x1 - x0) + (a.y - y0) * (y1 - y0)) / L2))
        return round(f0 + (f1 - f0) * u, 2)

    def _stand_z(self, a: Agent):
        """Standhöhe abseits von Treppe, Rampe und Übergang (in Etagen): auf den ersten Stufen einer Treppe,
        die man von der Seite betreten hat, die Stufenhöhe; draußen die Höhe des Geländes (Terrassen,
        Böschung zur Einfahrt), sonst die Etage."""
        for ax, ay, ux, uy, run, rise in self.G.stair_feet.get(a.room, ()):
            x, y = a.x - ax, a.y - ay
            sv, lat = x * ux + y * uy, -x * uy + y * ux
            if 0.0 <= sv <= run and abs(lat) <= Builder.STAIR_W / 2 and rise * sv / run <= Builder.STEP_OVER:
                return round(a.floor + rise * sv / run / FLOOR_H, 2)
        if a.floor <= 0 and self.L.rooms[a.room].outside:
            z = self.G.ground.get((math.floor(a.x / 0.5), math.floor(a.y / 0.5)))
            if z is not None and abs(z - a.floor * FLOOR_H) <= 1.2:
                return round(z / FLOOR_H, 3)
        return a.floor

    def _transit_at(self, a: Agent) -> tuple:
        """Wo man auf dem Übergang gerade ist: (x, y, Höhe in Etagen). Gerade Linie, am Fenster in drei
        Stücken (vor der Wand hoch auf Brüstungshöhe, gerade durch die Öffnung, drinnen hinunter)."""
        t0, t1, p0, p1 = a.transit[:4]
        u = min(1.0, max(0.0, (self.t - t0) / max(t1 - t0, DT)))
        if a.arc is None:
            return p0[0] + (p1[0] - p0[0]) * u, p0[1] + (p1[1] - p0[1]) * u, p0[2] + (p1[2] - p0[2]) * u
        zs, ua, ub, qa, qb = a.arc
        if u < ua:
            v = u / ua
            return p0[0] + (qa[0] - p0[0]) * v, p0[1] + (qa[1] - p0[1]) * v, p0[2] + (zs - p0[2]) * v
        if u < ub:
            v = (u - ua) / (ub - ua)
            return qa[0] + (qb[0] - qa[0]) * v, qa[1] + (qb[1] - qa[1]) * v, zs
        v = (u - ub) / max(1.0 - ub, 1e-9)
        return qb[0] + (p1[0] - qb[0]) * v, qb[1] + (p1[1] - qb[1]) * v, zs + (p1[2] - zs) * v

    def _window_stand(self, a: Agent, link, nxt: str, pt) -> tuple:
        """Am Fenster bleibt man vor der Brüstung stehen (und hängt am Seil vor der Wand), nicht in der Wand.
        Welche Seite die eigene ist, sagt die Zelle dort: sie gehört nicht zum Raum hinter dem Fenster."""
        p = self.G.portals.get(link.key) or self.G.portals.get(tuple(sorted(link.key[:2]))) or {}
        if p.get("orient") not in ("v", "h"):
            c = self.G.nearest_cell(a.room, pt)
            d = math.hypot(c[0] - pt[0], c[1] - pt[1]) or 1.0
            return (pt[0] + (c[0] - pt[0]) / d * WIN_STAND, pt[1] + (c[1] - pt[1]) / d * WIN_STAND)
        nx, ny = (1.0, 0.0) if p["orient"] == "v" else (0.0, 1.0)
        cands = [(pt[0] + sg * nx * WIN_STAND, pt[1] + sg * ny * WIN_STAND) for sg in (1.0, -1.0)]
        cell = lambda q: ((math.floor(q[0] / 0.5) + 0.5) * 0.5, (math.floor(q[1] / 0.5) + 0.5) * 0.5)
        far, own = self.G.area.get(nxt, ()), self.G.area.get(a.room, ())
        return min(cands, key=lambda q: (cell(q) in far, cell(q) not in own, math.dist(q, (a.x, a.y))))

    def _window_cross(self, a: Agent, link, floor: int, into) -> tuple:
        """Die zwei Punkte, zwischen denen man gerade durch die Fensteröffnung steigt: vor und hinter der
        Wand, seitlich innerhalb der Öffnung (auch wenn der freie Platz drinnen schräg daneben liegt)."""
        p = self.G.portals.get(link.key) or self.G.portals.get(tuple(sorted(link.key[:2]))) or {}
        if p.get("orient") not in ("v", "h"):
            return (a.x, a.y), into
        k = 0 if p["orient"] == "v" else 1         # Achse quer zur Wand
        wall, mid, half = p["x" if k == 0 else "y"], p["y" if k == 0 else "x"], 0.85
        for x0, y0, x1, y1, *_ in self.G.sills.get(floor, ()):
            lo, hi = ((y0, y1) if k == 0 else (x0, x1))
            if abs((x0 if k == 0 else y0) - wall) < 0.05 and lo - 0.05 <= mid <= hi + 0.05:
                mid, half = (lo + hi) / 2, (hi - lo) / 2
                break
        here = (a.x, a.y)
        side = 1.0 if here[k] >= wall else -1.0
        lat = mid + max(-(half - 0.35), min(half - 0.35, here[1 - k] - mid)) if half > 0.35 else mid
        out = wall + side * max(0.35, abs(here[k] - wall))
        qa = (out, lat) if k == 0 else (lat, out)
        qb = (wall - side * 0.35, lat) if k == 0 else (lat, wall - side * 0.35)
        return qa, qb

    def _off_walls(self, a: Agent):
        """Niemand steht in der Wand: nach jeder Bewegung den Körper von Wänden und Brüstungen abrücken
        (nicht auf Treppe, Rampe, Leiter oder im Übergang: die liegen an oder in der Wandlinie)."""
        if not a.alive or a.transit or self._ramp_on(a) is not None:
            return
        if a.stair and a.wp_switch == 3 and len(a.wp) in (2, 3):
            return
        a.x, a.y = self.G.wall_push(a.room, a.x, a.y, self.destroyed)

    def _ramp_on(self, a: Agent):
        """Steht a auf einer Rampe? Dann (Verbindung, Höhe dort in Etagen), sonst None. Die abgesenkte
        Einfahrt gilt für jeden, der dort steht (der Boden ist die Rampe); auf der Rampe zu einer höheren
        Tür steht nur, wer sie gerade benutzt, alle anderen gehen darunter durch. Nur ihr flaches Ende
        (bis Stufenhöhe) überquert jeder obenauf statt durch die Platte."""
        if not self.G.ramps or not a.alive:
            return None
        for key, rp in self.G.ramps.items():
            if a.room != rp["room"]:
                continue
            raised = rp["z_door"] > rp["z_outer"]
            (ox, oy), (dx, dy) = rp["outer"], rp["door"]
            L2 = (dx - ox) ** 2 + (dy - oy) ** 2 or 1.0
            u = ((a.x - ox) * (dx - ox) + (a.y - oy) * (dy - oy)) / L2
            lat = abs((a.x - ox) * (dy - oy) - (a.y - oy) * (dx - ox)) / math.sqrt(L2)
            # die Brücke ist so breit wie ihre Platte, der Graben der Einfahrt etwas breiter
            if -0.02 <= u <= 1.05 and lat <= rp["w"] / 2 + (0.0 if raised else 0.15):
                u = min(1.0, max(0.0, u))
                z = rp["z_outer"] + (rp["z_door"] - rp["z_outer"]) * u
                if raised and a.ramp != key and z - rp["z_outer"] > Builder.STEP_OVER:
                    continue        # hier geht man unter der Rampe durch
                return key, round(z / FLOOR_H, 2)
        return None

    def _ramp_high(self, a: Agent):
        """Die Rampe, auf der a mehr als eine Stufe über bzw. unter dem Gelände steht (sonst None)."""
        on = self._ramp_on(a)
        if on is None or abs(on[1] * FLOOR_H - self.G.ramps[on[0]]["z_outer"]) <= Builder.STEP_OVER:
            return None
        return on[0]

    def _ramp_keep(self, a: Agent, high):
        """Nach der Bewegung: von der Rampe geht niemand seitlich hinunter (1 bis 3,5 m Kante) und niemand
        steigt von der Seite auf. Wer oben auf ihr stand, bleibt auf ihrer Platte und verlässt sie nur am
        freien Ende oder durch die Tür. Wer sie verlassen hat, benutzt sie nicht mehr: der Weg zur Tür führt
        dann wieder über ihr freies Ende."""
        if not a.alive or a.transit:
            return
        if high is not None and a.room == self.G.ramps[high]["room"]:
            rp = self.G.ramps[high]
            (ox, oy), (dx, dy) = rp["outer"], rp["door"]
            n = math.hypot(dx - ox, dy - oy) or 1.0
            ux, uy = (dx - ox) / n, (dy - oy) / n
            sv = (a.x - ox) * ux + (a.y - oy) * uy
            lat = -(a.x - ox) * uy + (a.y - oy) * ux
            half = rp["w"] / 2 - 0.05
            if abs(lat) > half or sv > n:
                sv, lat = min(sv, n), max(-half, min(half, lat))
                a.x, a.y = ox + ux * sv - uy * lat, oy + uy * sv + ux * lat
        if a.ramp is not None and self._ramp_on(a) is None:
            key, a.ramp = a.ramp, None
            rp = self.G.ramps[key]
            if a.room == rp["room"] and a.wp and a.wp_room in key and a.wp_room != a.room \
                    and len(a.wp) == a.wp_switch and a.wp[0] != rp["outer"]:
                a.wp.insert(0, rp["outer"])

    def _on_stair(self, a: Agent) -> bool:
        """Steht der Agent wirklich auf dem Treppenlauf (zwischen den Enden, nicht daneben)?"""
        (x0, y0, _), (x1, y1, _) = a.stair
        L2 = (x1 - x0) ** 2 + (y1 - y0) ** 2 or 1.0
        u = ((a.x - x0) * (x1 - x0) + (a.y - y0) * (y1 - y0)) / L2
        off = abs((a.x - x0) * (y1 - y0) - (a.y - y0) * (x1 - x0)) / math.sqrt(L2)
        return -0.1 <= u <= 1.1 and off <= 1.0

    def _jitter(self, a: Agent):
        """Kleine Körperbewegung beim Stehen, aber nie in die Wand hinein."""
        nx, ny = a.x + self.rng.gauss(0, 0.03), a.y + self.rng.gauss(0, 0.03)
        if self.G.inside_inner(a.room, nx, ny) or not self.G.inside_inner(a.room, a.x, a.y) \
                and self.G.inside(a.room, nx, ny):
            a.x, a.y = nx, ny

    def _walk(self, a: Agent, tx: float, ty: float, step: float, direct: bool = False) -> bool:
        """Einen Schritt Richtung (tx, ty) gehen. Innerhalb des Raums wird um Wände herum
        gelaufen (Zellen-Weg), nie geradeaus durch eine Wand. True = angekommen."""
        step = min(step, (a.vel + ACCEL * DT) * DT)      # anlaufen statt aus dem Stand sofort Höchsttempo
        if a.fight_cap is not None:
            step = min(step, a.fight_cap * DT)
        if direct:
            pts = [(tx, ty)]
        else:
            key = (a.room, round(tx, 2), round(ty, 2))
            if a.route_key != key:
                a.route = self.G.route(a.room, (a.x, a.y), (tx, ty))
                a.route_key = key
            pts = a.route
        if step > SIDE_SPEED * DT and pts:
            # Sprinten geht nur vorwärts: liegt der nächste Punkt weit neben dem Blick (neues Ziel, Ecke,
            # Gegner im Blick), wird erst gedreht und so lange höchstens SIDE_SPEED gelaufen
            q = next((q for q in pts if math.hypot(q[0] - a.x, q[1] - a.y) > 0.3), pts[-1])
            off = abs((math.atan2(q[1] - a.y, q[0] - a.x) - a.yaw + math.pi) % (2 * math.pi) - math.pi)
            if off > SIDE_OFF:
                step = SIDE_SPEED * DT
        while True:
            # Zwischenpunkt schon 0,3 m vorher abhaken, aber nur, wenn es von hier aus frei weitergeht:
            # sonst schneidet man die Ecke und streift die Wand oder die Kante eines Treppenlochs
            while len(pts) > 1 and math.hypot(pts[0][0] - a.x, pts[0][1] - a.y) <= 0.3 \
                    and self.G._clear_body((a.x, a.y), pts[1], a.room):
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
            if not direct:
                # Möbelkante gestreift (der letzte Abschnitt zu einem Punkt neben einem Möbel): herausschieben
                for x0, y0, x1, y1 in self.G.prop_rects.get(a.room, ()):
                    if x0 < a.x < x1 and y0 < a.y < y1:
                        dx, dy = min(a.x - x0, x1 - a.x), min(a.y - y0, y1 - a.y)
                        if dx <= dy:
                            a.x = x0 - 0.01 if a.x - x0 < x1 - a.x else x1 + 0.01
                        else:
                            a.y = y0 - 0.01 if a.y - y0 < y1 - a.y else y1 + 0.01
            a.moving = True
            return False

    def _barricade(self, defs):
        """Jeder Verteidiger hat 2 Barrikaden. Gute Teams verbarrikadieren die Türen und Fenster
        der Site zuerst, schwache vergessen welche. Gibt die geplanten Barrikaden zurück; gebaut
        werden sie in der Vorbereitungsphase von Hand."""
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
        return [(key, seg) for _, key, seg in cands[: 2 * len(defs)] if self.rng.random() < 0.55 + 0.45 * skill]

    def _try_breach(self, a: Agent, link, nxt: str):
        if a.team != "attack" or link.kind not in ("soft_wall", "hatch"):
            return
        if link.key not in self.reinforced:
            a.breaching = link.key
            a.breach_how = "melee"
            if a.gadgets.get("breach"):
                a.breach_how = "charge"
                # Sprengladung: schneller und gefährlich für Gegner direkt dahinter
                a.gadgets["breach"] -= 1
                a.gadget_hand = "breach"
                a.busy_until = self.t + 1.5
                self._noise(a, a.room, 1, kind="breach")      # Ansetzen und Piepen hört man nebenan
                self.events.append({"t": self.t, "type": "gadget", "by": a.id, "gadget": "breach",
                                    "room": nxt, "target": list(link.key)})
            else:
                a.busy_until = self.t + 3.0
        elif a.gadgets.get("hard_breach") and self._device_at(link.key, ("jammer", "shock")):
            # Abwehr hinter der Wand: am Störsender zündet die Ladung nicht (man nimmt sie wieder mit),
            # der Strom zerstört sie und beißt. Das Team weiß danach, dass diese Wand so nicht aufgeht.
            dev = self._device_at(link.key, ("jammer", "shock"))
            self.dev_known.add(dev["id"])
            a.gadget_hand = "hard_breach"
            a.busy_until = self.t + 2.0
            self._noise(a, a.room, 1, kind="breach")
            if dev["type"] == "shock":
                a.gadgets["hard_breach"] -= 1
                a.hp = max(1, a.hp - SHOCK_DMG)
            self.events.append({"t": self.t, "type": "breach_denied", "by": a.id, "wall": list(link.key),
                                "how": dev["type"], "device": dev["id"]})
        elif a.gadgets.get("hard_breach"):
            a.gadgets["hard_breach"] -= 1
            a.gadget_hand = "hard_breach"
            a.breaching = link.key
            a.breach_how = "hard"
            a.busy_until = self.t + 3.5
            self._noise(a, a.room, 2, kind="breach")          # das Durchbrennen ist laut, lange bevor die Wand offen ist
            self.events.append({"t": self.t, "type": "gadget", "by": a.id, "gadget": "hard_breach",
                                "room": nxt, "target": list(link.key)})

    def _breach_blast(self, a: Agent, key, at):
        """Die Ladung geht hoch: wer auf der anderen Seite nah an der Öffnung steht, wird verletzt
        (auch Mitspieler). Der Zünder selbst steht seitlich in Deckung. Schaden nach Abstand [S]."""
        link = self.L.links[key]
        far = self.L.other(link, a.room)
        top, reach = (BREACH_DMG, BREACH_REACH) if a.breach_how == "charge" else (HARD_DMG, HARD_REACH)
        for g in self.agents:
            if not g.alive or g is a or g.room != far:
                continue
            d = math.hypot(g.x - at[0], g.y - at[1]) if at else self.rng.uniform(0.5, 6.0)
            if d >= reach:
                continue
            g.hp -= int(top * (1 - d / reach))
            g.damaged_by = a.id if g.team != a.team else None
            if g.hp <= 0:
                self._kill(a, g, False, weapon="breach")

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
            # ohne gelernten Blick: seitlich am Winkel entlang (Strafen), kaum rückwärts (Menschen: 7 % rückwärts)
            e = abs(math.degrees(off) - (abs(look) if look is not None else self.rng.uniform(40.0, 95.0)))
            if e < err:
                best, err = c, e
        return best

    def _drift(self, a: Agent, cover: str | None = None, v: float | None = None, look: float | None = None):
        """Am Ort: Platz im Raum bzw. hinter der Deckung einnehmen und kleine Bewegungen machen.
        v = Tempo aus dem Bewegungsnetz (m/s): 0 heißt wirklich still stehen, sonst bewegt sich der Bot in
        diesem Tempo ein Stück (Winkel wechseln). Ohne v: festes Gehtempo und ständiges leichtes Zappeln."""
        if a.down:
            return
        if self._ramp_high(a) is not None:
            a.cover = None      # oben auf der Rampe: stehen bleiben, nicht zu einem Platz daneben laufen
            return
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
                if self.t < a.shift_until:
                    # neuer Winkel: kurz neben die Deckung treten statt auf der Stelle zu drehen
                    nx, ny = self._micro_spot(a, (tx, ty), TAP_SPEED, None, 1.2)
                    self._walk(a, nx, ny, TAP_SPEED * DT)
                elif v is None:
                    if not a.still:
                        self._jitter(a)
                elif v >= 0.15 and not a.still:
                    # das Netz will Bewegung: kurz neben die Deckung (rausschauen), danach wieder dahinter
                    nx, ny = self._micro_spot(a, (tx, ty), v, look, 1.2)
                    self._walk(a, nx, ny, v * DT)
        elif getattr(a.brain, "pushing", False) and r.outside:
            # im Execute am eigenen Eingang nur kurz anhalten (Flash platzen lassen, Trade-Abstand, lauschen),
            # nicht zurück zu einem Platz draußen am Gebäude laufen
            a.cover = None
            a.hold_spot, a.hold_room = (a.x, a.y), a.room
        elif a.still and self.t >= a.shift_until and not (a.team == "attack" and r.outside and not a.at_spawn and (
                a.hold_room != a.room or a.hold_spot is None or self.t >= a.next_reposition
                or math.hypot(a.hold_spot[0] - a.x, a.hold_spot[1] - a.y) > 2.0)):
            # (Angreifer, die draußen noch nicht an ihrem Platz am Gebäude sind, laufen erst dorthin)
            # bewusst stillstehen: genau hier bleiben, kein Korrekturschritt, kein Wackeln (lautlos)
            a.cover = None
            if a.hold_room != a.room or a.hold_home is None:
                a.hold_home = (a.x, a.y)
            a.hold_spot, a.hold_room = (a.x, a.y), a.room
            if not (a.team == "attack" and r.outside and not a.at_spawn):
                a.next_reposition = max(a.next_reposition, self.t + 2.0)
            a.next_micro = max(a.next_micro, self.t + 2.0)
        else:
            a.cover = None
            # eigener Platz im Raum; gute Spieler wechseln öfter den Winkel
            # mit Bewegungsnetz (v) gibt es keinen Zeitplan fürs Umstellen: wann und wie viel sich der Bot am
            # Ort bewegt, kommt aus dem Netz (unten); ohne Netz alle paar Sekunden ein neuer Platz
            # Angreifer am Gebäude bleiben beim Drohnen nicht minutenlang auf einem Fleck: alle paar Sekunden ein
            # anderer Platz draußen (echte Runden: Angreifer stehen nur 34 % der Zeit)
            roam_out = a.team == "attack" and r.outside and not a.at_spawn and self.t >= a.next_reposition
            if a.hold_room != a.room or a.hold_spot is None or (v is None and self.t >= a.next_reposition) or roam_out:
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
                # Abstand halten: nicht direkt neben einen Mitspieler stellen (echte Runden: der nächste
                # Mitspieler ist im Median ~9,5 m weg, unter 5 m nur in 20 bis 28 % der Zeit)
                mates = [(m.x, m.y) for m in self.mates(a) if m.alive and m.room == a.room]
                if mates:
                    cands = cands + [self.G.spot(a.room, self.rng) for _ in range(4)] if not a.at_spawn and len(
                        cands) > 1 else cands
                    free = [c for c in cands if min(math.dist(c, m) for m in mates) >= MATE_GAP]
                    cands = free or [max(cands, key=lambda c: min(math.dist(c, m) for m in mates))]
                watch = a.face if a.face in self.L.rooms and a.face != a.room else None
                if watch and not r.outside and not a.at_spawn and self.L.link(a.room, watch):
                    # Winkel mit Abstand halten: nicht direkt an den Durchgang, den man bewacht, sondern tiefer
                    # im Raum (Menschen: Kill-Entfernung im Median ~9 m, unter 5 m nur 16 %)
                    door = self.G.waypoints(a.room, watch)[0]
                    if math.dist((a.x, a.y), door) < HOLD_DEEP:
                        cands = cands + [self.G.spot(a.room, self.rng) for _ in range(6)]
                    deep = [c for c in cands if math.dist(c, door) >= HOLD_DEEP]
                    if deep and self.rng.random() < 0.5 + 0.4 * skill:
                        cands = deep
                a.hold_spot = self._covered_spot(a.room, avoid, cands)
                a.hold_home = a.hold_spot
                a.next_reposition = self.t + (self.rng.uniform(OUT_MOVE[0], OUT_MOVE[1]) if a.team == "attack" and r.outside
                                              and not a.at_spawn else self.rng.uniform(4, 10) * (1.6 - skill))
            elif v is None and self.t >= a.next_micro:
                # Mikrobewegung beim Halten: alle 2-6 s ein kleiner Schritt (Recherche §8)
                a.next_micro = self.t + self.rng.uniform(2, 6)
                hx, hy = a.hold_spot
                nx, ny = hx + self.rng.uniform(-0.8, 0.8), hy + self.rng.uniform(-0.8, 0.8)
                if self.G.inside_inner(a.room, nx, ny):
                    a.hold_spot = (nx, ny)
            if self.t < a.shift_until and math.hypot(a.hold_spot[0] - a.x, a.hold_spot[1] - a.y) <= 0.3:
                # neuer Winkel: mit einem kleinen Schritt zur Seite einnehmen statt auf der Stelle zu drehen
                a.hold_spot = self._micro_spot(a, a.hold_home or a.hold_spot, TAP_SPEED, None, 2.0)
                a.pause_until = min(a.pause_until, self.t)
            tx, ty = a.hold_spot
            d = math.hypot(tx - a.x, ty - a.y)
            if self.t < a.shift_until and 0.3 < d <= 2.0 and (v is None or v < 0.15):
                self._walk(a, tx, ty, TAP_SPEED * DT)
            elif v is None:
                if d > 0.3:
                    self._walk(a, tx, ty, SPEED["walk"] * DT)
                else:
                    self._jitter(a)
            elif d > 2.0:
                a.relocating = True
                # Platz zügig einnehmen (zielgerichteter Weg); Angreifer draußen rennen zum Gebäude
                # (echte Runden: in den ersten 30 s rennen sie 29 % der Zeit)
                run = a.team == "attack" and r.outside and not a.at_spawn and d > 4.0
                self._walk(a, tx, ty, (SPEED["sprint"] * BUILDS[a.build].speed if run else max(v, 2.6)) * DT)
            elif v >= 0.15:
                if d <= 0.3:
                    # das Netz will Bewegung: ein Stück neben dem Platz einen neuen Winkel nehmen
                    tx, ty = a.hold_spot = self._micro_spot(a, a.hold_home or a.hold_spot, v, look, 2.5)
                # kleine Bewegungen sind kurze Schritte mit Pausen (im Mittel bleibt das Tempo v), kein Kriechen
                if self.t >= a.pause_until:
                    self._walk(a, tx, ty, max(v, TAP_SPEED) * DT)
                    if v < TAP_SPEED and self.rng.random() < 1.0 - 0.6 * v / TAP_SPEED:
                        a.pause_until = self.t + DT * max(1, round(self.rng.uniform(0.6, 1.6) * (TAP_SPEED / v - 1.0)))
        if a.team == "attack" and self.defuser_room == a.room and not a.has_defuser and not a.down:
            a.has_defuser, self.defuser_room = True, None

    def _combat(self, alive, actions):
        """Gefechte auf einer feinen Zeitachse: Jeder Schuss hat seinen eigenen Zeitpunkt (Reaktionszeit
        und Feuerrate auf die Millisekunde, nicht auf den Tick gerundet) und seinen eigenen Einschlagpunkt
        aus dem Zielmodell (r6sim/aim.py: Fadenkreuz, Rückstoß, Trefferzonen). Wer zuerst trifft, gewinnt
        das Duell; ein Trade gelingt nur, wenn die eigene Kugel schon unterwegs war (TRADE_WINDOW)."""
        end = self.t + DT
        items: list[tuple] = []     # (Zeit, lfd. Nr., Art, ...)
        for a in alive:
            if not a.alive or a.down:
                continue
            act = actions[a.id]
            mid = act.melee
            if mid is not None and mid in a.contacts and a.reviving is None and self.agents[mid].alive \
                    and not self.climbing(a) \
                    and math.dist((a.x, a.y), (self.agents[mid].x, self.agents[mid].y)) <= MELEE_RANGE:
                # Nahkampf: geht auch mit leerem Magazin oder mitten im Nachladen; wer zuschlägt, schießt nicht
                if a.melee_at is None or a.melee_at[0] != mid:
                    a.melee_at = (mid, max(a.contacts[mid]["react"], self.t) + MELEE_TIME)
                if a.melee_at[1] < end:
                    items.append((a.melee_at[1], len(items), "melee", a, self.agents[mid]))
                    a.melee_at = None
                continue
            a.melee_at = None
            tid = act.engage
            c = a.contacts.get(tid) if tid is not None else None
            if not c or a.reload_until is not None or a.reviving is not None or self.climbing(a):
                continue        # auf der Leiter: beide Hände an den Sprossen, kein Schuss
            first = max(c["react"], a.fire_ready, self.t)
            if first >= end:
                continue
            gun = a.gun()
            if a.ammo[a.hand] <= 0:
                self._reload(a)       # leer geschossen: lädt von selbst nach (oder die KI wechselt zur Pistole)
                continue
            gap = 60.0 / gun.rpm
            t0 = max(first, a.next_shot)      # Feuerrate gilt auch über die Tickgrenze hinweg
            k = 0
            while t0 + k * gap < end and k < a.ammo[a.hand]:
                items.append((t0 + k * gap, len(items), "shot", a, self.agents[tid], c, gun, act))
                k += 1
            a.next_shot = t0 + k * gap
        dmg: list[tuple] = []
        self._wallbangs(alive, actions, dmg)
        for a, e, res, gun, dist, factor in dmg:
            items.append((self.t + DT / 2, len(items), "wallbang", a, e, res, gun, dist, factor))
        items.sort(key=lambda x: (x[0], x[1]))
        gone: dict[int, float] = {}     # in diesem Tick ausgeschaltet (tot oder am Boden): wann
        fired = {}
        for it in items:
            ts, a, e = it[0], it[3], it[4]
            if a.id in gone and ts > gone[a.id] + TRADE_WINDOW:
                continue              # der Schütze war da schon ausgeschaltet: dieser Schuss fällt nie
            if it[2] == "wallbang":
                if e.alive and e.id not in gone:
                    self._hit(a, e, it[5], it[6], it[7], it[8], False, ts, gone)
                continue
            if it[2] == "melee":
                if e.alive and e.id not in gone:
                    gone[e.id] = ts
                    e.damaged_by = a.id
                    self._kill(a, e, False, weapon="melee")      # ein Schlag genügt [P]
                    self._noise(a, a.room, 1, kind="melee")
                continue
            c, gun, act = it[5], it[6], it[7]
            a.ammo[a.hand] -= 1
            a.shots_total += 1
            c["shots"] += 1
            fired[a.id] = a
            if not e.alive or e.id in gone:
                continue              # Ziel liegt schon: der Rest der Salve geht drüber
            dist = math.dist((a.x, a.y), (e.x, e.y))
            p = a.brain.p
            pre = bool(a.holding and c["expected"])
            aim = c.get("aim")
            if aim is None:
                aim = c["aim"] = Aim(self.rng, p.accuracy, p.crosshair, pre, c.get("flick", 0.0),
                                     c.get("pitch_off", 0.0))
            zs = zones(e.stance, self._cover_h(e), e.lean)
            bias = {"head": 0.9, "body": BODY_AIM}.get(act.aim)
            if bias is None:
                bias = max(BODY_AIM, min(0.9, 1.3 * (p.crosshair - 0.25)))      # Gewohnheit nach Rang
            if pre:
                bias = min(0.95, bias + 0.1)      # vorgezielt steht das Fadenkreuz schon auf Kopfhöhe
            ax, az = aim_point(zs, bias)
            dx, dz = aim.fire(self.rng, ts, dist, p.accuracy, gun.recoil, 1.0, e.moving)
            m = 1.0
            if a.moving:
                m *= p.move_penalty ** -0.55
                if a._speed == "sprint":
                    m *= 2.2
            if self.t < a.blinded_until:
                m *= 5.0
            m *= {"crouch": 0.95, "prone": 0.9}.get(a.stance, 1.0)
            pad = SHOT_CONE * dist * 0.5 if gun.pellets > 1 else 0.0     # Schrot: die Garbe trifft breiter
            zone = hit_zone(zs, ax + dx * m, az + dz * m, pad)
            if zone is None:
                continue
            if zone == "head" and gun.pellets > 1 and dist > 5.0:
                zone = "torso"        # ein paar Schrotkugeln am Kopf töten auf Distanz nicht sofort
            self._hit(a, e, "hs" if zone == "head" else "hit", gun, dist, 1.0, zone == "legs", ts, gone)
        for a in fired.values():
            # Schüsse sind laut
            self._noise(a, a.room, self._shot_loud(a), skip_contacts=True, kind="shot")

    @staticmethod
    def _shot_loud(a: Agent) -> int:
        """Wie weit (in Räumen) ein Schuss zu hören ist: mit Schalldämpfer auf der Hauptwaffe nur halb so weit."""
        return SUPPRESSOR_LOUD if a.suppressed and a.hand == "primary" else 2

    def _hit(self, a: Agent, e: Agent, res: str, gun, dist: float, factor: float, limb: bool, ts: float,
             gone: dict):
        """Ein Treffer: Schaden nach Zone, Entfernung und durchschlagenen Flächen; am Boden oder tot."""
        if res == "hs":
            hit = e.hp + DOWN_OVERKILL
        else:
            hit = gun.damage * gun.falloff(dist) * factor
            if limb and gun.pellets == 1:
                hit *= LIMB_FACTOR
        e.hp -= int(round(hit))
        e.damaged_by = a.id
        if a.id not in e.contacts and not e.down:
            if self.G.los((e.x, e.y), e.room, e.floor, (a.x, a.y), a.room, a.floor,
                          self._open(), self._bars(), self.D,
                          EYE.get(e.stance, 1.6), EYE.get(a.stance, 1.6)):
                # getroffen: zum Schützen drehen (Trefferanzeige); von hinten kostet das Zeit
                turn = math.radians(self._off_axis(e, a.x, a.y)) / TURN_FLICK
                # mit Schalldämpfer gibt es keine Trefferrichtung: erst suchen, woher es kam
                lost = SUPPRESSOR_BLIND if a.suppressed and a.hand == "primary" else 0.0
                e.yaw = math.atan2(a.y - e.y, a.x - e.x)
                e.contacts[a.id] = {"react": ts + e.brain.human.reaction_time() + 0.1 + turn + lost,
                                    "shots": 0, "expected": False, "seen": self.t, "flick": turn * TURN_FLICK}
            elif not (a.suppressed and a.hand == "primary"):
                # getroffen ohne Sicht (Wallbang): nur Richtung/Raum, wie die Trefferanzeige
                e.heard.append(EnemyInfo(a.id, a.room, self.t, "hit"))
        if e.hp <= 0:
            gone[e.id] = ts
            # tödlicher Körpertreffer: beim ersten Mal geht man nur zu Boden (kein Kopfschuss,
            # kein massiver Überschaden, eigener Schütze egal)
            if res != "hs" and not e.down and not e.was_down and e.hp > -DOWN_OVERKILL \
                    and len(self.standing(e.team)) > 1:
                self._down(a, e)
            else:
                self._kill(a, e, res == "hs")
                if factor < 1.0 and self.events and self.events[-1]["type"] == "kill":
                    self.events[-1]["through"] = True      # durch Wand, Boden oder Barrikade

    def _wallbangs(self, alive, actions, dmg):
        """Ohne Sicht durch weiche Flächen schießen (Action.wallbang): die KI nennt, wo sie den Gegner
        vermutet. Die Kugeln fliegen wirklich dorthin: durch weiche Wände, Barrikaden, Luken, Böden
        und Decken, auch durch mehrere hintereinander, jede kostet Schaden je nach Material und Waffe.
        Harte und verstärkte Flächen halten alles auf. Getroffen wird nur, wer wirklich in der
        Schussbahn steht."""
        for a in alive:
            wb = actions[a.id].wallbang
            if not wb or not a.alive or a.down or actions[a.id].engage is not None or a.contacts \
                    or a.reload_until is not None or a.ammo[a.hand] <= 0 or self.t < a.fire_ready \
                    or self.t < a.busy_until or a.reviving is not None:
                continue
            room = wb.get("room")
            e = self.agents[wb["id"]] if 0 <= wb.get("id", -1) < len(self.agents) else None
            if e is None or e.team == a.team or room not in self.L.rooms or room == a.room:
                continue
            fl = self.L.rooms[room].floor
            sure = max(0.0, min(1.0, float(wb.get("sure", 0.4))))
            gun = a.gun()
            # Wo der Schütze hinzielt: steht der Gegner noch dort, liegt die Vermutung je nach Info
            # mehr oder weniger daneben; sonst irgendwo in den Raum
            if e.alive and e.room == room:
                sd = (0.25 + 1.2 * (1.0 - sure)) * (1.3 - 0.6 * a.brain.p.accuracy)
                aim = (e.x + self.rng.gauss(0, sd), e.y + self.rng.gauss(0, sd))
            else:
                aim = self.G.spot(room, self.rng)
            if math.dist((a.x, a.y), aim) > WALLBANG_RANGE:
                continue
            z1, z2 = EYE.get(a.stance, 1.6) - 0.15, 0.9
            surf = self.D.trace((a.x, a.y), a.floor, z1, aim, fl, z2, self.reinforced, self.destroyed,
                                self.barricades, PENETRATION.get(gun.klass, 2))
            direct = self.L.link(a.room, room)
            if surf is None or (not surf and not (direct and self.D.holes.get(direct.key))):
                continue          # harte Fläche im Weg, zu viele Wände, oder gar nichts dazwischen
                                  # (durch ein vorhandenes Loch in der Wand dazwischen geht es ungebremst)
            n = min((6 if sure > 0.7 else 4) + int(self.rng.random() * 6), a.ammo[a.hand])
            a.ammo[a.hand] -= n
            a.shots_total += n
            a.fire_ready = self.t + n * 60.0 / gun.rpm
            fz = fl * FLOOR_H
            self.events.append({"t": self.t, "type": "wallbang", "by": a.id, "target": e.id, "room": room, "n": n,
                                "x": round(a.x, 2), "y": round(a.y, 2), "z": round(a.floor * FLOOR_H + z1, 2),
                                "x2": round(aim[0], 2), "y2": round(aim[1], 2), "z2": round(fz + z2, 2),
                                "through": sorted(s.kind for s in surf)})
            self._pierce(a, surf, n)
            if e.alive and e.room == room:
                dist = math.dist((a.x, a.y), (e.x, e.y))
                body = WB_BODY * {"prone": 0.5, "crouch": 0.85}.get(e.stance, 1.0) * (0.6 if e.moving else 1.0)
                factor = pierce_factor(surf, gun.wall)
                spread = 0.12 + 0.02 * dist
                for _ in range(n):
                    bx, by = aim[0] + self.rng.gauss(0, spread), aim[1] + self.rng.gauss(0, spread)
                    if math.hypot(bx - e.x, by - e.y) < body:
                        hs = self.rng.random() < WB_HEAD and e.stance != "prone"
                        dmg.append((a, e, "hs" if hs else "body", gun, dist, factor))
            self._noise(a, a.room, self._shot_loud(a), kind="shot")

    def _kill(self, killer: Agent, victim: Agent, hs: bool, weapon: str = "gun"):
        if not victim.alive:
            return
        self._fall(victim, dead=True)
        victim.alive, victim.hp, victim._died_at = False, 0, self.t
        if self.first_contact is None:
            self.first_contact = round(self.t, 2)
        victim.down = False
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
        atk, dfn = self.standing("attack"), self.standing("defend")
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
                      "loadouts": {a.id: {"weapon": a.weapon, "weapon_name": WEAPONS[a.weapon].name,
                                          "secondary": "pistol", "build": a.build, "max_hp": a.max_hp,
                                          "suppressed": a.suppressed,
                                          "gadgets": dict(self._loadout(a.team, a.slot, a.brain.pers))}
                                   for a in self.agents},
                      "strats": {t: next(a.brain.strat for a in self.agents if a.team == t)
                                 for t in ("attack", "defend")},
                      "props": [vars(p) for p in self.L.props.values()],
                      "drone_holes": [list(k) for k in sorted(self.L.drone_holes)],
                      "cameras": [{k: c[k] for k in ("id", "room", "x", "y", "floor", "armored")} for c in self.cams],
                      # Vorbereitungsphase: t von -45 bis 0; agents = [id, x, y, z, Raum, Tätigkeit] der Verteidiger
                      "prep": {"duration": PREP_TIME, "frames": self.prep_frames},
                      "frames": self.frames, "events": self.events}
        return RoundResult(winner, reason, round(self.t, 2), self.site["name"], self.planted, self.kills,
                           [(a.id, a.team, self.ranks[a.team], a.kills, a.alive) for a in self.agents],
                           replay, plant_possible=self.plant_possible, plant_tried=self.plant_tried,
                           first_contact=self.first_contact, look_stats=self.look_stats)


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
