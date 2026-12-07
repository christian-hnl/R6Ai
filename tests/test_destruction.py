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


# ---------------------------------------------------------------- Schussbahn, Material, Wallbang
from r6brain import Action
from r6sim.destruction import BAR_BREAK_HITS, BAR_PEEK_HITS, Surface, pierce_factor
from r6sim.weapons import WEAPONS


def test_trace_counts_soft_surfaces_and_stops_at_hard_ones():
    L, G = _chalet()
    D = Destruction(L, G)
    key, u, a, b, pa, pb = _soft_pair(L, G, D)
    fl = L.rooms[a].floor
    s = D.trace(pa, fl, 1.4, pb, fl, 1.0)
    assert s is not None and [x.kind for x in s] == ["wall"] and s[0].key == key
    assert D.trace(pa, fl, 1.4, pb, fl, 1.0, reinforced={key}) is None       # verstärkt hält
    assert D.trace(pa, fl, 1.4, pb, fl, 1.0, limit=0) is None                # zu viele Flächen
    D.full(key, u)
    assert D.trace(pa, fl, 1.4, pb, fl, 1.0) == []                           # durchs Loch: nichts im Weg
    # eine harte Wand hält jede Kugel auf
    hard = next(sg for sg in D.floor_segs[fl] if sg[4] == "wall")
    mx, my = (hard[0] + hard[2]) / 2, (hard[1] + hard[3]) / 2
    nx, ny = (1.0, 0.0) if abs(hard[0] - hard[2]) < abs(hard[1] - hard[3]) else (0.0, 1.0)
    assert D.trace((mx - nx, my - ny), fl, 1.4, (mx + nx, my + ny), fl, 1.0) is None


def test_material_and_weapon_set_the_damage_behind_a_surface():
    w = lambda k: pierce_factor([Surface(k, None, 0, 0, 0)], WEAPONS["assault_rifle"].wall)
    assert w("floor") < w("hatch") < w("wall") < w("barricade") < 1.0
    two = pierce_factor([Surface("wall", None, 0, 0, 0)] * 2, WEAPONS["assault_rifle"].wall)
    assert abs(two - w("wall") ** 2) < 1e-9
    one = lambda g: pierce_factor([Surface("wall", None, 0, 0, 0)], WEAPONS[g].wall)
    assert one("shotgun") < one("assault_rifle") < one("dmr")


def test_trace_goes_through_soft_floors():
    L, G = _chalet()
    D = Destruction(L, G)
    for r in sorted(L.rooms):
        for lo in D.rooms_below(r):
            cells = [c for c in G._inner.get(lo, []) if G.inside(r, *c) and G.inside_inner(r, *c)]
            if len(cells) < 4:
                continue
            c = cells[len(cells) // 2]
            fu, fl = L.rooms[r].floor, L.rooms[lo].floor
            s = D.trace(c, fu, 1.4, c, fl, 0.9)
            if s is None:
                continue
            assert [x.kind for x in s] == ["floor"] and s[0].key == r
            assert D.trace(c, fl, 1.4, c, fu, 0.9) is not None           # von unten durch die Decke
            D.floor_hole(r, c[0], c[1], 0.4)
            assert D.trace(c, fu, 1.4, c, fl, 0.9) == []
            assert D.trace(c, fu, 1.4, c, fu - 2, 0.9) is None           # nie durch zwei Etagen
            return
    raise AssertionError("kein weicher Boden gefunden")


def _duel(seed=11):
    """Runde, in der ein Angreifer und ein Verteidiger links und rechts einer weichen Wand stehen."""
    L = Layout.load(os.path.join(ROOT, "chalet_approx.json"))
    R = Round(L, "diamond", "diamond", seed)
    key, u, a, b, pa, pb = _soft_pair(L, R.G, R.D)
    R.reinforced.discard(key)
    R.destroyed.discard(key)
    R.peek.discard(key)
    R.D.holes.pop(key, None)
    atk = next(x for x in R.agents if x.team == "attack")
    dfn = next(x for x in R.agents if x.team == "defend")
    for ag, room, p in ((atk, a, pa), (dfn, b, pb)):
        ag.room, ag.floor, ag.x, ag.y = room, L.rooms[room].floor, p[0], p[1]
        ag.contacts.clear()
        ag.busy_until = ag.fire_ready = ag.arrive_at = 0.0
        ag.moving = False
    return R, key, atk, dfn


def _bang(R, atk, dfn, sure=1.0):
    acts = {x.id: Action() for x in R.agents}
    acts[atk.id] = Action(wallbang={"id": dfn.id, "room": dfn.room, "sure": sure})
    dmg = []
    atk.fire_ready = 0.0
    R._wallbangs([x for x in R.agents if x.alive], acts, dmg)
    return dmg


def test_wallbang_flies_through_the_wall_leaves_holes_and_hurts_less():
    R, key, atk, dfn = _duel()
    ammo = atk.ammo[atk.hand]
    hits = []
    for _ in range(6):
        atk.ammo[atk.hand] = ammo
        hits += _bang(R, atk, dfn)
    ev = [e for e in R.events if e["type"] == "wallbang"]
    assert ev and ev[0]["through"] == ["wall"] and {"x", "y", "z", "x2", "y2", "z2", "n"} <= set(ev[0])
    assert R.D.holes.get(key)                                   # Einschusslöcher in der Wand
    assert atk.ammo[atk.hand] < ammo
    assert hits and all(h[1] is dfn and h[5] <= atk.gun().wall + 1e-9 for h in hits if h[5] < 1.0)
    assert any(h[5] < 1.0 for h in hits)                        # Schaden durch die Wand ist reduziert


def test_wallbang_does_nothing_against_a_reinforced_wall():
    R, key, atk, dfn = _duel()
    R.reinforced.add(key)
    ammo = atk.ammo[atk.hand]
    assert _bang(R, atk, dfn) == []
    assert atk.ammo[atk.hand] == ammo and not R.D.holes.get(key)
    assert not [e for e in R.events if e["type"] == "wallbang"]


def test_barricade_gets_holes_breaks_and_can_be_rebuilt():
    L = Layout.load(os.path.join(ROOT, "chalet_approx.json"))
    R = Round(L, "gold", "gold", 3)
    key = next(iter(R.barricades))
    seg = R.barricades[key]
    d = next(x for x in R.agents if x.team == "defend")
    a = next(x for x in R.agents if x.team == "attack")
    s = [Surface("barricade", key, 0, 0, 1.0)]
    assert seg in R._bars()
    R._pierce(a, s, BAR_PEEK_HITS)
    assert key in R.barricades and seg not in R._bars()          # zerschossen: man sieht durch
    R._pierce(a, s, BAR_BREAK_HITS)
    assert key not in R.barricades                               # zerfallen
    link = L.links[key]
    p = R.G.portals[key]
    d.room, d.floor = link.a, L.rooms[link.a].floor
    d.x, d.y = R.G.nearest_cell(link.a, (p["x"], p["y"]))
    for _ in range(40):
        if not R._build_barricade(d, key) or key in R.barricades:
            break
    assert key in R.barricades and seg in R._bars()
    assert any(e["type"] == "barricade_up" for e in R.events)


def test_sound_carries_through_openings_and_is_damped_by_reinforcement():
    L = Layout.load(os.path.join(ROOT, "chalet_approx.json"))
    R = Round(L, "gold", "gold", 5)
    key = next(k for k in sorted(R.D.walls) if len(k) == 2
               and not L.rooms[k[0]].outside and not L.rooms[k[1]].outside)
    a, b = key
    l = L.links[key]
    R.reinforced.discard(key); R.destroyed.discard(key); R.peek.discard(key)
    soft = R._link_sound(l)
    R.reinforced.add(key)
    hard = R._link_sound(l)
    R.reinforced.discard(key); R.destroyed.add(key)
    opened = R._link_sound(l)
    assert opened < soft < hard
    assert R._muffle(a, a) == 1.0 and R._hear(a, 2)[a] == 0.0
    assert b in R._hear(a, 2)


def test_rounds_use_wallbangs_through_walls_and_floors():
    L = Layout.load(os.path.join(ROOT, "chalet_approx.json"))
    through = set()
    for seed in range(8):
        R = Round(L, "diamond", "diamond", 900 + seed, record=True)
        R.run()
        for e in R.events:
            if e["type"] == "wallbang":
                through |= set(e["through"])
    assert through & {"wall", "floor"}
