"""Scorecard: Wie nah sind die Bots an den Zielwerten aus der Recherche?

    python -m r6sim.bench                      # alle Ränge, beide Maps
    python -m r6sim.bench --rounds 300 --ranks copper gold champion
    python -m r6sim.bench --rules              # nur Regeln, ohne gelernte Entscheidungen
    python -m r6sim.bench --json runs/bench.json

Gemessen wird gleicher Rang gegen gleichen Rang (Angriffs-Winrate, Rundenlänge, Plant-Versuch
wenn möglich, Headshot-Anteil, erstes Gefecht = erster Spieler am Boden oder tot) und ein Rang gegen den nächsttieferen (K/D). Die Zielbänder
stehen in docs/R6_VERHALTEN_RECHERCHE.md (Abschnitte 3 und 8) und sind dort als belegt,
plausibel oder geschätzt markiert; fast alle sind Schätzungen, weil es pro Rang keine
öffentlichen Aggregate gibt.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
from multiprocessing import Pool

from r6brain import RANKS, Layout
from r6sim.sim import simulate_round

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAPS = [os.path.join(ROOT, "maps", "lagerhaus.json"), os.path.join(ROOT, "maps", "chalet_approx.json")]

# Zielwerte je Rang (Copper .. Champion), Recherche 3.5 und 8
T_ROUND_S = [80, 90, 95, 105, 115, 120, 130, 135]         # Median Aktionsphase
T_HS = [0.33, 0.37, 0.41, 0.45, 0.49, 0.53, 0.56, 0.60]   # Headshot-Anteil der Kills
T_PLANT = [0.2, 0.25, 0.3, 0.4, 0.5, 0.55, 0.65, 0.75]    # Plant-Versuch, wenn möglich (Obergrenze)
T_FIRST = [20, 25, 30, 40, 55, 65, 80, 90]                # erstes Gefecht, s nach Aktionsstart


def targets(rank: str) -> dict:
    i = RANKS.index(rank)
    return {
        "attack_wr": (0.40 if i < 3 else 0.45, 0.55),
        "round_s": (T_ROUND_S[i] * 0.85, T_ROUND_S[i] * 1.15),
        "hs": (T_HS[i] - 0.05, T_HS[i] + 0.05),
        # Anteil der Runden mit Plant-Versuch, wenn der Träger ungestört in der Site stand
        "plant_try": (T_PLANT[i] - 0.15, T_PLANT[i] + 0.15),
        "first_kill_s": (T_FIRST[i] * 0.7, T_FIRST[i] * 1.4),
        "kd_up": (1.1, 1.5),
    }


def _job(args):
    path, atk, dfn, seeds, policies = args
    L = Layout.load(path)
    out = []
    for s in seeds:
        r = simulate_round(L, atk, dfn, s, policies=policies)
        out.append((r.winner, r.reason, r.duration, r.planted,
                    r.first_contact,   # erstes Gefecht: erster Spieler am Boden oder tot
                    sum(1 for k in r.kills if k[2] == "attack"), sum(1 for k in r.kills if k[2] == "defend"),
                    sum(1 for k in r.kills if k[4]), len(r.kills), r.plant_possible, r.plant_tried))
    return atk, dfn, out


def run(ranks: list[str], rounds: int, maps: list[str] | None = None, seed: int = 1000,
        policies: dict | None = None, procs: int | None = None, cross: bool = True) -> dict:
    """Ergebnis pro Rang: Messwerte, Zielband und ob getroffen."""
    maps = maps or MAPS
    per = max(1, rounds // len(maps))
    jobs = []
    for r in ranks:
        for mi, m in enumerate(maps):
            seeds = [seed + mi * 100000 + i for i in range(per)]
            jobs.append((m, r, r, seeds, policies))
            i = RANKS.index(r)
            if cross and i > 0:
                half = seeds[: max(1, per // 2)]
                jobs.append((m, r, RANKS[i - 1], half, policies))
                jobs.append((m, RANKS[i - 1], r, half, policies))
    if procs == 1:
        results = [_job(j) for j in jobs]
    else:
        with Pool(procs or os.cpu_count()) as pool:
            results = pool.map(_job, jobs, chunksize=1)
    out = {}
    for r in ranks:
        same = [x for a, d, rows in results if a == r and d == r for x in rows]
        n = len(same)
        kills = sum(x[8] for x in same)
        reasons: dict = {}
        for x in same:
            reasons[x[1]] = reasons.get(x[1], 0) + 1
        firsts = [x[4] for x in same if x[4] is not None]
        m = {"n": n,
             "attack_wr": round(sum(x[0] == "attack" for x in same) / n, 3),
             "round_s": round(statistics.median(x[2] for x in same), 1),
             "hs": round(sum(x[7] for x in same) / max(kills, 1), 3),
             "plant": round(sum(x[3] for x in same) / n, 3),
             "plant_try": round(sum(x[10] for x in same) / max(1, sum(x[9] for x in same)), 3),
             "first_kill_s": round(statistics.median(firsts), 1) if firsts else None,
             "reasons": {k: round(v / n, 3) for k, v in sorted(reasons.items())}}
        # K/D des höheren Rangs gegen den nächsttieferen (beide Seiten gemischt)
        i = RANKS.index(r)
        up = dn = 0
        for a, d, rows in results:
            if i > 0 and a == r and d == RANKS[i - 1]:
                up += sum(x[5] for x in rows)
                dn += sum(x[6] for x in rows)
            elif i > 0 and d == r and a == RANKS[i - 1]:
                up += sum(x[6] for x in rows)
                dn += sum(x[5] for x in rows)
        m["kd_up"] = round(up / dn, 2) if dn else None
        t = targets(r)
        m["ok"] = {k: (m[k] is not None and lo <= m[k] <= hi) for k, (lo, hi) in t.items()
                   if not (k == "kd_up" and m[k] is None)}
        m["target"] = {k: [round(lo, 2), round(hi, 2)] for k, (lo, hi) in t.items()}
        out[r] = m
    return out


LABELS = [("attack_wr", "Angriff gewinnt"), ("round_s", "Runde (Median s)"), ("plant_try", "Plant-Versuch"),
          ("hs", "Headshot-Anteil"), ("first_kill_s", "Erstes Gefecht s"), ("kd_up", "K/D vs. Rang darunter")]


def table(res: dict) -> str:
    lines = [f"{'Rang':<10}" + "".join(f"{lab:>26}" for _, lab in LABELS)]
    hit = total = 0
    for rank, m in res.items():
        row = f"{rank:<10}"
        for k, _ in LABELS:
            v = m[k]
            if v is None or k not in m["ok"]:
                row += f"{'-':>26}"
                continue
            lo, hi = m["target"][k]
            ok = m["ok"][k]
            hit += ok
            total += 1
            row += f"{f'{v:g} [{lo:g}-{hi:g}] ' + ('ok' if ok else '!!'):>26}"
        lines.append(row)
    lines.append(f"Im Zielband: {hit} von {total}")
    return "\n".join(lines)


def score(res: dict) -> tuple[int, int]:
    hit = sum(sum(m["ok"].values()) for m in res.values())
    return hit, sum(len(m["ok"]) for m in res.values())


def main():
    ap = argparse.ArgumentParser(description="Scorecard der Bots gegen die Recherche-Zielwerte")
    ap.add_argument("--rounds", type=int, default=200, help="Runden pro Rang (gleicher Rang)")
    ap.add_argument("--ranks", nargs="*", default=RANKS)
    ap.add_argument("--seed", type=int, default=1000)
    ap.add_argument("--rules", action="store_true", help="ohne gelernte Entscheidungen")
    ap.add_argument("--json", help="Ergebnis zusätzlich als JSON speichern")
    ap.add_argument("--per-map", action="store_true", help="jede Map einzeln werten (Summe über beide Maps)")
    args = ap.parse_args()
    pol = {"attack": False, "defend": False} if args.rules else None
    if args.per_map:
        total = [0, 0]
        out = {}
        for m in MAPS:
            res = run(args.ranks, args.rounds, maps=[m], seed=args.seed, policies=pol)
            print(os.path.basename(m))
            print(table(res))
            h, n = score(res)
            total[0] += h
            total[1] += n
            out[os.path.basename(m)] = res
        print(f"Summe beider Maps im Zielband: {total[0]} von {total[1]}")
        if args.json:
            os.makedirs(os.path.dirname(args.json) or ".", exist_ok=True)
            with open(args.json, "w", encoding="utf-8") as f:
                json.dump(out, f, indent=1, ensure_ascii=False)
        return
    res = run(args.ranks, args.rounds, seed=args.seed, policies=pol)
    print(table(res))
    for rank, m in res.items():
        print(f"{rank:<10} geplantet in {m['plant']:.0%} der Runden, Rundenende: {m['reasons']}")
    if args.json:
        os.makedirs(os.path.dirname(args.json) or ".", exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
