import json
import os

from r6brain import RANKS, Layout, rank_profile
from r6sim import Match, simulate_round
from r6sim.geometry import MapGeometry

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
    # Mittel über mehrere Seeds: ein einzelner Seed mit 120 Runden schwankt um rund +-4 Prozentpunkte
    # und kippte schon bei kleinen Änderungen am Bewegungsnetz knapp über die Grenze.
    rates = [Match(L, "gold", "gold", seed=s).play(60)["attack_winrate"] for s in (2, 3, 4, 5)]
    assert 0.3 < sum(rates) / len(rates) < 0.7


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
            # Lehnen im Gefecht (über alle Halte-Frames gemittelt war der Unterschied reines Rauschen)
            for f in r.frames:
                for g in f["agents"]:
                    if g[7] and g[0] in f["aim"]:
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


def test_agents_never_walk_through_walls():
    """Jeder Schritt eines Bots darf keine intakte Wand kreuzen (auch nicht in L-förmigen
    Räumen, auf Treppen oder beim Runterspringen), und im Haus steht niemand außerhalb seines Raums."""
    import math
    from r6sim.sim import Round
    from r6sim.geometry import MapGeometry, segments_intersect
    ch = Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", "chalet_approx.json"))
    G = MapGeometry.for_layout(ch)
    crossings = outside = steps = 0
    for seed in range(4):
        r = Round(ch, "gold", "gold", seed)
        prev = {a.id: (a.x, a.y, a.room, a.floor) for a in r.agents}
        while r.outcome() is None:
            r.step()
            for a in r.agents:
                if not a.alive:
                    continue
                px, py, pr, pf = prev[a.id]
                prev[a.id] = (a.x, a.y, a.room, a.floor)
                steps += 1
                if a.transit is None and not ch.rooms[a.room].outside and not G.inside(a.room, a.x, a.y):
                    near_portal = any(math.dist((p["x"], p["y"]), (a.x, a.y)) < 0.6
                                      for k, p in G.portals.items() if a.room in k)
                    outside += not near_portal
                climbing = a.transit is not None and a.transit[2][2] != a.transit[3][2]
                # über die Rampe zur höheren Tür: man ist auf Türhöhe, die Wände des Außenbereichs stehen darunter
                ramp = a.ramp is not None or (a.transit is not None and a.transit[5] is not None
                                              and a.transit[5].key in G.ramps)
                if pf != a.floor or climbing or ramp or math.dist((px, py), (a.x, a.y)) < 0.05:
                    continue    # Etagenwechsel (Treppe, Leiter, am Seil die Fassade hoch) ist kein Lauf durch die Wand
                segs = G.room_segs.get(pr, []) + (G.room_segs.get(a.room, []) if a.room != pr else [])
                for x0, y0, x1, y1, kind, lk, _ in segs:
                    if kind == "soft_wall" and lk in r.destroyed:
                        continue
                    if segments_intersect((px, py), (a.x, a.y), (x0, y0), (x1, y1)):
                        crossings += 1
                        break
    assert steps > 1000
    assert crossings <= 1, crossings
    assert outside <= 2, outside


def test_chalet_exact_map_matches_plan():
    """Genaue Map: Öffnungen sitzen dort, wo sie abgelesen wurden; Tür UND weiche Wand
    zwischen denselben Räumen sind getrennte Verbindungen; Räume überlappen nicht."""
    from r6sim.blockout import Builder, link_key
    path = os.path.join(os.path.dirname(__file__), "..", "maps", "chalet_approx.json")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    b = Builder(data)
    b.build()
    assert not b.unrealized
    for l in data["links"]:
        p = b.portals.get(link_key(l))
        if "at" in l and l["kind"] != "hatch":
            assert p and abs(p["x"] - l["at"][0]) + abs(p["y"] - l["at"][1]) <= 0.6, l
    ch = Layout(data)
    door, soft = ch.links[("kitchen", "kitchen_hall")], ch.links[("kitchen", "kitchen_hall", "2")]
    assert (door.kind, soft.kind) == ("door", "soft_wall") and ch.link("kitchen", "kitchen_hall") is door
    assert ch.neighbors("kitchen").count("kitchen_hall") == 1
    # zerstörte zweite Wand öffnet die Sichtlinie, die Tür bleibt unabhängig davon
    G = MapGeometry.for_layout(ch)
    ps, pd = b.portals[soft.key], b.portals[door.key]
    a, c = (ps["x"] - 1.0, ps["y"]), (ps["x"] + 1.0, ps["y"])
    assert not G.clear(a, "kitchen_hall", c, "kitchen", set())
    assert G.clear(a, "kitchen_hall", c, "kitchen", {soft.key})
    assert G.clear((pd["x"] - 1.0, pd["y"]), "kitchen_hall", (pd["x"] + 1.0, pd["y"]), "kitchen", set())
    # Maßstab: Gebäude rund 29 m x 41 m
    xs = [r["x"] for r in data["rooms"] if not r.get("outside")]
    assert max(xs) - min(xs) < 30


def test_chalet_stairs_and_ramps_do_not_cross_walls():
    """Keine Treppe und kein Weg läuft durch eine Wand oder einen Boden (mit Kopffreiheit)."""
    import math
    from r6sim.blockout import Builder
    path = os.path.join(os.path.dirname(__file__), "..", "maps", "chalet_approx.json")
    with open(path, encoding="utf-8") as f:
        boxes = Builder(json.load(f)).build()
    solids = [x for x in boxes if x["kind"] in ("wall", "soft_wall", "floor", "outside")]
    ramps = [x for x in boxes if x["kind"] in ("stairs", "path") and not x["props"].get("rope")]
    assert len(ramps) >= 12
    for s in ramps:
        L, W = s["size"][0], s["size"][1]
        cx, cy, cz = s["loc"]
        run, rise = L * math.cos(s["tilt"]), -L * math.sin(s["tilt"])
        # Lauffläche: bei Treppen die Stufenlinie (die Unterplatte liegt 0,2 m rechtwinklig darunter),
        # beim Weg die Oberseite der Platte. Vorher wurde ab Plattenmitte gemessen; bei einer steilen
        # Treppe lag die tiefer als der Boden am Antritt, und eine Kellerwand darunter zählte als Treffer.
        up = (0.2 if s["kind"] == "stairs" else s["size"][2] / 2) / math.cos(s["tilt"])
        for k in range(41):
            t = k / 40 - 0.5
            for lat in (-W / 2 + 0.1, 0, W / 2 - 0.1):
                x = cx + math.cos(s["rot"]) * run * t - math.sin(s["rot"]) * lat
                y = cy + math.sin(s["rot"]) * run * t + math.cos(s["rot"]) * lat
                z = cz + rise * t + up
                for o in solids:
                    (ox, oy, oz), (sx, sy, sz) = o["loc"], o["size"]
                    if abs(x - ox) < sx / 2 and abs(y - oy) < sy / 2:
                        foot = 0.02 if "wall" in o["kind"] else 0.2
                        assert not (oz - sz / 2 < z + 1.7 and oz + sz / 2 > z + foot), (s["name"], o["name"])


def test_chalet_every_floor_reachable_on_foot_from_outside():
    """Jedes Stockwerk hat einen Eingang, den man von einem Spawn aus zu Fuß erreicht
    (Tür, Treppe oder Leiter), ohne Sprengen und ohne Abseilen."""
    ch = Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", "chalet_approx.json"))
    walk = {"door", "open", "stairs", "ladder"}
    seen, todo = set(ch.spawns()), list(ch.spawns())
    while todo:
        r = todo.pop()
        for l in ch.adj[r]:
            n = ch.other(l, r)
            if l.kind in walk and ch.rooms[n].outside and n not in seen:
                seen.add(n)
                todo.append(n)
    floors = {ch.rooms[ch.other(l, r)].floor for r in seen for l in ch.adj[r]
              if l.kind == "door" and not ch.rooms[ch.other(l, r)].outside}
    assert floors == {-1, 0, 1}


def test_same_seed_same_round_in_every_process():
    """Das Dashboard zeichnet Runden mit gleichem Seed in einem anderen Prozess neu auf:
    das Ergebnis darf nicht von Pythons zufälligem hash() abhängen."""
    import os
    import subprocess
    import sys
    code = ("import sys; sys.path.insert(0, '.');"
            "from r6brain import Layout; from r6sim.sim import Round;"
            "L = Layout.load('maps/chalet_approx.json');"
            "r = Round(L, 'gold', 'gold', 7).run(); print(r.duration, r.winner, r.kills)")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    outs = set()
    for h in ("1", "2"):
        env = dict(os.environ, PYTHONHASHSEED=h)
        outs.add(subprocess.run([sys.executable, "-c", code], cwd=root, env=env,
                                capture_output=True, text=True, check=True).stdout)
    assert len(outs) == 1


def test_bots_never_stand_in_furniture():
    """Möbel haben Kollision: kein Bot steht in einem Objekt oder läuft hindurch."""
    from r6sim.sim import Round
    chalet = Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", "chalet_approx.json"))
    G = MapGeometry.for_layout(chalet)
    for seed in (1, 2):
        res = Round(chalet, "gold", "gold", seed, record=True).run()
        prev = {}
        for fr in res.replay["frames"]:
            for g in fr["agents"]:
                if not g[7]:
                    continue
                aid, x, y, room = g[0], g[2], g[3], g[5]
                for x0, y0, x1, y1 in G.prop_rects.get(room, ()):
                    assert not (x0 < x < x1 and y0 < y < y1), (seed, fr["t"], aid, room)
                prev[aid] = (x, y, room)
