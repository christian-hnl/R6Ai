"""Bots gegen das 3D-Modell: jeder steht auf etwas (Boden, Stufe, Rampe, Gelände), niemand steckt in
Wand, Boden oder Treppenkörper, und alle Durchgänge sind zu Fuß erreichbar."""
import json
import math
import os

import numpy as np
import pytest

from r6brain import Layout
from r6sim.blockout import FLOOR_H, Builder, build_boxes
from r6sim.geometry import MapGeometry
from r6sim.sim import Round

ROOT = os.path.join(os.path.dirname(__file__), "..")
MAP = os.path.join(ROOT, "maps", "chalet_approx.json")
# Geländer und Handläufe sind 5 cm dünn (der Körper hat hier keinen Radius), Möbel umgeht die Wegsuche
# über ihre Zellen, weiche Wände und Luken sind zerstörbar (der Bot geht durch das Loch), Seil und
# Leiter hält man in der Hand.
THIN = {"opening", "railing", "handrail", "ladder", "soft_wall", "hatch", "prop_low", "prop_high"}


@pytest.fixture(scope="module")
def chalet():
    with open(MAP, encoding="utf-8") as f:
        data = json.load(f)
    return Layout.load(MAP), data


class Solid:
    """Die Quader des Modells als Punkt-in-Körper-Test (Modellkoordinaten, y gespiegelt)."""

    def __init__(self, data, also=()):
        self.boxes = [b for b in build_boxes(data)[0] if (b["kind"] not in THIN or b["kind"] in also)
                      and min(b["size"]) > 1e-6 and not b["props"].get("rope")]
        self.c = np.array([[b["loc"][0], -b["loc"][1], b["loc"][2]] for b in self.boxes])
        self.h = np.array([b["size"] for b in self.boxes]) / 2
        self.rot = np.array([b.get("rot") or 0.0 for b in self.boxes])
        self.tilt = np.array([b.get("tilt") or 0.0 for b in self.boxes])

    def inside(self, x, y, z, eps=0.0):
        d = np.array([x, -y, z]) - self.c
        a, t = self.rot, -self.tilt
        lx = d[:, 0] * np.cos(a) - d[:, 1] * np.sin(a)
        ly = d[:, 0] * np.sin(a) + d[:, 1] * np.cos(a)
        q = np.abs(np.column_stack([lx * np.cos(t) + d[:, 2] * np.sin(t), ly, -lx * np.sin(t) + d[:, 2] * np.cos(t)]))
        return np.nonzero((q <= self.h - eps).all(axis=1))[0]

    def support(self, x, y, z):
        """Abstand der Füße zur nächsten Oberfläche darunter/darüber (+ = Füße stecken so tief drin),
        None = im Bereich von 0,35 m über bis 0,6 m unter den Füßen ist nichts."""
        for dz in np.arange(0.35, -0.6, -0.02):
            if len(self.inside(x, y, z + dz, -1e-6)):
                return float(dz)
        return None


def test_bots_stand_on_the_model_and_not_inside_it(chalet):
    L, data = chalet
    S, ground = Solid(data), Solid(data, also=("hatch",))      # auf der geschlossenen Luke steht man
    seen, floating, sunk, in_solid, n = set(), [], [], [], 0
    for seed in range(3):
        rd = Round(L, ["gold", "copper", "champion"][seed], ["gold", "platinum", "bronze"][seed], seed, None, False)
        while not rd.outcome():
            rd.step()
            for a in rd.agents:
                if not a.alive:
                    continue
                fz = rd._floor_z(a)
                key = (round(a.x * 4), round(a.y * 4), round(fz * 20), bool(a.transit))
                if key in seen:
                    continue
                seen.add(key)
                n += 1
                z = fz * FLOOR_H
                kind = a.transit[5].kind if a.transit and a.transit[5] is not None else None
                where = (seed, round(rd.t, 2), a.id, a.room, round(a.x, 2), round(a.y, 2), fz)
                if not a.transit:
                    gap = ground.support(a.x, a.y, z)
                    if gap is None:
                        floating.append(where)
                    elif abs(gap) > 0.3:
                        sunk.append(where + (round(gap, 2),))
                # durchs Fenster steigt man geduckt, sonst steht der Körper bis 1,5 m über den Füßen
                for h in ((0.3, 0.6, 1.0) if kind == "window" else (0.6, 1.0, 1.5)):
                    hit = S.inside(a.x, a.y, z + h, 0.03)
                    if len(hit):
                        in_solid.append(where + (S.boxes[hit[0]]["name"], h))
                        break
    assert n > 2000
    assert not floating, floating[:5]
    assert not sunk, sunk[:5]
    assert len(in_solid) <= 1, in_solid[:5]


@pytest.mark.parametrize("name", ["chalet_approx", "lagerhaus"])
def test_every_passage_is_reachable_on_foot(name):
    """Treppenlöcher, Treppenkörper und Gräben sind gesperrt, ohne dass ein Durchgang abgeschnitten wird."""
    G = MapGeometry.for_layout(Layout.load(os.path.join(ROOT, "maps", name + ".json")))
    assert G.nav_issues == []
    for rid, r in G.rooms.items():
        if r.get("outside") or not G.cells.get(rid):
            continue
        assert len(G._components(G.cells[rid])) == 1, rid
    if name == "chalet_approx":
        assert G.nowalk[1] and G.nowalk[0] and G.nowalk[-1]
        # draußen kommt man auf einer Höhe ganz ums Haus (auch wo kein Außenbereich eingezeichnet ist)
        comps = G._components(G._path_cells("front_yard"))
        assert len(comps[0]) > 0.99 * sum(len(c) for c in comps)


def test_model_details_bots_rely_on(chalet):
    """Luke bündig im Boden, Podest hinter dem Treppenloch, Schwelle in der Tür über der Rampe, Gelände
    unter dem Überstand, keine Grube am Fuß von Rampe und Außentreppe."""
    _, data = chalet
    b = Builder(data)
    b.build()
    by = {x["name"]: x for x in b.boxes}
    for x in b.boxes:
        if x["kind"] == "hatch":
            assert x["size"][2] == pytest.approx(0.3) and (x["loc"][2] + 0.15) % FLOOR_H == pytest.approx(0, abs=1e-6)
    assert any(x["props"].get("landing") for x in b.boxes)
    sill = [x for x in b.boxes if x["props"].get("sill")]
    assert len(sill) == 1 and sill[0]["loc"][2] + sill[0]["size"][2] / 2 == pytest.approx(0.0)
    rp = b.portals[("great_room", "lakeside")]["ramp"]
    assert rp["z_door"] == 0.0 and rp["z_outer"] == -FLOOR_H
    # am Fuß der Rampe und unter ihr liegt das Gelände auf Seehöhe (keine Grube), unter dem Überstand auch
    (ox, oy), (dx, dy) = rp["outer"], rp["door"]
    for u in (0.0, 0.3, 0.7):
        c = (math.floor((ox + (dx - ox) * u) / 0.5), math.floor((oy + (dy - oy) * u) / 0.5))
        assert b.ground_top[c] == pytest.approx(-FLOOR_H)
    under = [x for x in b.boxes if x["name"].startswith("ground_") and x["loc"][2] + x["size"][2] / 2 == pytest.approx(-FLOOR_H)
             and abs(x["loc"][0] - 16.5) < x["size"][0] / 2 and abs(x["loc"][1] - 41.25) < x["size"][1] / 2]
    assert under, "kein Gelände unter dem Überstand vor der Kellerwand"
    assert all(abs(z - round(z / 0.35) * 0.35) < 0.02 or z > -FLOOR_H for z in b.ground_top.values())
    assert min(b.ground_top.values()) >= -FLOOR_H - 1e-6
    assert by  # (Namen eindeutig genug zum Nachschlagen)


def test_wall_push_keeps_the_body_out_of_walls_and_sills(chalet):
    L, _ = chalet
    G = MapGeometry.for_layout(L)
    # Wand zwischen Lager und Spielzimmer bei y = 39: wer an ihr klebt, rückt auf seine Seite
    x, y = G.wall_push("bar_stock", 2.51, 39.03)
    assert y == pytest.approx(39.22) and x == pytest.approx(2.51)
    x, y = G.wall_push("gaming", 2.51, 38.97)
    assert y == pytest.approx(38.78)
    # Fensterbrüstung (in den Sichtlinien eine Lücke): draußen bleibt man davor
    x, y = G.wall_push("cliffside", 0.46, 30.12)
    assert x == pytest.approx(0.28)
    # in der Türöffnung und mitten im Raum passiert nichts
    assert G.wall_push("gaming", 1.4, 38.9) == (1.4, 38.9)
    assert G.wall_push("gaming", 3.0, 35.0) == (3.0, 35.0)


def test_ramp_stairs_foot_and_window_heights(chalet):
    L, _ = chalet
    rd = Round(L, "gold", "gold", 0, None, False)
    a = next(g for g in rd.agents if g.team == "attack")
    a.transit, a.stair, a.wp = None, None, []
    # Rampe zur Tür im Erdgeschoss über dem Seeufer: wer sie benutzt, steht auf ihrer Höhe, wer unten
    # quer geht, steht am flachen Ende obenauf und sonst auf dem Gelände darunter
    rp = rd.G.ramps[("great_room", "lakeside")]
    (ox, oy), (dx, dy) = rp["outer"], rp["door"]
    a.room, a.floor = "lakeside", -1
    a.x, a.y = ox + (dx - ox) * 0.5, oy + (dy - oy) * 0.5
    a.ramp = ("great_room", "lakeside")
    assert rd._floor_z(a) == pytest.approx(-0.5, abs=0.01)
    a.ramp = None
    assert rd._floor_z(a) == pytest.approx(-1.0, abs=0.01)
    a.x, a.y = ox + (dx - ox) * 0.08, oy + (dy - oy) * 0.08
    assert rd._floor_z(a) == pytest.approx(-0.92, abs=0.01)
    # Einfahrt zur Garage: der Boden selbst ist die Rampe, für jeden
    rg = rd.G.ramps[("b_garage", "front_yard")]
    a.room, a.floor = "front_yard", 0
    a.x, a.y = (rg["outer"][0] + rg["door"][0]) / 2, rg["door"][1]
    assert rd._floor_z(a) == pytest.approx(-0.5, abs=0.01)
    # Treppenfuß: die ersten Stufen betritt man auch von der Seite
    ax, ay, ux, uy, run, rise = rd.G.stair_feet["b_blue"][0]
    a.room, a.floor = "b_blue", -1
    a.x, a.y = ax + ux * 0.3, ay + uy * 0.3
    assert rd._floor_z(a) == pytest.approx(-1 + rise * 0.3 / run / FLOOR_H, abs=0.01)
    # Fenster: Standplatz vor der Brüstung auf der eigenen Seite, Weg hoch - hinüber - hinunter
    link = L.link("cliffside", "gaming")
    a.room, a.floor, a.x, a.y = "cliffside", 0, -3.0, 30.0
    sx, sy = rd._window_stand(a, link, "gaming", (0.5, 30.1))
    assert sx == pytest.approx(-0.05) and sy == pytest.approx(30.1)
    qa, qb = rd._window_cross(a, link, 0, (0.75, 30.25))
    assert qa[0] < 0.5 < qb[0] and 29.25 < qa[1] == qb[1] < 30.95


def test_nobody_leaves_ramp_or_stairs_sideways(chalet):
    """Von der Rampe über dem Seeufer und von der halben Treppe geht niemand seitlich hinunter (vorher
    sprang die Höhe um bis zu eine Etage: beim Halten lief der Bot zu einem Platz neben der Rampe, und zum
    Aufheben eines Mitspielers quer von der Außentreppe)."""
    from r6brain.interface import Action
    from r6sim.sim import DT
    L, _ = chalet
    rd = Round(L, "gold", "gold", 0, None, False)
    a, m = [g for g in rd.agents if g.team == "attack"][:2]
    for g in rd.agents:
        g.arrive_at = g.busy_until = 0.0
    key = ("great_room", "lakeside")
    rp = rd.G.ramps[key]
    (ox, oy), (dx, dy) = rp["outer"], rp["door"]
    entry = (dx, dy - 3.0)

    def on_ramp(u):
        a.transit, a.stair, a.room, a.floor = None, None, "lakeside", -1
        a.x, a.y = ox + (dx - ox) * u, oy + (dy - oy) * u
        a.ramp, a.wp, a.wp_room, a.wp_switch = key, [rp["door"], entry], "great_room", 2

    # wer oben auf der Rampe hält, bleibt dort stehen
    on_ramp(0.5)
    for _ in range(8):
        rd._move(a, Action(hold=True))
        rd.t += DT
    assert (a.x, a.y) == (ox + (dx - ox) * 0.5, oy + (dy - oy) * 0.5)
    assert rd._floor_z(a) == pytest.approx(-0.5, abs=0.01)
    # ein Schritt zur Seite endet an der Kante der Platte, nicht 1,75 m tiefer daneben
    high = rd._ramp_high(a)
    assert high == key
    a.x += 1.5
    rd._ramp_keep(a, high)
    assert abs(a.x - ox) <= rp["w"] / 2 and a.ramp == key
    assert rd._floor_z(a) == pytest.approx(-0.5, abs=0.01)
    # am freien Ende hinunter und weggegangen: die Rampe gilt nicht mehr als benutzt, der Weg zur Tür
    # führt wieder über ihr freies Ende (nicht unter der Rampe durch und an der Tür nach oben)
    on_ramp(0.0)
    a.x, a.y = ox + 3.0, oy + 2.0
    rd._ramp_keep(a, None)
    assert a.ramp is None and a.wp[0] == rp["outer"] and len(a.wp) == a.wp_switch + 1
    assert rd._floor_z(a) == pytest.approx(-1.0, abs=0.01)

    # Außentreppe zum Lagerfeuer, halbe Höhe, schon im oberen Bereich gezählt: ein Mitspieler liegt oben
    # neben der Treppe. Erst die Treppe zu Ende, dann hin (nicht quer von den Stufen)
    ax, ay, ux, uy, run, rise = rd.G.stair_feet["ext_stairs"][0]
    top = (ax + ux * run, ay + uy * run)
    a.ramp, a.room, a.floor = None, "campfire", 0
    a.x, a.y = ax + ux * run / 2, ay + uy * run / 2
    a.stair, a.wp, a.wp_room, a.wp_switch = ((ax, ay, -1), (top[0], top[1], 0)), [top, (top[0] + 1.0, top[1])], "campfire", 3
    m.room, m.floor, m.x, m.y, m.down = "campfire", 0, a.x + 2.5, a.y - 0.5, True
    zs = [rd._floor_z(a)]
    assert zs[0] == pytest.approx(-0.5, abs=0.01)
    for _ in range(20):
        on = bool(a.stair)
        rd._move(a, Action(revive=m.id))
        rd.t += DT
        if on and a.stair:
            assert abs(-(a.x - ax) * uy + (a.y - ay) * ux) < 0.05      # bleibt auf der Linie der Treppe
        zs.append(rd._floor_z(a))
    assert zs == sorted(zs) and max(q - p for p, q in zip(zs, zs[1:])) < 0.3 and zs[-1] == 0
    assert a.stair is None and math.hypot(a.x - m.x, a.y - m.y) <= 1.3
