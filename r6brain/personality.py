"""Persönlichkeit: Was einen Spieler neben seinem Skill ausmacht.

Der Rang bestimmt, WIE GUT jemand etwas macht (profiles.py). Die Persönlichkeit
bestimmt, WAS er gern macht: aggressiv entry fraggen oder geduldig ankern,
viel schleichen oder sprinten, gern lehnen oder liegen, Lieblings-Gadget,
eigene Ideen. Alles regelbasiert und zufällig verteilt, nicht aus Daten gelernt.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, asdict

ROLES = ["entry", "support", "flex", "anchor", "roamer"]
# Zweit-Gadget: jeder Spieler nimmt eines mit. Wie oft welches gewählt wird, ist geschätzt [S].
ATTACK_GADGETS = {"flash": 0.36, "smoke": 0.22, "frag": 0.32, "claymore": 0.10}
DEFEND_GADGETS = {"wire": 0.22, "shield": 0.14, "impact": 0.22, "c4": 0.2, "alarm": 0.11, "armor_cam": 0.11}


@dataclass
class Personality:
    role: str            # Lieblingsrolle
    aggression: float    # 0 = passiv, 1 = sucht jedes Duell
    patience: float      # 0 = ungeduldig, 1 = wartet ewig
    lurk: float          # Neigung, allein zu flanken / zu lurken
    ego: float           # ignoriert Team-Calls und Plan
    creativity: float    # eigene Ideen (Spawnpeek, Off-Angles, Flankenwache ...)
    tilt_sensitivity: float
    sneaky: float        # schleicht lieber als zu sprinten
    lean_habit: float    # lehnt gern um Ecken
    prone_habit: float   # legt sich gern hin
    crouch_habit: float  # hockt gern beim Halten
    fav_attack: str      # Lieblings-Gadget im Angriff
    fav_defend: str      # Lieblings-Gadget in der Verteidigung
    tilt: float = 0.0    # aktuelle Frustration (0..1), aus vorherigen Runden

    def to_dict(self) -> dict:
        return asdict(self)


def sample_personality(rng: random.Random) -> Personality:
    def b(a=2.0, c=2.0):
        return rng.betavariate(a, c)
    return Personality(
        role=rng.choice(ROLES), aggression=b(), patience=b(), lurk=b(1.4, 3.5), ego=b(1.5, 3.0),
        creativity=b(1.5, 3.0), tilt_sensitivity=b(), sneaky=b(), lean_habit=b(), prone_habit=b(1.2, 4.0),
        crouch_habit=b(), fav_attack=rng.choices(list(ATTACK_GADGETS), list(ATTACK_GADGETS.values()))[0],
        fav_defend=rng.choices(list(DEFEND_GADGETS), list(DEFEND_GADGETS.values()))[0])


def apply_personality(profile, pers: Personality):
    """Skill bleibt vom Rang, aber Stil und Laune verschieben die Entscheidungen."""
    from dataclasses import replace
    tilt = pers.tilt
    return replace(
        profile,
        overpeek=min(0.95, profile.overpeek * (0.5 + 1.0 * pers.aggression) * (1 + 0.8 * tilt)),
        hesitation=min(0.9, profile.hesitation * (1.4 - 0.8 * pers.aggression)),
        temperature=profile.temperature * (1 + 0.8 * tilt),
        teamplay=profile.teamplay * (1 - 0.5 * pers.ego) * (1 - 0.3 * tilt),
        callout_rate=profile.callout_rate * (1 - 0.4 * tilt),
    )
