"""Menschliche Mechanik: Reaktionszeit, Treffer, Wahrnehmung.

Eine Engine mit echtem Zielen kann diese Werte als Vorgaben für ihren
Aim-Controller nutzen (z. B. Verzögerung vor dem ersten Schuss, Streuung).
"""
from __future__ import annotations

import math
import random

from .profiles import RankProfile


# Zentrales Sehen: mitten im Bild wird ein Gegner bis zu (1 + FOCUS_GAIN)-mal schneller bemerkt [S]
FOCUS_GAIN = 3.0


class HumanModel:
    def __init__(self, profile: RankProfile, rng: random.Random):
        self.p = profile
        self.rng = rng

    def reaction_time(self, expected: bool = False) -> float:
        """Sekunden vom Sichtkontakt bis zum ersten Schuss. Wer den Winkel
        erwartet (Crosshair schon dort), reagiert schneller."""
        base = self.p.reaction_ms / 1000.0
        if expected:
            base *= 1.0 - 0.35 * self.p.crosshair
        t = base * math.exp(self.rng.gauss(0, self.p.reaction_spread))
        # gelegentlich ein "Wo kam der her?!"-Moment
        if self.rng.random() < 0.06 * (1.2 - self.p.spot):
            t += self.rng.uniform(0.2, 0.6)
        return max(0.12, t)

    def shot(self, moving: bool, close: bool, holding_angle: bool, shots_fired: int,
             target_cover: str | None = None, stance: str = "stand", target_stance: str = "stand",
             target_lean: int = 0, blinded: bool = False, sprinting: bool = False) -> str:
        """Einfaches Trefferwürfeln für Engines ohne eigenes Zielmodell. Der Simulator r6sim nutzt es
        nicht mehr: dort bestimmt r6sim/aim.py den Einschlagpunkt (Fadenkreuz, Rückstoß, Trefferzonen).
        Ergebnis eines Schusses: 'hs' | 'hit' | 'miss'.
        target_cover: 'low' (nur Oberkörper sichtbar) | 'high' (nur Kopf/Schulter beim Peeken)."""
        acc, hs = self.p.accuracy, self.p.headshot
        if blinded:
            acc *= 0.08
            hs *= 0.05
        if sprinting:
            acc *= 0.25
            hs *= 0.2
        if stance == "crouch":
            acc *= 1.08
        elif stance == "prone":
            acc *= 1.15
            hs *= 1.1
        if target_stance == "crouch":
            acc *= 0.9
        elif target_stance == "prone":
            acc *= 0.6
            hs *= 1.15   # wer liegt, zeigt vor allem den Kopf
        if target_lean:
            acc *= 0.7
        if target_cover == "low":
            acc *= 0.45
            hs *= 0.9
        elif target_cover == "high":
            acc *= 0.35
            hs *= 0.75
        if moving:
            acc *= self.p.move_penalty
            hs *= self.p.move_penalty * 0.7
        if close:
            acc *= 1.35
            hs *= 1.25
        if holding_angle:
            hs *= 1.0 + self.p.crosshair
        # Rückstoß: lange Salven werden ungenauer, schlechte Spieler stärker
        recoil = max(0.4, 1.0 - shots_fired * 0.03 * (1.4 - self.p.accuracy * 1.5))
        acc *= recoil
        hs *= recoil
        r = self.rng.random()
        if r < hs:
            return "hs"
        if r < hs + acc:
            return "hit"
        return "miss"

    def spot_chance(self, dt: float, same_room: bool, target_moving: bool, expected: bool,
                    target_cover: str | None = None, target_stance: str = "stand",
                    target_lean: int = 0, blinded: bool = False, smoke: bool = False,
                    focus: float = 0.0, scale: float = 1.0) -> float:
        """focus: 0 am Rand des Sichtfelds .. 1 mitten im Bild. Wer genau dorthin schaut, wo der Gegner
        steht, bemerkt ihn viel schneller als aus dem Augenwinkel (zentrales Sehen) [S].
        scale: Sichtbedingungen (Entfernung, Licht), 1 = gut; verlangsamt das Bemerken."""
        if blinded:
            return 0.0
        rate = 1.8 * self.p.spot * (1.6 if same_room else 0.8)
        rate *= (1.0 + FOCUS_GAIN * max(0.0, min(1.0, focus))) * max(0.0, scale)
        if smoke:
            rate *= 0.2
        if target_stance == "crouch":
            rate *= 0.85
        elif target_stance == "prone":
            rate *= 0.55
        if target_lean:
            rate *= 0.8
        if target_cover == "low":
            rate *= 0.75
        elif target_cover == "high":
            rate *= 0.55
        if target_moving:
            rate *= 1.4
        if expected:
            rate *= 1.0 + self.p.crosshair
        return 1.0 - math.exp(-rate * dt)

    def hear_chance(self, dt: float, loudness: float) -> float:
        """Chance, in dt Sekunden ein Geräusch dieser Lautstärke wahrzunehmen. Gute Spieler hören genauer
        hin (Kopfhörer laut, kein Gerede): das hängt am Rang-Wert sound. [S]"""
        return 1.0 - math.exp(-loudness * (0.45 + 0.75 * self.p.sound) * dt)
