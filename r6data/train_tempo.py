"""Lernt den Bewegungsrhythmus aus importierten Runden: python -m r6data.train_tempo [replays/human]

Prüft per Kreuzvalidierung über ganze Matches, ob das Modell unbekannte Runden besser vorhersagt als
eine Kette ohne Lage-Information und als die reine Häufigkeit jeder Klasse.
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

from r6brain.tempo import CLASSES, context

LIMITS = (0.5, 1.45, 2.2, 3.65, 5.05)     # Mitte zwischen den Tempo-Werten des Simulators (m/s)
TRAVEL = (3, 4.0)                          # unterwegs: in +-3 s mindestens 4 m vom Fleck gekommen
PRIOR = 30.0                               # Gewicht der allgemeinen Kette in seltenen Lagen


def speed_index(v: float) -> int:
    return sum(v >= x for x in LIMITS)


def sequences(rnd: dict) -> list[tuple]:
    """(Lage, Klasse vorher, Klasse jetzt) pro Spieler und Sekunde, nur während er unterwegs ist.

    Wann ein Bot an seinem Ziel steht, entscheidet r6brain selbst; sonst würde Stehen doppelt zählen.
    """
    fps, side = rnd["fps"], {p["slot"]: p["side"] for p in rnd["players"]}
    pos: dict = defaultdict(dict)
    for f, fr in enumerate(rnd["frames"]):
        for a in fr["agents"]:
            pos[a[0]][f] = a[1:3]
    kills = [e["t"] for e in rnd["events"]]
    out = []
    for slot, p in pos.items():
        prev = None
        for f in range(min(p), max(p) - fps + 1, fps):
            if any(i not in p for i in range(f, f + fps + 1)):
                prev = None
                continue
            now = speed_index(sum(math.dist(p[i], p[i + 1]) for i in range(f, f + fps)))
            a, b = p.get(f - TRAVEL[0] * fps, p[min(p)]), p.get(f + TRAVEL[0] * fps, p[max(p)])
            if prev is not None and math.dist(a, b) >= TRAVEL[1]:
                t = f / fps
                last = max((k for k in kills if k <= t), default=None)
                out.append((context(side[slot], t, None if last is None else t - last), prev, now))
            prev = now
    return out


def fit(rows: list[tuple]) -> dict:
    n = len(CLASSES)
    base = {s: [[1.0] * n for _ in range(n)] for s in ("attack", "defend")}
    ctx: dict = defaultdict(lambda: [[0.0] * n for _ in range(n)])
    for c, a, b in rows:
        base[c.split("|")[0]][a][b] += 1
        ctx[c][a][b] += 1
    out = {}
    for c, m in ctx.items():
        prior = base[c.split("|")[0]]
        out[c] = [[(x + PRIOR * q / sum(pr)) / (sum(row) + PRIOR) for x, q in zip(row, pr)]
                  for row, pr in zip(m, prior)]
    return out


def loss(table: dict, rows: list[tuple]) -> float:
    return -sum(math.log(table[c][a][b]) if c in table else math.log(1 / len(CLASSES)) for c, a, b in rows) / len(rows)


def flat(rows: list[tuple], keep_prev: bool) -> list[tuple]:
    """Vergleichsmodelle: ohne Lage, wahlweise auch ohne vorherige Klasse."""
    return [(c.split("|")[0] + "|0|0", a if keep_prev else 0, b) for c, a, b in rows]


def main():
    src = Path(sys.argv[1] if len(sys.argv) > 1 else "replays/human")
    matches: dict = defaultdict(list)
    n = 0
    for f in sorted(src.glob("*-r*.json")):
        matches[f.name.split("-")[0]] += sequences(json.loads(f.read_text(encoding="utf-8")))
        n += 1
    if len(matches) < 2:
        raise SystemExit("Mindestens zwei Matches nötig (zuerst: python -m r6data).")
    res = {"nur Häufigkeit": 0.0, "Kette": 0.0, "Kette mit Lage": 0.0}
    total = sum(map(len, matches.values()))
    for m, test in matches.items():
        train = [r for k, v in matches.items() if k != m for r in v]
        w = len(test) / total
        res["nur Häufigkeit"] += w * loss(fit(flat(train, False)), flat(test, False))
        res["Kette"] += w * loss(fit(flat(train, True)), flat(test, True))
        res["Kette mit Lage"] += w * loss(fit(train), test)
    res = {k: round(v, 4) for k, v in res.items()}
    print("Vorhersagefehler auf ungesehenen Matches (kleiner = besser):", res)
    table = fit([r for v in matches.values() for r in v])
    table = {c: [[round(x, 4) for x in row] for row in m] for c, m in sorted(table.items())}
    Path("r6brain/tempo_human.json").write_text(json.dumps(
        {"rounds": n, "steps": total, "cv_loss": res, "classes": CLASSES, "transitions": table},
        ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
