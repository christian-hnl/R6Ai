"""Niemand springt: zwischen zwei Frames legt kein Bot mehr zurück als im Sprint, auch nicht an
Leitern, beim Abseilen oder an Geländestufen."""
import math
import os

from r6brain import Layout
from r6sim.geometry import MapGeometry
from r6sim.sim import DT, SPEED, Round

MAPS = {m: Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", m + ".json"))
        for m in ("lagerhaus", "chalet_approx")}


def _jumps(L, rank, seeds):
    out = []
    for seed in seeds:
        r = Round(L, rank, rank, seed, record=True)
        r.run()
        for f0, f1 in zip(r.frames, r.frames[1:]):
            for a0, a1 in zip(f0["agents"], f1["agents"]):
                if a0[7] and a1[7]:
                    d = math.hypot(a1[2] - a0[2], a1[3] - a0[3])
                    if d > SPEED["sprint"] * 1.15 * DT + 0.15 or abs(a1[4] - a0[4]) > 0.75:
                        out.append((seed, f1["t"], a0[0], a0[5], a1[5], round(d, 2)))
    return out


def test_no_position_jumps_on_both_maps():
    for name, L in MAPS.items():
        assert _jumps(L, "gold", range(4)) == [], name
    assert _jumps(MAPS["lagerhaus"], "copper", range(2)) == []


def test_links_without_portal_meet_where_rooms_touch():
    L = MAPS["lagerhaus"]
    G = MapGeometry.for_layout(L)
    for a, b in (("hof", "balkon"), ("gasse", "dach")):
        pa, pb = G.closest(a, b)
        assert G.waypoints(a, b)[0] == pa and G.waypoints(b, a)[0] == pb
        assert math.dist(pa, pb) < 6.0      # vorher bis 28 m (Richtung Raummitte statt nächster Stelle)


def test_ladder_climb_takes_time_and_height_changes_gradually():
    L = MAPS["lagerhaus"]
    r = Round(L, "gold", "gold", 1)
    a = next(x for x in r.agents if x.team == "attack")
    G = r.G
    pa, pb = G.closest("hof", "balkon")
    a.room, a.x, a.y, a.floor = "hof", pa[0], pa[1], 0
    a.arrive_at = a.busy_until = 0.0
    from r6brain.interface import Action
    zs = []
    for _ in range(40):
        r._move(a, Action(move_to="balkon", path=["hof", "balkon"], speed="run"))
        zs.append(r._floor_z(a))
        r.t += DT
        if a.room == "balkon":
            break
    assert a.room == "balkon" and a.transit is None
    assert math.dist((a.x, a.y), pb) < 1.0
    mid = [z for z in zs if 0 < z < 1]
    assert len(mid) >= 3 and zs == sorted(zs)
