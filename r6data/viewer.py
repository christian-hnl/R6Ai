"""Echte Chalet-Runden im Replay-Viewer ansehen: python -m r6data.viewer [replays/human]

Legt die Spielkoordinaten auf unseren ungefähren Chalet-Graphen und schreibt Replays für tools/viewer.html.
Die Ausrichtung wurde an sechs Runden angepasst (rund 90 % der Positionen liegen in einem Raum).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from r6brain import Layout

CHALET = 407558616688
SCALE, SHIFT = (0.892, -1.059), (20.59, 28.64)     # Spiel -> Karte, y ist gespiegelt
FLOORS = {-1: -3.7, 0: 0.0, 1: 4.4}                # Fußbodenhöhe je Etage


def to_map(x: float, y: float, z: float) -> tuple[float, float, int]:
    floor = min(FLOORS, key=lambda f: abs(FLOORS[f] - z))
    return x * SCALE[0] + SHIFT[0], y * SCALE[1] + SHIFT[1], floor


def room_at(layout: Layout, x: float, y: float, floor: int) -> str:
    """Raum an der Stelle, sonst der nächste auf der Etage."""
    def gap(r):
        return max(abs(x - r.x) - r.w / 2, 0) + max(abs(y - r.y) - r.d / 2, 0) + (0.01 if r.outside else 0)
    return min((r for r in layout.rooms.values() if r.floor == floor), key=gap).id


def to_replay(rnd: dict, layout: Layout) -> dict:
    info = {p["slot"]: p for p in rnd["players"]}
    death = {e["victim"]: e["t"] for e in rnd["events"]}
    last: dict[int, list] = {}
    frames = []
    for fr in rnd["frames"]:
        for s, x, y, z, _ in fr["agents"]:
            mx, my, floor = to_map(x, y, z)
            note = info[s]["operator"] + (" (du)" if info[s]["me"] else "")
            last[s] = [s, info[s]["side"], round(mx, 1), round(my, 1), floor, room_at(layout, mx, my, floor),
                       100, 1, 0, note, None, "stand", 0, "", None]
        frames.append({"t": fr["t"], "agents": [a[:6] + [0, 0] + a[8:] if death.get(s, 1e9) <= fr["t"] else a
                                                for s, a in sorted(last.items())]})
    events = [{"t": e["t"], "type": "kill", "by": e["killer"], "victim": e["victim"], "hs": False,
               "room": last[e["victim"]][5]} for e in rnd["events"] if e["victim"] in last]
    return {"map": layout.name, "site": "?", "site_rooms": [], "winner": rnd["winner"], "reason": "",
            "ranks": {"attack": "Mensch", "defend": "Mensch"}, "rooms": [vars(r) for r in layout.rooms.values()],
            "links": [{"a": k.a, "b": k.b, "kind": k.kind} for k in layout.links.values()],
            "props": [vars(p) for p in layout.props.values()], "personalities": {}, "strats": {},
            "frames": frames[::2], "events": events}


def main():
    src = Path(sys.argv[1] if len(sys.argv) > 1 else "replays/human")
    layout = Layout.load("maps/chalet_approx.json")
    (src / "viewer").mkdir(exist_ok=True)
    for f in sorted(src.glob("*-r*.json")):
        rnd = json.loads(f.read_text(encoding="utf-8"))
        if rnd["map_id"] == CHALET:
            out = src / "viewer" / f.name
            out.write_text(json.dumps(to_replay(rnd, layout), ensure_ascii=False), encoding="utf-8")
            print(out)


if __name__ == "__main__":
    main()
