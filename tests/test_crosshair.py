"""Crosshair-Placement und Zielhöhe (r6sim/crosshair.py, Round._aim_yaw)."""
import math
import os

from r6brain import Layout
from r6sim import crosshair as xh
from r6sim.aim import Aim
from r6sim.blockout import FLOOR_H
from r6sim.geometry import MapGeometry
from r6sim.sim import simulate_round

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAGER = os.path.join(ROOT, "maps", "lagerhaus.json")


def test_ray_free_stops_at_wall_and_passes_gaps():
    segs = [(2.0, -1.0, 2.0, -0.3, "wall", None, None), (2.0, 0.3, 2.0, 1.0, "wall", None, None)]
    assert abs(xh.ray_free(segs, (0.0, 0.5), 0.0, 10.0) - 2.0) < 1e-6
    assert xh.ray_free(segs, (0.0, 0.0), 0.0, 10.0) == 10.0          # durch die Lücke (Tür)
    assert xh.ray_free(segs, (0.0, 0.5), math.pi, 10.0) == 10.0      # nach hinten frei


def test_quality_follows_rank_profile():
    assert xh.quality(0.15) == 0.0 and xh.quality(0.5) == 1.0
    assert 0.0 < xh.quality(0.3) < 1.0


def test_stairs_are_aimed_up_and_down():
    L = Layout.load(LAGER)
    G = MapGeometry.for_layout(L)
    for (a, b), p in G.portals.items():
        if p.get("kind") != "stairs":
            continue
        lo, hi = p["low_room"], p["high_room"]
        x, y, z = xh.portal_point(G, lo, hi, p["low"], True)
        eye = (p["low"][0], p["low"][1], L.rooms[lo].floor * FLOOR_H + 1.6)
        assert xh.pitch_to(eye, (x, y, z)) > 0.1            # die Treppe hoch: nach oben zielen
        x, y, z = xh.portal_point(G, hi, lo, p["high"], True)
        eye = (p["high"][0], p["high"][1], L.rooms[hi].floor * FLOOR_H + 1.6)
        assert xh.pitch_to(eye, (x, y, z)) < -0.1           # runter: nach unten
        return
    raise AssertionError("Lagerhaus hat keine Treppe?")


def test_pitch_error_carries_into_first_shot():
    import random
    lo = [Aim(random.Random(s), 0.3, 0.3, True, 0.0, -0.3).ez for s in range(300)]
    ok = [Aim(random.Random(s), 0.3, 0.3, True, 0.0, 0.0).ez for s in range(300)]
    assert sum(lo) / 300 < sum(ok) / 300 - 0.02     # zu tief gezielt: erster Schuss geht tiefer


def _looks(rank, seeds=range(4)):
    L = Layout.load(LAGER)
    n = wall = 0
    perr = 0.0
    for s in seeds:
        r = simulate_round(L, rank, rank, s, record=s == 0)
        if s == 0:
            assert any(f.get("pitch") for f in r.replay["frames"])        # Viewer bekommt die Zielhöhe
        for st in r.look_stats.values():
            n += st[0]
            wall += st[1]
            perr += st[2]
    return wall / n, perr / n


def test_crosshair_placement_scales_with_rank():
    w_lo, p_lo = _looks("copper")
    w_hi, p_hi = _looks("champion")
    assert w_hi < w_lo            # Champions schauen seltener aus nächster Nähe in eine Wand
    assert p_hi < p_lo            # und halten das Fadenkreuz näher an Kopfhöhe
