"""Bewegungsrhythmus, gelernt aus echten Runden (Imitation Learning, siehe r6data/train_tempo.py).

Eine Markov-Kette über Tempo-Klassen: Wie wahrscheinlich wechselt ein Mensch in dieser Lage von
"steht" zu "schleicht", von "geht" zu "rennt" usw.? Schrittweite: eine Sekunde.
Die Datei tempo_human.json enthält nur zusammengefasste Wahrscheinlichkeiten, keine Spielerdaten.
"""
from __future__ import annotations

import json
import random
from functools import lru_cache
from pathlib import Path

CLASSES = ("hold", "sneak", "careful", "walk", "run", "sprint")
PHASES = (20.0, 45.0, 90.0)          # Grenzen in Sekunden seit Beginn der Action-Phase


def context(team: str, t: float, since_kill: float | None) -> str:
    phase = sum(t >= p for p in PHASES)
    return f"{team}|{phase}|{int(since_kill is not None and since_kill < 8)}"


@lru_cache(maxsize=1)
def load() -> dict:
    path = Path(__file__).with_name("tempo_human.json")
    return json.loads(path.read_text(encoding="utf-8"))["transitions"] if path.exists() else {}


class Tempo:
    def __init__(self, rng: random.Random, table: dict | None = None):
        self.rng = rng
        self.table = load() if table is None else table
        self.state = "walk"
        self.next_t = 0.0

    def step(self, team: str, t: float, since_kill: float | None = None) -> str | None:
        """Aktuelle Tempo-Klasse; None, wenn kein gelerntes Modell vorliegt."""
        rows = self.table.get(context(team, t, since_kill))
        if not rows:
            return None
        if t >= self.next_t:
            self.next_t = t + 1.0
            self.state = self.rng.choices(CLASSES, rows[CLASSES.index(self.state)])[0]
        return self.state
