import json
import os
import random

from r6brain import ARMS, StrategyLearner
from r6sim.train import Trainer

MAP = os.path.join(os.path.dirname(__file__), "..", "maps", "lagerhaus.json")


def test_learner_finds_best_plan():
    rng = random.Random(0)
    lr = StrategyLearner()
    good = 2   # dieser Plan gewinnt öfter
    for _ in range(1500):
        i, _ = lr.choose("m", "gold", "defend", rng)
        lr.update("m", "gold", "defend", i, float(rng.random() < (0.7 if i == good else 0.45)))
    assert lr.choose("m", "gold", "defend", rng, greedy=True)[1] == ARMS["defend"][good]
    assert lr.summary("m", "gold", "defend")["p_best"] > 0.5
    assert StrategyLearner.from_dict(json.loads(json.dumps(lr.to_dict()))).table == lr.table


def test_trainer_runs_and_snapshot_is_json(tmp_path):
    tr = Trainer([MAP], str(tmp_path / "state.json"), eval_every=50, eval_rounds=4, air_speed=1e9)
    tr.run_forever(max_rounds=60)
    snap = json.loads(json.dumps(tr.snapshot()))
    assert snap["rounds"] >= 60
    assert snap["curves"]["eval"] and snap["curves"]["x"]
    assert tr.featured and tr.featured["replay"]["names"]
    assert os.path.exists(tmp_path / "state.json")
    again = Trainer([MAP], str(tmp_path / "state.json"))
    assert again.rounds == tr.rounds


def test_archive_and_geometry(tmp_path):
    tr = Trainer([MAP], None, eval_every=1000, air_speed=1e9)
    tr.sample_every = 10
    tr.run_forever(max_rounds=40)
    assert tr.archive
    e = next(iter(tr.archive.values()))
    view = json.loads(json.dumps(e["view"]))
    assert view["replay"]["frames"] and len(view["replay"]["names"]) == 10
    assert "aim" in view["replay"]["frames"][0]
    geo = json.loads(tr.geometry(tr.layouts[0].name))
    assert len(geo["boxes"]) > 20
