"""CLI: python -m r6sim --atk gold --def gold --rounds 200 [--replay replay.json]"""
import argparse
import json

from r6brain import Layout
from r6sim.sim import Match, simulate_round


def main():
    ap = argparse.ArgumentParser(description="R6-artiger Bot-Simulator")
    ap.add_argument("--map", default="maps/lagerhaus.json")
    ap.add_argument("--atk", default="gold", help="Rang der Angreifer")
    ap.add_argument("--def", dest="dfn", default="gold", help="Rang der Verteidiger")
    ap.add_argument("--rounds", type=int, default=200)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--replay", help="eine Runde aufzeichnen (JSON für tools/viewer.html)")
    args = ap.parse_args()
    layout = Layout.load(args.map)
    if args.replay:
        r = simulate_round(layout, args.atk, args.dfn, args.seed, record=True)
        with open(args.replay, "w", encoding="utf-8") as f:
            json.dump(r.replay, f, ensure_ascii=False)
        print(f"Replay gespeichert: {args.replay}  Sieger: {r.winner} ({r.reason}), {r.duration}s")
        return
    print(json.dumps(Match(layout, args.atk, args.dfn, args.seed).play(args.rounds), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
