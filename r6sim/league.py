"""Self-Play-Liga mit PPO für das Taktik-Netz (r6brain/tactic.py).

    python -m r6sim.league --minutes 60                 # trainieren -> r6brain/tactic_weights.json
    python -m r6sim.league --minutes 30 --resume        # weitertrainieren
    python -m r6sim.league --eval-only                  # Netz gegen reine Regeln und gegen das alte lineare Modell

Ablauf je Runde (alle Ränge, beide Maps): Eine Seite spielt mit dem aktuellen Netz (der "Lerner"),
die andere mit einem Gegner aus der Liga: das aktuelle Netz selbst, ein früherer Stand (Snapshot),
die reinen Regeln oder das alte lineare Modell. So lernt das Netz nicht nur, sich selbst zu schlagen,
sondern gegen verschiedene Spielweisen robust zu sein. Gelernt wird mit PPO aus den Entscheidungen
des Lerners: Ergebnis der Runde (+1/-1) minus der Erwartung des Wert-Netzes.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse
import json
import random
import time
from multiprocessing import Pool

from r6brain import RANKS, Layout
from r6brain.policy import default_policy
from r6brain.tactic import FILE, TacticNet, ppo_update
from r6sim.sim import Round, simulate_round

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAPS = [os.path.join(ROOT, "maps", "lagerhaus.json"), os.path.join(ROOT, "maps", "chalet_approx.json")]
OPPONENTS = (("self", 0.35), ("snapshot", 0.25), ("rules", 0.25), ("linear", 0.15))
_layouts: dict[str, Layout] = {}
_cache: dict = {}


def _layout(path: str) -> Layout:
    if path not in _layouts:
        _layouts[path] = Layout.load(path)
    return _layouts[path]


def _net(d: dict | None):
    if d is None:
        return None
    key = id(d)
    if key not in _cache:
        _cache.clear()
        _cache[key] = TacticNet.from_dict(d)
    return _cache[key]


def _pairing(rng: random.Random) -> tuple[str, str]:
    a = rng.randrange(len(RANKS))
    if rng.random() < 0.6:
        return RANKS[a], RANKS[a]
    b = min(max(a + rng.randint(-2, 2), 0), len(RANKS) - 1)
    return RANKS[a], RANKS[b]


def _play_job(args):
    learner_d, snaps, seeds, explore = args
    learner = TacticNet.from_dict(learner_d)
    snap_nets = [TacticNet.from_dict(s) for s in snaps]
    samples, stats = [], {"rounds": 0, "learner_wins": 0, "by_opp": {}}
    for seed in seeds:
        rng = random.Random(seed)
        atk, dfn = _pairing(rng)
        side = rng.choice(("attack", "defend"))
        other = "defend" if side == "attack" else "attack"
        opp = rng.choices([o for o, _ in OPPONENTS], [w for _, w in OPPONENTS])[0]
        if opp == "snapshot" and not snap_nets:
            opp = "self"
        opp_pol = {"self": learner, "snapshot": rng.choice(snap_nets) if snap_nets else None,
                   "rules": False, "linear": default_policy() or False}[opp]
        rd = Round(_layout(rng.choice(MAPS)), atk, dfn, seed, policies={side: learner, other: opp_pol},
                   explore=explore, log=True)
        res = rd.run()
        won = res.winner == side
        stats["rounds"] += 1
        stats["learner_wins"] += won
        b = stats["by_opp"].setdefault(opp, [0, 0])
        b[0] += 1
        b[1] += won
        learn_sides = (side, other) if opp == "self" else (side,)
        for a in rd.agents:
            if a.team not in learn_sides:
                continue
            r = 1.0 if res.winner == a.team else -1.0
            for (name, options, priors, x, of, idx, p, rat) in a.brain.trace:
                samples.append((name, options, priors, x, of, idx, p, rat, r, (seed, a.id)))
    return samples, stats


def _eval_job(args):
    d, path, rank, seeds = args
    net = TacticNet.from_dict(d)
    lin = default_policy() or False
    L = _layout(path)
    out = {"base": 0, "atk": 0, "def": 0, "lin_atk": 0, "lin_def": 0, "vs_lin_atk": 0, "vs_lin_def": 0}
    for s in seeds:
        for key, pols in (("base", {"attack": False, "defend": False}),
                          ("atk", {"attack": net, "defend": False}),
                          ("def", {"attack": False, "defend": net}),
                          ("lin_atk", {"attack": lin, "defend": False}),
                          ("lin_def", {"attack": False, "defend": lin}),
                          ("vs_lin_atk", {"attack": net, "defend": lin}),
                          ("vs_lin_def", {"attack": lin, "defend": net})):
            out[key] += simulate_round(L, rank, rank, s, policies=pols).winner == "attack"
    return rank, len(seeds), out


def evaluate(net: TacticNet, pool: Pool, rounds: int = 160, ranks=("copper", "silver", "gold", "diamond", "champion"),
             seed: int = 991000) -> dict:
    """Gleicher Rang, gleiche Seeds. Gewinne in Prozentpunkten Siegquote der jeweiligen Seite:
    net_vs_rules = Netz gegen Regeln, lin_vs_rules = altes lineares Modell gegen Regeln,
    net_vs_lin = Netz gegen das lineare Modell (beide Seiten gemittelt)."""
    d = net.to_dict()
    per = max(1, rounds // len(MAPS))
    jobs = [(d, m, r, [seed + mi * 7000 + ri * 500 + i for i in range(per)])
            for ri, r in enumerate(ranks) for mi, m in enumerate(MAPS)]
    agg: dict = {}
    for rank, n, out in pool.map(_eval_job, jobs, chunksize=1):
        a = agg.setdefault(rank, {"n": 0, **{k: 0 for k in out}})
        a["n"] += n
        for k in out:
            a[k] += out[k]
    res = {}
    for rank, a in agg.items():
        n = a["n"]
        res[rank] = {
            "n": n,
            "net_vs_rules_pp": round(100 * ((a["atk"] - a["base"]) + (a["base"] - a["def"])) / (2 * n), 1),
            "lin_vs_rules_pp": round(100 * ((a["lin_atk"] - a["base"]) + (a["base"] - a["lin_def"])) / (2 * n), 1),
            # Netz greift gegen lineare Verteidiger an / verteidigt gegen lineare Angreifer, Siegquote des Netzes
            "net_vs_lin_wr": round(((a["vs_lin_atk"]) + (n - a["vs_lin_def"])) / (2 * n), 3),
        }
    tot = sum(a["n"] for a in agg.values())
    res["mittel"] = {k: round(sum(res[r][k] * res[r]["n"] for r in agg) / tot, 3 if k.endswith("wr") else 1)
                     for k in ("net_vs_rules_pp", "lin_vs_rules_pp", "net_vs_lin_wr")}
    res["mittel"]["n"] = tot
    return res


def train(minutes: float, out: str = str(FILE), resume: bool = False, procs: int | None = None,
          rounds_per_iter: int = 160, explore: float = 0.05, seed: int = 1, eval_rounds: int = 160,
          snapshot_every: int = 10, max_iters: int | None = None, lr: float = 1e-3, log=print) -> TacticNet:
    procs = procs or os.cpu_count() or 1
    net = (TacticNet.load(out) if resume and os.path.exists(out) else None) or TacticNet(seed=seed)
    rounds0 = net.meta.get("rounds", 0)
    snaps: list[dict] = []
    rounds = 0
    t0 = time.time()
    it = 0
    hist = []
    log(f"Taktik-Netz: {net.n_params} Gewichte")
    with Pool(procs) as pool:
        while time.time() - t0 < minutes * 60 and (max_iters is None or it < max_iters):
            d = net.to_dict()
            per = max(1, rounds_per_iter // procs)
            base = seed * 10_000_019 + rounds0 + rounds
            jobs = [(d, snaps[-6:], [base + p * per + i for i in range(per)], explore) for p in range(procs)]
            samples, wins, n, by_opp = [], 0, 0, {}
            for smp, st in pool.map(_play_job, jobs, chunksize=1):
                samples += smp
                wins += st["learner_wins"]
                n += st["rounds"]
                for k, (a, b) in st["by_opp"].items():
                    c = by_opp.setdefault(k, [0, 0])
                    c[0] += a
                    c[1] += b
            rounds += n
            # Folge-IDs (Runde, Bot) als Zahlen: aufeinanderfolgende Entscheidungen eines Bots gehören zusammen
            ids: dict = {}
            samples = [(*smp_[:9], ids.setdefault(smp_[9], len(ids))) for smp_ in samples]
            st = ppo_update(net, samples, lr=lr, seed=it, explore=explore) if samples else {}
            it += 1
            hist.append((wins / max(1, n), by_opp))
            if it % snapshot_every == 0:
                snaps.append(net.to_dict())
            if it % 5 == 0:
                opp = ", ".join(f"{k} {b / a:.2f}" for k, (a, b) in sorted(by_opp.items()) if a)
                log(f"[{(time.time() - t0) / 60:5.1f} min] {rounds0 + rounds} Runden, {len(samples)} Entsch., "
                    f"Lerner gewinnt {wins / max(1, n):.2f} ({opp}), KL zum Prior {st.get('kl_prior', 0):.3f}, "
                    f"Wertfehler {st.get('vloss', 0):.3f}")
                net.meta.update({"rounds": rounds0 + rounds})
                net.save(out)
        net.meta.update({"rounds": rounds0 + rounds, "params": net.n_params, "maps": [os.path.basename(m) for m in MAPS],
                         "opponents": dict(OPPONENTS)})
        if eval_rounds:
            ev = evaluate(net, pool, eval_rounds)
            net.meta["eval"] = ev
            for rank, e in ev.items():
                log(f"  {rank:<9} {e}")
    net.save(out)
    return net


def main():
    ap = argparse.ArgumentParser(description="PPO-Self-Play-Liga für das Taktik-Netz")
    ap.add_argument("--minutes", type=float, default=60)
    ap.add_argument("--out", default=str(FILE))
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--procs", type=int)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--rounds-per-iter", type=int, default=160)
    ap.add_argument("--eval-rounds", type=int, default=160)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--eval-only", action="store_true")
    args = ap.parse_args()
    if args.eval_only:
        net = TacticNet.load(args.out)
        with Pool(args.procs or os.cpu_count()) as pool:
            print(json.dumps(evaluate(net, pool, args.eval_rounds), indent=1))
        return
    train(args.minutes, args.out, args.resume, args.procs, args.rounds_per_iter, seed=args.seed,
          eval_rounds=args.eval_rounds, lr=args.lr)


if __name__ == "__main__":
    main()
