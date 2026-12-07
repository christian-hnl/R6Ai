"""Vorbereitungsphase: wird gespielt, nicht gewürfelt."""
import os

from r6brain import Layout
from r6sim.sim import PREP_TIME, Round

MAPS = {m: Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", m + ".json"))
        for m in ("lagerhaus", "chalet_approx")}
L = MAPS["lagerhaus"]


def _ev(r, typ):
    return next(e for e in r.events if e["type"] == typ)


def test_prep_runs_before_action_and_clock_starts_at_zero():
    r = Round(L, "gold", "gold", 4, record=True)
    assert r.t == 0.0
    assert len(r.prep_frames) == int(PREP_TIME / 0.25)
    assert r.prep_frames[0]["t"] == -PREP_TIME and r.prep_frames[-1]["t"] < 0
    assert all(e["t"] >= 0 for e in r.events)
    rep = r.run().replay
    assert rep["prep"]["duration"] == PREP_TIME and len(rep["prep"]["frames"]) == len(r.prep_frames)


def test_defenders_start_in_site_and_walk_to_their_positions():
    r = Round(L, "champion", "champion", 7, record=True)
    first = r.prep_frames[0]["agents"]
    assert all(a[4] in r.site["rooms"] for a in first)
    moved = sum(1 for a0, a1 in zip(first, r.prep_frames[-1]["agents"]) if (a0[1], a0[2]) != (a1[1], a1[2]))
    assert moved >= 3
    # keine Sprünge: niemand ist schneller als ein Sprint
    for f0, f1 in zip(r.prep_frames, r.prep_frames[1:]):
        for a0, a1 in zip(f0["agents"], f1["agents"]):
            assert ((a0[1] - a1[1]) ** 2 + (a0[2] - a1[2]) ** 2) ** 0.5 <= 2.6


def test_reinforcements_cost_time_and_stay_within_team_limit():
    done = []
    for seed in range(12):
        r = Round(MAPS["chalet_approx"], "champion", "champion", seed)
        assert len(r.reinforced) <= 10
        done.append(len(r.reinforced))
    assert max(done) >= 5
    # ohne Zeit schafft niemand etwas
    import r6sim.sim as S
    old = S.PREP_TIME
    S.PREP_TIME = 3.0
    try:
        r = Round(MAPS["chalet_approx"], "champion", "champion", 1)
        assert len(r.reinforced) == 0 and not r.barricades
        assert _ev(r, "prep")["undone"] > 0
    finally:
        S.PREP_TIME = old


def test_intel_comes_only_from_what_drones_saw():
    seen_any = found = 0
    for seed in range(15):
        r = Round(L, "gold", "gold", seed)
        intel = set(_ev(r, "setup")["intel"])
        defs = {a.id for a in r.agents if a.team == "defend"}
        assert intel <= defs
        seen_any += bool(intel)
        found += r.site_found
        atk = next(a for a in r.agents if a.team == "attack")
        assert set(atk.brain.known) == intel
        # eine der zwei Drohnen ist verbraucht, überlebende liegen geparkt im Gebäude
        assert all(a.gadgets["drone"] == 1 for a in r.agents if a.team == "attack")
        assert all(d.parked for d in r.drones if d.alive)
    assert seen_any >= 10 and found >= 10


def test_no_drones_means_no_intel_and_no_site():
    import r6sim.sim as S
    orig = S.Round._loadout

    def no_drone(team, slot, pers):
        g = orig(team, slot, pers)
        g.pop("drone", None)
        return g
    S.Round._loadout = staticmethod(no_drone)
    try:
        for seed in range(5):
            r = Round(L, "champion", "champion", seed)
            assert not r.site_found and not _ev(r, "setup")["intel"] and not r.drones
    finally:
        S.Round._loadout = staticmethod(orig)


def test_better_teams_find_the_site_more_often():
    def rate(rank):
        return sum(Round(MAPS["chalet_approx"], rank, rank, s).site_found for s in range(40)) / 40
    assert rate("champion") > rate("copper")
    assert rate("champion") >= 0.9
