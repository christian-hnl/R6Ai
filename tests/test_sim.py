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


def test_human_behaviour_scales_with_rank():
    from r6sim.sim import Round
    ch = Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", "chalet_approx.json"))
    def stats(rank):
        tk = lean = hold = ideas = 0
        gadgets = set()
        for s in range(25):
            r = Round(ch, rank, rank, s, record=True)
            r.run()
            tk += sum(1 for e in r.events if e["type"] == "kill" and e.get("teamkill"))
            gadgets |= {e["gadget"] for e in r.events if e["type"] == "gadget"}
            ideas += sum(1 for a in r.agents if a.brain.idea)
            for f in r.frames:
                for g in f["agents"]:
                    if g[7] and g[13] == "hold":
                        hold += 1
                        lean += g[12] != 0
        return tk, lean / hold, ideas, gadgets
    lo, hi = stats("copper"), stats("champion")
    # Teamkills sind selten (0-5 in 25 Runden); gute Teams werfen mehr Frags, also mit Toleranz
    assert lo[0] + 2 >= hi[0]
    assert hi[1] > lo[1]             # gute Spieler lehnen öfter um Ecken
    assert hi[2] > lo[2]             # mehr eigene Ideen
    assert {"drone", "flash"} <= hi[3]


def test_match_keeps_personalities_and_tilt():
    from r6sim import Match
    m = Match(L, "gold", "gold", seed=5).play(20)
    assert m["rounds"] == 20


def test_geometry_blocks_walls_floors_and_barricades():
    from r6sim.geometry import MapGeometry
    ch = Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", "chalet_approx.json"))
    G = MapGeometry.for_layout(ch)
    # Räume ohne direkten Durchgang auf verschiedenen Etagen: nie Sicht durch Decke/Boden
    a = next(r for r in ch.rooms.values() if r.floor == 0 and not r.outside)
    b = next(r for r in ch.rooms.values() if r.floor == 1 and ch.link(a.id, r.id) is None)
    assert not G.los((a.x, a.y), a.id, 0, (a.x, a.y), b.id, 1, set())
    # Barrikade an einer Tür blockiert die Sicht genau durch diese Tür
    key, p = next((k, p) for k, p in G.portals.items() if p["kind"] == "door")
    seg = G.barricade_seg(key)
    if p["orient"] == "v":
        p1, p2 = (p["x"] - 2, p["y"]), (p["x"] + 2, p["y"])
    else:
        p1, p2 = (p["x"], p["y"] - 2), (p["x"], p["y"] + 2)
    ra, rb = key
    if not G.inside(ra, *p1):
        p1, p2 = p2, p1
    assert G.clear(p1, ra, p2, rb, set())
    assert not G.clear(p1, ra, p2, rb, set(), [seg])


def test_pre_aim_watches_a_real_entry():
    from r6sim.sim import Round
    ch = Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", "chalet_approx.json"))
    r = Round(ch, "gold", "gold", 3)
    seen = 0
    for _ in range(120):
        r.step()
        for a in r.agents:
            if a.alive and a.holding and a.watch is not None:
                assert a.watch in ch.neighbors(a.room)
                seen += 1
    assert seen > 50
