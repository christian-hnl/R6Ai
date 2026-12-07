"""Lernt menschliche Bewegung (Tempo, Blick, Drehung) aus eigenen Replays: python -m r6data.train_motion [ordner]

Der Ordner enthält die von `python -m r6data` geschriebenen Runden (eine JSON pro Runde, 5 Frames/s,
Position und Blickrichtung aller Spieler, Kills). Standard: replays/human.

Pro Spieler und Sekunde entsteht ein Beispiel "Lage -> was tat der Mensch in der nächsten Sekunde":
Tempo in m/s (aus der gelaufenen Strecke), wie weit der Blick von der Laufrichtung abwich und wie stark
er den Blick drehte. Geprüft wird per Kreuzvalidierung über ganze Matches gegen zwei Vergleichsmodelle
(reine Häufigkeit und eine Markov-Kette nur aus dem vorherigen Zustand). Ergebnis: r6brain/motion_human.json.
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

from r6brain.motion import (FILE, LOOK_EDGES, N_IN, N_LOOK, N_SPEED, N_TURN, SPEED_EDGES,  # setzt BLAS-Threads
                            TURN_EDGES, MotionModel, bin_of, features, look_inputs)
from r6brain.nn import MLP, softmax

import numpy as np

TRAVEL = (3, 4.0)                          # unterwegs: in +-3 s mindestens 4 m vom Fleck gekommen
YAW_TO_HEADING = 90.0                      # Replay-Yaw + 90 Grad = Richtung im Grundriss (aus den Daten geprüft:
#                                            bei schnellem Geradeauslauf liegt der Blick dann im Mittel 11 Grad daneben)
HEADS = (("speed", N_SPEED), ("look", N_LOOK), ("turn", N_TURN))


def wrap(deg: float) -> float:
    return (deg + 180.0) % 360.0 - 180.0


def round_rows(rnd: dict, yaw_offset: float = YAW_TO_HEADING, yaw_unit: str = "deg") -> list[dict]:
    """Pro Spieler und Sekunde: Merkmale x und was er tat (v m/s, travel, look Grad oder None, turn Grad).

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
        hist: list[float] = []
        prev_look, prev_turn, prev_sign = None, 0.0, 0
        lo, hi = min(p), max(p)
        for f in range(lo, hi - fps + 1, fps):
            if any(i not in p for i in range(f, f + fps + 1)):
                hist, prev_look, prev_turn, prev_sign = [], None, 0.0, 0
                continue
            t = f / fps
            v = sum(math.dist(p[i][:2], p[i + 1][:2]) for i in range(f, f + fps))
            offs = []
            for i in range(f, f + fps):
                dx, dy = p[i + 1][0] - p[i][0], p[i + 1][1] - p[i][1]
                if math.hypot(dx, dy) > 0.1:
                    offs.append(wrap(p[i + 1][2] + yaw_offset - math.degrees(math.atan2(dy, dx))))
            look = float(np.median(np.abs(offs))) if v > 1.0 and len(offs) >= 3 else None
            sign = (1 if float(np.median(offs)) > 0 else -1) if look is not None and look > 15 else 0
            turn = abs(wrap(p[f + fps][2] - p[f][2]))
            a, b = p.get(f - TRAVEL[0] * fps, p[lo]), p.get(f + TRAVEL[0] * fps, p[hi])
            travel = math.dist(a[:2], b[:2]) >= TRAVEL[1]
            if hist:
                last = max((k for k in kills if k <= t), default=None)
                mates = [s for s in pos if s != slot and side.get(s) == side.get(slot)
                         and deaths.get(s, 1e9) > t and f in pos[s]]
                foes = [s for s in pos if side.get(s) != side.get(slot) and deaths.get(s, 1e9) > t and f in pos[s]]
                enemies = sum(1 for s in side if side[s] != side.get(slot) and deaths.get(s, 1e9) > t)
                d = [math.dist(pos[s][f][:2], p[f][:2]) for s in mates]
                de = [math.dist(pos[s][f][:2], p[f][:2]) for s in foes]
                x = features(side.get(slot) == "attack", t, None if last is None else t - last, travel, hist[:3],
                             prev_look, prev_turn, len(mates), enemies, min(d) if d else None,
                             sum(u < 8.0 for u in d), min(de) if de else None)
                out.append({"x": x, "v": v, "travel": travel, "look": look, "turn": turn,
                            "flip": (sign != prev_sign) if sign and prev_sign else None})
            hist.insert(0, v)
            prev_look, prev_turn = look, turn
            prev_sign = sign or prev_sign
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
    X = np.array([r["x"] for r in rows], dtype=np.float64)
    V = np.array([r["v"] for r in rows], dtype=np.float64)
    ys = np.array([bin_of(SPEED_EDGES, r["v"]) for r in rows])
    yl = np.array([bin_of(LOOK_EDGES, r["look"]) if r["look"] is not None else -1 for r in rows])
    yt = np.array([bin_of(TURN_EDGES, r["turn"]) for r in rows])
    return X, V, (ys, yl, yt)


def _fit(net: MLP, X, heads, epochs: int, seed: int, lr: float) -> MLP:
    """Kreuzentropie je Kopf; heads = [(Anzahl Klassen, Ziel-Bins oder -1)]."""
    rng = np.random.default_rng(seed)
    n = len(X)
    for ep in range(epochs):
        idx = rng.permutation(n)
        for s in range(0, n, 256):
            j = idx[s:s + 256]
            out, hs = net.forward(X[j], keep=True)
            g = np.zeros_like(out)
            o = 0
            for k, y in heads:
                m = y[j] >= 0
                pr = softmax(out[:, o:o + k])
                tg = np.zeros_like(pr)
                tg[np.arange(len(j))[m], y[j][m]] = 1
                g[:, o:o + k] = (pr - tg) * m[:, None]
                o += k
            net.adam(net.backward(hs, g / len(j)), lr=lr * (0.95 ** ep), l2=2e-5)
    return net


def train_model(X, V, Y, epochs: int = 40, seed: int = 0, hidden: int = 96, lr: float = 3e-3) -> MotionModel:
    ys, yl, yt = Y
    net = _fit(MLP([N_IN, hidden, hidden, N_SPEED], seed=seed, out_scale=0.05), X, [(N_SPEED, ys)], epochs, seed, lr)
    X2 = look_inputs(X, V)
    net2 = _fit(MLP([X2.shape[1], hidden, hidden, N_LOOK + N_TURN], seed=seed + 1, out_scale=0.05), X2,
                [(N_LOOK, yl), (N_TURN, yt)], epochs, seed + 1, lr)
    return MotionModel(net, net2)


def nll(p: np.ndarray, y: np.ndarray) -> float:
    m = y >= 0
    return float(-np.mean(np.log(np.clip(p[m, y[m]], 1e-9, 1)))) if m.any() else float("nan")


def prev_bins(X) -> tuple:
    """Vorheriger Zustand je Kopf (aus den Merkmalen zurückgerechnet) für die Markov-Vergleichsmodelle."""
    ps = np.array([bin_of(SPEED_EDGES, v * 5.0) for v in X[:, 7]])
    pl = np.where(X[:, 12] > 0, np.array([bin_of(LOOK_EDGES, v * 180) for v in X[:, 13]]), N_LOOK)
    pt = np.array([bin_of(TURN_EDGES, v * 180) for v in X[:, 14]])
    return ps, pl, pt


def baseline_tables(X, Y):
    """Vergleich: Häufigkeit je (unterwegs, vorheriger Zustand) als Markov-Kette bzw. reine Häufigkeit."""
    travel = X[:, 6].astype(int)
    tabs = []
    for (_, k), y, pv in zip(HEADS, Y, prev_bins(X)):
        mk = np.ones((2, 12, k))
        m = y >= 0
        np.add.at(mk, (travel[m], pv[m], y[m]), 1)
        fr = np.bincount(y[m], minlength=k) + 1.0
        tabs.append((mk / mk.sum(-1, keepdims=True), fr / fr.sum()))
    return tabs


def baseline_probs(tabs, X):
    travel = X[:, 6].astype(int)
    return [(mk[travel, pv], np.tile(fr, (len(X), 1))) for (mk, fr), pv in zip(tabs, prev_bins(X))]


def hists(rows) -> dict:
    """Zusammengefasste Verteilungen (für den Vergleich Mensch gegen Bots ohne Rohdaten)."""
    def h(vals, edges):
        c = np.bincount([bin_of(edges, v) for v in vals], minlength=len(edges) - 1).astype(float)
        return (c / max(1.0, c.sum())).round(4).tolist()
    looks = [r["look"] for r in rows if r["look"] is not None]
    flips = [r["flip"] for r in rows if r["flip"] is not None]
    return {"speed_all": h([r["v"] for r in rows], SPEED_EDGES),
            "speed_travel": h([r["v"] for r in rows if r["travel"]], SPEED_EDGES),
            "speed_hold": h([r["v"] for r in rows if not r["travel"]], SPEED_EDGES),
            "look": h(looks, LOOK_EDGES),
            "turn": h([r["turn"] for r in rows], TURN_EDGES),
            "look_mean_deg": round(float(np.mean(looks)), 1) if looks else float("nan"),
            "travel_share": round(float(np.mean([r["travel"] for r in rows])), 3) if rows else 0.0,
            "look_sign_keep": round(1.0 - float(np.mean(flips)), 3) if flips else 0.7,
            "n": len(rows)}


def cross_validate(matches: dict, epochs: int = 25) -> dict:
    keys = sorted(matches)
    res = defaultdict(list)
    for k in keys:   # jedes Match einmal ungesehen
        X, V, Y = arrays([r for m in keys if m != k for r in matches[m]])
        Xt, Vt, Yt = arrays(matches[k])
        model = train_model(X, V, Y, epochs=epochs)
        pn = (model.predict_speed(Xt), *model.predict_look(Xt, Vt))
        base = baseline_probs(baseline_tables(X, Y), Xt)
        for (name, _), p, (bm, bf), y in zip(HEADS, pn, base, Yt):
            for kind, val in (("net", nll(p, y)), ("markov", nll(bm, y)), ("freq", nll(bf, y))):
                if not math.isnan(val):
                    res[f"{kind}_{name}"].append((val, int((y >= 0).sum())))
    return {k: round(sum(v * w for v, w in vals) / sum(w for _, w in vals), 4) for k, vals in res.items()}


def main():
    src = Path(sys.argv[1] if len(sys.argv) > 1 else "replays/human")
    matches = load_dir(src)
    if not matches:
        print(f"Keine Runden in {src}. Erst `python -m r6data` ausführen.")
        return
    keys = sorted(matches)
    allrows = [r for k in keys for r in matches[k]]
    print(f"{len(allrows)} Beispiele aus {len(keys)} Matches")
    cv = cross_validate(matches)
    print("Kreuzvalidierung (Fehler auf ungesehenen Matches, kleiner ist besser):")
    for name, _ in HEADS:
        print(f"  {name:<6} Netz {cv['net_' + name]:.3f}  Markov {cv['markov_' + name]:.3f}  "
              f"Häufigkeit {cv['freq_' + name]:.3f}")
    X, V, Y = arrays(allrows)
    model = train_model(X, V, Y, epochs=40)
    human = hists(allrows)
    params = model.net.n_params + model.net2.n_params
    model.meta = {"samples": len(allrows), "rounds": len(list(src.glob("*-r*.json"))), "matches": len(keys), "cv": cv,
                  "human": human, "look_sign_keep": human["look_sign_keep"], "params": params}
    model.sign_keep = human["look_sign_keep"]
    model.save(FILE)
    print(f"gespeichert: {FILE} ({params} Gewichte)")


if __name__ == "__main__":
    main()
