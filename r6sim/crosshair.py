"""Crosshair-Placement: wohin ein Spieler zielt, wenn gerade kein Gegner im Bild ist.

Gute Spieler halten das Fadenkreuz auf Kopfhöhe dort, wo ein Gegner zuerst auftauchen kann: an der
Kante eines Durchgangs (Tür, Fenster, Treppenende, Luke) statt mitten in eine Wand oder auf den
Boden. Schwache Spieler zielen eher tief (Richtung Boden), weiter daneben und schauen öfter einfach
dahin, wohin sie laufen, auch wenn da eine Wand ist.

Alles in Weltkoordinaten (Meter, z nach oben). Die Qualität kommt aus dem Rang-Profil
(`Profile.crosshair`: Copper 0,15 bis Champion 0,50). Alle Zahlen sind eigene Schätzwerte [S].
"""
from __future__ import annotations

import math

from .geometry import FLOOR_H

HEAD_Z = 1.6              # Kopfhöhe eines stehenden Gegners über seinem Boden [S]
DOOR_HALF = 0.42          # Kante eines Durchgangs: so weit neben der Mitte (Türen ~1 m breit) [S]
WALL_NEAR = 2.5           # näher als das: man schaut "in die Wand" [S]
PITCH_MAX = 1.2           # rad, steiler schaut niemand (Treppenhaus, Luke über einem)
TURN_PITCH = 3.0          # rad/s ruhiges Nachführen der Höhe
CARRY = 0.18              # Anteil eines Höhenfehlers, der beim ersten Schuss noch drinsteckt [S]


def quality(crosshair: float) -> float:
    """0 (Copper) .. 1 (Champion) aus dem Profilwert."""
    return max(0.0, min(1.0, (crosshair - 0.15) / 0.35))


def ray_free(segs, p, ang: float, maxd: float = 12.0) -> float:
    """Freie Strecke vom Punkt p in Richtung ang bis zur ersten Wand (Segmente des Raums).
    Türen und Fenster sind Lücken in den Segmenten: der Blick geht durch."""
    dx, dy = math.cos(ang), math.sin(ang)
    best = maxd
    px, py = p
    for sg in segs:
        x0, y0, x1, y1 = sg[0], sg[1], sg[2], sg[3]
        ex, ey = x1 - x0, y1 - y0
        den = dx * ey - dy * ex
        if abs(den) < 1e-9:
            continue
        wx, wy = x0 - px, y0 - py
        t = (wx * ey - wy * ex) / den          # Strecke entlang des Blicks
        u = (wx * dy - wy * dx) / den          # Anteil entlang des Segments
        if 0.0 < t < best and -1e-6 <= u <= 1.0 + 1e-6:
            best = t
    return best


def portal_point(G, room: str, other: str, eye, edge: bool, side_pref: float = 0.0):
    """Wohin man auf einen Durchgang zielt: (x, y, z Kopfhöhe dahinter). Mit edge an die Kante,
    an der man einen Gegner zuerst sieht (die Seite, auf der man selbst steht: man hält eng am
    Türrahmen), sonst auf die Mitte. Treppen: das andere Ende, Luke: die Öffnung über/unter einem."""
    p = G.portals.get(tuple(sorted((room, other))))
    rooms = G.rooms
    fl_o = rooms[other].get("floor", 0) if other in rooms else 0
    fl_r = rooms[room].get("floor", 0) if room in rooms else 0
    if p is None:
        x, y = G.waypoints(room, other)[0]
        return x, y, fl_o * FLOOR_H + HEAD_Z
    kind = p.get("kind")
    if kind == "stairs":
        far = p["high"] if p["low_room"] == room else p["low"]
        return far[0], far[1], fl_o * FLOOR_H + HEAD_Z
    if kind in ("hatch", "overlook"):
        # nach oben auf die Öffnung in der Decke bzw. nach unten in den Raum darunter
        z = max(fl_o, fl_r) * FLOOR_H if fl_o > fl_r else fl_o * FLOOR_H + 0.9
        return p["x"], p["y"], z
    x, y = p["x"], p["y"]
    if edge and p.get("orient") in ("h", "v"):
        # Wand der Öffnung verläuft bei "v" entlang y, bei "h" entlang x
        along = 1 if p["orient"] == "v" else 0
        off = (eye[along] - (y if along else x))
        s = 1.0 if off > 0 else -1.0
        if abs(off) < 0.3:
            s = 1.0 if side_pref >= 0 else -1.0
        if along:
            y += s * DOOR_HALF
        else:
            x += s * DOOR_HALF
    return x, y, fl_o * FLOOR_H + HEAD_Z


def pitch_to(eye_xyz, tgt_xyz) -> float:
    d = math.hypot(tgt_xyz[0] - eye_xyz[0], tgt_xyz[1] - eye_xyz[1])
    return max(-PITCH_MAX, min(PITCH_MAX, math.atan2(tgt_xyz[2] - eye_xyz[2], max(0.4, d))))


class Placement:
    """Zustand pro Spieler: langsam wandernder Zielfehler (seitlich, Höhe) und ob er an die Kante
    statt auf die Mitte eines Durchgangs zielt. Neu gewürfelt alle paar Sekunden."""
    __slots__ = ("yaw_err", "pitch_err", "edge", "fix_wall", "until", "side")

    def __init__(self):
        self.yaw_err = 0.0
        self.pitch_err = 0.0
        self.edge = False
        self.fix_wall = False
        self.until = -1e9
        self.side = 1.0

    def update(self, rng, t: float, q: float):
        if t < self.until:
            return
        # Copper: ~12 Grad daneben und ~10 Grad zu tief (Fadenkreuz Richtung Boden),
        # Champion: ~2 Grad, fast genau auf Kopfhöhe [S]
        self.yaw_err = rng.gauss(0.0, 0.035 + 0.17 * (1.0 - q))
        self.pitch_err = -(0.015 + 0.16 * (1.0 - q)) + rng.gauss(0.0, 0.015 + 0.05 * (1.0 - q))
        self.edge = rng.random() < 0.15 + 0.8 * q
        self.fix_wall = rng.random() < 0.2 + 0.75 * q
        self.side = 1.0 if rng.random() < 0.5 else -1.0
        self.until = t + rng.uniform(0.8, 2.2) * (1.4 - 0.5 * q)
