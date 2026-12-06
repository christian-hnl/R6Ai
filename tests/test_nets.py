import os
import random

import numpy as np

from r6brain import Layout
from r6brain.motion import CLASSES, N_IN, default_motion, features
from r6brain.nn import MLP
from r6brain.policy import N_FEATS
from r6brain.tactic import TacticNet, ppo_update
from r6sim.sim import Round

ROOT = os.path.join(os.path.dirname(__file__), "..")
CHALET = Layout.load(os.path.join(ROOT, "maps", "chalet_approx.json"))


def test_mlp_gradient_matches_numeric():
    net = MLP([5, 7, 3], seed=1, out_scale=0.5)
    x = np.random.default_rng(0).standard_normal((4, 5))
    out, hs = net.forward(x, keep=True)
    g = net.backward(hs, np.ones_like(out))
    eps = 1e-6
    net.W[0][2, 3] += eps
    up = net.forward(x).sum()
    net.W[0][2, 3] -= 2 * eps
    down = net.forward(x).sum()
    net.W[0][2, 3] += eps
    assert abs((up - down) / (2 * eps) - g[0][0][2, 3]) < 1e-5


def test_untrained_net_plays_exactly_like_the_rules():
    net = TacticNet(seed=3)
    net.pol.W[-1][:] = 0
    x = [0.5] * N_FEATS
    pr = net.probs("fight", ["duel", "back", "chase"], [0.6, 0.3, 0.1], x, 1.0)
    assert np.allclose(pr, [0.6, 0.3, 0.1], atol=1e-6)


def test_ppo_learns_a_bandit_but_stays_capped():
    rng = random.Random(0)
    net = TacticNet(seed=0, hidden=32)
    x_hi = [1.0, 1.0] + [0.0] * (N_FEATS - 2)
    x_lo = [1.0, 0.0] + [0.0] * (N_FEATS - 2)
    for it in range(25):
        samples = []
        for _ in range(300):
            x = x_hi if rng.random() < 0.5 else x_lo
            i, p = net.choose_ex("retake", ["go", "wait"], [0.5, 0.5], x, 1.0, rng)
            good = (i == 0) == (x is x_hi)
            r = 1.0 if rng.random() < (0.8 if good else 0.2) else -1.0
            samples.append(("retake", ["go", "wait"], [0.5, 0.5], x, None, i, p, 1.0, r))
        ppo_update(net, samples, lr=3e-3, seed=it)
    assert net.probs("retake", ["go", "wait"], [0.5, 0.5], x_hi, 1.0)[0] > 0.7
    assert net.probs("retake", ["go", "wait"], [0.5, 0.5], x_lo, 1.0)[1] > 0.7
    # Rationalität 0 = reine Gewohnheit, egal was gelernt wurde
    assert np.allclose(net.probs("retake", ["go", "wait"], [0.5, 0.5], x_hi, 0.0), [0.5, 0.5])
    # gedeckelt: eine starke Gewohnheit bleibt sichtbar
    assert net.probs("retake", ["go", "wait"], [0.02, 0.98], x_hi, 1.0)[0] < 0.4
    again = TacticNet.from_dict(net.to_dict())
    assert abs(again.probs("retake", ["go", "wait"], [0.5, 0.5], x_hi, 1.0)[0]
               - net.probs("retake", ["go", "wait"], [0.5, 0.5], x_hi, 1.0)[0]) < 1e-3


def test_motion_model_from_real_rounds():
    m = default_motion()
    assert m is not None and m.meta["samples"] > 1000
    cv = m.meta["cv"]
    # auf ungesehenen Matches besser als die Markov-Kette und als reine Häufigkeit
    assert cv["net_tempo"] < cv["markov_tempo"] < cv["freq_tempo"]
    assert cv["net_look"] < cv["freq_look"]
    x = features(True, 30.0, None, 3, 10.0, 4, 5, 5.0, 2)
    assert len(x) == N_IN
    c, deg = m.sample(x, random.Random(1))
    assert 0 <= c < len(CLASSES) and -180 <= deg <= 180


def test_round_with_net_logs_routes_and_looks():
    net = TacticNet(seed=1)
    rd = Round(CHALET, "gold", "gold", 5, policies={"attack": net, "defend": net}, log=True, record=True)
    res = rd.run()
    names = {t[0] for a in rd.agents for t in a.brain.trace}
    assert {"atk_plan", "fight", "route"} <= names
    for a in rd.agents:
        for name, options, priors, x, of, idx, p, rat in a.brain.trace:
            assert 0 <= idx < len(options) and 0 < p <= 1
            if name == "route":
                assert of is not None and len(of) == len(options)
    assert res.winner in ("attack", "defend")
