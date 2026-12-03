"""Macht aus gelesenen Replays einen Imitation-Learning-Datensatz.

Zwei Ausgaben, beide ohne Namen oder Konto-IDs (nur Slots 0..9):
- Runde (JSON): Positionen aller Figuren mit 5 Bildern pro Sekunde und der Kill-Feed
- Beispiele (JSONL): pro lebendem Spieler und Sekunde "Situation -> was hat der Mensch getan"
"""
from __future__ import annotations

import bisect
import math

FPS = 5
HORIZON = 2.0            # Sekunden, über die die Entscheidung gemessen wird
# Grenzen in m/s, geschätzt (nicht kalibriert). Namen wie r6brain.Action.speed
SPEEDS = ((0.3, "hold"), (1.2, "sneak"), (2.2, "careful"), (3.4, "walk"), (4.4, "run"))


def speed_class(v: float) -> str:
    return next((name for limit, name in SPEEDS if v < limit), "sprint")


def _resample(path: list, dead: float | None, end: float) -> dict[int, tuple]:
    """Bildnummer -> (x, y, z, yaw). Stillstand wird nicht gesendet: letzte Position gilt weiter."""
    times = [p[0] for p in path]
    yaws, last = [], 0.0
    for p in path:
        last = p[4] if p[4] is not None else last
        yaws.append(last)
    stop = min(end, dead if dead is not None else end)
    out = {}
    for f in range(math.ceil(max(0.0, times[0]) * FPS), int(stop * FPS) + 1):
        t = f / FPS
        i = bisect.bisect_right(times, t) - 1
        a = path[i]
        x, y, z = a[1:4]
        if i + 1 < len(path) and 0 < path[i + 1][0] - a[0] < 0.5:
            b, k = path[i + 1], (t - a[0]) / (path[i + 1][0] - a[0])
            x, y, z = x + (b[1] - x) * k, y + (b[2] - y) * k, z + (b[3] - z) * k
        out[f] = (round(x, 2), round(y, 2), round(z, 2), round(yaws[i]))
    return out


def build_round(r: dict) -> dict:
    """Ergebnis von dissect.parse() -> speicherbare Runde der Action-Phase."""
    tracks = {s: _resample(p, r["deaths"].get(s), r["duration"]) for s, p in r["paths"].items() if p}
    frames = [{"t": f / FPS, "agents": [[s, *tr[f]] for s, tr in sorted(tracks.items()) if f in tr]}
              for f in range(int(r["duration"] * FPS) + 1)]
    keep = ("version", "map_id", "match_type", "round", "winner", "duration", "players")
    return {"format": 1, **{k: r[k] for k in keep}, "fps": FPS,
            "agent_fields": ["slot", "x", "y", "z", "yaw"],
            "events": [e for e in r["events"] if e["t"] >= 0], "frames": frames}


def samples(rnd: dict) -> list[dict]:
    """Situation -> Entscheidung. Gegnerpositionen fehlen absichtlich: der Mensch kannte sie nicht sicher."""
    info = {p["slot"]: p for p in rnd["players"]}
    pos = [{a[0]: a[1:] for a in f["agents"]} for f in rnd["frames"]]
    ahead = int(HORIZON * FPS)
    out = []
    for f in range(FPS, len(pos) - ahead, FPS):
        t = f / FPS
        dead = {e["victim"] for e in rnd["events"] if e["t"] <= t}
        for slot, (x, y, z, yaw) in pos[f].items():
            before, after = pos[f - FPS].get(slot), pos[f + ahead].get(slot)
            if before is None or after is None:            # gerade erschienen oder stirbt gleich
                continue
            me = info[slot]
            mates = [p["slot"] for p in rnd["players"] if p["side"] == me["side"] and p["slot"] != slot]
            foes = [p["slot"] for p in rnd["players"] if p["side"] != me["side"]]
            way = sum(math.dist(pos[i][slot][:2], pos[i + 1][slot][:2]) for i in range(f, f + ahead))
            last = max((e["t"] for e in rnd["events"] if e["t"] <= t), default=None)
            out.append({
                "map_id": rnd["map_id"], "round": rnd["round"], "t": t, "slot": slot, "me": me["me"],
                "obs": {"team": me["side"], "operator": me["operator"], "pos": [x, y, z], "yaw": yaw,
                        "speed": round(math.dist(before[:2], (x, y)), 2),
                        "teammates": [[round(c - o, 2) for c, o in zip(pos[f][m][:3], (x, y, z))]
                                      for m in mates if m in pos[f] and m not in dead],
                        "teammates_alive": sum(m not in dead for m in mates),
                        "enemies_alive": sum(e not in dead for e in foes),
                        "since_last_kill": None if last is None else round(t - last, 1)},
                "act": {"move": [round(after[i] - (x, y, z)[i], 2) for i in range(3)],
                        "turn": (after[3] - yaw + 180) % 360 - 180,
                        "speed": speed_class(way / HORIZON)}})
    return out
