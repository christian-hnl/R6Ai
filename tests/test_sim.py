import os

from r6brain import RANKS, Layout, rank_profile
from r6sim import Match, simulate_round

MAP = os.path.join(os.path.dirname(__file__), "..", "maps", "lagerhaus.json")
L = Layout.load(MAP)


def test_profiles_scale_with_rank():
    lo, hi = rank_profile("copper"), rank_profile("champion")
    assert lo.reaction_ms > hi.reaction_ms
    assert lo.accuracy < hi.accuracy
    assert lo.overpeek > hi.overpeek
    assert len(RANKS) == 8


def test_round_terminates_and_is_deterministic():
    a = simulate_round(L, "gold", "gold", seed=42)
    b = simulate_round(L, "gold", "gold", seed=42)
    assert a.winner in ("attack", "defend")
    assert a.duration <= 180 + 45 + 1
    assert (a.winner, a.reason, a.kills) == (b.winner, b.reason, b.kills)


def test_higher_rank_wins_more():
    strong = Match(L, "diamond", "silver", seed=1).play(60)
    weak = Match(L, "silver", "diamond", seed=1).play(60)
    assert strong["attack_winrate"] > 0.7
    assert weak["attack_winrate"] < 0.3


def test_equal_ranks_are_balanced():
    m = Match(L, "gold", "gold", seed=2).play(120)
    assert 0.3 < m["attack_winrate"] < 0.7


def test_replay_contains_frames():
    r = simulate_round(L, "platinum", "platinum", seed=3, record=True)
    assert r.replay["frames"] and r.replay["events"][0]["type"] == "setup"


def test_chalet_runs_on_all_sites():
    ch = Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", "chalet_approx.json"))
    for i in range(len(ch.sites)):
        r = simulate_round(ch, "gold", "gold", seed=10 + i, site_index=i)
        assert r.winner in ("attack", "defend")


def test_chalet_blockout_realizes_all_links():
    import json, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
    from blockout_geometry import build_boxes
    with open(os.path.join(os.path.dirname(__file__), "..", "maps", "chalet_approx.json"), encoding="utf-8") as f:
        boxes, unrealized = build_boxes(json.load(f))
    assert unrealized == []
    assert sum(b["kind"] == "soft_wall" for b in boxes) >= 10
