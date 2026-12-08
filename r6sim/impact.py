"""Wie viel hängt an jeder gelernten Entscheidung? Obergrenze dessen, was Lernen dort holen kann.

    python -m r6sim.impact --rounds 240 --rank diamond

Für jede Entscheidung und jede Option spielt eine Seite so, als würde sie **immer** diese Option wählen
(alles andere nach den Regeln), die andere Seite rein nach Regeln. Der Abstand zwischen bester und
schlechtester Option (in Prozentpunkten Siegquote) zeigt, wie viel an der Entscheidung überhaupt hängt.
Liegt er im Messfehler, kann dort auch das beste Lernverfahren nichts gewinnen.
"""
from __future__ import annotations

import argparse
import json
import os
from multiprocessing import Pool

import r6brain  # noqa: F401
from r6brain import Layout
from r6sim.sim import simulate_round

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAPS = [os.path.join(ROOT, "maps", "lagerhaus.json"), os.path.join(ROOT, "maps", "chalet_approx.json")]
# Entscheidung -> (Seite, Optionen)
DECISIONS = {
    "atk_plan": ("attack", ["rush", "default", "split", "vertical", "fake"]),
    "atk_go": ("attack", ["frueh", "normal", "spaet"]),
    "atk_execute": ("attack", ["frueh", "normal", "spaet"]),
    "plant": ("attack", ["plant", "wait", "hunt"]),
    "plant_contact": ("attack", ["fight", "keep"]),
    "fight": ("both", ["duel", "chase", "back"]),
    "route": ("both", ["r0", "r1", "r2"]),
    "def_plan": ("defend", ["default", "stack", "roam_heavy", "retake"]),
    "def_rotate": ("defend", ["stay", "rotate"]),
    "roam_return": ("defend", ["stay", "return"]),
    "def_swing": ("defend", ["hold", "swing"]),
    "retake": ("defend", ["go", "wait"]),
    "defuse": ("defend", ["defuse", "clear"]),
    "aim": ("both", ["head", "body"]),
    "face_sound": ("both", ["turn", "ignore"]),
    "emp": ("attack", ["throw", "keep"]),
    "c4": ("defend", ["throw", "keep"]),
    "claymore": ("attack", ["place", "keep"]),
    "listen": ("both", ["hold", "creep", "keep"]),
}


class Forced:
    """Wählt bei einer Entscheidung immer dieselbe Option, sonst nach Gewohnheit (Prior)."""

    def __init__(self, name: str, option: str):
        self.name, self.option = name, option

    def choose(self, name, options, priors, x, rationality, rng, explore=0.0, opt_feats=None):
        if name == self.name and self.option in options:
            rng.random()
            return self.option
        return rng.choices(options, priors)[0]


def _job(args):
    name, option, side, rank, path, seeds = args
    L = Layout.load(path)
    wins = 0
    for s in seeds:
        pol = Forced(name, option) if option else False
        pols = {"attack": pol if side == "attack" else False, "defend": pol if side == "defend" else False}
        wins += simulate_round(L, rank, rank, s, policies=pols).winner == side
    return name, option, side, wins, len(seeds)


def measure(rounds: int, rank: str, pool: Pool, seed: int = 771000, decisions=None) -> dict:
    per = max(1, rounds // (len(MAPS) * 2))
    jobs = []
    for name, (side, options) in DECISIONS.items():
        if decisions and name not in decisions:
            continue
        for sd in (("attack", "defend") if side == "both" else (side,)):
            for opt in options:
                for mi, m in enumerate(MAPS):
                    for h in range(2):
                        jobs.append((name, opt, sd, rank, m, [seed + mi * 5000 + h * per + i for i in range(per)]))
    agg: dict = {}
    for name, opt, sd, w, n in pool.imap_unordered(_job, jobs, chunksize=1):
        a = agg.setdefault(f"{name}/{sd}", {}).setdefault(opt, [0, 0])
        a[0] += w
        a[1] += n
    out = {}
    for key, opts in agg.items():
        wr = {o: round(100 * w / n, 1) for o, (w, n) in opts.items()}
        n = next(iter(opts.values()))[1]
        out[key] = {"n": n, "wr": wr, "spread_pp": round(max(wr.values()) - min(wr.values()), 1),
                    "noise_pp": round(100 * 2 * (0.25 / n) ** 0.5 * 2 ** 0.5, 1)}
    return out


def main():
    ap = argparse.ArgumentParser(description="Einfluss jeder Entscheidung auf die Siegquote messen")
    ap.add_argument("--rounds", type=int, default=240)
    ap.add_argument("--rank", default="diamond")
    ap.add_argument("--procs", type=int)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--json")
    args = ap.parse_args()
    with Pool(args.procs or os.cpu_count()) as pool:
        res = measure(args.rounds, args.rank, pool, decisions=args.only)
    for key, r in sorted(res.items(), key=lambda kv: -kv[1]["spread_pp"]):
        print(f"{key:<22} Abstand {r['spread_pp']:5.1f} pp (Messfehler ~{r['noise_pp']:.1f})  {r['wr']}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)


if __name__ == "__main__":
    main()
