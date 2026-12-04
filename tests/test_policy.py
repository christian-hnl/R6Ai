import json
import os
import random

from r6brain import DecisionPolicy, Layout
from r6brain.policy import N_FEATS
from r6sim.sim import Round, simulate_round

ROOT = os.path.join(os.path.dirname(__file__), "..")
MAP = os.path.join(ROOT, "maps", "lagerhaus.json")
CHALET = os.path.join(ROOT, "maps", "chalet_approx.json")
L = Layout.load(MAP)


def test_policy_learns_and_respects_rationality():
    rng = random.Random(0)
    pol = DecisionPolicy()
    x_hi = [1.0, 1.0] + [0.0] * (N_FEATS - 2)
    x_lo = [1.0, 0.0] + [0.0] * (N_FEATS - 2)
    # "go" gewinnt, wenn das Merkmal hoch ist, sonst "wait"
    for _ in range(6000):
        x = x_hi if rng.random() < 0.5 else x_lo
        opt = rng.choice(["go", "wait"])
        p_win = 0.75 if (opt == "go") == (x is x_hi) else 0.3
        pol.update("d", opt, x, float(rng.random() < p_win), 0.05)
    assert pol.value("d", "go", x_hi) > pol.value("d", "wait", x_hi) + 0.2
    assert pol.value("d", "wait", x_lo) > pol.value("d", "go", x_lo) + 0.2
    prior = [0.5, 0.5]
    # Rationalität 0 = reine Gewohnheit (Prior), hohe Rationalität = spielt, was gewinnt
    assert pol.probs("d", ["go", "wait"], prior, x_hi, 0.0) == prior
    lo = pol.probs("d", ["go", "wait"], prior, x_hi, 0.2)[0]
    hi = pol.probs("d", ["go", "wait"], prior, x_hi, 1.0)[0]
    assert 0.5 < lo < hi and hi > 0.8
    # ein starker Prior bleibt auch für gute Spieler sichtbar (menschlich, nicht optimal)
    assert pol.probs("d", ["go", "wait"], [0.02, 0.98], x_hi, 1.0)[0] < 0.75
    again = DecisionPolicy.from_dict(json.loads(json.dumps(pol.to_dict())))
    assert abs(again.value("d", "go", x_hi) - pol.value("d", "go", x_hi)) < 1e-3
    assert pol.value("unbekannt", "x", x_hi) == 0.5


def test_round_logs_decisions_from_observation_only():
    pol = DecisionPolicy()
    r = Round(L, "gold", "gold", 7, policies={"attack": pol, "defend": pol}, log=True)
    res = r.run()
    names = set()
    for a in r.agents:
        for name, opt, x in a.brain.decisions:
            names.add(name)
            assert len(x) == N_FEATS and all(-1.5 <= v <= 1.5 for v in x)
    assert {"atk_plan", "def_plan", "atk_go", "fight"} <= names
    # gleiche Policy + gleicher Seed = gleiche Runde
    again = simulate_round(L, "gold", "gold", 7, policies={"attack": pol, "defend": pol})
    assert (res.winner, res.kills) == (again.winner, again.kills)


def test_rank_sets_rationality():
    lo = Round(L, "copper", "champion", 1)
    atk = [a.brain.rational for a in lo.agents if a.team == "attack"]
    dfn = [a.brain.rational for a in lo.agents if a.team == "defend"]
    assert max(atk) < 0.45 < min(dfn)


def test_selfplay_trains_and_saves(tmp_path):
    from r6sim.selfplay import train
    out = str(tmp_path / "w.json")
    pol = train(1.0, out, procs=1, batch=3, max_iters=2, eval_rounds=0, maps=[MAP], log=lambda *_: None)
    assert pol.meta["rounds"] == 6 and pol.meta["decisions"] > 50
    loaded = DecisionPolicy.load(out)
    assert "fight" in loaded.w and any(abs(v) > 0 for v in loaded.w["fight"]["duel"])


def test_bench_reports_targets():
    from r6sim.bench import run, table
    res = run(["gold"], 4, maps=[MAP], procs=1, cross=False)
    m = res["gold"]
    assert m["n"] == 4 and set(m["ok"]) <= set(m["target"]) and "attack_wr" in m["ok"]
    assert "gold" in table(res)


def test_mechanics_in_replay():
    """Drohnen fahren wirklich, Löcher haben Koordinaten, Blickrichtung und Wahrnehmung stehen im Replay."""
    ch = Layout.load(CHALET)
    kinds, drones_moved, destroyed, perc, yaw = set(), 0, 0, 0, 0
    for seed in range(6):
        r = Round(ch, "diamond", "diamond", seed, record=True)
        r.run()
        assert [e["type"] for e in r.events[:2]] == ["setup", "prep"]
        for e in r.events:
            if e["type"] == "hole":
                kinds.add(e["kind"])
                if "x" in e:
                    assert e["z1"] >= e["z0"] and e["w"] > 0
            destroyed += e["type"] == "drone_destroyed"
        track = {}
        for f in r.frames:
            assert all(-3.15 <= v <= 3.15 for v in f["yaw"].values())
            perc += bool(f["perc"])
            yaw += len(f["yaw"])
            for d in f["drones"]:
                track.setdefault(d[0], set()).add((d[2], d[3]))
        drones_moved += sum(len(v) > 5 for v in track.values())
    assert {"drone", "hatch"} <= kinds or {"drone", "full"} <= kinds
    assert drones_moved > 10 and destroyed > 0 and perc > 50 and yaw > 1000


def test_hatches_and_drone_holes():
    ch = Layout.load(CHALET)
    hatch = next(l for l in ch.links.values() if l.kind == "hatch")
    assert not ch.passable(hatch, hatch.a, set(), "attack")
    assert ch.passable(hatch, hatch.a, {hatch.key}, "attack")
    assert not ch.los(hatch.a, hatch.b, set()) and ch.los(hatch.a, hatch.b, {hatch.key})
    assert ch.drone_holes and all(ch.links[k].kind in ("soft_wall", "hard_wall") for k in ch.drone_holes)
    r = Round(ch, "gold", "gold", 1)
    key = sorted(ch.drone_holes)[0]
    link = ch.links[key]
    assert r._drone_pass(link, link.a) and not ch.passable(link, link.a, set(), "attack")
    # Schussloch: Sicht ja, Durchgang nein
    r.peek.add(key)
    assert r._los(link.a, link.b) and not ch.passable(link, link.a, r.destroyed, "attack")


def test_opening_markers_in_geometry():
    import sys
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    from blockout_geometry import build_boxes
    with open(CHALET, encoding="utf-8") as f:
        boxes, _ = build_boxes(json.load(f))
    ops = [b for b in boxes if b["kind"] == "opening"]
    assert len(ops) > 20 and all(b["props"]["link_kind"] in ("door", "window") and "|" in b["props"]["link"]
                                 for b in ops)
