"""Chalet als 3D-Map: geschlossene Hülle (keine Spalten an Ecken, zwischen Etagen, unter dem Dach,
im Gelände), echte Treppenstufen, Leiter zum Klettern, Spawns weit genug vom Haus."""
import json
import math
import os

from r6brain import Layout
from r6sim.blockout import CELL, FLOOR_H, Builder
from r6sim.sim import DT, Round

MAP = os.path.join(os.path.dirname(__file__), "..", "maps", "chalet_approx.json")
with open(MAP, encoding="utf-8") as f:
    DATA = json.load(f)


def _build():
    b = Builder(json.loads(json.dumps(DATA)))
    return b, b.build()


def _covers(box, x, y, z=None):
    (cx, cy, cz), (sx, sy, sz) = box["loc"], box["size"]
    if box["rot"] or box["tilt"]:
        return False
    ok = abs(x - cx) <= sx / 2 + 1e-6 and abs(y - cy) <= sy / 2 + 1e-6
    return ok and (z is None or abs(z - cz) <= sz / 2 + 1e-6)


def test_wall_corners_are_closed():
    """Wo eine waagrechte und eine senkrechte Wand an einer Ecke zusammenkommen, ist das ganze
    Eck-Quadrat (Wandstärke x Wandstärke) gefüllt: kein Licht- oder Blickspalt durch die Ecke."""
    b, boxes = _build()
    walls = [x for x in boxes if x["kind"] in ("wall", "soft_wall")]
    bad = []
    for floor in b.grid:
        runs = b.boundaries(floor)
        vs, hs = set(), set()
        for (orient, line, _ra, _rb), rs in runs.items():
            for s, e in rs:
                for p in (s, e):
                    (vs if orient == "v" else hs).add((line, p) if orient == "v" else (p, line))
        z = floor * FLOOR_H + 1.0
        fw = [w for w in walls if abs(w["loc"][2] - w["size"][2] / 2 - floor * FLOOR_H) < 0.5]
        for (i, j) in vs & hs:
            x, y = i * CELL, j * CELL
            for dx in (-0.09, 0.0, 0.09):
                for dy in (-0.09, 0.0, 0.09):
                    if not any(_covers(w, x + dx, y + dy, z) for w in fw):
                        bad.append((floor, x, y, dx, dy))
    # Ecken an Türen/Fenstern sind offen gewollt (Öffnung reicht bis an die Ecke): höchstens wenige
    assert len(bad) <= 2, bad[:10]


def test_no_open_band_between_floors_or_under_roof():
    """Außenwände reichen über die Deckenplatte (kein Streifen zwischen den Etagen) und jede Zelle,
    über der kein Raum mehr liegt, hat ein Dach bzw. eine Decke."""
    b, boxes = _build()
    ext = [x for x in boxes if x["props"].get("exterior") and x["kind"] in ("wall", "soft_wall")]
    full = [x for x in ext if x["size"][2] > FLOOR_H - 0.1]
    assert full and all(x["size"][2] >= FLOOR_H - 0.01 for x in full)
    # keine zwei Außenwände in derselben Ebene übereinander (Flimmern Beton gegen Holz)
    for p in full:
        for q in full:
            if p is q or p["size"][0] != q["size"][0] or p["loc"][:2] != q["loc"][:2]:
                continue
            (pz, ph), (qz, qh) = (p["loc"][2], p["size"][2]), (q["loc"][2], q["size"][2])
            assert min(pz + ph / 2, qz + qh / 2) - max(pz - ph / 2, qz - qh / 2) <= 0.001, (p["name"], q["name"])
    roofs = [x for x in boxes if x["kind"] == "roof"]
    tops = [x for x in boxes if x["kind"] in ("roof", "floor", "outside")]
    for f, g in b.grid.items():
        above = b.grid.get(f + 1, {})
        for (i, j) in g:
            if (i, j) in above:
                continue
            x, y = (i + 0.5) * CELL, (j + 0.5) * CELL
            z = (f + 1) * FLOOR_H - 0.1
            assert any(_covers(r, x, y, z) for r in tops), (f, x, y)
    assert len(roofs) >= 5


def test_ground_has_no_holes_around_the_house():
    """Rund ums Haus liegt überall Gelände (oder Haus): kein Blick ins Leere zwischen Außenbereichen."""
    b, boxes = _build()
    surf = [x for x in boxes if x["kind"] in ("outside", "terrain", "roof", "floor")]
    cells = set()
    for s in surf:
        (cx, cy, _), (sx, sy, _) = s["loc"], s["size"]
        for i in range(math.floor((cx - sx / 2) / CELL + 0.01), math.ceil((cx + sx / 2) / CELL - 0.01)):
            for j in range(math.floor((cy - sy / 2) / CELL + 0.01), math.ceil((cy + sy / 2) / CELL - 0.01)):
                cells.add((i, j))
    outs = [r for r in DATA["rooms"] if r.get("outside") and r["floor"] <= 0]
    x0 = min(r["x"] - r["w"] / 2 for r in outs)
    x1 = max(r["x"] + r["w"] / 2 for r in outs)
    y0 = min(r["y"] - r["d"] / 2 for r in outs)
    y1 = max(r["y"] + r["d"] / 2 for r in outs)
    miss = [(i, j) for i in range(int(x0 / CELL), int(x1 / CELL)) for j in range(int(y0 / CELL), int(y1 / CELL))
            if (i, j) not in cells]
    assert miss == []


def test_stairs_have_steps_and_rails():
    """Treppen sind keine glatte Rampe mehr: Stufen von höchstens ~20 cm, Handläufe, Geländer am
    Treppenloch oben."""
    _, boxes = _build()
    steps = [x for x in boxes if x["kind"] == "step"]
    links = {x["props"]["link"] for x in boxes if x["kind"] == "stairs"}
    assert len(links) >= 5
    for lk in links:
        st = sorted((x for x in steps if x["props"]["link"] == lk), key=lambda x: x["props"]["step"])
        assert len(st) >= 15, lk
        tops = [x["loc"][2] + x["size"][2] / 2 for x in st]
        rises = [b - a for a, b in zip(tops, tops[1:])]
        assert all(0.1 < r < 0.21 for r in rises), (lk, rises[:3])
    assert sum(x["kind"] == "handrail" for x in boxes) >= 4 * len(links)
    assert sum(x["kind"] == "railing" for x in boxes) >= 10


def test_ladder_is_a_ladder_and_climbing_takes_time():
    """Leiter auf den Balkon: Holme und Sprossen statt Rampe. Klettern dauert (hoch ~1 m/s),
    die Höhe steigt stetig, und auf der Leiter schießt niemand."""
    _, boxes = _build()
    rungs = [x for x in boxes if x["kind"] == "ladder"]
    assert len(rungs) >= 10
    L = Layout.load(MAP)
    r = Round(L, "gold", "gold", 1)
    G = r.G
    low, high = G.ladder_end("patio", "office_balcony")
    assert math.dist(low, high) < 1.6      # steil, nicht wie eine Rampe
    a = next(x for x in r.agents if x.team == "attack")
    a.room, (a.x, a.y), a.floor = "patio", low, 0
    a.arrive_at = a.busy_until = 0.0
    a.contacts = {}
    from r6brain.interface import Action
    zs, climbing = [], 0
    for _ in range(60):
        r._move(a, Action(move_to="office_balcony", path=["patio", "office_balcony"], speed="sprint"))
        zs.append(r._floor_z(a))
        climbing += r.climbing(a)
        r.t += DT
        if a.room == "office_balcony" and not a.transit:
            break
    assert a.room == "office_balcony"
    assert climbing * DT >= 3.0                         # 3,5 m hoch dauert mindestens 3 s
    assert zs == sorted(zs) and len([z for z in zs if 0 < z < 1]) >= 8
    assert math.dist((a.x, a.y), high) < 0.5
    assert any(e["type"] == "climb" and e["dir"] == "up" for e in r.events)


def test_attack_spawns_are_far_from_the_house():
    """Angreifer starten wie im Vorbild weit draußen (im Schnitt über 35 m vom Haus)."""
    L = Layout.load(MAP)
    from r6sim.geometry import MapGeometry
    G = MapGeometry.for_layout(L)
    house = [c for rid, cs in G.area.items() if not L.rooms[rid].outside for c in cs][::4]
    ds = []
    for seed in range(3):
        r = Round(L, "gold", "gold", seed, record=True)
        r.run()
        for ag in r.frames[0]["agents"]:
            if ag[1] == "attack":
                ds.append(min(math.dist((ag[2], ag[3]), c) for c in house))
    assert sum(ds) / len(ds) > 35 and min(ds) > 15


def test_render_extras_do_not_change_simulator_data():
    """Dach, Gelände, Stufen und Geländer sind nur Darstellung: Wandsegmente, Raster und Durchgänge
    für den Simulator sind dieselben wie ohne sie."""
    b, _ = _build()
    plain = Builder(json.loads(json.dumps(DATA)))
    for name in ("_roofs", "_ground", "_stair_rails", "_stair_geo"):
        setattr(plain, name, lambda *a, **k: None)
    plain.build()
    assert dict(b.segs) == dict(plain.segs)
    assert {f: dict(g) for f, g in b.grid.items()} == {f: dict(g) for f, g in plain.grid.items()}
    assert b.portals == plain.portals


def _climber(r, room, start):
    a = next(x for x in r.agents if x.team == "attack")
    a.room, (a.x, a.y), a.floor = room, start, r.L.rooms[room].floor
    a.arrive_at = a.busy_until = 0.0
    a.contacts = {}
    return a


def test_ladder_down_and_falling_off():
    """Runter geht schneller als hoch; wer auf der Leiter zu Boden geht oder stirbt, liegt am
    Fuß der Leiter und klettert nicht weiter."""
    from r6brain.interface import Action
    L = Layout.load(MAP)
    r = Round(L, "gold", "gold", 2)
    low, high = r.G.ladder_end("patio", "office_balcony")
    a = _climber(r, "office_balcony", high)
    n = 0
    for _ in range(60):
        r._move(a, Action(move_to="patio", path=["office_balcony", "patio"], speed="run"))
        n += r.climbing(a)
        r.t += DT
        if a.room == "patio" and not a.transit:
            break
    assert a.room == "patio" and 1.5 <= n * DT < 3.6      # hoch dauert gut 4 s
    # hoch und mittendrin getroffen
    r2 = Round(L, "gold", "gold", 3)
    b = _climber(r2, "patio", low)
    for _ in range(40):
        r2._move(b, Action(move_to="office_balcony", path=["patio", "office_balcony"], speed="run"))
        r2.t += DT
        if r2.climbing(b) and r2._floor_z(b) > 0.4:
            break
    assert r2.climbing(b)
    enemy = next(x for x in r2.agents if x.team == "defend")
    z_hit = r2._floor_z(b)
    r2._down(enemy, b)
    zs = []
    for _ in range(6):          # kurzer Sturz ans untere Ende, kein Weiterklettern
        r2._move(b, Action(move_to="office_balcony", path=["patio", "office_balcony"], speed="run"))
        zs.append(r2._floor_z(b))
        r2.t += DT
    assert zs == sorted(zs, reverse=True) and zs[0] <= z_hit
    assert not b.transit and b.room == "patio" and math.dist((b.x, b.y), low) < 0.3
    assert r2._floor_z(b) == 0


def test_see_between_floors_through_stairwell():
    """Durch ein Treppenloch sieht man zwischen zwei Etagen, auch weiter als 6 m von der Treppe,
    aber nicht durch Decken, Luken oder Wände."""
    from r6sim.geometry import MapGeometry
    data = json.load(open(MAP, encoding="utf-8"))
    g = MapGeometry(data)
    stairs = {c for cs in g.open_floor.values() for c, (_, _, st) in cs.items() if st}
    assert len(stairs) >= 40
    hatch = {(math.floor(p["x"] / CELL), math.floor(p["y"] / CELL)) for p in g.portals.values() if p["kind"] == "hatch"}
    assert not (hatch & {c for cs in g.open_floor.values() for c in cs})
    # West-Treppe: Antritt unten im Osten (x = 5,25), Austritt oben im Westen (x = 1,75), Loch darüber.
    # Oben am Treppenkopf, unten 3,5 m hinter dem Antritt (8 m auseinander): nur durch das Loch zu sehen
    up, low = ((0.75, 25.25), "f2_west_hall", 1), ((8.75, 25.25), "gaming_hall", 0)
    assert g.see_open_floor(*up, *low, set())
    assert g.los(*up, *low, set()) and g.los(*low, *up, set())
    # weiter hinten verdeckt die Decke des Erdgeschosses (Kante des Lochs)
    far = ((12.75, 25.25), "gaming_hall", 0)
    assert not g.see_open_floor(*up, *far, set()) and not g.los(*up, *far, set())
    # von der anderen Seite des Lochs (oben im Osten) sieht man nur auf den Lauf, nicht in den Raum darunter
    assert not any(g.see_open_floor((6.75, 25.25), "f2_west_hall", 1, (x, 25.25), "gaming_hall", 0, set())
                   for x in (5.25, 6.25, 8.25))
    # Räume ohne Loch dazwischen sehen sich nie
    a, b = "dining", "b_hall"
    assert not any(g.los(p, a, 0, q, b, -1, set()) for p in g.cells[a][::2] for q in g.cells[b][::2])


def test_railings_are_open():
    """Geländer sind Handlauf, Knieleiste und Pfosten, keine Platten: man sieht hindurch."""
    _, boxes = _build()
    rails = [x for x in boxes if x["kind"] == "railing"]
    assert rails
    for x in rails:
        sx, sy, sz = x["size"]
        assert sz <= 0.1 or max(sx, sy) <= 0.1, (x["name"], x["size"])
