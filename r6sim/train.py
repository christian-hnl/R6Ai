"""Training mit Live-Dashboard.

    python -m r6sim.train                 # Training starten, Dashboard auf http://localhost:8765
    python -m r6sim.train --port 9000 --maps maps/lagerhaus.json
    python -m r6sim.train --no-serve --rounds 5000   # ohne Dashboard, nur Training

Self-Play über alle Ränge: In jeder Runde wählen beide Teams per
StrategyLearner einen Plan, die Runde wird simuliert und beide lernen aus dem
Ergebnis. Regelmäßig misst eine Evaluation den gelernten Plan gegen die
ungelernte Basis (gleicher Rang, gierige Wahl), das ist die Lernkurve.
Daneben läuft eine "Featured"-Serie (first to 4) in Zuschauer-Tempo, die das
Dashboard wie eine Übertragung zeigt.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import signal
import threading
import time
from collections import OrderedDict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from r6brain import RANKS, Layout, StrategyLearner
from r6brain.learn import arm_label
from r6sim.sim import simulate_round

from r6sim import model

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DASHBOARD = os.path.join(ROOT, "tools", "dashboard.html")

# Frei erfundene Teamnamen und Spielernamen (kein echtes Team, keine echten Spieler)
TEAM_NAMES = ["Nordlicht", "Graphit", "Kobalt", "Vulkan", "Sturmhaus", "Eisfuchs", "Funkturm",
              "Bergwerk", "Leuchtfeuer", "Polarstern", "Rotdorn", "Hafenkran"]
RANK_DE = {"copper": "Kupfer", "bronze": "Bronze", "silver": "Silber", "gold": "Gold", "platinum": "Platin",
           "emerald": "Smaragd", "diamond": "Diamant", "champion": "Champion"}
HANDLES = ["Kiesel", "Mops", "Fjord", "Zander", "Brösel", "Lynx", "Halm", "Quarz", "Wotan", "Pixel",
           "Rauch", "Taube", "Moos", "Kralle", "Nebel", "Ahorn", "Dachs", "Frost", "Spule", "Zunder"]


class Trainer:
    def __init__(self, maps: list[str], state_path: str | None, seed: int = 1,
                 eval_every: int = 300, eval_rounds: int = 48, air_speed: float = 4.0):
        self.layouts = [Layout.load(m) for m in maps]
        self.map_paths = {L.name: p for L, p in zip(self.layouts, maps)}
        self._geom: dict[str, bytes] = {}
        self.rng = random.Random(seed)
        self.state_path = state_path
        self.eval_every, self.eval_rounds, self.air_speed = eval_every, eval_rounds, air_speed
        self.lock = threading.Lock()
        self.learner = StrategyLearner()
        self.rounds = 0
        self.kills = self.hs = 0
        self.attack_wins = 0
        self.started = time.time()
        self.recent = deque(maxlen=400)           # (atk_rank, def_rank, winner, duration, map)
        self.feed = deque(maxlen=14)              # letzte Trainingsrunden (Ticker)
        self.archive: OrderedDict = OrderedDict()  # Runden-Replays (id -> meta + Ansicht)
        self.archive_max, self.sample_every = 600, 60
        self.curves = {"x": [], "rank_wr": {r: [] for r in RANKS}, "attack_wr": [],
                       "eval": [], "certainty": []}
        self.featured: dict | None = None
        self.series: dict | None = None
        self.next_air = 0.0
        self.running = True
        if state_path and os.path.exists(state_path):
            self._load(state_path)

    # ---------------------------------------------------------- Persistenz
    def _load(self, path):
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        self.learner = StrategyLearner.from_dict(d["learner"])
        self.rounds, self.kills, self.hs = d.get("rounds", 0), d.get("kills", 0), d.get("hs", 0)
        self.attack_wins = d.get("attack_wins", 0)
        self.curves = d.get("curves", self.curves)

    def save(self):
        if not self.state_path:
            return
        with self.lock:
            d = {"learner": self.learner.to_dict(), "rounds": self.rounds, "kills": self.kills,
                 "hs": self.hs, "attack_wins": self.attack_wins, "curves": self.curves}
        os.makedirs(os.path.dirname(self.state_path) or ".", exist_ok=True)
        tmp = self.state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, self.state_path)

    # ------------------------------------------------------------ Training
    def _pairing(self):
        a = self.rng.randrange(len(RANKS))
        b = min(max(a + self.rng.randint(-2, 2), 0), len(RANKS) - 1)
        return RANKS[a], RANKS[b]

    def _play(self, L: Layout, atk: str, dfn: str, record=False, explore=True):
        ia, pa = self.learner.choose(L.name, atk, "attack", self.rng, greedy=not explore)
        idf, pd = self.learner.choose(L.name, dfn, "defend", self.rng, greedy=not explore)
        seed = self.rng.randrange(1 << 30)
        plans = {"attack": pa, "defend": pd}
        res = simulate_round(L, atk, dfn, seed, record=record, plans=plans)
        tags = _highlights(res)
        win = 1.0 if res.winner == "attack" else 0.0
        with self.lock:
            self.learner.update(L.name, atk, "attack", ia, win)
            self.learner.update(L.name, dfn, "defend", idf, 1 - win)
            self.rounds += 1
            self.attack_wins += int(win)
            self.kills += len(res.kills)
            self.hs += sum(1 for k in res.kills if k[4])
            self.recent.append((atk, dfn, res.winner, res.duration, L.name))
            self.feed.appendleft({"n": self.rounds, "map": L.name, "atk": atk, "def": dfn,
                                  "winner": res.winner, "reason": res.reason,
                                  "plan_atk": arm_label("attack", pa), "plan_def": arm_label("defend", pd)})
            n = self.rounds
        # Archiv: Highlights immer, sonst jede 40. Runde. Die Sim ist deterministisch,
        # also wird eine ausgewählte Runde mit gleichem Seed noch einmal aufgezeichnet.
        big = any(t == "Ace" or (t.startswith("Clutch") and not t.endswith("1v2")) for t in tags)
        if not record and (big or n % self.sample_every == 0):
            rep = simulate_round(L, atk, dfn, seed, record=True, plans=plans).replay
            self._archive(n, "highlight" if big else "sample", tags, L, atk, dfn, res, pa, pd, rep)
        return res, pa, pd

    def _archive(self, n, kind, tags, L, atk, dfn, res, pa, pd, rep, view=None, rid=None):
        rid = rid or f"r{n}"
        if view is None:
            hand = random.Random(n).sample(HANDLES, 10)
            teams = [{"name": f"{RANK_DE[atk]} (Angriff)", "rank": atk, "players": hand[:5], "score": 0},
                     {"name": f"{RANK_DE[dfn]} (Verteidigung)", "rank": dfn, "players": hand[5:], "score": 0}]
            rep["names"] = {i: teams[1]["players"][i] for i in range(5)}
            rep["names"].update({5 + i: teams[0]["players"][i] for i in range(5)})
            rep["plans"] = {"attack": arm_label("attack", pa), "defend": arm_label("defend", pd)}
            atk_team = 0
            winner_team = 0 if res.winner == "attack" else 1
            teams[winner_team]["score"] = 1
            view = {"id": rid, "speed": self.air_speed, "atk_team": atk_team, "round": n,
                    "winner_team": winner_team, "replay": rep,
                    "series_after": {"teams": teams, "history": [{"round": n, "winner": winner_team}],
                                     "winner": None}}
        meta = {"id": rid, "n": n, "kind": kind, "tags": tags, "map": L.name, "atk": atk, "def": dfn,
                "winner": res.winner, "reason": res.reason, "duration": res.duration,
                "kills": len(res.kills), "plan_atk": arm_label("attack", pa),
                "plan_def": arm_label("defend", pd), "wall": time.time(),
                "title": (f"{view['series_after']['teams'][0]['name']} vs. {view['series_after']['teams'][1]['name']}"
                          if kind == "featured" else f"{RANK_DE[atk]} greift {RANK_DE[dfn]} an")}
        with self.lock:
            self.archive[rid] = {"meta": meta, "view": view}
            # Featured-Runden bleiben länger: zuerst die ältesten Trainingsrunden entfernen
            while len(self.archive) > self.archive_max:
                feat = sum(1 for e in self.archive.values() if e["meta"]["kind"] == "featured")
                old = next((k for k, e in self.archive.items()
                            if e["meta"]["kind"] != "featured" or feat > 150), None)
                self.archive.pop(old if old is not None else next(iter(self.archive)))

    def train_step(self):
        L = self.rng.choice(self.layouts)
        self._play(L, *self._pairing())
        if self.rounds % 50 == 0:
            self._sample_curves()
        if self.rounds % self.eval_every == 0:
            self._evaluate()

    def _sample_curves(self):
        with self.lock:
            rec = list(self.recent)
            c = self.curves
            c["x"].append(self.rounds)
            for r in RANKS:
                g = [(x[2] == "attack") if x[0] == r else (x[2] == "defend")
                     for x in rec if r in (x[0], x[1]) and x[0] != x[1]]
                c["rank_wr"][r].append(round(sum(g) / len(g), 3) if len(g) >= 10 else None)
            c["attack_wr"].append(round(sum(x[2] == "attack" for x in rec) / max(len(rec), 1), 3))
            certs = [self.learner.summary(L.name, r, s)["certainty"]
                     for L in self.layouts for r in RANKS for s in ("attack", "defend")]
            c["certainty"].append(round(sum(certs) / len(certs), 3))
            for k in ("x", "attack_wr", "certainty"):
                c[k] = c[k][-400:]
            for r in RANKS:
                c["rank_wr"][r] = c["rank_wr"][r][-400:]

    def _evaluate(self):
        """Gelernter Plan (gierig) gegen die ungelernte Basis, gleicher Rang, beide Seiten."""
        rng = random.Random(self.rounds)
        games = [(rng.choice(self.layouts), rng.choice(RANKS), "attack" if i % 2 == 0 else "defend",
                  rng.randrange(1 << 30)) for i in range(self.eval_rounds)]
        wins = base = 0
        for L, r, side, seed in games:
            _, plan = self.learner.choose(L.name, r, side, rng, greedy=True)
            wins += simulate_round(L, r, r, seed, plans={side: plan}).winner == side
            # gleicher Seed ohne Plan = Basis gegen Basis (Referenz)
            base += simulate_round(L, r, r, seed).winner == side
        with self.lock:
            self.curves["eval"].append([self.rounds, round(wins / self.eval_rounds, 3),
                                        round(base / self.eval_rounds, 3)])
            self.curves["eval"] = self.curves["eval"][-200:]

    # ------------------------------------------------------------ Featured
    def _new_series(self):
        a, b = self._pairing()
        names = self.rng.sample(TEAM_NAMES, 2)
        hand = self.rng.sample(HANDLES, 10)
        self.series = {"id": self.rng.randrange(1 << 30), "map": self.rng.choice(self.layouts).name,
                       "teams": [{"name": names[0], "rank": a, "players": hand[:5], "score": 0},
                                 {"name": names[1], "rank": b, "players": hand[5:], "score": 0}],
                       "round": 0, "atk_team": 0, "history": [], "winner": None}

    def featured_step(self):
        if time.time() < self.next_air:
            return
        if self.series is None or self.series["winner"] is not None:
            self._new_series()
        s = self.series
        L = next(l for l in self.layouts if l.name == s["map"])
        s["round"] += 1
        # Seitenwechsel nach 3 Runden, danach jede Runde (wie Overtime)
        s["atk_team"] = 0 if s["round"] <= 3 else 1
        if s["round"] > 6:
            s["atk_team"] = s["round"] % 2
        ta, td = s["teams"][s["atk_team"]], s["teams"][1 - s["atk_team"]]
        res, pa, pd = self._play(L, ta["rank"], td["rank"], record=True)
        winner_idx = s["atk_team"] if res.winner == "attack" else 1 - s["atk_team"]
        rep = res.replay
        # Spieler-IDs: Verteidiger 0-4, Angreifer 5-9 -> Namen
        names = {}
        for i in range(5):
            names[i] = td["players"][i]
            names[5 + i] = ta["players"][i]
        rep["names"] = names
        rep["plans"] = {"attack": arm_label("attack", pa), "defend": arm_label("defend", pd)}
        with self.lock:
            s["teams"][winner_idx]["score"] += 1
            s["history"].append({"round": s["round"], "winner": winner_idx, "reason": res.reason,
                                 "atk_team": s["atk_team"]})
            sc = [t["score"] for t in s["teams"]]
            if max(sc) >= 4 and (abs(sc[0] - sc[1]) >= 2 or max(sc) >= 5):
                s["winner"] = 0 if sc[0] > sc[1] else 1
            self.featured = {"id": f"{s['id']}-{s['round']}", "aired_at": time.time(),
                             "speed": self.air_speed, "atk_team": s["atk_team"],
                             "round": s["round"], "winner_team": winner_idx,
                             "series_after": json.loads(json.dumps(s)), "replay": rep}
        self.next_air = time.time() + res.duration / self.air_speed + 6.0
        self._archive(self.rounds, "featured", _highlights(res), L, ta["rank"], td["rank"], res, pa, pd, rep,
                      view=self.featured, rid=self.featured["id"])

    # ------------------------------------------------------------ 3D-Geometrie
    def geometry(self, map_name: str) -> bytes:
        """Geometrie für die 3D-Ansicht: die Quader des Generators (wie der Blender-Blockout), und als
        Standard dazu das Sculta-Modell der Map (maps/models/), in dem kein Teil in einem anderen steckt."""
        if map_name not in self._geom:
            self._geom[map_name] = json.dumps(geometry_payload(map_name, self.map_paths[map_name])).encode()
        return self._geom[map_name]

    # --------------------------------------------------------------- State
    def snapshot(self) -> dict:
        with self.lock:
            el = max(time.time() - self.started, 1e-6)
            rec = list(self.recent)
            strat = {}
            for L in self.layouts:
                strat[L.name] = {r: {s: self.learner.summary(L.name, r, s) for s in ("attack", "defend")}
                                 for r in RANKS}
            ser = json.loads(json.dumps(self.series)) if self.series else None
            fid = self.featured["id"] if self.featured else None
            return {
                "rounds": self.rounds, "rounds_per_s": round(self._rps, 1) if hasattr(self, "_rps") else 0,
                "uptime_s": round(el), "kills": self.kills,
                "hs_rate": round(self.hs / max(self.kills, 1), 3),
                "attack_wr": round(sum(x[2] == "attack" for x in rec) / max(len(rec), 1), 3),
                "avg_round_s": round(sum(x[3] for x in rec) / max(len(rec), 1), 1),
                "maps": [L.name for L in self.layouts], "ranks": RANKS,
                "curves": self.curves, "strategies": strat, "feed": list(self.feed),
                "featured_id": fid, "series": ser,
            }

    def run_forever(self, max_rounds: int | None = None, featured: bool = True):
        last_save, last_n, last_t = time.time(), self.rounds, time.time()
        while self.running and (max_rounds is None or self.rounds < max_rounds):
            if featured:
                self.featured_step()
            self.train_step()
            now = time.time()
            if now - last_t > 2:
                self._rps = (self.rounds - last_n) / (now - last_t)
                last_n, last_t = self.rounds, now
            if now - last_save > 30:
                self.save()
                last_save = now
        self.save()


def _highlights(res) -> list[str]:
    """Sehenswerte Runden: Ace (ein Spieler macht 5 Kills) und Clutch (letzter Überlebender
    gewinnt aus einem 1 gegen mindestens 2)."""
    tags = []
    per = {}
    for k in res.kills:
        per[k[1]] = per.get(k[1], 0) + 1
    if per and max(per.values()) >= 5:
        tags.append("Ace")
    team_of = {a[0]: a[1] for a in res.agents}
    alive = {"attack": 5, "defend": 5}
    for k in sorted(res.kills):
        alive[team_of[k[3]]] -= 1
        w, l = res.winner, ("defend" if res.winner == "attack" else "attack")
        if alive[w] == 1 and alive[l] >= 2:
            tags.append(f"Clutch 1v{alive[l]}")
            break
    return tags


def geometry_payload(map_name: str, path: str) -> dict:
    """Was /api/geometry liefert. Passt das gespeicherte Sculta-Modell zur Map, bekommt jeder beschnittene
    Quader sein Netz mit ("mesh": Punkte p und Dreiecke i im eigenen System des Quaders), ganz verdeckte
    Teile "gone", und "model" nennt die Quelle. Sonst bleibt es bei den Quadern, mit dem Grund in "model"."""
    _, boxes = model.map_boxes(path)
    m = model.load(path, boxes)
    if m is None:
        glb = model.model_paths(path)[0]
        why = "veraltet" if os.path.exists(glb) else "fehlt"
        if why == "veraltet":
            print(f"Sculta-Modell von {map_name} passt nicht mehr zur Map, die 3D-Ansicht zeichnet die Quader. "
                  f"Neu bauen: python tools/sculta_chalet.py {path} --install", flush=True)
        return {"map": map_name, "boxes": boxes, "model": {"source": "boxes", "why": why}}
    boxes = model.solid(boxes)
    for i, (pts, tris) in m["parts"].items():
        boxes[i] = dict(boxes[i], mesh={"p": [round(v, 4) for p in pts for v in p],
                                        "i": [v for t in tris for v in t]})
    for i in m["gone"]:
        boxes[i] = dict(boxes[i], gone=True)
    meta = m["meta"]
    return {"map": map_name, "boxes": boxes,
            "model": {"source": "sculta", "parts": meta.get("parts"), "trimmed": len(m["parts"]),
                      "checked_pairs": meta.get("checked_pairs"), "sculta": meta.get("sculta")}}


def make_handler(trainer: Trainer):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body: bytes, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in ("/", "/index.html"):
                with open(DASHBOARD, "rb") as f:
                    return self._send(200, f.read(), "text/html")
            if path in ("/arena.js", "/sound.js"):
                with open(os.path.join(ROOT, "tools", path[1:]), "rb") as f:
                    return self._send(200, f.read(), "text/javascript")
            if path == "/api/state":
                return self._send(200, json.dumps(trainer.snapshot(), ensure_ascii=False).encode())
            if path == "/api/geometry":
                q = parse_qs(urlparse(self.path).query).get("map", [""])[0]
                if q not in trainer.map_paths:
                    return self._send(404, b'{"error":"unknown map"}')
                return self._send(200, trainer.geometry(q))
            if path == "/api/rounds":
                with trainer.lock:
                    metas = [e["meta"] for e in reversed(trainer.archive.values())]
                return self._send(200, json.dumps(metas, ensure_ascii=False).encode())
            if path == "/api/round":
                rid = parse_qs(urlparse(self.path).query).get("id", [""])[0]
                with trainer.lock:
                    e = trainer.archive.get(rid)
                    body = json.dumps(e["view"], ensure_ascii=False) if e else None
                if body is None:
                    return self._send(404, b'{"error":"Runde nicht mehr im Archiv"}')
                return self._send(200, body.encode())
            if path == "/api/featured":
                with trainer.lock:
                    body = json.dumps(trainer.featured or {}, ensure_ascii=False)
                return self._send(200, body.encode())
            self._send(404, b'{"error":"not found"}')
    return H


def main():
    ap = argparse.ArgumentParser(description="Training mit Live-Dashboard")
    ap.add_argument("--maps", nargs="+", default=[os.path.join(ROOT, "maps", "lagerhaus.json"),
                                                  os.path.join(ROOT, "maps", "chalet_approx.json")])
    ap.add_argument("--state", default=os.path.join(ROOT, "runs", "training.json"),
                    help="Lernstand (wird fortgesetzt, wenn vorhanden)")
    ap.add_argument("--fresh", action="store_true", help="Lernstand ignorieren und neu anfangen")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--rounds", type=int, help="nach so vielen Runden aufhören")
    ap.add_argument("--speed", type=float, default=4.0, help="Abspieltempo der Featured-Runden")
    ap.add_argument("--no-serve", action="store_true")
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    if args.fresh and os.path.exists(args.state):
        os.remove(args.state)
    tr = Trainer(args.maps, args.state, seed=args.seed, air_speed=args.speed)
    # systemd beendet mit SIGTERM: Schleife sauber verlassen, run_forever speichert zum Schluss
    signal.signal(signal.SIGTERM, lambda *_: setattr(tr, "running", False))
    if args.no_serve:
        tr.run_forever(args.rounds or 2000, featured=False)
        print(json.dumps({k: v for k, v in tr.snapshot().items() if k in
                          ("rounds", "attack_wr", "hs_rate")}, indent=2))
        print("Letzte Evaluation (gelernt vs. Basis):", tr.curves["eval"][-1:] )
        return
    srv = ThreadingHTTPServer((args.host, args.port), make_handler(tr))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"Dashboard: http://localhost:{args.port}   (Strg+C beendet, Lernstand: {args.state})")
    try:
        tr.run_forever(args.rounds)
    except KeyboardInterrupt:
        tr.running = False
        tr.save()
        print("\nGespeichert.")


if __name__ == "__main__":
    main()
