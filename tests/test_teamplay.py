"""Angriffsplan: Push von mehreren Seiten (r6brain/teamplan.py, Brain._lane_play)."""
import os
import random

from r6brain import Layout, teamplan
from r6sim.sim import Round
from r6sim.teamplay import measure

ROOT = os.path.join(os.path.dirname(__file__), "..", "maps")
MAPS = [Layout.load(os.path.join(ROOT, m)) for m in ("lagerhaus.json", "chalet_approx.json")]
CHALET = MAPS[1]


def test_every_site_has_entrances_reachable_without_crossing_the_site():
    for L in MAPS:
        for s in L.sites:
            cands = teamplan.lane_candidates(L, s["rooms"])
            assert cands, s["rooms"]
            for c in cands:
                assert c["stage"] not in s["rooms"] and c["room"] in s["rooms"]
                assert L.link(c["stage"], c["room"]) is not None


def test_two_groups_take_different_sides():
    for L in MAPS:
        for s in L.sites:
            lanes = teamplan.pick_lanes(L, s["rooms"], 2, 1.0, random.Random(3))
            if len({c["stage"] for c in teamplan.lane_candidates(L, s["rooms"])}) < 2:
                continue
            assert len(lanes) == 2
            assert lanes[0]["stage"] != lanes[1]["stage"]


def test_good_teams_split_more_often_than_weak_ones():
    rs = [i / 200 for i in range(200)]
    weak = sum(teamplan.n_groups("default", 0.0, 0.1, False, r) > 1 for r in rs)
    good = sum(teamplan.n_groups("default", 1.0, 0.85, False, r) > 1 for r in rs)
    assert good > weak * 2


def test_whole_team_agrees_on_the_same_plan():
    for seed in range(6):
        R = Round(CHALET, "diamond", "diamond", seed)
        atk = [a.brain for a in R.agents if a.team == "attack"]
        team = [b for b in atk if not b.lone]
        plans = {tuple((l["stage"], l["room"]) for l in b.lanes) for b in team}
        assert len(plans) == 1, plans
        for b in team:
            g = next(i for i, grp in enumerate(b.groups) if b.slot in grp)
            assert b.lane == b.lanes[g]


def test_execute_goes_through_the_own_entrance_and_is_measured():
    seen = False
    for seed in range(4):
        R = Round(CHALET, "champion", "champion", 100 + seed, None, True)
        res = R.run()
        notes = {g[9] for fr in res.replay["frames"] for g in fr["agents"] if g[1] == "attack"}
        seen |= any(n.startswith("Execute von") for n in notes)
        m = measure(res, CHALET)
        assert m["sides"] >= 0 and 0 <= m["cross"] <= m["def_deaths"]
    assert seen
