"""Wie spielen Menschen? Verhaltens-Kennzahlen aus Runden: python -m r6data.behavior [ordner]

Liest die von `python -m r6data` geschriebenen Runden (Position und Blick aller Spieler, Kills) und misst
Bild für Bild: Tempo, Stop and Go, Drehung, Blick gegen Laufrichtung, Abstand im Team und die Lage bei
jedem Kill (Entfernung, Fadenkreuz-Abstand in den Sekunden davor, wer stand und wer lief).

Dieselbe Messung läuft über Simulator-Runden (`python -m r6sim.humanlike --detail`), damit Menschen und Bots
Zahl für Zahl vergleichbar sind. Grundlage von docs/R6_VERHALTEN_RECHERCHE.md, Abschnitt 10.
"""
from __future__ import annotations

import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

FILE = str(Path(__file__).with_name("behavior_human.json"))   # zusammengefasste Kennzahlen der echten Runden
YAW_TO_HEADING = 90.0      # Replay-Yaw + 90 Grad = Richtung im Grundriss (wie r6data.train_motion)
STILL = 0.3                # m/s: darunter steht der Spieler
RUN = 3.8                  # m/s: ab hier rennt er
FLICK = 240.0              # Grad/s: sehr schnelle Drehung
PRE = (2.0, 1.0, 0.5)      # Sekunden vor dem Kill, an denen der Fadenkreuz-Abstand gemessen wird


def wrap(d: float) -> float:
    return (d + 180.0) % 360.0 - 180.0


def _share(x, lo=None, hi=None) -> float:
    x = np.asarray(x, dtype=float)
    if not len(x):
        return float("nan")
    m = np.ones(len(x), bool)
    if lo is not None:
        m &= x >= lo
    if hi is not None:
        m &= x < hi
    return round(float(m.mean()), 3)


def _med(x) -> float:
    return round(float(np.median(x)), 2) if len(x) else float("nan")


def measure(rounds: list[dict], yaw_offset: float = YAW_TO_HEADING) -> dict:
    """Kennzahlen über eine Liste von Runden im r6data-Format (fps, players, events, frames)."""
    speed = {"attack": [], "defend": []}
    early = {"attack": [], "defend": []}          # erste 30 s
    bouts = {"s": [], "m": []}
    turn_still, turn_move, offs, offs_fast, mate = [], [], [], [], {"attack": [], "defend": []}
    kd, kdz, pre = [], [], defaultdict(list)
    victim_err, kspeed, gaps, redeath, durs, zchg = [], [], [], [], [], 0
    nfr = flick = 0
    for r in rounds:
        fps = r["fps"]
        side = {p["slot"]: p["side"] for p in r["players"]}
        P: dict = defaultdict(dict)
        for i, fr in enumerate(r["frames"]):
            for a in fr["agents"]:
                P[a[0]][i] = a[1:]
        kills = [e for e in r["events"] if e.get("type") == "kill"]
        if r["frames"]:
            durs.append(r["frames"][-1]["t"])
        gaps += [b["t"] - a["t"] for a, b in zip(kills, kills[1:])]
        for i, k in enumerate(kills):
            later = [x["t"] - k["t"] for x in kills[i + 1:] if x["victim"] == k.get("killer")]
            redeath.append(later[0] if later else 1e9)
        for s, p in P.items():
            sd = side.get(s, "attack")
            cur, n = None, 0
            for i in sorted(p) + [None]:
                st = None
                if i is not None and i + 1 in p:
                    v = math.dist(p[i][:2], p[i + 1][:2]) * fps
                    if v <= 12.0:                      # größere Sprünge sind Lücken in den Daten
                        w = abs(wrap(p[i + 1][3] - p[i][3])) * fps
                        st = "s" if v < STILL else "m"
                        speed[sd].append(v)
                        if i / fps < 30.0:
                            early[sd].append(v)
                        (turn_still if v < STILL else turn_move).append(w)
                        nfr += 1
                        flick += w >= FLICK
                        zchg += abs(p[i + 1][2] - p[i][2]) > 0.3
                        if v > 1.5:
                            hd = math.degrees(math.atan2(p[i + 1][1] - p[i][1], p[i + 1][0] - p[i][0]))
                            o = abs(wrap(p[i][3] + yaw_offset - hd))
                            offs.append(o)
                            if v >= 4.0:
                                offs_fast.append(o)
                if st != cur:
                    if cur:
                        bouts[cur].append(n / fps)
                    cur, n = st, 0
                n += 1
            for i in sorted(p)[::fps]:
                d = [math.dist(P[o][i][:2], p[i][:2]) for o in P
                     if o != s and side.get(o) == sd and i in P[o] and abs(P[o][i][2] - p[i][2]) < 2.0]
                if d:
                    mate[sd].append(min(d))
        for k in kills:
            ki, vi = k.get("killer"), k.get("victim")
            if ki not in P or vi not in P:
                continue
            fk = int(k["t"] * fps)
            f0 = next((f for f in range(fk, fk - 3 * fps, -1) if f in P[ki] and f in P[vi]), None)
            if f0 is None:
                continue
            a, b = P[ki][f0], P[vi][f0]
            kd.append(math.dist(a[:2], b[:2]))
            kdz.append(abs(a[2] - b[2]))
            if kd[-1] > 0.5:
                bear = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
                victim_err.append(abs(wrap(b[3] + yaw_offset - bear - 180.0)))
            for sec in PRE:
                f = f0 - round(sec * fps)
                if f in P[ki] and f in P[vi]:
                    a2, b2 = P[ki][f], P[vi][f]
                    if math.dist(a2[:2], b2[:2]) > 0.5:
                        bear = math.degrees(math.atan2(b2[1] - a2[1], b2[0] - a2[0]))
                        pre[sec].append(abs(wrap(a2[3] + yaw_offset - bear)))
            if f0 - fps in P[ki]:
                kspeed.append(math.dist(P[ki][f0][:2], P[ki][f0 - fps][:2]))
    sb, mb = np.array(bouts["s"] or [0.0]), np.array(bouts["m"] or [0.0])
    same = np.array(kd)[np.array(kdz) < 1.5] if kd else np.array([])
    out = {
        "rounds": len(rounds), "seconds": 0,
        "kills": len(kd),
        "atk_early_run": _share(early["attack"], RUN), "atk_early_still": _share(early["attack"], None, STILL),
        "run_atk": _share(speed["attack"], RUN), "run_def": _share(speed["defend"], RUN),
        "still_atk": _share(speed["attack"], None, STILL), "still_def": _share(speed["defend"], None, STILL),
        "still_bout_med": _med(sb), "still_long_time": round(float(sb[sb >= 10].sum() / max(1e-9, sb.sum())), 3),
        "move_bout_med": _med(mb),
        "switch_per_min": round(60.0 * (len(sb) + len(mb)) / max(1.0, float(sb.sum() + mb.sum())), 1),
        "turn_still_zero": _share(turn_still, None, 1.0), "turn_still_p95": round(float(np.percentile(turn_still, 95)), 1)
        if turn_still else float("nan"),
        "turn_move_med": _med(turn_move), "flicks_per_min": float("nan"),
        "fast_sideways": _share(offs_fast, 60.0), "backward": _share(offs, 120.0),
        "mate_atk_med": _med(mate["attack"]), "mate_def_med": _med(mate["defend"]),
        "kill_dist_med": _med(same), "kill_close": _share(same, None, 5.0), "kill_cross_floor": _share(kdz, 1.5),
        "aim_2s": _med(pre[2.0]), "aim_1s": _med(pre[1.0]), "aim_05s": _med(pre[0.5]),
        "victim_facing": _share(victim_err, None, 30.0), "victim_behind": _share(victim_err, 90.0),
        "killer_fast": _share(kspeed, 2.0), "killer_still": _share(kspeed, None, 0.5),
        "killer_dies_5s": _share(redeath, None, 5.0), "next_kill_3s": _share(gaps, None, 3.0),
        "round_med": _med(durs), "z_change": round(zchg / max(1, nfr), 4),
    }
    if rounds and nfr:
        fps0 = rounds[0]["fps"]
        out["flicks_per_min"] = round(flick / (nfr / fps0 / 60.0), 2)
        out["seconds"] = int(nfr / fps0)
    return out


LABELS = [
    ("atk_early_run", "Angreifer erste 30 s: rennt", "%"), ("atk_early_still", "Angreifer erste 30 s: steht", "%"),
    ("run_atk", "rennt (ab 3,8 m/s), Angriff", "%"), ("run_def", "rennt, Verteidigung", "%"),
    ("still_atk", "steht, Angriff", "%"), ("still_def", "steht, Verteidigung", "%"),
    ("still_bout_med", "Steh-Phase Median", "s"), ("still_long_time", "Stehzeit in Phasen ab 10 s", "%"),
    ("move_bout_med", "Laufstück Median", "s"), ("switch_per_min", "Wechsel Stehen/Laufen pro Minute", ""),
    ("turn_still_zero", "im Stand ohne Drehung", "%"), ("turn_still_p95", "Drehung im Stand, 95 %", "°/s"),
    ("turn_move_med", "Drehung in Bewegung, Median", "°/s"), ("flicks_per_min", "schnelle Drehungen pro Minute", ""),
    ("fast_sideways", "seitwärts bei Sprinttempo", "%"), ("backward", "läuft rückwärts", "%"),
    ("mate_atk_med", "nächster Mitspieler, Angriff", "m"), ("mate_def_med", "nächster Mitspieler, Verteidigung", "m"),
    ("kill_dist_med", "Kill-Entfernung Median", "m"), ("kill_close", "Kills unter 5 m", "%"),
    ("kill_cross_floor", "Kills über Etagen", "%"),
    ("aim_2s", "Fadenkreuz-Abstand 2 s vor Kill", "°"), ("aim_1s", "… 1 s vorher", "°"), ("aim_05s", "… 0,5 s vorher", "°"),
    ("victim_facing", "Opfer schaut zum Killer", "%"), ("victim_behind", "Opfer von hinten erwischt", "%"),
    ("killer_fast", "Killer lief schnell (Sekunde davor)", "%"), ("killer_still", "Killer stand", "%"),
    ("killer_dies_5s", "Killer stirbt binnen 5 s", "%"), ("next_kill_3s", "nächster Kill binnen 3 s", "%"),
    ("round_med", "Rundendauer Median", "s"), ("z_change", "Bilder mit Höhenwechsel", "%"),
]


def gap(key: str, human: float, bot: float) -> float:
    """Abstand einer Bot-Kennzahl zur menschlichen, 0 = gleich, 1 = völlig daneben (gedeckelt). Relativ zum
    Menschenwert; bei Anteilen nahe null zählt ein Sockel von 5 Prozentpunkten, damit 0,1 % gegen 0 % nicht
    als riesiger Fehler zählt."""
    unit = next(u for k, _, u in LABELS if k == key)
    if human != human or bot != bot:
        return float("nan")
    floor = 0.05 if unit == "%" else 0.5
    return round(min(1.0, abs(bot - human) / max(abs(human), floor)), 3)


def score(human: dict, bots: dict) -> dict:
    """Menschlichkeit über alle Kennzahlen: mittlerer Abstand und wie viele innerhalb von 20 % liegen."""
    g = [gap(k, human[k], bots[k]) for k, _, _ in LABELS]
    g = [x for x in g if x == x]
    return {"mean_gap": round(float(np.mean(g)), 3), "within_20": sum(x <= 0.2 for x in g), "n": len(g)}


def fmt(v: float, unit: str) -> str:
    if v != v:
        return "–"
    return f"{100 * v:.1f} %" if unit == "%" else f"{v:g} {unit}".strip()


def table(cols: dict[str, dict], ref: str | None = None) -> str:
    """Kennzahlen nebeneinander; mit ref (Name der Menschen-Spalte) dahinter der Abstand jeder Bot-Spalte."""
    names = list(cols)
    others = [n for n in names if ref and n != ref]
    lines = [f"{'':<38}" + "".join(f"{n:>16}" for n in names) + "".join(f"{'Abstand ' + n:>16}" for n in others)]
    for key, label, unit in LABELS:
        lines.append(f"{label:<38}" + "".join(f"{fmt(cols[n][key], unit):>16}" for n in names)
                     + "".join(f"{gap(key, cols[ref][key], cols[n][key]):>16.2f}" for n in others))
    for n in others:
        sc = score(cols[ref], cols[n])
        lines.append(f"{n}: mittlerer Abstand {sc['mean_gap']:.3f}, {sc['within_20']} von {sc['n']} Kennzahlen "
                     f"innerhalb von 20 % der Menschen")
    return "\n".join(lines)


def load_dir(src: Path) -> list[dict]:
    out = []
    for fn in sorted(src.glob("*-r*.json")):
        r = json.loads(fn.read_text(encoding="utf-8"))
        if "frames" in r and "fps" in r:
            out.append(r)
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    src = Path(args[0] if args else "replays/human")
    rounds = load_dir(src)
    if not rounds:
        print(f"Keine Runden in {src}. Erst `python -m r6data` ausführen.")
        return
    m = measure(rounds)
    print(f"{m['rounds']} Runden, {m['seconds']} Spielersekunden, {m['kills']} Kills")
    print(table({"Menschen": m}))
    if "--save" in sys.argv:
        Path(FILE).write_text(json.dumps(m, indent=1), encoding="utf-8")
        print(f"gespeichert: {FILE}")


if __name__ == "__main__":
    main()
