"""Self-Play-Training der gelernten Entscheidungen (r6brain/policy.py).

    python -m r6sim.selfplay --minutes 20           # trainieren, Ergebnis nach r6brain/policy_weights.json
    python -m r6sim.selfplay --minutes 5 --resume   # auf den vorhandenen Gewichten weiterlernen
    python -m r6sim.selfplay --eval-only            # nur messen: gelernt gegen reine Regeln

Ablauf: Alle zehn Bots spielen mit derselben Policy gegeneinander (alle Ränge, beide Maps).
Jede Entscheidung wird mit den Merkmalen protokolliert, die der Bot in dem Moment kannte.
Nach der Runde lernt das Modell pro Entscheidung und Option: Hat das Team gewonnen?
Die menschlichen Grenzen (Reaktionszeit, Streuung, Wahrnehmung, Rang-Gewohnheiten) bleiben
dabei aktiv, gelernt wird also "was gewinnt für einen Spieler mit diesen Grenzen".

Mehrere Prozesse spielen parallel und schicken ihre Gewichtsänderungen zurück.
"""
from __future__ import annotations

import argparse
import os
import random
import time
from multiprocessing import Pool

from r6brain import RANKS, DecisionPolicy, Layout
from r6brain.policy import WEIGHTS_FILE
from r6sim.sim import Round, simulate_round

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAPS = [os.path.join(ROOT, "maps", "lagerhaus.json"), os.path.join(ROOT, "maps", "chalet_approx.json")]
_layouts: dict[str, Layout] = {}


def _layout(path: str) -> Layout:
    if path not in _layouts:
        _layouts[path] = Layout.load(path)
    return _layouts[path]


def _pairing(rng: random.Random) -> tuple[str, str]:
    a = rng.randrange(len(RANKS))
    if rng.random() < 0.6:
        return RANKS[a], RANKS[a]
    b = min(max(a + rng.randint(-2, 2), 0), len(RANKS) - 1)
    return RANKS[a], RANKS[b]


def _train_job(args):
    weights, maps, seeds, explore, lr = args
    pol = DecisionPolicy.from_dict(weights)
    before = {n: {o: list(w) for o, w in opts.items()} for n, opts in pol.w.items()}
    wins = n_dec = 0
    counts: dict = {}
    for seed in seeds:
        rng = random.Random(seed)
        atk, dfn = _pairing(rng)
        rd = Round(_layout(rng.choice(maps)), atk, dfn, seed, policies={"attack": pol, "defend": pol},
                   explore=explore, log=True)
        res = rd.run()
        wins += res.winner == "attack"
        for a in rd.agents:
            won = 1.0 if res.winner == a.team else 0.0
            for name, opt, x in a.brain.decisions:
                pol.update(name, opt, x, won, lr)
                key = f"{name}:{opt}"
                c = counts.setdefault(key, [0, 0.0])
                c[0] += 1
                c[1] += won
                n_dec += 1
    delta = {}
    for n, opts in pol.w.items():
        for o, w in opts.items():
            old = before.get(n, {}).get(o) or [0.0] * len(w)
            delta.setdefault(n, {})[o] = [a - b for a, b in zip(w, old)]
    return delta, wins, len(seeds), n_dec, counts


def _eval_job(args):
    weights, path, rank, seeds = args
    pol = DecisionPolicy.from_dict(weights)
    L = _layout(path)
    out = {"base": 0, "atk": 0, "def": 0, "both": 0}
    for s in seeds:
        for key, pols in (("base", {"attack": False, "defend": False}),
                          ("atk", {"attack": pol, "defend": False}),
                          ("def", {"attack": False, "defend": pol}),
                          ("both", {"attack": pol, "defend": pol})):
            out[key] += simulate_round(L, rank, rank, s, policies=pols).winner == "attack"
    return rank, len(seeds), out


def evaluate(pol: DecisionPolicy, pool: Pool, rounds: int = 120, ranks=("copper", "silver", "gold", "diamond", "champion"),
             maps=None, seed: int = 777000) -> dict:
    """Gelernt gegen reine Regeln, gleicher Rang, gleiche Seeds. Gewinn in Prozentpunkten:
    Angriff = gelernte Angreifer gegen Regel-Verteidiger, Verteidigung umgekehrt."""
    maps = maps or MAPS
    w = pol.to_dict()
    per = max(1, rounds // len(maps))
    jobs = [(w, m, r, [seed + mi * 5000 + i for i in range(per)]) for r in ranks for mi, m in enumerate(maps)]
    agg: dict = {}
    for rank, n, out in pool.map(_eval_job, jobs, chunksize=1):
        a = agg.setdefault(rank, {"n": 0, "base": 0, "atk": 0, "def": 0, "both": 0})
        a["n"] += n
        for k in out:
            a[k] += out[k]
    res = {}
    for rank, a in agg.items():
        n = a["n"]
        res[rank] = {"n": n, "base_attack_wr": round(a["base"] / n, 3),
                     "gain_attack_pp": round(100 * (a["atk"] - a["base"]) / n, 1),
                     "gain_defend_pp": round(100 * (a["base"] - a["def"]) / n, 1),
                     "selfplay_attack_wr": round(a["both"] / n, 3)}
    return res


def train(minutes: float, out: str, resume: bool = False, procs: int | None = None, batch: int = 40,
          explore: float = 0.12, lr0: float = 0.03, seed: int = 1, maps=None, eval_rounds: int = 120,
          max_iters: int | None = None, log=print) -> DecisionPolicy:
    maps = maps or MAPS
    procs = procs or os.cpu_count() or 1
    pol = DecisionPolicy.load(out) if resume and os.path.exists(out) else DecisionPolicy()
    rounds0 = pol.meta.get("rounds", 0)
    rounds = decisions = 0
    t0 = time.time()
    it = 0
    with Pool(procs) as pool:
        while time.time() - t0 < minutes * 60 and (max_iters is None or it < max_iters):
            lr = lr0 / (1 + (rounds0 + rounds) / 6000) ** 0.5
            w = pol.to_dict()
            jobs = [(w, maps, [seed * 1_000_003 + (rounds0 + rounds) + p * batch + i for i in range(batch)],
                     explore, lr) for p in range(procs)]
            wins = n = 0
            for delta, wn, rn, nd, _ in pool.map(_train_job, jobs, chunksize=1):
                for name, opts in delta.items():
                    for o, d in opts.items():
                        cur = pol.w.setdefault(name, {}).setdefault(o, [0.0] * len(d))
                        for i, v in enumerate(d):
                            cur[i] += v / procs
                wins += wn
                n += rn
                decisions += nd
            rounds += n
            it += 1
            if it % 10 == 0:
                log(f"[{(time.time() - t0) / 60:5.1f} min] {rounds0 + rounds} Runden, lr {lr:.4f}, "
                    f"Angriff gewinnt {wins / n:.2f}, {decisions} Entscheidungen")
                pol.meta = {"rounds": rounds0 + rounds, "decisions": pol.meta.get("decisions", 0)}
                pol.save(out)
        pol.meta = {"rounds": rounds0 + rounds,
                    "decisions": (pol.meta.get("decisions", 0) if resume else 0) + decisions,
                    "explore": explore, "maps": [os.path.basename(m) for m in maps]}
        if eval_rounds:
            pol.meta["eval"] = evaluate(pol, pool, eval_rounds, maps=maps)
            for rank, e in pol.meta["eval"].items():
                log(f"  {rank:<9} gelernt vs. Regeln: Angriff {e['gain_attack_pp']:+.1f} pp, "
                    f"Verteidigung {e['gain_defend_pp']:+.1f} pp (n={e['n']})")
    pol.save(out)
    return pol


def main():
    ap = argparse.ArgumentParser(description="Self-Play-Training der gelernten Entscheidungen")
    ap.add_argument("--minutes", type=float, default=20)
    ap.add_argument("--out", default=str(WEIGHTS_FILE))
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--procs", type=int)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--eval-rounds", type=int, default=160)
    ap.add_argument("--eval-only", action="store_true")
    args = ap.parse_args()
    if args.eval_only:
        pol = DecisionPolicy.load(args.out)
        with Pool(args.procs or os.cpu_count()) as pool:
            for rank, e in evaluate(pol, pool, args.eval_rounds).items():
                print(rank, e)
        return
    train(args.minutes, args.out, args.resume, args.procs, seed=args.seed, eval_rounds=args.eval_rounds)


if __name__ == "__main__":
    main()
