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


@dataclass
class EnemyInfo:
    id: int
    room: str
    t: float            # Zeitpunkt der Info (Spielzeit)
    source: str         # seen | heard | callout | intel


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


@dataclass
class Action:
    move_to: str | None = None       # Zielraum (Engine läuft dorthin)
    path: list[str] | None = None    # optional: konkrete Route (Räume)
    speed: str = "walk"              # run | walk | careful
    hold: bool = False               # stehen bleiben (Winkel halten)
    cover: str | None = None         # hinter diesem Objekt (Prop-ID im aktuellen Raum) Deckung nehmen
    engage: int | None = None        # auf diesen Gegner schießen
    plant: bool = False
    defuse: bool = False
    callouts: list[EnemyInfo] = field(default_factory=list)
    # nur in setup()
    reinforce: list[tuple] = field(default_factory=list)
    spawn: str | None = None
    note: str = ""                   # Debug: was denkt der Bot gerade
