"""Zielmodell: Fadenkreuz, Rückstoß und Trefferzonen statt einer Trefferchance pro Schuss.

Jeder Schuss hat einen Einschlagpunkt auf der Ebene des Ziels (Meter, x seitlich, z Höhe über dem
Boden). Er setzt sich zusammen aus
- dem Zielpunkt, den der Schütze anpeilt (Brust oder Kopf, Action.aim bzw. Gewohnheit nach Rang),
- dem Zielfehler des Fadenkreuzes: groß nach einem schnellen Schwenk, klein beim Vorzielen, und
  er wird von Schuss zu Schuss nachgeführt (gute Spieler schneller),
- dem Rückstoß: jeder Schuss hebt das Fadenkreuz, der Spieler zieht einen Teil davon gegen,
- der Streuung des einzelnen Schusses (Laufen, Sprint, Blendung, lange Salven).
Getroffen ist, was an dieser Stelle vom Gegner zu sehen ist: Kopf, Rumpf, Beine oder nichts
(Haltung, Deckung und Lehnen ändern die sichtbare Fläche). Entfernung wirkt von selbst: Winkel-
fehler mal Distanz.

Alle Zahlen sind eigene Schätzwerte [S], so gewählt, dass auf 8 m im Stand die bisherigen
Trefferquoten der Rang-Profile herauskommen (Copper rund 24 % Treffer, 2 % Kopf; Champion rund
42 % und 6 %).
"""
from __future__ import annotations

import math

D0 = 4.0                 # Meter, die zur Entfernung dazuzählen: nahe Ziele wandern schneller durchs Bild [S]
SIGMA_LO, SIGMA_HI = 0.0415, 0.0250   # Gesamtfehler (rad) bei accuracy 0,22 bzw. 0,36 [S]
RECOIL_KICK = 0.008      # rad pro Schuss bei recoil 1,0, vor dem Gegenziehen [S]
TRADE_WINDOW = 0.03      # Kugeln, die so kurz nach dem eigenen Tod noch unterwegs sind, zählen (s) [S]
BODY_AIM = -0.4          # "auf den Körper": Zielpunkt unter der Brustmitte (Bauch), Kopf wäre +1 [S]
PITCH_CARRY = 0.15       # Anteil des Höhenfehlers beim Sichtkontakt, der im ersten Schuss bleibt [S]
SHOT_CONE = 0.035        # Schrot: Halbwinkel der Garbe (rad) [S]

# sichtbare Körperzonen von vorn: (Zone, halbe Breite, z unten, z oben) in Metern [S]
BODY = {
    "stand": (("legs", 0.17, 0.0, 0.85), ("torso", 0.21, 0.85, 1.45), ("head", 0.08, 1.47, 1.70)),
    "crouch": (("legs", 0.20, 0.0, 0.45), ("torso", 0.21, 0.45, 1.00), ("head", 0.08, 1.02, 1.25)),
    "prone": (("torso", 0.24, 0.0, 0.28), ("head", 0.08, 0.10, 0.32)),
}
COVER_Z = {"low": 1.0, "high": 1.38}     # Deckung verdeckt alles darunter [S]


def zones(stance: str = "stand", cover: str | None = None, lean: int = 0) -> list:
    """Sichtbare Zonen als (Zone, x0, x1, z0, z1). Kopf zuerst: er liegt vor dem Rumpf."""
    zmin = COVER_Z.get(cover, 0.0)
    out = []
    for name, hw, z0, z1 in BODY.get(stance, BODY["stand"]):
        z0 = max(z0, zmin)
        if z1 - z0 <= 0.01:
            continue
        x0, x1 = -hw, hw
        if lean:
            x0 = -0.03          # lehnt aus der Deckung: nur eine Körperhälfte ist draußen
        out.append((name, x0, x1, z0, z1))
    out.sort(key=lambda b: b[0] != "head")
    return out


def aim_point(zs: list, bias: float) -> tuple:
    """Zielpunkt: zwischen Brustmitte (bias 0) und Kopfmitte (bias 1), darunter Richtung Bauch
    (bias < 0), immer auf etwas Sichtbarem."""
    head = next((b for b in zs if b[0] == "head"), None)
    torso = next((b for b in zs if b[0] == "torso"), None)
    if head is None and torso is None:
        b = zs[0] if zs else ("legs", -0.1, 0.1, 0.0, 0.5)
        return (b[1] + b[2]) / 2, (b[3] + b[4]) / 2
    if torso is None:
        return (head[1] + head[2]) / 2, (head[3] + head[4]) / 2
    cx, cz = (torso[1] + torso[2]) / 2, (torso[3] + torso[4]) / 2
    if head is None:
        return cx, cz
    hx, hz = (head[1] + head[2]) / 2, (head[3] + head[4]) / 2
    z = cz + (hz - cz) * bias
    return cx + (hx - cx) * max(0.0, bias), max(z, torso[3] + 0.05)


def hit_zone(zs: list, x: float, z: float, pad: float = 0.0) -> str | None:
    for name, x0, x1, z0, z1 in zs:
        if x0 - pad <= x <= x1 + pad and z0 - pad <= z <= z1 + pad:
            return name
    return None


def sigma(accuracy: float) -> float:
    """Gesamtfehler in rad aus der Zielgenauigkeit des Profils (linear zwischen den Eckwerten)."""
    u = (accuracy - 0.22) / 0.14
    return max(0.012, SIGMA_LO + (SIGMA_HI - SIGMA_LO) * u)


def control(accuracy: float) -> float:
    """Anteil des Rückstoßes, den der Spieler gegenzieht."""
    return max(0.3, min(0.97, 0.35 + 1.6 * accuracy))


class Aim:
    """Zustand des Fadenkreuzes für ein Ziel: Fehler in rad (seitlich, hoch) und Schüsse der Salve."""
    __slots__ = ("ex", "ez", "shots", "last")

    def __init__(self, rng, accuracy: float, crosshair: float, expected: bool, flick: float = 0.0,
                 pitch_off: float = 0.0):
        s = sigma(accuracy)
        # erster Schuss: nach einem Schwenk liegt man daneben, beim Vorzielen fast drauf
        start = s * ((1.0 - crosshair) * 0.6 if expected else 1.0 + min(1.0, flick / math.pi) * 0.8)
        self.ex, self.ez = rng.gauss(0, start), rng.gauss(0, start)
        # Fadenkreuz stand zu tief/hoch (Crosshair-Placement): ein Rest davon steckt im ersten Schuss
        self.ez += max(-0.5, min(0.5, pitch_off)) * PITCH_CARRY
        self.shots = 0
        self.last = None

    def fire(self, rng, t: float, dist: float, accuracy: float, recoil: float, spread: float = 1.0,
             target_moving: bool = False) -> tuple:
        """Ein Schuss: gibt die Abweichung vom Zielpunkt in Metern (x, z) auf Zielentfernung zurück."""
        s = sigma(accuracy)
        ctl = control(accuracy)
        # Nachführen zwischen den Schüssen: nach längerer Pause ist das Fadenkreuz wieder beruhigt
        gap = 0.09 if self.last is None else max(0.02, t - self.last)
        if gap > 0.6:
            self.shots = 0
        keep = (0.82 - 0.25 * ctl) ** (gap / 0.09)
        wander = 0.6 * s * math.sqrt(max(0.0, 1.0 - keep * keep)) * (1.25 if target_moving else 1.0)
        self.ex = self.ex * keep + rng.gauss(0, wander)
        self.ez = self.ez * keep + rng.gauss(0, wander)
        grow = 1.0 + min(1.2, self.shots * 0.05 * recoil * (1.5 - ctl))      # lange Salven streuen
        sx = rng.gauss(0, 0.6 * s * spread * grow)
        sz = rng.gauss(0, 0.6 * s * spread * grow)
        d = max(1.0, dist) + D0
        out = ((self.ex + sx) * d, (self.ez + sz) * d)
        # Rückstoß wirkt auf die nächsten Schüsse: hoch, ein wenig seitlich
        kick = RECOIL_KICK * recoil * (1.0 - ctl)
        self.ez += kick
        self.ex += rng.gauss(0, kick * 0.4)
        self.shots += 1
        self.last = t
        return out
