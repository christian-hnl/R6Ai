"""Verhalten wie in echten Runden: Messwerkzeug und die daraus gebauten Regeln."""
import json
import math
import os

from r6brain import Layout
from r6data.behavior import FILE, LABELS, gap, measure, score, table
from r6sim.humanlike import to_round
from r6sim.sim import ACCEL, DT, FLOOR_H, SIDE_OFF, SIDE_SPEED, SPRINT_LOOK, simulate_round

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAP = os.path.join(ROOT, "maps", "lagerhaus.json")


def _round(frames, kills=()):
    return {"fps": 5, "players": [{"slot": 0, "side": "attack"}, {"slot": 1, "side": "defend"}],
            "events": [{"type": "kill", "t": t, "killer": k, "victim": v} for t, k, v in kills], "frames": frames}


def test_measure_on_synthetic_round():
    # Spieler 0 rennt 4 s geradeaus in x-Richtung (5 m/s, Blick nach vorn), steht dann 2 s;
    # Spieler 1 steht die ganze Zeit 10 m vor ihm und wird am Ende getroffen
    frames = []
    for i in range(31):
        x = min(i, 20) * 1.0
        frames.append({"t": i / 5, "agents": [[0, x, 0.0, 0.0, -90], [1, 30.0, 0.0, 0.0, 90]]})
    m = measure([_round(frames, [(6.0, 0, 1)])])
    assert m["kills"] == 1
    assert abs(m["kill_dist_med"] - 10.0) < 1e-6
    assert m["aim_1s"] == 0.0 and m["victim_facing"] == 1.0
    assert m["fast_sideways"] == 0.0 and m["backward"] == 0.0
    assert m["run_atk"] > 0.6 and m["still_def"] == 1.0
    assert m["killer_still"] == 1.0
    assert m["turn_still_zero"] == 1.0
    text = table({"A": m})
    assert all(label in text for _, label, _ in LABELS)


def test_human_reference_is_aggregated_only():
    ref = json.load(open(FILE, encoding="utf-8"))
    assert {k for k, _, _ in LABELS} <= set(ref)
    assert all(isinstance(v, (int, float)) for v in ref.values())      # nur Kennzahlen, keine Rohdaten
    assert ref["rounds"] >= 73


def _bot_rounds(n=6):
    L = Layout.load(MAP)
    return [simulate_round(L, "gold", "gold", 500 + s, record=True) for s in range(n)]


def test_bots_accelerate_and_sprint_forward():
    res = _bot_rounds()
    fast = side = 0
    for r in res:
        fr = r.replay["frames"]
        prev_v = {}
        for f0, f1 in zip(fr, fr[1:]):
            for g0, g1 in zip(f0["agents"], f1["agents"]):
                if not g1[7] or g0[5] != g1[5] or g0[0] not in f0["yaw"]:
                    prev_v.pop(g0[0], None)
                    continue
                v = math.hypot(g1[2] - g0[2], g1[3] - g0[3]) / DT
                if g0[0] in prev_v and v < 6.0:
                    # aus dem Stand nicht sofort Höchsttempo (kleiner Spielraum für Restschritte am Wegpunkt)
                    assert v <= prev_v[g0[0]] + ACCEL * DT + 1.3, (f0["t"], g0[0], prev_v[g0[0]], v)
                prev_v[g0[0]] = v
                if v >= 4.0:
                    fast += 1
                    hd = math.atan2(g1[3] - g0[3], g1[2] - g0[2])
                    off = abs((f0["yaw"][g0[0]] - hd + math.pi) % (2 * math.pi) - math.pi)
                    side += off > math.radians(60)
    assert fast > 20
    assert side / fast < 0.15            # Menschen: 0 %, vor dem Umbau 18 %
    assert SPRINT_LOOK < 4.0


def test_bots_behave_closer_to_humans():
    ref = json.load(open(FILE, encoding="utf-8"))
    m = measure([to_round(r) for r in _bot_rounds(10)])
    # im Stand bleibt das Fadenkreuz meist ruhig (Menschen 92 %, vor dem Umbau 58 %)
    assert m["turn_still_zero"] > 0.72
    # Stop and Go: deutlich mehr Wechsel als vorher (Menschen 32 pro Minute, vorher 15)
    assert m["switch_per_min"] > 19
    assert m["still_bout_med"] <= 1.0
    assert abs(m["turn_still_zero"] - ref["turn_still_zero"]) < 0.2


def test_gap_and_score():
    # relativ zum Menschenwert, gedeckelt bei 1; Anteile nahe null mit 5 Prozentpunkten Sockel
    assert gap("kill_dist_med", 10.0, 8.0) == 0.2
    assert gap("fast_sideways", 0.001, 0.0) < 0.05
    assert gap("turn_still_p95", 5.0, 100.0) == 1.0
    h = json.loads(open(FILE, encoding="utf-8").read())
    sc = score(h, h)
    assert sc["mean_gap"] == 0.0 and sc["within_20"] == sc["n"] == len(LABELS)
    assert "mittlerer Abstand" in table({"M": h, "B": h}, ref="M")


def test_bot_height_in_metres_and_no_sideways_sprint():
    L = Layout.load(os.path.join(ROOT, "maps", "chalet_approx.json"))
    res = simulate_round(L, "gold", "gold", 11, record=True)
    rnd = to_round(res)
    floors = {g[4] for fr in res.replay["frames"] for g in fr["agents"]}
    zs = {a[3] for fr in rnd["frames"] for a in fr["agents"]}
    # die Messung rechnet Etagen in Meter um wie in den echten Runden
    if max(floors) >= 1:
        assert max(zs) >= FLOOR_H * 0.99
    m = measure([rnd])
    assert m["fast_sideways"] != m["fast_sideways"] or m["fast_sideways"] <= 0.02
    assert SIDE_SPEED < SPRINT_LOOK and 0.8 < SIDE_OFF < 1.3
