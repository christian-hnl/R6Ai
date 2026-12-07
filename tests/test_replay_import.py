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
    assert _pawns(table + b"\0" * 20, [{"id": i, "alliance": "4"} for i in ids],
                  {a: [(0, 0, 0, 0, 0)] * 30, b: [(0, 0, 0, 0, 0)] * 30}, 9000) == {ids[0]: a, ids[1]: b}


def test_tempo_model_drives_bots_and_stays_optional():
    import random

    from r6brain.tempo import CLASSES, Tempo, load
    from r6data.train_tempo import fit, sequences
    assert load() and all(abs(sum(row) - 1) < 0.01 for m in load().values() for row in m)
    t = Tempo(random.Random(1))
    assert {t.step("attack", float(s)) for s in range(200)} <= set(CLASSES)
    assert Tempo(random.Random(1), {}).step("attack", 5.0) is None
    table = fit(sequences(build_round(_parsed())))          # läuft dauerhaft mit 3 m/s: "walk" bleibt "walk"
    walk = CLASSES.index("walk")
    assert max(table["attack|0|0"][walk]) == table["attack|0|0"][walk][walk]


def test_viewer_replay_maps_players_to_rooms():
    from r6brain import Layout
    from r6data.viewer import to_replay
    rep = to_replay(build_round(_parsed()), Layout.load("maps/chalet_approx.json"))
    assert rep["frames"][0]["agents"][0][5] in {r["id"] for r in rep["rooms"]}
    assert rep["frames"][-1]["agents"][1][7] == 0           # Opfer bleibt tot liegen


def test_import_only_new_rounds(tmp_path, monkeypatch):
    import sys

    import r6data.__main__ as cli
    src, out = tmp_path / "MatchReplay", tmp_path / "out"
    for name in ("Match-A/Match-A-R01.rec", "Match-A/Match-A-R02.rec"):
        (src / name).parent.mkdir(parents=True, exist_ok=True)
        (src / name).write_bytes(b"x")
    calls = []

    def fake_parse(path):
        calls.append(path)
        rnd = _parsed()
        rnd["round"] = int(path[-6:-4]) - 1
        return rnd
    monkeypatch.setattr(cli, "parse", fake_parse)

    def run():
        monkeypatch.setattr(sys, "argv", ["r6data", str(src), "--out", str(out), "--new-only"])
        cli.main()
    run()
    assert len(calls) == 2 and len(json.loads((out / "imported.json").read_text())) == 2
    lines = (out / "samples.jsonl").read_text().count("\n")
    (src / "Match-B").mkdir()
    (src / "Match-B" / "Match-B-R01.rec").write_bytes(b"x")
    run()                                                    # nur die neue Runde, alte Beispiele bleiben
    assert len(calls) == 3 and calls[-1].endswith("Match-B-R01.rec")
    assert (out / "samples.jsonl").read_text().count("\n") == lines * 3 // 2
    assert json.loads((out / "summary.json").read_text())["rounds"] == 3
