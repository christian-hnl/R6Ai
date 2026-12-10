"""Wie menschlich bewegen sich die Bots? Vergleich mit echten Runden.

    python -m r6sim.humanlike                     # Bots mit Bewegungsnetz gegen die Menschen-Referenz
    python -m r6sim.humanlike --compare           # zusätzlich: Bots ohne Netz (Regeln + alte Markov-Kette)
    python -m r6sim.humanlike --human replays/human   # Referenz direkt aus den Rohdaten statt aus motion_human.json
    python -m r6sim.humanlike --detail            # Verhaltens-Kennzahlen (r6data.behavior) Menschen gegen Bots

Gemessen wird genau wie beim Lernen (r6data/train_motion.py), pro Spieler und Sekunde: Tempo in m/s
(insgesamt, unterwegs und am Ort), wie weit der Blick beim Laufen von der Laufrichtung abweicht und wie
stark der Blick gedreht wird. Verglichen werden die Verteilungen mit der Jensen-Shannon-Divergenz
(0 = identisch, 1 = völlig verschieden).
"""
from __future__ import annotations

import argparse
import json
import math
import os
from multiprocessing import Pool
from pathlib import Path

import r6brain  # noqa: F401  (setzt BLAS-Threads, bevor NumPy lädt)
import r6brain.brain as brain_mod
from r6brain import RANKS, Layout
from r6brain.motion import default_motion
from r6data.behavior import FILE as BEHAVIOR_FILE, YAW_TO_HEADING, load_dir as load_rounds, measure as measure_behavior, table
from r6data.train_motion import hists, load_dir, round_rows
from r6sim.sim import DT, FLOOR_H, simulate_round

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAPS = [os.path.join(ROOT, "maps", "lagerhaus.json"), os.path.join(ROOT, "maps", "chalet_approx.json")]


def to_rows(res, layout_path: str) -> list:
    """Simulator-Replay ins Format der echten Runden bringen und messen."""
    rp = res.replay
    frames = []
    for fr in rp["frames"]:
        yaw = fr["yaw"]
        frames.append({"t": fr["t"], "agents": [[g[0], g[2], g[3], g[4], yaw[g[0]]] for g in fr["agents"]
                                                if g[7] and g[0] in yaw]})
    rnd = {"fps": round(1 / DT), "players": [{"slot": a[0], "side": a[1]} for a in res.agents],
           "events": [{"type": "kill", "t": k[0], "victim": k[3]} for k in res.kills], "frames": frames}
    return round_rows(rnd, yaw_offset=0.0, yaw_unit="rad")


def to_round(res) -> dict:
    """Simulator-Replay als Runde im Format der echten Runden (für r6data.behavior)."""
    frames = []
    for fr in res.replay["frames"]:
        yaw = fr["yaw"]
        # Höhe in Metern wie in den echten Runden (der Simulator zählt Etagen): sonst zählten Kills über
        # Etagen erst ab 1,5 Etagen Unterschied und Höhenwechsel auf Treppen fast nie
        frames.append({"t": fr["t"], "agents": [[g[0], g[2], g[3], g[4] * FLOOR_H, math.degrees(yaw[g[0]]) - YAW_TO_HEADING]
                                                for g in fr["agents"] if g[7] and g[0] in yaw]})
    return {"fps": round(1 / DT), "players": [{"slot": a[0], "side": a[1]} for a in res.agents],
            "events": [{"type": "kill", "t": k[0], "killer": k[1], "victim": k[3]} for k in res.kills],
            "frames": frames}


def _detail_job(args):
    path, seeds = args
    L = Layout.load(path)
    return [to_round(simulate_round(L, RANKS[s % len(RANKS)], RANKS[s % len(RANKS)], s, record=True)) for s in seeds]


def detail(rounds: int, pool: Pool, seed: int = 7000) -> dict:
    """Verhaltens-Kennzahlen der Bots (wie r6data.behavior für Menschen)."""
    per = max(1, rounds // (len(MAPS) * 4))
    jobs = [(m, [seed + mi * 10000 + p * per + i for i in range(per)]) for mi, m in enumerate(MAPS) for p in range(4)]
    return measure_behavior([r for part in pool.map(_detail_job, jobs, chunksize=1) for r in part])


def _job(args):
    use_motion, path, seeds = args
    brain_mod.USE_MOTION = bool(use_motion)
    L = Layout.load(path)
    rows = []
    for s in seeds:
        rank = RANKS[s % len(RANKS)]
        rows += to_rows(simulate_round(L, rank, rank, s, record=True), path)
    return rows


KEYS = ("speed_all", "speed_travel", "speed_hold", "look", "turn")
LABEL = {"speed_all": "Tempo gesamt", "speed_travel": "Tempo unterwegs", "speed_hold": "Tempo am Ort",
         "look": "Blick", "turn": "Drehung"}


def js(p, q) -> float:
    p, q = np.asarray(p) + 1e-9, np.asarray(q) + 1e-9
    p, q = p / p.sum(), q / q.sum()
    m = (p + q) / 2
    return float(0.5 * (p * np.log2(p / m)).sum() + 0.5 * (q * np.log2(q / m)).sum())


def measure(use_motion, rounds: int, pool: Pool, seed: int = 4242) -> list:
    per = max(1, rounds // (len(MAPS) * 4))
    jobs = [(use_motion, m, [seed + mi * 10000 + p * per + i for i in range(per)]) for mi, m in enumerate(MAPS)
            for p in range(4)]
    rows = []
    for r in pool.map(_job, jobs, chunksize=1):
        rows += r
    return rows


def compare(rows, ref: dict) -> dict:
    """Abstand der Bot-Verteilungen zu den Menschen (Jensen-Shannon je Größe, 0 = gleich)."""
    h = hists(rows)
    out = {k: round(js(h[k], ref[k]), 4) for k in KEYS}
    out["mittel"] = round(float(np.mean([out[k] for k in KEYS])), 4)
    out["look_mean_deg"] = h["look_mean_deg"]
    out["travel_share"] = h["travel_share"]
    out["run_share"] = round(float(sum(h["speed_travel"][-3:])), 3)     # ab 3,5 m/s unterwegs
    out["still_share"] = h["speed_all"][0]
    out["hists"] = h
    return out


def report(name: str, rows, ref: dict) -> dict:
    out = compare(rows, ref)
    print(f"{name:<24} " + "  ".join(f"{LABEL[k]} {out[k]:.3f}" for k in KEYS) + f"  | Mittel {out['mittel']:.3f}")
    print(f"{'':<24} Blick im Mittel {out['look_mean_deg']:.0f}°, rennt {100 * out['run_share']:.0f} % der Sekunden "
          f"unterwegs, steht still {100 * out['still_share']:.0f} %, unterwegs {100 * out['travel_share']:.0f} %")
    return out


def main():
    ap = argparse.ArgumentParser(description="Bewegung der Bots gegen echte Runden messen")
    ap.add_argument("--rounds", type=int, default=80)
    ap.add_argument("--human", help="Ordner mit echten Runden (sonst Referenz aus motion_human.json)")
    ap.add_argument("--compare", action="store_true", help="auch ohne Bewegungsnetz (alte Markov-Kette) messen")
    ap.add_argument("--detail", action="store_true",
                    help="Verhaltens-Kennzahlen (Stop and Go, Drehung, Kills) der Bots neben denen der Menschen")
    ap.add_argument("--json", help="Ergebnis als JSON speichern")
    args = ap.parse_args()
    if args.detail:
        if args.human:
            human = measure_behavior(load_rounds(Path(args.human)))
        else:
            human = json.loads(Path(BEHAVIOR_FILE).read_text(encoding="utf-8"))
        with Pool(os.cpu_count()) as pool:
            bots = detail(args.rounds, pool)
        print(f"Menschen: {human['rounds']} Runden, {human['kills']} Kills | Bots: {bots['rounds']} Runden, "
              f"{bots['kills']} Kills")
        print(table({"Menschen": human, "Bots": bots}, ref="Menschen"))
        if args.json:
            Path(args.json).write_text(json.dumps({"human": human, "bots": bots}, indent=1), encoding="utf-8")
        return
    if args.human:
        ref = hists([r for v in load_dir(Path(args.human)).values() for r in v])
    else:
        ref = default_motion().meta["human"]
    print("Abstand zu echten Runden (Jensen-Shannon, 0 = gleich verteilt wie Menschen)")
    print(f"{'Mensch (Referenz)':<24} Blick im Mittel {ref['look_mean_deg']:.0f}°, rennt "
          f"{100 * sum(ref['speed_travel'][-3:]):.0f} % der Sekunden unterwegs, steht still "
          f"{100 * ref['speed_all'][0]:.0f} %, unterwegs {100 * ref['travel_share']:.0f} %")
    res = {}
    with Pool(os.cpu_count()) as pool:
        if args.compare:
            res["ohne_netz"] = report("Bots ohne Netz", measure(False, args.rounds, pool), ref)
        res["netz"] = report("Bots mit Bewegungsnetz", measure(True, args.rounds, pool), ref)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)


if __name__ == "__main__":
    main()
