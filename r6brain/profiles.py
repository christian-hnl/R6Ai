"""Rang-Profile.

WICHTIG: Die Zahlen hier sind Schätzungen, nicht aus echten Daten abgeleitet.
Die Rang-Werte folgen docs/R6_VERHALTEN_RECHERCHE.md (Abschnitt 8, dort als belegt,
plausibel oder geschätzt markiert). Kalibriert auf: gleicher Rang ≈ 50 % / K/D 1,0,
ein Rang höher ≈ K/D 1,2-1,3 (Abschnitt 3.1).
Öffentlich gibt es pro Rang nur grobe Aggregate (z. B. K/D, Winrate,
Headshot-Quote). Bewegungs- und Entscheidungsdaten gibt es nicht öffentlich.
Die Parameter sind so gebaut, dass sie später gegen solche Aggregate und gegen
eigene Replays kalibriert werden können (siehe docs/DATEN.md).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, fields, replace

RANKS = ["copper", "bronze", "silver", "gold", "platinum", "emerald", "diamond", "champion"]


@dataclass(frozen=True)
class RankProfile:
    rank: str
    # Mechanik
    reaction_ms: float          # Median der Reaktionszeit beim Sichtkontakt
    reaction_spread: float      # Streuung (Lognormal-Sigma)
    accuracy: float             # Trefferchance pro Schuss im Stand (Körper)
    headshot: float             # Headshot-Chance pro Schuss im Stand
    move_penalty: float         # Faktor auf Treffer, wenn man beim Schießen läuft (1 = kein Malus)
    crosshair: float            # Vorteil, wenn man einen erwarteten Winkel hält (0..1)
    spot: float                 # Wie schnell man Gegner im Sichtfeld bemerkt (0..1)
    # Entscheidungen / Spielverständnis
    temperature: float          # Rauschen in Entscheidungen (hoch = zufälliger)
    callout_rate: float         # Wahrscheinlichkeit, Info ans Team weiterzugeben
    callout_delay_s: float      # typische Verzögerung bis zum Callout
    memory_s: float             # wie lange man sich Gegnerpositionen merkt
    teamplay: float             # Trades, zusammen pushen, Abstand halten (0..1)
    intel: float                # Qualität der Drohnen-Phase (0..1)
    rotation_delay_s: float     # Verzögerung, bis man auf neue Info reagiert und rotiert
    overpeek: float             # Neigung zu unnötigen Peeks / Chasen (0..1)
    hesitation: float           # Wahrscheinlichkeit, kurz stehen zu bleiben / umzuschauen
    wander: float               # Abweichung vom optimalen Weg (0..1)
    roam_return_s: float        # Restzeit, bei der Roamer zur Site zurückkehren
    # aus docs/R6_VERHALTEN_RECHERCHE.md, Abschnitt 8 (belegt/plausibel/geschätzt dort markiert)
    first_fight_s: float = 40   # wann Angreifer typischerweise das erste Gefecht suchen
    drone_before_enter: float = 0.35  # Anteil Räume, die vor dem Betreten gedrohnt/gecleart werden
    plant_with_cover: float = 0.4     # plantet nur mit mind. 1 Mitspieler in der Nähe
    defuse_deny: float = 0.5          # Defuse verhindern hat Vorrang
    roamer_returns: float = 0.6       # Roamer kehrt überhaupt zurück
    rotate_on_commit: float = 0.5     # rotiert erst, wenn mehrere Gegner bestätigt sind
    no_swing_end: float = 0.45        # in den letzten 20 s nicht rausswingen
    duel_lean_crouch: float = 0.3     # Crouch/Lean im Duell
    wallbang: float = 0.2             # schießt mit frischer Info durch weiche Wände
    gadget_use: float = 0.55          # wie konsequent Gadgets eingesetzt werden
    plant_focus: float = 0.4          # denkt als Defuser-Träger ans Planten, statt weiter Gefechte zu suchen
    sound: float = 0.55               # wie gut man Geräusche nutzt: hören, orten, darauf reagieren (0..1) [S]


# Endpunkte (Copper, Champion); dazwischen wird interpoliert.
_LOW = dict(first_fight_s=20, drone_before_enter=0.1, plant_with_cover=0.1, defuse_deny=0.2,
            roamer_returns=0.3, rotate_on_commit=0.2, no_swing_end=0.2, duel_lean_crouch=0.05,
            wallbang=0.05, gadget_use=0.35, plant_focus=0.12, sound=0.2,
            reaction_ms=360, reaction_spread=0.32, accuracy=0.22, headshot=0.032,
            move_penalty=0.40, crosshair=0.15, spot=0.45, temperature=1.2,
            callout_rate=0.20, callout_delay_s=3.0, memory_s=6, teamplay=0.10,
            intel=0.15, rotation_delay_s=16, overpeek=0.40, hesitation=0.30,
            wander=0.35, roam_return_s=15)
_HIGH = dict(first_fight_s=90, drone_before_enter=0.8, plant_with_cover=0.9, defuse_deny=0.95,
             roamer_returns=0.9, rotate_on_commit=0.9, no_swing_end=0.9, duel_lean_crouch=0.5,
             wallbang=0.6, gadget_use=0.75, plant_focus=0.95, sound=0.9,
             reaction_ms=230, reaction_spread=0.18, accuracy=0.36, headshot=0.099,
             move_penalty=0.75, crosshair=0.50, spot=0.75, temperature=0.25,
             callout_rate=0.92, callout_delay_s=0.7, memory_s=25, teamplay=0.85,
             intel=0.80, rotation_delay_s=4, overpeek=0.08, hesitation=0.10,
             wander=0.05, roam_return_s=65)


def rank_profile(rank: str) -> RankProfile:
    rank = rank.lower()
    if rank not in RANKS:
        raise ValueError(f"Unbekannter Rang {rank!r}, erlaubt: {RANKS}")
    t = RANKS.index(rank) / (len(RANKS) - 1)
    # leicht konvex: der Abstand zwischen den oberen Rängen ist kleiner
    t = t ** 0.85
    vals = {k: _LOW[k] + (_HIGH[k] - _LOW[k]) * t for k in _LOW}
    return RankProfile(rank=rank, **vals)


def individual_profile(base: RankProfile, rng: random.Random, spread: float = 0.12) -> RankProfile:
    """Echte Spieler im selben Rang sind unterschiedlich: der eine zielt gut und
    spielt dumm, der andere umgekehrt. Jeder Bot bekommt eine eigene Variante."""
    changes = {}
    for f in fields(base):
        if f.name == "rank":
            continue
        v = getattr(base, f.name)
        if f.name == "sound":
            # später dazugekommen: eigener Zufall, damit alle älteren Werte (und Seeds) gleich bleiben
            factor = math.exp(random.Random(rng.getstate()[1][1] ^ 0x50D4).gauss(0, spread))
        else:
            factor = math.exp(rng.gauss(0, spread))
        nv = v * factor
        if f.name in ("accuracy", "headshot", "move_penalty", "crosshair", "spot",
                      "callout_rate", "teamplay", "intel", "overpeek", "hesitation", "wander",
                      "drone_before_enter", "plant_with_cover", "defuse_deny", "roamer_returns",
                      "rotate_on_commit", "no_swing_end", "duel_lean_crouch", "wallbang", "gadget_use", "plant_focus",
                      "sound"):
            nv = min(max(nv, 0.0), 0.98)
        changes[f.name] = nv
    return replace(base, **changes)
