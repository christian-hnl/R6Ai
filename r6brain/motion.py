"""Menschliche Bewegung, gelernt aus echten Runden (Imitation Learning, r6data/train_motion.py).

Version 2: Das Netz steuert die Bewegung **stufenlos und in jeder Lage**, nicht mehr nur eine von sechs
Tempo-Klassen unterwegs. Pro Sekunde sagt es für einen Spieler in dieser Lage voraus:

* **Tempo in m/s** (0 = stehen bis Sprint), auch beim Halten: steht jemand ganz still oder bewegt er sich
  ein Stück (Winkel wechseln, kurz rauslehnen)?
* **Blick**: wie weit er beim Laufen von der Laufrichtung wegschaut (Ecken checken, Umschauen),
* **Drehung**: wie stark er den Blick in dieser Sekunde dreht (beim Halten: ruhig zielen oder scannen).

Eingaben sind nur Dinge, die ein Spieler selbst weiß: Seite, Zeit, Zeit seit dem letzten Kill, ob er
gerade irgendwohin unterwegs ist, eigenes Tempo der letzten drei Sekunden, letzter Blick und letzte Drehung,
lebende Mitspieler/Gegner, Abstand zu Mitspielern und zum nächsten Gegner, von dem er weiß.
Die Datei motion_human.json enthält nur Netzgewichte und zusammengefasste Häufigkeiten, keine Spielerdaten.
"""
from __future__ import annotations

import json
import random
from functools import lru_cache
from pathlib import Path

import numpy as np

from .nn import MLP, softmax

CLASSES = ("hold", "sneak", "careful", "walk", "run", "sprint")   # Namen der Tempo-Stufen der Engine
SPEED_EDGES = (0.0, 0.15, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.5)   # m/s
LOOK_EDGES = (0, 8, 15, 25, 35, 60, 90, 135, 180)     # Grad Abweichung des Blicks von der Laufrichtung
TURN_EDGES = (0, 3, 10, 25, 50, 90, 180)              # Grad Blickdrehung pro Sekunde
N_SPEED, N_LOOK, N_TURN = len(SPEED_EDGES) - 1, len(LOOK_EDGES) - 1, len(TURN_EDGES) - 1
N_IN = 21
V_MAX = 5.0
FILE = Path(__file__).with_name("motion_human.json")


def bin_of(edges, v: float) -> int:
    return min(len(edges) - 2, sum(v >= e for e in edges[1:-1]))


def speed_class(v: float) -> str:
    """Tempo-Stufe der Engine (für Lautstärke und Zielgenauigkeit) zu einem Tempo in m/s."""
    return CLASSES[sum(v >= x for x in (0.15, 1.3, 2.0, 3.2, 4.1))]


def features(atk: bool, t: float, since_kill: float | None, travel: bool, v_hist, prev_look: float | None,
             prev_turn: float, mates_alive: int, enemies_alive: int, near_mate_m: float | None, mates_8m: int,
             near_enemy_m: float | None) -> list[float]:
    """v_hist: eigenes Tempo (m/s) der letzten drei Sekunden, jüngste zuerst."""
    tt = min(t, 180.0) / 180.0
    v = [min(x, V_MAX) / V_MAX for x in (list(v_hist) + [0.0, 0.0, 0.0])[:3]]
    return [1.0, float(atk), tt, tt * tt,
            float(since_kill is not None), min(since_kill if since_kill is not None else 30.0, 30.0) / 30.0,
            float(travel), v[0], v[1], v[2], float(v[0] < 0.03), float(v[0] > 0.75),
            float(prev_look is not None), min(abs(prev_look or 0.0), 180.0) / 180.0,
            min(abs(prev_turn), 180.0) / 180.0,
            mates_alive / 4.0, enemies_alive / 5.0,
            min(near_mate_m if near_mate_m is not None else 30.0, 30.0) / 30.0, min(mates_8m, 4) / 4.0,
            float(near_enemy_m is not None), min(near_enemy_m if near_enemy_m is not None else 40.0, 40.0) / 40.0]


def look_inputs(x, v) -> np.ndarray:
    """Eingaben des Blick-Netzes: die Lage plus das Tempo dieser Sekunde (wer sprintet, schaut nach vorn)."""
    x = np.asarray(x, dtype=np.float64).reshape(-1, N_IN)
    v = np.minimum(np.asarray(v, dtype=np.float64).reshape(-1, 1), V_MAX) / V_MAX
    return np.hstack([x, v, v * v, (v > 0.75).astype(np.float64)])


class MotionModel:
    """Zwei Netze: Tempo aus der Lage, danach Blick und Drehung aus Lage **und** gewähltem Tempo."""

    def __init__(self, net: MLP, net2: MLP, meta: dict | None = None):
        self.net, self.net2 = net, net2
        self.meta = meta or {}
        self.sign_keep = float(self.meta.get("look_sign_keep", 0.7))

    def predict_speed(self, x) -> np.ndarray:
        return softmax(self.net.forward(np.asarray(x, dtype=np.float64).reshape(-1, N_IN)))

    def predict_look(self, x, v) -> tuple[np.ndarray, np.ndarray]:
        out = self.net2.forward(look_inputs(x, v))
        return softmax(out[:, :N_LOOK]), softmax(out[:, N_LOOK:])

    def sample(self, x: list[float], rng: random.Random, v: float | None = None) -> tuple[float, float, float]:
        """(Tempo m/s, Blickabweichung in Grad ohne Vorzeichen, Drehung in Grad) für die nächste Sekunde.
        Ist v vorgegeben (z. B. weil die Lage das Tempo erzwingt), wird nur der Blick dazu gezogen."""
        if v is None:
            p = self.predict_speed(x)[0].tolist()
            b = rng.choices(range(N_SPEED), p)[0]
            v = 0.0 if b == 0 else min(4.9, rng.uniform(SPEED_EDGES[b], SPEED_EDGES[b + 1]))
        pl, pt = self.predict_look(x, v)
        bl = rng.choices(range(N_LOOK), pl[0].tolist())[0]
        bt = rng.choices(range(N_TURN), pt[0].tolist())[0]
        return v, rng.uniform(LOOK_EDGES[bl], LOOK_EDGES[bl + 1]), rng.uniform(TURN_EDGES[bt], TURN_EDGES[bt + 1])

    def to_dict(self) -> dict:
        return {"version": 3, "n_in": N_IN, "speed_edges": SPEED_EDGES, "look_edges": LOOK_EDGES,
                "turn_edges": TURN_EDGES, "meta": self.meta, "net": self.net.to_dict(), "net2": self.net2.to_dict()}

    @classmethod
    def from_dict(cls, d: dict) -> "MotionModel | None":
        if d.get("version") != 3 or d.get("n_in") != N_IN or tuple(d.get("speed_edges", ())) != SPEED_EDGES \
                or tuple(d.get("look_edges", ())) != LOOK_EDGES or tuple(d.get("turn_edges", ())) != TURN_EDGES:
            return None
        return cls(MLP.from_dict(d["net"]), MLP.from_dict(d["net2"]), d.get("meta", {}))

    def save(self, path=FILE):
        Path(path).write_text(json.dumps(self.to_dict(), ensure_ascii=False), encoding="utf-8")


@lru_cache(maxsize=1)
def default_motion() -> MotionModel | None:
    return MotionModel.from_dict(json.loads(FILE.read_text(encoding="utf-8"))) if FILE.exists() else None
