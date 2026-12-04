"""Liest eine Siege-Replay-Datei (.rec, eine Runde) und liefert Positionen, Kills und Rundenverlauf.

Das Dateiformat ist nicht dokumentiert. Header, Uhr und Kill-Feed folgen den Mustern des
Open-Source-Projekts r6-dissect (MIT); die Bewegungspakete sind selbst entschlüsselt.

Aufbau: Klartext-Header, danach viele zstd-Blöcke. Entpackt enthalten sie u. a. zwei Folgen von
Frames ``{u32 tick, u32 länge, u32 0, daten}``: Bewegung und Ereignisse, beide auf derselben Tick-Uhr.

Spielernamen und IDs werden nur intern zum Zuordnen benutzt und nie ausgegeben.
"""
from __future__ import annotations

import bisect
import math
import re
import struct
from collections import Counter, defaultdict

ZSTD = b"\x28\xb5\x2f\xfd"
MOVE = bytes.fromhex("607385fe")        # Zustand eines Objekts
CLOCK = bytes.fromhex("1f07efc904")     # Rundenuhr in Sekunden
FEED = bytes.fromhex("5934e58b04")      # Kill-Feed
FEED_KILLER = bytes.fromhex("22d9133cba")
FEED_VICTIM = bytes.fromhex("22ac190f70")
ATTACK, DEFEND = "attack", "defend"


class ReplayError(ValueError):
    """Datei ist kein lesbares Replay oder enthält nicht, was wir brauchen."""


def _decompress(raw: bytes) -> bytes:
    try:
        from compression import zstd                      # Python >= 3.14
        new = zstd.ZstdDecompressor
    except ImportError:
        try:
            import zstandard                               # pip install zstandard
        except ImportError as e:
            raise RuntimeError("Replays brauchen Python 3.14+ oder 'pip install zstandard'") from e

        def new():
            return zstandard.ZstdDecompressor().decompressobj()
    out, pos = [], raw.find(ZSTD)
    while pos >= 0:
        dec = new()
        try:
            out.append(dec.decompress(raw[pos:]))
            pos = raw.find(ZSTD, len(raw) - len(dec.unused_data))
        except Exception:                                  # Magic-Bytes zufällig in den Daten
            pos = raw.find(ZSTD, pos + 4)
    return b"".join(out)


def read_header(raw: bytes) -> dict:
    """Klartext-Header: Schlüssel/Wert-Paare und Spielerliste."""
    if not raw.startswith(b"dissect"):
        raise ReplayError("keine Siege-Replay-Datei")
    end = raw.find(ZSTD)
    head = raw[:end if end >= 0 else len(raw)]
    toks, i = [], 0
    while i < len(head) - 8:
        n = head[i]
        s = head[i + 8:i + 8 + n]
        if n and head[i + 1:i + 8] == b"\0" * 7 and len(s) == n and (min(s) >= 32):
            toks.append(s.decode("utf-8", "replace"))
            i += 8 + n
        else:
            i += 1
    meta: dict = {}
    players: list[dict] = []
    per_player = {"playername", "team", "alliance", "rolename"}
    for k, v in zip(toks, toks[1:]):
        if k == "playerid" and v.isdigit():
            players.append({"id": int(v)})
        elif k in per_player and players:
            players[-1].setdefault(k, v)
        elif k in ("version", "worldid", "matchtype", "gamemodeid", "roundnumber", "recordingplayerid",
                   "startingteamscore0", "startingteamscore1", "teamscore0", "teamscore1", "datetime"):
            meta.setdefault(k, v)
    meta["players"] = [p for p in players if "playername" in p]
    return meta


def _chain(d: bytes, o: int, limit: int = 10 ** 9) -> list[tuple[int, int]]:
    """Folgt Frames ab Offset o, solange sie plausibel sind: [(offset, tick), ...]."""
    out: list[tuple[int, int]] = []
    while o + 12 <= len(d) and len(out) < limit:
        tick, size, zero = struct.unpack_from("<III", d, o)
        if zero or size > 3_000_000 or (out and not 0 <= tick - out[-1][1] <= 3000):
            break
        out.append((o, tick))
        o += 12 + size
    return out


def _frames_around(d: bytes, o: int, back: int) -> list[tuple[int, int]]:
    """Frame-Folge, deren erster Frame den Offset o enthält."""
    for b in range(12, back):
        if o - b < 0:
            break
        c = _chain(d, o - b, 25)
        if len(c) >= 20 and c[1][0] > o and c[-1][1] > c[0][1]:
            return _chain(d, o - b)
    return []


class _Ticks:
    def __init__(self, frames: list[tuple[int, int]]):
        self.off = [f[0] for f in frames]
        self.tick = [f[1] for f in frames]

    def at(self, o: int) -> int | None:
        i = bisect.bisect_right(self.off, o) - 1
        return self.tick[i] if 0 <= i else None


def _tracks(d: bytes) -> tuple[dict, _Ticks]:
    """Objekt-ID -> [(tick, x, y, z, yaw|None), ...]"""
    rows, i = [], d.find(MOVE)
    first, animated = [], Counter()
    prev_end = -1
    while i >= 0:
        if i >= 12 and d[i - 8:i - 4] == b"\0" * 4:
            size = struct.unpack_from("<I", d, i - 4)[0]
            if len(first) < 400 and i - 12 - prev_end == 14:
                first.append(i - 26)                      # Kandidat für einen Frame-Kopf
            prev_end = i + size
            if size > 900:                                # nur Figuren haben ein animiertes Skelett
                animated[d[i - 12:i - 4]] += 1
            if d[i + 4] & 0x80 and d[i + 5] & 1 and i + 38 <= len(d):
                rows.append(i)
        i = d.find(MOVE, i + 4)
    frames: list[tuple[int, int]] = []
    for o in first:
        frames = _chain(d, o)
        if len(frames) >= 500:
            break
    if len(frames) < 500:
        raise ReplayError("keine Bewegungsdaten gefunden")
    ticks, end = _Ticks(frames), frames[-1][0]
    figures = {o for o, n in animated.items() if n >= 20}
    out = defaultdict(list)
    for i in rows:
        if d[i - 12:i - 4] not in figures:
            continue
        if not frames[0][0] <= i <= end:
            continue
        x, y, z = struct.unpack_from("<3f", d, i + 6)
        if not (abs(x) < 500 and abs(y) < 500 and abs(z) < 60):
            continue
        yaw = None
        if d[i + 5] & 2:
            qx, qy, qz, qw = struct.unpack_from("<4f", d, i + 22)
            if abs(qx * qx + qy * qy + qz * qz + qw * qw - 1) < 0.02:
                yaw = math.degrees(math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz)))
        out[d[i - 12:i - 4]].append((ticks.at(i), x, y, z, yaw))
    return out, ticks


def _pawns(d: bytes, players: list[dict], tracks: dict, spawn_tick: int) -> dict[int, bytes]:
    """Spieler-ID -> Objekt-ID der Figur.

    Das Spiel speichert Tabellen mit Spieler-ID, Status und gesteuertem Objekt. Drohnen und Kameras
    sind schon aussortiert (kein Skelett), übrig bleibt die eigene Figur.
    """
    # Alle Angreifer-Figuren erscheinen gleichzeitig am Ende der Vorbereitung, Verteidiger vorher
    late = {o for o, t in tracks.items() if t and t[0][0] >= spawn_tick - 100 and t[0][0] <= spawn_tick + 100}
    real = {o for o, t in tracks.items() if len(t) >= 20}

    def fits(p, obj):
        return obj in real and (p.get("alliance") == "4") != (obj in late)

    votes = Counter()
    for p in players:
        for m in re.finditer(re.escape(struct.pack("<Q", p["id"])), d):
            for gap in (*range(1, 7), *range(9, 15)):      # ggf. steht erst noch eine Drohne/Kamera davor
                obj = d[m.end() + gap:m.end() + gap + 8]
                if obj in tracks and fits(p, obj):
                    votes[p["id"], obj] += 3 if gap < 7 else 1
                    break
    out: dict[int, bytes] = {}
    for (pid, obj), _ in votes.most_common():              # beste Paare zuerst, jede Figur nur einmal
        if pid not in out and obj not in out.values():
            out[pid] = obj
    for defend in (True, False):                           # fehlt auf einer Seite genau einer: Ausschluss
        miss = [p["id"] for p in players if (p.get("alliance") == "4") == defend and p["id"] not in out]
        free = [o for o in real - set(out.values()) if (o not in late) == defend]
        if len(miss) == len(free) == 1:
            out[miss[0]] = free[0]
    return out


def _string(d: bytes, o: int) -> str:
    return d[o + 1:o + 1 + d[o]].decode("utf-8", "replace")


def parse(path: str) -> dict:
    with open(path, "rb") as f:
        raw = f.read()
    meta = read_header(raw)
    d = _decompress(raw)
    tracks, _ = _tracks(d)

    # --- Uhr: Tick -> Sekunden -----------------------------------------
    clock_at = [m.start() for m in re.finditer(re.escape(CLOCK), d)]
    ev: list[tuple[int, int]] = []
    for o in clock_at[:12]:
        ev = _frames_around(d, o, 600)
        if len(ev) >= 500:
            break
    if len(ev) < 500:
        raise ReplayError("keine Ereignisdaten gefunden")
    evt = _Ticks(ev)
    clock = [(evt.at(o), struct.unpack_from("<I", d, o + 5)[0]) for o in clock_at if o >= ev[0][0]]
    # Übergang Vorbereitung -> Action: die Uhr springt nach oben (z. B. 0 -> 179)
    jump = next((i for i in range(1, len(clock)) if clock[i][1] - clock[i - 1][1] > 60), None)
    if jump is None:
        raise ReplayError("Action-Phase nicht gefunden")
    t0 = clock[jump][0]
    steps = [b[0] - a[0] for a, b in zip(clock, clock[1:]) if a[1] - b[1] == 1]
    rate = sum(steps) / len(steps)
    anchors, sec = [(t0, 0.0)], 0.0
    for a, b in zip(clock[jump:], clock[jump + 1:]):
        sec += 1.0 if a[1] - b[1] == 1 else (b[0] - a[0]) / rate
        anchors.append((b[0], sec))
    at = [a[0] for a in anchors]

    def seconds(tick: int) -> float:
        i = bisect.bisect_right(at, tick) - 1
        if i < 0:
            return (tick - t0) / rate
        if i + 1 < len(anchors) and at[i + 1] > at[i]:
            (a, s), (b, e) = anchors[i], anchors[i + 1]
            return s + (tick - a) / (b - a) * (e - s)
        return anchors[i][1] + (tick - at[i]) / rate

    # --- Spieler ---------------------------------------------------------
    # Angreifer erscheinen kurz vor dem Uhrensprung: häufigster Starttick in diesem Fenster
    near = [t[0][0] for t in tracks.values() if t and t0 - 5 * rate <= t[0][0] <= t0 + 2 * rate]
    spawn_tick = sorted(near)[len(near) // 2] if near else t0
    pawns = _pawns(d, meta["players"], tracks, spawn_tick)
    players, slot_of, paths = [], {}, {}
    for slot, p in enumerate(meta["players"]):
        slot_of[p["playername"]] = slot
        side = DEFEND if p.get("alliance") == "4" else ATTACK
        players.append({"slot": slot, "side": side, "team": int(p.get("team", 0)),
                        "operator": p.get("rolename", "?"),
                        "me": str(p["id"]) == meta.get("recordingplayerid"),
                        "tracked": p["id"] in pawns})
        if p["id"] in pawns:
            paths[slot] = [(seconds(t), x, y, z, yaw) for t, x, y, z, yaw in tracks[pawns[p["id"]]]]

    # --- Kill-Feed ---------------------------------------------------------
    kills, dead = [], {}
    for m in re.finditer(re.escape(FEED), d):
        o = m.start()
        if o < ev[0][0]:
            continue
        k = d.find(FEED_KILLER, o, o + 400)
        v = d.find(FEED_VICTIM, k, k + 120) if k >= 0 else -1
        if v < 0:
            continue
        victim = slot_of.get(_string(d, v + 5))
        if victim is None or victim in dead:               # Einträge werden mehrfach gesendet
            continue
        t = round(seconds(evt.at(o)), 2)
        dead[victim] = t
        kills.append({"t": t, "type": "kill", "killer": slot_of.get(_string(d, k + 5)), "victim": victim})
    kills.sort(key=lambda e: e["t"])

    # Gegenprobe der Zuordnung: Nach dem Tod sendet die Figur nur noch wenige Sekunden (Animation)
    for p in players:
        path, t = paths.get(p["slot"]), dead.get(p["slot"])
        if path and t is not None and not -1.0 <= path[-1][0] - t <= 12.0:
            p["tracked"] = False
            del paths[p["slot"]]

    won0 = int(meta.get("teamscore0", 0)) > int(meta.get("startingteamscore0", 0))
    won1 = int(meta.get("teamscore1", 0)) > int(meta.get("startingteamscore1", 0))
    winner = None
    if won0 != won1:
        winner = next((p["side"] for p in players if p["team"] == (0 if won0 else 1)), None)
    return {"version": meta.get("version"), "map_id": int(meta.get("worldid", 0)),
            "match_type": int(meta.get("matchtype", 0)), "round": int(meta.get("roundnumber", 0)),
            "winner": winner, "duration": round(seconds(ev[-1][1]), 2),
            "players": players, "events": kills, "paths": paths, "deaths": dead}
