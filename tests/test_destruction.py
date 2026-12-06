"""Zerstörung: echte Löcher in weichen Wänden und Böden (r6sim/destruction.py)."""
import os

from r6brain import Layout
from r6sim.destruction import Destruction
from r6sim.geometry import MapGeometry
from r6sim.sim import EYE, Round

ROOT = os.path.join(os.path.dirname(__file__), "..", "maps")


def _chalet():
    L = Layout.load(os.path.join(ROOT, "chalet_approx.json"))
    return L, MapGeometry.for_layout(L)


def _soft_pair(L, G, D):
    """Eine weiche Wand zwischen zwei Innenräumen und je ein Punkt davor/dahinter auf Höhe des Lochs."""
    for key, (x0, y0, x1, y1, fl) in sorted(D.walls.items()):
        if len(key) != 2:
            continue
        a, b = key
        if L.rooms[a].outside or L.rooms[b].outside:
            continue
        u = D.length(key) / 2
        px, py = D.point(key, u)
        nx, ny = (1.0, 0.0) if D.orient(key) == "v" else (0.0, 1.0)
        for s in (1, -1):
            pa, pb = (px + s * nx * 1.5, py + s * ny * 1.5), (px - s * nx * 1.5, py - s * ny * 1.5)
            if G.inside(a, *pa) and G.inside(b, *pb):
                return key, u, a, b, pa, pb
    raise AssertionError("keine weiche Innenwand gefunden")


def test_bullets_make_small_sight_holes_not_doors():
    L, G = _chalet()
    D = Destruction(L, G)
    key, u, a, b, pa, pb = _soft_pair(L, G, D)
    fl = L.rooms[a].floor
    assert not G.los(pa, a, fl, pb, b, fl, {key}, (), D)          # intakt: keine Sicht
    for _ in range(12):
        D.bullet(key, u, 1.6)
    assert not D.passable(key)                                  # Kugeln allein: kein Durchgang
    assert G.los(pa, a, fl, pb, b, fl, {key}, (), D, 1.6, 1.6)  # Kopfhöhe: Sichtlinie durchs Loch
    assert not G.los(pa, a, fl, pb, b, fl, {key}, (), D, EYE["prone"], EYE["prone"])   # liegend: nichts


def test_melee_and_charge_open_a_passage():
    L, G = _chalet()
    D = Destruction(L, G)
    key, u, *_ = _soft_pair(L, G, D)
    D.melee(key, u, 2)
    assert not D.passable(key)
    D.melee(key, u, 5)
    assert D.passable(key)
    p = D.pass_point(key)
    assert abs(D.project(key, p) - u) < 0.6


def test_reinforced_walls_only_open_with_hard_breach():
    L = Layout.load(os.path.join(ROOT, "chalet_approx.json"))
    R = Round(L, "gold", "gold", 7)
    key = next(k for k in sorted(R.D.walls) if len(k) == 2)
    R.reinforced.add(key)
    R.destroyed.discard(key)
    R.D.holes.pop(key, None)
    room = key[0]
    for _ in range(5):
        R._blast_room(room)
    assert key not in R.D.holes and key not in R.destroyed


def test_floor_hole_gives_vertical_sight():
    L, G = _chalet()
    D = Destruction(L, G)
    for r in sorted(L.rooms):
        below = D.rooms_below(r)
        if not below:
            continue
        lo = below[0]
        cells = [c for c in G._inner.get(lo, []) if G.inside(r, *c) and G.inside_inner(r, *c)]
        if len(cells) < 4:
            continue
        c = cells[len(cells) // 2]
        fu, fl = L.rooms[r].floor, L.rooms[lo].floor
        assert not G.los(c, r, fu, (c[0] + 0.3, c[1]), lo, fl, set(), (), D)
        assert D.floor_hole(r, c[0], c[1], 0.4) is not None
        assert G.los((c[0] + 0.2, c[1]), r, fu, (c[0] - 0.3, c[1]), lo, fl, set(), (), D, 1.1, 1.6)
        return
    raise AssertionError("kein Raum über einem anderen gefunden")


def test_rounds_record_hole_geometry_and_still():
    L = Layout.load(os.path.join(ROOT, "chalet_approx.json"))
    kinds, moves = set(), set()
    for seed in range(6):
        R = Round(L, "platinum", "platinum", 300 + seed, record=True)
        R.run()
        for e in R.events:
            if e["type"] == "hole" and e.get("hid"):
                kinds.add(e["kind"])
                assert {"x", "y", "z0", "z1", "w", "orient"} <= set(e)
        moves |= {g[13] for fr in R.frames for g in fr["agents"]}
    assert "rotation" in kinds
    assert "still" in moves
