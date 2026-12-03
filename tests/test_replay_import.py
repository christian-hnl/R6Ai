import json

import pytest

from r6data.dataset import build_round, samples, speed_class
from r6data.dissect import ReplayError, _pawns, read_header


def _parsed():
    players = [{"slot": s, "side": side, "team": s, "operator": "X", "me": s == 0, "tracked": True}
               for s, side in enumerate(("attack", "defend"))]
    walk = [(i / 10, i * 0.3, 0.0, 0.0, 90.0) for i in range(101)]       # 3 m/s
    still = [(-5.0, 5.0, 5.0, 4.0, 0.0)]                                # sendet nichts mehr
    return {"version": "t", "map_id": 1, "match_type": 1, "round": 0, "winner": "attack", "duration": 10.0,
            "players": players, "paths": {0: walk, 1: still}, "deaths": {1: 6.0},
            "events": [{"t": 6.0, "type": "kill", "killer": 0, "victim": 1}]}


def test_samples_describe_human_decision():
    rnd = build_round(_parsed())
    json.dumps(rnd)
    rows = samples(rnd)
    runner = [r for r in rows if r["slot"] == 0]
    assert all(r["act"]["speed"] == "walk" and r["act"]["move"][0] == pytest.approx(6, abs=0.1) for r in runner)
    assert runner[0]["obs"]["enemies_alive"] == 1 and runner[-1]["obs"]["enemies_alive"] == 0
    camper = [r for r in rows if r["slot"] == 1]
    assert camper and all(r["act"]["speed"] == "hold" and r["t"] < 6 for r in camper)
    assert speed_class(9) == "sprint"


def test_header_rejects_other_files():
    with pytest.raises(ReplayError):
        read_header(b"kein replay")


def test_each_figure_belongs_to_one_player():
    a, b = b"\x01\x02\x03\xf0" + b"\0" * 4, b"\x05\x06\x07\xf0" + b"\0" * 4
    ids = [0x1122334455667788, 0x99AABBCCDDEEFF11]
    table = b"".join(i.to_bytes(8, "little") + b"\x39\x01\x03\x01\xff" + o for i, o in zip(ids, (a, b)))
    assert _pawns(table + b"\0" * 20, [{"id": i} for i in ids], {a: [], b: []}) == {ids[0]: a, ids[1]: b}
