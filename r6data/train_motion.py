"""Lernt menschliche Bewegung (Tempo + Blick) aus eigenen Replays: python -m r6data.train_motion [ordner]

Der Ordner enthält die von `python -m r6data` geschriebenen Runden (eine JSON pro Runde, 5 Frames/s,
Position und Blickrichtung aller Spieler, Kills). Standard: replays/human.

Pro Spieler und Sekunde entsteht ein Beispiel "Lage -> was tat der Mensch in der nächsten Sekunde":
Tempo-Klasse (aus der gelaufenen Strecke) und wie weit der Blick von der Laufrichtung abwich.
Geprüft wird per Kreuzvalidierung über ganze Matches gegen zwei Vergleichsmodelle (reine Häufigkeit
und eine Markov-Kette nur aus dem vorherigen Zustand). Ergebnis: r6brain/motion_human.json.
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

from r6brain.motion import CLASSES, FILE, LOOK_EDGES, N_IN, N_LOOK, MotionModel, features  # setzt BLAS-Threads
from r6brain.nn import MLP, softmax

import numpy as np

LIMITS = (0.5, 1.45, 2.2, 3.65, 5.05)     # Mitte zwischen den Tempo-Werten des Simulators (m/s)
TRAVEL = (3, 4.0)                          # unterwegs: in +-3 s mindestens 4 m vom Fleck gekommen
YAW_TO_HEADING = 90.0                      # Replay-Yaw + 90 Grad = Richtung im Grundriss (aus den Daten geprüft)


def speed_index(v: float) -> int:
    return sum(v >= x for x in LIMITS)


def look_bin(deg: float) -> int:
    return min(N_LOOK - 1, sum(abs(deg) >= e for e in LOOK_EDGES[1:-1]))


def wrap(deg: float) -> float:
    return (deg + 180.0) % 360.0 - 180.0


def round_rows(rnd: dict, yaw_offset: float = YAW_TO_HEADING, yaw_unit: str = "deg") -> list[tuple]:
    """(x, Tempo-Klasse oder -1, Blick-Bin oder -1, |Blick| in Grad oder nan) pro Spieler und Sekunde.

    Funktioniert für echte Runden (r6data) und für Simulator-Replays, die in dasselbe Format
    gebracht wurden (siehe r6sim/humanlike.py), damit beide gleich gemessen werden.
    """
    fps = rnd["fps"]
    side = {p["slot"]: p["side"] for p in rnd["players"]}
    pos: dict = defaultdict(dict)
    for f, fr in enumerate(rnd["frames"]):
        for a in fr["agents"]:
            yaw = a[4] if yaw_unit == "deg" else math.degrees(a[4])
            pos[a[0]][f] = (a[1], a[2], yaw)
    deaths = {e["victim"]: e["t"] for e in rnd["events"] if e.get("type") == "kill"}
    kills = sorted(deaths.values())
    out = []
    for slot, p in pos.items():
        prev_c, prev_l = None, 0.0
        lo, hi = min(p), max(p)
        for f in range(lo, hi - fps + 1, fps):
            if any(i not in p for i in range(f, f + fps + 1)):
                prev_c = None
                continue
            t = f / fps
            dist = sum(math.dist(p[i][:2], p[i + 1][:2]) for i in range(f, f + fps))
            c = speed_index(dist)
            offs = []
            for i in range(f, f + fps):
                dx, dy = p[i + 1][0] - p[i][0], p[i + 1][1] - p[i][1]
                if math.hypot(dx, dy) > 0.1:
                    h = math.degrees(math.atan2(dy, dx))
                    offs.append(abs(wrap(p[i + 1][2] + yaw_offset - h)))
            look = float(np.median(offs)) if dist > 1.0 and len(offs) >= 3 else None
            a, b = p.get(f - TRAVEL[0] * fps, p[lo]), p.get(f + TRAVEL[0] * fps, p[hi])
            travel = math.dist(a[:2], b[:2]) >= TRAVEL[1]
            if prev_c is not None and (travel or look is not None):
                last = max((k for k in kills if k <= t), default=None)
                mates = [s for s in pos if s != slot and side.get(s) == side.get(slot)
                         and deaths.get(s, 1e9) > t and f in pos[s]]
                enemies = sum(1 for s in side if side[s] != side.get(slot) and deaths.get(s, 1e9) > t)
                d = [math.dist(pos[s][f][:2], p[f][:2]) for s in mates]
                x = features(side.get(slot) == "attack", t, None if last is None else t - last, prev_c, prev_l,
                             len(mates), enemies, min(d) if d else None, sum(v < 8.0 for v in d))
                out.append((x, c if travel else -1, look_bin(look) if look is not None else -1,
                            look if look is not None else float("nan")))
            prev_c = c
            prev_l = look if look is not None else 0.0
    return out


def load_dir(src: Path) -> dict[str, list]:
    matches: dict = defaultdict(list)
    for fn in sorted(src.glob("*-r*.json")):
        rnd = json.loads(fn.read_text(encoding="utf-8"))
        if "frames" not in rnd or "fps" not in rnd:
            continue
        matches[fn.name.split("-r")[0]] += round_rows(rnd)
    return matches


def arrays(rows):
    X = np.array([r[0] for r in rows], dtype=np.float64)
    yc = np.array([r[1] for r in rows])
    yl = np.array([r[2] for r in rows])
    return X, yc, yl


def train_net(X, yc, yl, epochs: int = 60, seed: int = 0, hidden: int = 64, lr: float = 3e-3) -> MLP:
    net = MLP([N_IN, hidden, hidden, len(CLASSES) + N_LOOK], seed=seed, out_scale=0.05)
    rng = np.random.default_rng(seed)
    n = len(X)
    nc = len(CLASSES)
    for ep in range(epochs):
        idx = rng.permutation(n)
        for s in range(0, n, 256):
            j = idx[s:s + 256]
            out, hs = net.forward(X[j], keep=True)
            g = np.zeros_like(out)
            mc, ml = yc[j] >= 0, yl[j] >= 0
            pc, pl = softmax(out[:, :nc]), softmax(out[:, nc:])
            tc = np.zeros_like(pc)
            tc[np.arange(len(j))[mc], yc[j][mc]] = 1
            tl = np.zeros_like(pl)
            tl[np.arange(len(j))[ml], yl[j][ml]] = 1
            g[:, :nc] = (pc - tc) * mc[:, None]
            g[:, nc:] = (pl - tl) * ml[:, None]
            net.adam(net.backward(hs, g / len(j)), lr=lr * (0.97 ** ep), l2=1e-5)
    return net


def nll(p: np.ndarray, y: np.ndarray) -> float:
    m = y >= 0
    return float(-np.mean(np.log(np.clip(p[m, y[m]], 1e-9, 1)))) if m.any() else float("nan")


def baseline_tables(X, yc, yl):
    """Vergleich: Häufigkeit je Seite und vorheriger Tempo-Klasse (Markov) bzw. reine Häufigkeit."""
    nc = len(CLASSES)
    prev = X[:, 6:6 + nc].argmax(1)
    atk = X[:, 1].astype(int)
    prevl = np.array([look_bin(v * 180) for v in X[:, 6 + nc]])
    mc = np.ones((2, nc, nc))
    ml = np.ones((2, N_LOOK, N_LOOK))
    for a, p, c in zip(atk, prev, yc):
        if c >= 0:
            mc[a, p, c] += 1
    for a, p, l in zip(atk, prevl, yl):
        if l >= 0:
            ml[a, p, l] += 1
    fc = np.bincount(yc[yc >= 0], minlength=nc) + 1.0
    fl = np.bincount(yl[yl >= 0], minlength=N_LOOK) + 1.0
    return mc / mc.sum(-1, keepdims=True), ml / ml.sum(-1, keepdims=True), fc / fc.sum(), fl / fl.sum()


def baseline_probs(tables, X):
    mc, ml, fc, fl = tables
    nc = len(CLASSES)
    prev = X[:, 6:6 + nc].argmax(1)
    atk = X[:, 1].astype(int)
    prevl = np.array([look_bin(v * 180) for v in X[:, 6 + nc]])
    return mc[atk, prev], ml[atk, prevl], np.tile(fc, (len(X), 1)), np.tile(fl, (len(X), 1))


def reference(yc, yl, looks=None) -> dict:
    """Zusammengefasste Verteilungen der Menschen, damit der Vergleich ohne Rohdaten läuft."""
    fc = np.bincount(yc[yc >= 0], minlength=len(CLASSES)).astype(float)
    fl = np.bincount(yl[yl >= 0], minlength=N_LOOK).astype(float)
    out = {"tempo": (fc / fc.sum()).round(4).tolist(), "look": (fl / fl.sum()).round(4).tolist()}
    if looks is not None and len(looks):
        out["look_mean_deg"] = round(float(np.mean(looks)), 1)
    return out


def main():
    src = Path(sys.argv[1] if len(sys.argv) > 1 else "replays/human")
    matches = load_dir(src)
    if not matches:
        print(f"Keine Runden in {src}. Erst `python -m r6data` ausführen.")
        return
    keys = sorted(matches)
    print(f"{sum(len(v) for v in matches.values())} Beispiele aus {len(keys)} Matches")
    res = defaultdict(list)
    for k in keys:   # Kreuzvalidierung: jedes Match einmal ungesehen
        tr = [r for m in keys if m != k for r in matches[m]]
        X, yc, yl = arrays(tr)
        Xt, yct, ylt = arrays(matches[k])
        net = train_net(X, yc, yl, epochs=40)
        pc, pl = MotionModel(net).predict(Xt)
        bmc, bml, bfc, bfl = baseline_probs(baseline_tables(X, yc, yl), Xt)
        w = len(Xt)
        for name, val in (("net_tempo", nll(pc, yct)), ("markov_tempo", nll(bmc, yct)), ("freq_tempo", nll(bfc, yct)),
                          ("net_look", nll(pl, ylt)), ("markov_look", nll(bml, ylt)), ("freq_look", nll(bfl, ylt))):
            if not math.isnan(val):
                res[name].append((val, w))
    cv = {k: round(sum(v * w for v, w in vals) / sum(w for _, w in vals), 4) for k, vals in res.items()}
    print("Kreuzvalidierung (Fehler auf ungesehenen Matches, kleiner ist besser):")
    for part in ("tempo", "look"):
        print(f"  {part:<6} Netz {cv['net_' + part]:.3f}  Markov {cv['markov_' + part]:.3f}  "
              f"Häufigkeit {cv['freq_' + part]:.3f}")
    allrows = [r for k in keys for r in matches[k]]
    X, yc, yl = arrays(allrows)
    net = train_net(X, yc, yl, epochs=60)
    model = MotionModel(net, {"samples": len(allrows), "matches": len(keys), "cv": cv,
                              "human": reference(yc, yl, [r[3] for r in allrows if not math.isnan(r[3])]), "params": net.n_params})
    model.save(FILE)
    print(f"gespeichert: {FILE} ({net.n_params} Gewichte)")


if __name__ == "__main__":
    main()
