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
    assert full and all(x["size"][2] >= FLOOR_H + 0.3 - 0.02 for x in full)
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
