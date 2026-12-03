"""Strategie-Lernen: erster echter Lernbaustein der KI.

Pro Map, Rang und Seite lernt ein Bandit, welcher Team-Plan Runden gewinnt:
- Angriff: Tempo (rush / default / slow) x Split (alle über Main oder Main + Pinch)
- Verteidigung: Anzahl Roamer (0 bis 3)

Die Pläne werden weiterhin von "menschlichen" Bots des jeweiligen Rangs
ausgeführt; gelernt wird nur, welcher Plan zu diesem Rang auf dieser Map passt.
Kennt keinen Simulator (nur Plan-Dicts und Belohnungen 0/1), bleibt also portabel.
"""
from __future__ import annotations

import math
import random

ARMS: dict[str, list[dict]] = {
    "attack": [{"tempo": t, "split": s} for t in ("rush", "default", "slow") for s in (False, True)],
    "defend": [{"n_roam": n} for n in (0, 1, 2, 3)],
}


def arm_label(side: str, plan: dict | None) -> str:
    if plan is None:
        return "Basis (ungelernt)"
    if side == "attack":
        return f"{plan['tempo']}{' + Pinch' if plan['split'] else ''}"
    return f"{plan['n_roam']} Roamer"


class StrategyLearner:
    """Softmax-Bandit mit laufendem Mittelwert und sinkender Exploration.

    Damit nicht jeder Rang bei null anfängt, wird der Rang-Wert zum Map-Wert
    (alle Ränge zusammen) hin geschrumpft: wenig eigene Spiele -> Map-Wissen zählt
    mehr, viele eigene Spiele -> der Rang entscheidet selbst.
    """

    def __init__(self, temp0: float = 0.25, temp_min: float = 0.03, shrink: float = 40.0):
        self.temp0, self.temp_min, self.shrink = temp0, temp_min, shrink
        self.table: dict[str, dict] = {}

    @staticmethod
    def key(map_name: str, rank: str, side: str) -> str:
        return f"{map_name}|{rank}|{side}"

    def _entry(self, map_name: str, rank: str, side: str) -> dict:
        k = self.key(map_name, rank, side)
        if k not in self.table:
            n = len(ARMS[side])
            self.table[k] = {"n": [0] * n, "v": [0.5] * n}
        return self.table[k]

    def temperature(self, e: dict) -> float:
        return max(self.temp_min, self.temp0 / math.sqrt(1 + sum(e["n"]) / 40))

    def values(self, map_name: str, rank: str, side: str) -> list[float]:
        e = self._entry(map_name, rank, side)
        g = self._entry(map_name, "*", side)
        k = self.shrink
        return [(n * v + k * gv) / (n + k) for n, v, gv in zip(e["n"], e["v"], g["v"])]

    def policy(self, map_name: str, rank: str, side: str) -> list[float]:
        e = self._entry(map_name, rank, side)
        t = self.temperature(e)
        vals = self.values(map_name, rank, side)
        m = max(vals)
        w = [math.exp((v - m) / t) for v in vals]
        s = sum(w)
        return [x / s for x in w]

    def choose(self, map_name: str, rank: str, side: str, rng: random.Random,
               greedy: bool = False) -> tuple[int, dict]:
        e = self._entry(map_name, rank, side)
        if greedy:
            vals = self.values(map_name, rank, side)
            i = max(range(len(vals)), key=lambda j: (vals[j], e["n"][j]))
        else:
            r, i = rng.random(), 0
            for i, p in enumerate(self.policy(map_name, rank, side)):
                r -= p
                if r <= 0:
                    break
        return i, dict(ARMS[side][i])

    def update(self, map_name: str, rank: str, side: str, arm: int, reward: float):
        for r in (rank, "*"):
            e = self._entry(map_name, r, side)
            e["n"][arm] += 1
            lr = max(1.0 / e["n"][arm], 0.01)   # Mittelwert, später gleitend (Gegner lernen mit)
            e["v"][arm] += lr * (reward - e["v"][arm])

    def summary(self, map_name: str, rank: str, side: str) -> dict:
        e = self._entry(map_name, rank, side)
        pol = self.policy(map_name, rank, side)
        vals = self.values(map_name, rank, side)
        best = max(range(len(pol)), key=lambda j: pol[j])
        ent = -sum(p * math.log(p) for p in pol if p > 0) / math.log(len(pol))
        return {"best": arm_label(side, ARMS[side][best]), "p_best": round(pol[best], 3),
                "certainty": round(1 - ent, 3), "games": sum(e["n"]),
                "arms": [{"label": arm_label(side, a), "p": round(p, 3), "v": round(v, 3), "n": n}
                         for a, p, v, n in zip(ARMS[side], pol, vals, e["n"])]}

    def to_dict(self) -> dict:
        return {"version": 1, "table": self.table}

    @classmethod
    def from_dict(cls, d: dict) -> "StrategyLearner":
        s = cls()
        s.table = d.get("table", {})
        return s
