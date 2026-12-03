"""Rang-Profile.

WICHTIG: Die Zahlen hier sind Schätzungen, nicht aus echten Daten abgeleitet.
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


# Endpunkte (Copper, Champion); dazwischen wird interpoliert.
_LOW = dict(reaction_ms=340, reaction_spread=0.32, accuracy=0.17, headshot=0.025,
            move_penalty=0.40, crosshair=0.05, spot=0.35, temperature=1.2,
            callout_rate=0.20, callout_delay_s=3.0, memory_s=6, teamplay=0.10,
            intel=0.15, rotation_delay_s=16, overpeek=0.40, hesitation=0.30,
            wander=0.35, roam_return_s=15)
_HIGH = dict(reaction_ms=205, reaction_spread=0.18, accuracy=0.40, headshot=0.11,
             move_penalty=0.75, crosshair=0.60, spot=0.80, temperature=0.25,
             callout_rate=0.92, callout_delay_s=0.7, memory_s=25, teamplay=0.85,
             intel=0.80, rotation_delay_s=4, overpeek=0.08, hesitation=0.10,
             wander=0.05, roam_return_s=55)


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
        factor = math.exp(rng.gauss(0, spread))
        nv = v * factor
        if f.name in ("accuracy", "headshot", "move_penalty", "crosshair", "spot",
                      "callout_rate", "teamplay", "intel", "overpeek", "hesitation", "wander"):
            nv = min(max(nv, 0.0), 0.98)
        changes[f.name] = nv
    return replace(base, **changes)
