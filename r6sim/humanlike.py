"""Wie menschlich bewegen sich die Bots? Vergleich mit echten Runden.

    python -m r6sim.humanlike                     # Bots mit Bewegungsnetz gegen die Menschen-Referenz
    python -m r6sim.humanlike --compare           # zusätzlich: alte Markov-Kette ohne Netz
    python -m r6sim.humanlike --human replays/human   # Referenz direkt aus den Rohdaten statt aus motion_human.json

Gemessen wird genau wie beim Lernen (r6data/train_motion.py): pro Spieler und Sekunde die Tempo-Klasse
(nur unterwegs) und wie weit der Blick von der Laufrichtung abweicht (nur beim Laufen). Verglichen werden
die Verteilungen mit der Jensen-Shannon-Divergenz (0 = identisch, 1 = völlig verschieden) und die
mittlere Blickabweichung in Grad.
"""
from __future__ import annotations

import argparse
import math
import os
from multiprocessing import Pool
from pathlib import Path

import r6brain  # noqa: F401  (setzt BLAS-Threads, bevor NumPy lädt)
import r6brain.brain as brain_mod
from r6brain import RANKS, Layout
from r6brain.motion import CLASSES, N_LOOK, default_motion
from r6data.train_motion import load_dir, round_rows
from r6sim.sim import DT, simulate_round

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


def _job(args):
    use_motion, path, seeds = args
    brain_mod.USE_MOTION = bool(use_motion)
    brain_mod.USE_MOTION_LOOK = use_motion == "look"
    L = Layout.load(path)
    rows = []
    for s in seeds:
        rank = RANKS[s % len(RANKS)]
        rows += to_rows(simulate_round(L, rank, rank, s, record=True), path)
    return rows


def hist(rows) -> tuple[np.ndarray, np.ndarray, float]:
    yc = np.array([r[1] for r in rows])
    yl = np.array([r[2] for r in rows])
    looks = np.array([r[3] for r in rows if not math.isnan(r[3])])
    fc = np.bincount(yc[yc >= 0], minlength=len(CLASSES)).astype(float)
    fl = np.bincount(yl[yl >= 0], minlength=N_LOOK).astype(float)
    return fc / max(1, fc.sum()), fl / max(1, fl.sum()), float(looks.mean()) if len(looks) else float("nan")


def js(p, q) -> float:
    p, q = np.asarray(p) + 1e-9, np.asarray(q) + 1e-9
    p, q = p / p.sum(), q / q.sum()
    m = (p + q) / 2
    return float(0.5 * (p * np.log2(p / m)).sum() + 0.5 * (q * np.log2(q / m)).sum())


def measure(use_motion: bool, rounds: int, pool: Pool, seed: int = 4242) -> list:
    per = max(1, rounds // (len(MAPS) * 4))
    jobs = [(use_motion, m, [seed + mi * 10000 + p * per + i for i in range(per)]) for mi, m in enumerate(MAPS)
            for p in range(4)]
    rows = []
    for r in pool.map(_job, jobs, chunksize=1):
        rows += r
    return rows


def report(name: str, rows, ref_t, ref_l, ref_mean) -> dict:
    t, l, mean = hist(rows)
    out = {"tempo_js": round(js(t, ref_t), 4), "look_js": round(js(l, ref_l), 4), "look_mean_deg": round(mean, 1),
           "tempo": t.round(3).tolist(), "look": l.round(3).tolist()}
    print(f"{name:<22} Tempo JS {out['tempo_js']:.3f}  Blick JS {out['look_js']:.3f}  "
          f"Blick im Mittel {mean:5.1f}° (Mensch {ref_mean:5.1f}°)")
    print(f"{'':<22} Tempo {dict(zip(CLASSES, out['tempo']))}")
    return out


def main():
    ap = argparse.ArgumentParser(description="Bewegung der Bots gegen echte Runden messen")
    ap.add_argument("--rounds", type=int, default=80)
    ap.add_argument("--human", help="Ordner mit echten Runden (sonst Referenz aus motion_human.json)")
    ap.add_argument("--compare", action="store_true", help="auch ohne Bewegungsnetz (alte Markov-Kette) und mit "
                                                          "Blick aus dem Netz messen")
    args = ap.parse_args()
    if args.human:
        rows = [r for v in load_dir(Path(args.human)).values() for r in v]
        ref_t, ref_l, ref_mean = hist(rows)
    else:
        m = default_motion()
        ref = m.meta["human"]
        ref_t, ref_l, ref_mean = np.array(ref["tempo"]), np.array(ref["look"]), ref.get("look_mean_deg", float("nan"))
    print(f"{'Mensch (Referenz)':<22} Tempo {dict(zip(CLASSES, np.round(ref_t, 3).tolist()))}")
    with Pool(os.cpu_count()) as pool:
        if args.compare:
            report("Bots ohne Netz", measure(False, args.rounds, pool), ref_t, ref_l, ref_mean)
            report("Netz: Tempo + Blick", measure("look", args.rounds, pool), ref_t, ref_l, ref_mean)
        report("Netz: Tempo (Standard)", measure(True, args.rounds, pool), ref_t, ref_l, ref_mean)


if __name__ == "__main__":
    main()
