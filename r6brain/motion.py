"""Menschliche Bewegung, gelernt aus echten Runden (Imitation Learning, r6data/train_motion.py).

Ein kleines neuronales Netz sagt für die nächste Sekunde voraus, wie ein Mensch in dieser Lage
unterwegs ist:

* **Tempo** (stehen, schleichen, vorsichtig, gehen, laufen, sprinten) als Verteilung,
* **Blick**: wie weit er von der Laufrichtung wegschaut (Ecken checken, Umschauen), als stetiger
  Winkel in Grad (aus einer Verteilung über Winkelbereiche gezogen).

Eingaben sind nur Dinge, die ein Spieler selbst weiß: Seite, Zeit, Zeit seit dem letzten Kill,
eigenes Tempo und Blick der letzten Sekunde, lebende Mitspieler/Gegner, Abstand zu Mitspielern.
Die Datei motion_human.json enthält nur Netzgewichte und zusammengefasste Häufigkeiten, keine
Spielerdaten.
"""
from __future__ import annotations

import json
import random
from functools import lru_cache
from pathlib import Path

import numpy as np

from .nn import MLP, softmax

CLASSES = ("hold", "sneak", "careful", "walk", "run", "sprint")
LOOK_EDGES = (0, 15, 35, 60, 90, 135, 180)     # Grad Abweichung des Blicks von der Laufrichtung
N_LOOK = len(LOOK_EDGES) - 1
N_IN = 17
FILE = Path(__file__).with_name("motion_human.json")


def features(atk: bool, t: float, since_kill: float | None, prev_cls: int, prev_look_deg: float,
             mates_alive: int, enemies_alive: int, near_mate_m: float | None, mates_8m: int) -> list[float]:
    x = [1.0, float(atk), min(t, 180.0) / 180.0, (min(t, 180.0) / 180.0) ** 2,
         float(since_kill is not None), min(since_kill if since_kill is not None else 30.0, 30.0) / 30.0]
    oh = [0.0] * len(CLASSES)
    oh[max(0, min(len(CLASSES) - 1, prev_cls))] = 1.0
    x += oh
    x += [min(abs(prev_look_deg), 180.0) / 180.0, mates_alive / 4.0, enemies_alive / 5.0,
          min(near_mate_m if near_mate_m is not None else 30.0, 30.0) / 30.0, min(mates_8m, 4) / 4.0]
    return x


class MotionModel:
    def __init__(self, net: MLP, meta: dict | None = None):
        self.net = net
        self.meta = meta or {}

    def predict(self, x) -> tuple[np.ndarray, np.ndarray]:
        out = self.net.forward(np.asarray(x, dtype=np.float64).reshape(-1, N_IN))
        return softmax(out[:, :len(CLASSES)]), softmax(out[:, len(CLASSES):])

    def sample(self, x: list[float], rng: random.Random) -> tuple[int, float]:
        """(Tempo-Klasse, Blickabweichung in Grad mit Vorzeichen) für die nächste Sekunde."""
        pt, pl = self.predict(x)
        c = rng.choices(range(len(CLASSES)), pt[0].tolist())[0]
        b = rng.choices(range(N_LOOK), pl[0].tolist())[0]
        deg = rng.uniform(LOOK_EDGES[b], LOOK_EDGES[b + 1])
        return c, deg if rng.random() < 0.5 else -deg

    def to_dict(self) -> dict:
        return {"version": 1, "n_in": N_IN, "classes": CLASSES, "look_edges": LOOK_EDGES,
                "meta": self.meta, "net": self.net.to_dict()}

    @classmethod
    def from_dict(cls, d: dict) -> "MotionModel | None":
        if d.get("n_in") != N_IN:
            return None
        return cls(MLP.from_dict(d["net"]), d.get("meta", {}))

    def save(self, path=FILE):
        Path(path).write_text(json.dumps(self.to_dict(), ensure_ascii=False), encoding="utf-8")


@lru_cache(maxsize=1)
def default_motion() -> MotionModel | None:
    return MotionModel.from_dict(json.loads(FILE.read_text(encoding="utf-8"))) if FILE.exists() else None
