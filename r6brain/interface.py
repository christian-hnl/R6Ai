"""Schnittstelle zwischen Engine und KI.

Die Engine füllt pro Tick eine Observation pro Bot und führt die Action aus.
Das ist der einzige Vertrag; alles andere in r6brain ist Engine-unabhängig.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class AgentView:
    id: int
    room: str
    hp: int
    alive: bool = True
    moving: bool = False
    has_defuser: bool = False
    pos: tuple | None = None         # (x, y) in Metern, falls die Engine sie liefert (eigene/Mitspieler)
    downed: bool = False             # am Boden (kampfunfähig, verblutet, kann wiederbelebt werden)
    max_hp: int = 100                # je nach Körperbau
    slot: int = -1                   # Platz im Team (0..4): daran hängt die Rolle (z. B. 2 = harter Durchbruch, 3 = EMP)


@dataclass
class EnemyInfo:
    id: int
    room: str
    t: float            # Zeitpunkt der Info (Spielzeit)
    source: str         # seen | heard | callout | intel
    downed: bool = False        # nur bei "seen": Gegner liegt am Boden
    dist: float | None = None   # nur bei "seen": Entfernung in Metern
    kind: str = ""              # nur bei "heard": Art des Geräuschs (step, crawl, shot, breach, barricade, hole,
                                # climb, rappel, wire, trap, alarm, melee, gadget, build); siehe r6brain/memory.py
    off: float | None = None    # nur bei "seen": Grad neben der eigenen Blickrichtung (0 = mitten im Fadenkreuz)


@dataclass
class Observation:
    t: float                         # Sekunden seit Rundenstart (Action-Phase)
    time_left: float                 # Restzeit der Runde
    team: str                        # attack | defend
    slot: int                        # 0..4, Position im Team
    me: AgentView
    teammates: list[AgentView]
    visible_enemies: list[EnemyInfo] # gerade im Sichtfeld
    heard: list[EnemyInfo]           # in diesem Tick gehört (Schritte, Breach)
    callouts: list[EnemyInfo]        # vom Team gemeldet
    damaged_by: int | None           # wer hat mich in diesem Tick getroffen (falls bekannt)
    destroyed: set                   # zerstörte Wände (Link-Keys)
    reinforced: set                  # verstärkte Wände (Link-Keys)
    planted: bool = False
    plant_room: str | None = None
    defuser_room: str | None = None  # wo der Defuser liegt (nur Angreifer, falls fallen gelassen)
    site_rooms: list[str] | None = None  # Verteidiger: die echte Site
    enemies_alive: int = 5
    gadgets: dict = field(default_factory=dict)   # verbleibende Gadgets, z. B. {"drone": 2, "flash": 2}
    blinded: bool = False                          # gerade geflasht
    smoked: set = field(default_factory=set)       # Räume mit Rauch
    wires: set = field(default_factory=set)        # Links mit Stacheldraht (nur eigene Seite sieht sie sicher)
    plant_heard: str | None = None                 # Verteidiger: Raum, in dem gerade geplantet wird (gehört)
    defuse_heard: str | None = None                # Angreifer: Raum, in dem gerade defused wird (gehört)
    mate_planting: str | None = None               # Angreifer: Raum, in dem ein Mitspieler gerade plantet (Ansage)
    weapon: str = "primary"                        # Waffe in der Hand: primary | secondary
    weapon_class: str = "assault_rifle"            # Art der Waffe in der Hand (assault_rifle, smg, shotgun, lmg, dmr, pistol)
    ammo: int = 30                                 # Schuss im Magazin der Waffe in der Hand
    mag: int = 30                                  # Magazingröße der Waffe in der Hand
    primary_ammo: int = 30                         # Schuss im Magazin der Hauptwaffe
    secondary_ammo: int = 12                       # Schuss im Magazin der Zweitwaffe (Pistole)
    reloading: bool = False
    cameras: int = 0                               # Verteidiger: so viele eigene Kameras laufen noch
    opened: set = field(default_factory=set)       # Wände mit Loch (Link-Keys) und ("floor", Raum) für Bodenlöcher
    barricades: set = field(default_factory=set)   # Türen/Fenster mit Barrikade (Link-Keys): Verteidiger alle eigenen,
                                                   # Angreifer nur die am eigenen Raum
    my_drones: list = field(default_factory=list)  # Räume, in denen eigene Drohnen gerade stehen/fahren
    dead_enemies: set = field(default_factory=set) # Gegner, die laut Killfeed tot sind (IDs)
    denied: set = field(default_factory=set)       # Angreifer: verstärkte Wände (Link-Keys), an denen ein harter Durchbruch
                                                   # gerade scheitert (Störsender oder Strom, vom Team bemerkt)


@dataclass
class Action:
    move_to: str | None = None       # Zielraum (Engine läuft dorthin)
    path: list[str] | None = None    # optional: konkrete Route (Räume)
    via: tuple | None = None         # optional: genau diese Verbindung (Link-Key) in den nächsten Raum nehmen, z. B.
                                     # die Wand, die man aufsprengen will, statt der Tür daneben
    speed: str = "walk"              # sprint | run | walk | careful | sneak
    speed_ms: float | None = None    # stufenloses Tempo in m/s (aus dem Bewegungsnetz); None = Tempo der Stufe
    stance: str = "stand"            # stand | crouch | prone
    lean: int = 0                    # -1 links, 0, 1 rechts (um Ecken lehnen)
    gadget: dict | None = None       # {"type": "flash", "room": "bar"}; Wurfladung der Verteidiger: {"type": "c4",
                                     # "room": Nachbarraum}; Richtmine: {"type": "claymore", "room": Nachbarraum,
                                     # optional "link": [a, b]} = an den Durchgang dorthin legen
    hold: bool = False               # stehen bleiben (Winkel halten)
    cover: str | None = None         # hinter diesem Objekt (Prop-ID im aktuellen Raum) Deckung nehmen
    engage: int | None = None        # auf diesen Gegner schießen
    aim: str | None = None           # wohin man dabei zielt: "head" (tötet sofort, kleines Ziel) oder "body";
                                     # None = Gewohnheit nach Rang
    melee: int | None = None         # diesen Gegner im Nahkampf schlagen (nur auf Armlänge; geht auch mit leerem Magazin)
    plant: bool = False
    defuse: bool = False
    reload: bool = False             # Waffe in der Hand nachladen
    weapon: str | None = None        # auf "primary" oder "secondary" wechseln (None = behalten)
    revive: int | None = None        # diesen Mitspieler (am Boden) wiederbeleben
    observe: bool = False            # Verteidiger, nur beim Halten: auf die Kameras schauen (dabei fast blind)
    callouts: list[EnemyInfo] = field(default_factory=list)
    # nur in setup()
    reinforce: list[tuple] = field(default_factory=list)
    spawn: str | None = None
    destroy: list[tuple] = field(default_factory=list)   # nur setup(): Wände, die Verteidiger aufschießen (Rotationslöcher)
    peek: list[tuple] = field(default_factory=list)      # nur setup(): kleine Schusslöcher (Sicht, kein Durchgang)
    devices: list = field(default_factory=list)          # nur setup(): Geräte der Verteidiger, [{"type": "jammer" |
                                                         # "shock" | "trap" | "stun_trap" | "alarm" | "armor_cam",
                                                         # "link": [a, b]}] (die Panzerkamera schaut durch den
                                                         # Durchgang in den Raum dahinter)
    watch: str | None = None         # beim Halten: Nachbarraum, auf dessen Durchgang vorgezielt wird
    at_spawn: bool = False           # Angreifer drohnt noch am Spawn (abseits, von drinnen nicht zu sehen)
    face: str | None = None          # dorthin schauen, auch im Laufen: Nachbarraum (dessen Durchgang) oder der eigene
                                     # Raum (umsehen). Gesehen wird nur, was im Sichtfeld liegt.
    look: float | None = None        # beim Laufen: Blick so viele Grad neben der Laufrichtung (Umschauen)
    still: bool = False              # beim Halten: bewusst stillstehen (keine Korrekturschritte, lautlos)
    open_wall: dict | None = None    # Loch machen: {"link": [a, b], "how": "shoot"|"melee"} oder
                                     # {"floor": Raum darunter, "how": "shoot"} (Vertikalspiel)
    wallbang: dict | None = None     # ohne Sicht durch Wand, Boden oder Decke schießen, dorthin, wo man den Gegner
                                     # vermutet: {"id": Gegner, "room": Raum, "sure": 0..1 (wie genau man die Stelle kennt)}
    barricade: tuple | None = None   # Barrikade an dieser Tür/diesem Fenster (Link-Key am eigenen Raum) neu aufbauen
    drone_to: str | None = None      # eigene geparkte Drohne weiter in diesen Raum fahren
    note: str = ""                   # Debug: was denkt der Bot gerade
