import os
import random

import numpy as np

from r6brain import Layout
from r6brain.motion import N_IN, default_motion, features, speed_class
from r6brain.nn import MLP
from r6brain.policy import N_FEATS
from r6brain.tactic import DECISIONS, OPTIONS, TacticNet, advantages, default_tactic, ppo_update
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
    assert net.probs("retake", ["go", "wait"], [0.02, 0.98], x_hi, 1.0)[0] < 0.53   # Deckel: je Option höchstens 2 Logits
    again = TacticNet.from_dict(net.to_dict())
    assert abs(again.probs("retake", ["go", "wait"], [0.5, 0.5], x_hi, 1.0)[0]
               - net.probs("retake", ["go", "wait"], [0.5, 0.5], x_hi, 1.0)[0]) < 1e-3


def test_motion_model_from_real_rounds():
    m = default_motion()
    assert m is not None and m.meta["samples"] > 1000
    cv = m.meta["cv"]
    # auf ungesehenen Matches besser als die Markov-Kette und als reine Häufigkeit
    for head in ("speed", "look", "turn"):
        assert cv["net_" + head] < cv["markov_" + head] < cv["freq_" + head]
    x = features(True, 30.0, None, True, [3.0, 2.5, 0.0], 10.0, 5.0, 4, 5, 5.0, 2, 20.0)
    assert len(x) == N_IN
    rng = random.Random(1)
    draws = [m.sample(x, rng) for _ in range(200)]
    assert all(0 <= v <= 5 and 0 <= look <= 180 and 0 <= turn <= 180 for v, look, turn in draws)
    assert len({round(v, 1) for v, _, _ in draws}) > 10          # stufenlos, nicht nur ein paar feste Stufen
    # wer sprintet, schaut nach vorn; wer langsam seitlich geht, schaut öfter weg (aus den Daten gelernt)
    fast = np.mean([m.sample(x, rng, 4.5)[1] for _ in range(300)])
    slow = np.mean([m.sample(x, rng, 1.2)[1] for _ in range(300)])
    assert fast < slow
    assert speed_class(0.0) == "hold" and speed_class(4.5) == "sprint" and speed_class(2.8) == "walk"


def test_motion_net_controls_speed_continuously_in_the_sim():
    rd = Round(CHALET, "gold", "gold", 3)
    speeds, looks = [], 0
    step = rd._move

    def spy(a, act):
        if act.speed_ms is not None and act.path and not act.hold:
            speeds.append(round(act.speed_ms, 2))
        nonlocal looks
        looks += act.look is not None
        return step(a, act)
    rd._move = spy
    rd.run()
    assert len(set(speeds)) > 30 and looks > 100
    assert max(speeds) > 3.5 and min(speeds) < 1.5


def test_gae_credits_the_decision_before_the_swing():
    # eine Folge: die Lage wird nach der 2. Entscheidung deutlich besser, am Ende gewonnen
    v = np.array([0.0, 0.0, 0.8, 0.8])
    adv = advantages(v, np.ones(4), np.zeros(4, dtype=int), lam=0.5)
    assert adv[1] > adv[0] > 0 and adv[1] > adv[2] and adv[1] > adv[3]
    # lam = 1: Rundenergebnis minus Schätzung, wie vorher
    assert np.allclose(advantages(v, np.ones(4), np.zeros(4, dtype=int), lam=1.0), 1 - v)
    # zwei Folgen werden nicht vermischt
    two = advantages(np.array([0.0, 0.5, 0.0]), np.array([1.0, 1.0, -1.0]), np.array([0, 0, 1]), lam=1.0)
    assert np.allclose(two, [1.0, 0.5, -1.0])


def test_ppo_ratio_is_one_before_any_update_even_with_exploration():
    rng = random.Random(0)
    net = TacticNet(seed=0, hidden=16)
    before = [w.copy() for w in net.pol.W]
    x = [1.0] + [0.0] * (N_FEATS - 1)
    samples = []
    for _ in range(64):
        i, p = net.choose_ex("retake", ["go", "wait"], [0.95, 0.05], x, 1.0, rng, explore=0.2)
        samples.append(("retake", ["go", "wait"], [0.95, 0.05], x, None, i, p, 1.0, 1.0, len(samples)))
    st = ppo_update(net, samples, epochs=1, lr=0.0, explore=0.2)
    assert st["clip_frac"] == 0.0 and all(np.allclose(a, b) for a, b in zip(before, net.pol.W))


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


def test_every_decision_of_a_round_is_in_the_vocabulary():
    """Sonst kann das Netz die Entscheidung nicht lernen: Unbekannte Namen bekommen keine eigene Spalte."""
    net = TacticNet(seed=1)
    seen = {}
    for seed in (5, 6, 7):
        rd = Round(CHALET, "champion", "champion", seed, policies={"attack": net, "defend": net}, log=True)
        rd.run()
        for a in rd.agents:
            for t in a.brain.trace:
                seen.setdefault(t[0], set()).update(t[1])
    assert set(seen) <= set(DECISIONS), set(seen) - set(DECISIONS)
    assert {"aim", "face_sound"} <= set(seen)
    for name, opts in seen.items():
        assert opts <= set(OPTIONS), (name, opts - set(OPTIONS))


def test_older_weight_file_with_smaller_vocabulary_is_kept():
    """Neue Entscheidungen hängen hinten an. Ein älteres Netz behält, was es gelernt hat, und spielt
    die neuen Entscheidungen nach dem Prior."""
    net = TacticNet(seed=4)
    x = list(np.random.default_rng(2).random(N_FEATS))
    d = net.to_dict()
    n_dec, n_opt = len(DECISIONS) - 3, len(OPTIONS) - 5
    keep = list(range(N_FEATS + n_dec)) + [N_FEATS + len(DECISIONS) + i for i in range(n_opt)] \
        + [N_FEATS + len(DECISIONS) + len(OPTIONS) + i for i in range(3)]
    old = {**d, "decisions": DECISIONS[:n_dec], "options": OPTIONS[:n_opt],
           "pol": {**d["pol"], "sizes": [len(keep)] + d["pol"]["sizes"][1:], "W": [np.asarray(d["pol"]["W"][0])[keep].tolist()] + d["pol"]["W"][1:]},
           "val": {**d["val"], "sizes": [N_FEATS + n_dec] + d["val"]["sizes"][1:],
                   "W": [np.asarray(d["val"]["W"][0])[:N_FEATS + n_dec].tolist()] + d["val"]["W"][1:]}}
    back = TacticNet.from_dict(old)
    assert back is not None and back.pol.sizes[0] == net.pol.sizes[0]
    same = TacticNet.from_dict(d)
    pr = [0.6, 0.3, 0.1]
    assert np.allclose(back.probs("fight", ["duel", "back", "chase"], pr, x, 1.0),
                       same.probs("fight", ["duel", "back", "chase"], pr, x, 1.0), atol=1e-9)
    assert np.allclose(back.probs("aim", ["head", "body"], [0.3, 0.7], x, 1.0), [0.3, 0.7], atol=1e-9)
    assert abs(back.value("fight", x) - same.value("fight", x)) < 1e-9
    # fremdes Vokabular (etwas, das es nicht mehr gibt) wird nicht geraten
    assert TacticNet.from_dict({**old, "options": ("gibtsnicht",) + tuple(old["options"][1:])}) is None


def test_shipped_weights_match_the_vocabulary():
    net = default_tactic()
    assert net is not None and net.pol.sizes[0] == N_FEATS + len(DECISIONS) + len(OPTIONS) + 3
