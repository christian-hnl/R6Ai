"""Wie taktisch greift das Team an? Kennzahlen aus simulierten Runden.

    python -m r6sim.teamplay --rounds 200

Gemessen wird pro Runde (Angreifer, echte Site):
- Seiten: aus wie vielen verschiedenen Nachbarräumen die Angreifer die Site zum ersten Mal betreten
  (1 = alle durch dieselbe Tür, 2+ = Push von mehreren Seiten)
- Gleichzeitig: wie viele Sekunden zwischen dem ersten und dem zweiten Angreifer in der Site liegen
  (kleiner = abgestimmter Execute)
- Drohne vorher: Anteil der Runden, in denen eine Angreifer-Drohne in der Site stand, bevor der
  erste Angreifer reinging
- Kreuzfeuer: Anteil der Verteidiger-Tode, bei denen ein zweiter Angreifer aus einem anderen Raum
  ebenfalls Sicht auf den Raum des Opfers hatte
- Siegquote des Angriffs
"""
from __future__ import annotations

import argparse
import os
import statistics
from multiprocessing import Pool

import r6brain  # noqa: F401  (setzt BLAS-Threads, bevor NumPy lädt)
from r6brain import RANKS, Layout
from r6sim.sim import simulate_round

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAPS = [os.path.join(ROOT, "maps", "lagerhaus.json"), os.path.join(ROOT, "maps", "chalet_approx.json")]


def _room_at(L: Layout, x: float, y: float, floor: int) -> str | None:
    for r in L.rooms.values():
        if r.floor == floor and abs(r.x - x) <= r.w / 2 and abs(r.y - y) <= r.d / 2:
            return r.id
    return None


def measure(res, L: Layout) -> dict:
    rp = res.replay
    site = set(rp["site_rooms"])
    first: dict[int, tuple] = {}
    prev: dict[int, str] = {}
    drone_in_site = None
    room_at: dict[int, str] = {}
    cross = n_def_deaths = 0
    kills = {k[3]: k for k in res.kills if k[2] == "attack"}
    for fr in rp["frames"]:
        for g in fr["agents"]:
            gid, team, room, alive = g[0], g[1], g[5], g[7]
            if not alive:
                continue
            room_at[gid] = room
            if team != "attack":
                continue
            if room in site and gid not in first and prev.get(gid) not in site and prev.get(gid):
                first[gid] = (fr["t"], prev[gid])
            prev[gid] = room
        if drone_in_site is None and not first:
            for d in fr.get("drones", []):
                if d[5] and d[1] in prev and _room_at(L, d[2], d[3], d[4]) in site:
                    drone_in_site = True
        for gid, k in list(kills.items()):
            if abs(k[0] - fr["t"]) < 1e-6 and gid in room_at:
                n_def_deaths += 1
                vr, kr = room_at[gid], room_at.get(k[1])
                others = [room_at[a] for a in prev if a != k[1] and a in room_at and room_at[a] != kr]
                if any(o == vr or L.los(o, vr, set()) for o in others):
                    cross += 1
                del kills[gid]
    ents = sorted(first.values())
    return {"rank": res.agents[0][2] if isinstance(res.agents[0][2], str) else "", "win": res.winner == "attack", "sides": len({p for _, p in ents}) if ents else 0,
            "gap": ents[1][0] - ents[0][0] if len(ents) >= 2 else None,
            "drone": bool(drone_in_site) if ents else None, "cross": cross, "def_deaths": n_def_deaths}


def _job(args):
    path, seeds = args
    L = Layout.load(path)
    return [measure(simulate_round(L, RANKS[s % len(RANKS)], RANKS[s % len(RANKS)], s, record=True), L)
            for s in seeds]


LOW = ("copper", "bronze", "silver", "gold")


def run(rounds: int, procs: int = 4, seed: int = 9100) -> dict:
    per = max(1, rounds // (len(MAPS) * procs))
    jobs = [(m, [seed + mi * 10000 + p * per + i for i in range(per)]) for mi, m in enumerate(MAPS)
            for p in range(procs)]
    with Pool(procs) as pool:
        rows = [r for part in pool.map(_job, jobs, chunksize=1) for r in part]
    out = {"alle": summary(rows),
           "Copper-Gold": summary([r for r in rows if r["rank"] in LOW]),
           "Platin-Champion": summary([r for r in rows if r["rank"] and r["rank"] not in LOW])}
    return out


def summary(rows: list) -> dict:
    if not rows:
        return {}
    entered = [r for r in rows if r["sides"]]
    gaps = [r["gap"] for r in rows if r["gap"] is not None]
    return {"runden": len(rows),
            "site_betreten_%": round(100 * len(entered) / len(rows), 1),
            "mehrere_seiten_%": round(100 * sum(r["sides"] >= 2 for r in entered) / max(1, len(entered)), 1),
            "seiten_mittel": round(statistics.mean(r["sides"] for r in entered), 2) if entered else 0,
            "abstand_1_2_median_s": round(statistics.median(gaps), 1) if gaps else None,
            "drohne_vorher_%": round(100 * sum(bool(r["drone"]) for r in entered) / max(1, len(entered)), 1),
            "kreuzfeuer_%": round(100 * sum(r["cross"] for r in rows) / max(1, sum(r["def_deaths"] for r in rows)), 1),
            "angriff_sieg_%": round(100 * sum(r["win"] for r in rows) / len(rows), 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=200)
    ap.add_argument("--procs", type=int, default=4)
    ap.add_argument("--seed", type=int, default=9100)
    args = ap.parse_args()
    res = run(args.rounds, args.procs, args.seed)
    keys = list(res["alle"])
    print(f"{'':24s}" + "".join(f"{g:>17s}" for g in res))
    for k in keys:
        print(f"{k:24s}" + "".join(f"{str(res[g].get(k, '')):>17s}" for g in res))


if __name__ == "__main__":
    main()
