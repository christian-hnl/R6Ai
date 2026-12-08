"""Waffen und Körperbau im Simulator.

Alle Namen und Zahlen sind EIGENE, geschätzte Werte (keine Spieldaten aus Rainbow Six Siege).
Nachgebildet wird nur die Mechanik: Schaden pro Treffer, Feuerrate, Magazin, Nachladen,
Anlegen (ADS), Schadensabfall über Distanz, Schrot, Schaden durch weiche Wände, und drei
Körperbau-Klassen (leicht und schnell bis schwer und zäh). Siehe docs/MECHANIKEN.md.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Weapon:
    id: str
    name: str
    klass: str            # assault_rifle | smg | shotgun | lmg | dmr | pistol
    damage: float         # Schaden pro Treffer am Körper auf kurze Distanz (Schrot: alle Kugeln zusammen)
    rpm: float            # Schuss pro Minute
    mag: int              # Schuss im Magazin
    reload_s: float       # Nachladen
    ads_s: float          # Anlegen aus dem Laufen
    drop_start: float     # ab hier (m) fällt der Schaden
    drop_end: float       # ab hier (m) bleibt nur noch min_factor
    min_factor: float
    pellets: int = 1
    recoil: float = 1.0   # Faktor auf den Rückstoß-Aufbau langer Salven
    wall: float = 0.7     # Schaden durch eine weiche Wand oder Barrikade

    def falloff(self, dist: float) -> float:
        if dist <= self.drop_start:
            return 1.0
        if dist >= self.drop_end:
            return self.min_factor
        u = (dist - self.drop_start) / (self.drop_end - self.drop_start)
        return 1.0 + (self.min_factor - 1.0) * u


# alle Werte geschätzt [S]
WEAPONS = {w.id: w for w in (
    Weapon("assault_rifle", "Sturmgewehr K7", "assault_rifle", 40, 680, 30, 2.6, 0.40, 25, 38, 0.65),
    Weapon("smg", "MP Wespe", "smg", 31, 820, 30, 2.3, 0.30, 16, 28, 0.55, recoil=0.9),
    Weapon("shotgun", "Pumpflinte R8", "shotgun", 110, 75, 6, 3.4, 0.35, 5, 14, 0.15, pellets=8,
           recoil=0.0, wall=0.5),
    Weapon("lmg", "lMG Amboss", "lmg", 42, 640, 80, 5.5, 0.52, 25, 38, 0.65, recoil=1.2),
    Weapon("dmr", "Schützengewehr D5", "dmr", 60, 300, 20, 2.8, 0.45, 40, 60, 0.8, recoil=0.5, wall=0.8),
    Weapon("pistol", "Pistole P9", "pistol", 42, 330, 15, 1.6, 0.20, 12, 22, 0.6, recoil=0.6),
)}

# So viele weiche Flächen (Wand, Boden, Barrikade, Luke) durchschlägt eine Kugel höchstens [S]
PENETRATION = {"dmr": 3, "lmg": 3, "assault_rifle": 2, "smg": 2, "pistol": 1, "shotgun": 1}

SWAP_TIME = 0.55          # Waffenwechsel [S]
SPRINT_OUT = 0.25         # aus dem Sprint zusätzlich bis zum ersten Schuss [S]
LIMB_FACTOR = 0.75        # Schaden an Arm/Bein [S]; welche Zone getroffen ist, bestimmt r6sim/aim.py
RESERVE_MAGS = 5          # Ersatzmagazine für die Hauptwaffe [S]
SUPPRESSOR_LOUD = 1       # mit Schalldämpfer hört man den Schuss nur einen Raum weit (ohne: zwei) [S]
SUPPRESSOR_BLIND = 0.25   # ohne Trefferrichtung braucht der Getroffene so viel länger, den Schützen zu finden [S]


@dataclass(frozen=True)
class Build:
    id: str
    hp: int
    speed: float          # Faktor auf das Lauftempo
    loud: float           # Faktor auf die Lautstärke der Schritte


# drei Klassen wie im Vorbild (schnell und dünn bis langsam und zäh); Faktoren geschätzt [S]
BUILDS = {b.id: b for b in (
    Build("light", 100, 1.06, 0.9),
    Build("medium", 110, 1.0, 1.0),
    Build("heavy", 125, 0.94, 1.12),
)}


def build_for(role: str) -> Build:
    return BUILDS[{"roamer": "light", "entry": "light", "anchor": "heavy"}.get(role, "medium")]


def suppressed_for(klass: str, sneaky: float) -> bool:
    """Schalldämpfer: nehmen Spieler, die gern leise spielen (rund ein Drittel [S]); nicht auf der Schrotflinte.
    Am Schaden ändert er nichts [P]."""
    return klass != "shotgun" and sneaky > 0.62


def primary_for(team: str, slot: int, role: str, aggression: float, patience: float) -> str:
    """Hauptwaffe aus Seite, Rolle und Typ (fest, ohne Zufall)."""
    if team == "attack":
        if slot in (0, 3) and aggression > 0.55:
            return "smg"
        if role == "support" and slot == 4:
            return "lmg"
        if patience > 0.72 and aggression < 0.45:
            return "dmr"
        return "assault_rifle"
    if role == "roamer" or aggression > 0.6:
        return "smg"
    return "shotgun" if slot == 1 else "smg"
