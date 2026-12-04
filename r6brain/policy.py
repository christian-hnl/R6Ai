"""Gelernte Entscheidungen (Self-Play), mit menschlichen Grenzen.

Die Regeln in brain.py legen fest, WAS ein Mensch dieses Rangs typischerweise tut (Prior,
aus der Recherche). Diese Policy lernt aus Self-Play dazu, WANN welche Option Runden gewinnt:
pro Entscheidungspunkt (losgehen oder weiter drohnen, Execute, planten oder auf Deckung warten,
Duell annehmen oder nachsetzen, rotieren, Retake ...) schätzt ein kleines lineares Modell die
Siegchance jeder Option aus dem, was der Bot gerade weiß.

Gewählt wird nicht die beste Option, sondern menschlich verrauscht:

    Logit(Option) = log(Prior des Rangs) + Rationalität * K * (Siegchance - Durchschnitt)

Die Rationalität steigt mit dem Rang (Copper folgt fast nur seinen Gewohnheiten, Champion
spielt, was gewinnt) und sinkt mit Tilt. Mechanik und Wahrnehmung bleiben in jedem Fall
begrenzt (Reaktionszeit, Streuung, nur Sicht/Sound/Drohne/Callouts): die Policy sieht nur
Merkmale aus der Observation und dem eigenen Gedächtnis des Bots.

Kennt keinen Simulator. Gewichte liegen in policy_weights.json (nur Zahlen, keine Spieldaten).
"""
from __future__ import annotations

import json
import math
import random
from functools import lru_cache
from pathlib import Path

N_BASE = 16          # Merkmale vor der Rang-Verdopplung (siehe Brain._feats)
N_FEATS = 2 * N_BASE
K_ADVANTAGE = 10.0   # 10 Prozentpunkte mehr Siegchance = Logit +1 bei Rationalität 1
MAX_SHIFT = 2.0

FEATURE_NAMES = ["bias", "restzeit", "rundenzeit", "mitspieler", "gegner", "ueberzahl", "hp",
                 "gegner_nah", "gegner_bekannt", "mitspieler_nah", "geplantet", "defuser",
                 "weg_zur_site", "extra1", "extra2", "extra3"]


def _sigmoid(z: float) -> float:
    if z < -30:
        return 0.0
    if z > 30:
        return 1.0
    return 1.0 / (1.0 + math.exp(-z))


class DecisionPolicy:
    def __init__(self, weights: dict | None = None, meta: dict | None = None):
        self.w: dict[str, dict[str, list[float]]] = weights or {}
        self.meta = meta or {}

    # ------------------------------------------------------------ Auswerten
    def value(self, name: str, option: str, x: list[float]) -> float:
        """Geschätzte Siegchance, wenn man hier diese Option wählt (0,5 = unbekannt)."""
        w = self.w.get(name, {}).get(option)
        if w is None:
            return 0.5
        return _sigmoid(sum(a * b for a, b in zip(w, x)))

    def probs(self, name: str, options: list[str], priors: list[float], x: list[float],
              rationality: float) -> list[float]:
        qs = [self.value(name, o, x) for o in options]
        ps = [max(p, 1e-4) for p in priors]
        tot = sum(ps)
        mean = sum(p * q for p, q in zip(ps, qs)) / tot
        # Deckel: das Gelernte verschiebt eine Gewohnheit höchstens um MAX_SHIFT Logits (Faktor ~7 in den
        # Chancen), damit auch ein Champion nie eine Gewohnheit komplett ablegt
        logits = [math.log(p) + max(-MAX_SHIFT, min(MAX_SHIFT, rationality * K_ADVANTAGE * (q - mean)))
                  for p, q in zip(ps, qs)]
        m = max(logits)
        e = [math.exp(l - m) for l in logits]
        s = sum(e)
        return [v / s for v in e]

    def choose(self, name: str, options: list[str], priors: list[float], x: list[float],
               rationality: float, rng: random.Random, explore: float = 0.0) -> str:
        pr = self.probs(name, options, priors, x, rationality)
        if explore > 0:
            n = len(options)
            pr = [(1 - explore) * p + explore / n for p in pr]
        r = rng.random()
        for o, p in zip(options, pr):
            r -= p
            if r <= 0:
                return o
        return options[-1]

    # --------------------------------------------------------------- Lernen
    def update(self, name: str, option: str, x: list[float], won: float, lr: float,
               l2: float = 1e-4) -> float:
        """Ein Schritt logistische Regression: Runde gewonnen (1) oder verloren (0)."""
        opts = self.w.setdefault(name, {})
        w = opts.get(option)
        if w is None:
            w = opts[option] = [0.0] * len(x)
        q = _sigmoid(sum(a * b for a, b in zip(w, x)))
        g = lr * (won - q)
        for i, xi in enumerate(x):
            w[i] += g * xi - lr * l2 * w[i]
        return q

    # ----------------------------------------------------------- Persistenz
    def to_dict(self) -> dict:
        return {"version": 1, "n_feats": N_FEATS, "meta": self.meta,
                "weights": {n: {o: [round(v, 5) for v in w] for o, w in opts.items()}
                            for n, opts in sorted(self.w.items())}}

    @classmethod
    def from_dict(cls, d: dict) -> "DecisionPolicy":
        if d.get("n_feats", N_FEATS) != N_FEATS:
            return cls()
        return cls({n: {o: list(w) for o, w in opts.items()} for n, opts in d.get("weights", {}).items()},
                   d.get("meta", {}))

    def save(self, path: str | Path):
        Path(path).write_text(json.dumps(self.to_dict(), ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "DecisionPolicy":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


WEIGHTS_FILE = Path(__file__).with_name("policy_weights.json")


@lru_cache(maxsize=1)
def default_policy() -> DecisionPolicy | None:
    """Die mitgelieferte, per Self-Play trainierte Policy (None, wenn keine Datei da ist)."""
    return DecisionPolicy.load(WEIGHTS_FILE) if WEIGHTS_FILE.exists() else None
