"""CLI: python -m r6data [Replay-Ordner ...] [--out replays/human]"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from r6data.dataset import build_round, samples
from r6data.dissect import ReplayError, parse

GAME = "steamapps/common/Tom Clancy's Rainbow Six Siege/MatchReplay"
DEFAULT = [f"C:/Program Files (x86)/Steam/{GAME}", f"D:/SteamLibrary/{GAME}",
           "C:/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/games/Tom Clancy's Rainbow Six Siege/MatchReplay"]


def main():
    ap = argparse.ArgumentParser(description="Eigene Siege-Replays in Trainingsdaten umwandeln")
    ap.add_argument("src", nargs="*", help="MatchReplay-Ordner (Standard: übliche Installationsorte)")
    ap.add_argument("--out", default="replays/human", help="Zielordner (wird nicht eingecheckt)")
    args = ap.parse_args()
    files = sorted(f for s in args.src or DEFAULT for f in Path(s).rglob("*.rec"))
    if not files:
        raise SystemExit("Keine .rec-Dateien gefunden. Ordner als Argument angeben.")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stats: Counter = Counter()
    with open(out / "samples.jsonl", "w", encoding="utf-8") as sf:
        for f in files:
            try:
                rnd = build_round(parse(str(f)))
            except ReplayError as e:
                stats["rounds_failed"] += 1
                print(f"übersprungen: {f.name}: {e}")
                continue
            match = hashlib.sha1(f.parent.name.encode()).hexdigest()[:8]
            name = f"{match}-r{rnd['round'] + 1:02d}"
            (out / f"{name}.json").write_text(json.dumps(rnd, separators=(",", ":")), encoding="utf-8")
            rows = samples(rnd)
            for row in rows:
                sf.write(json.dumps({"match": match, **row}, separators=(",", ":")) + "\n")
            tracked = sum(p["tracked"] for p in rnd["players"])
            stats.update(rounds=1, samples=len(rows), own_samples=sum(r["me"] for r in rows),
                         kills=len(rnd["events"]), players=len(rnd["players"]), players_tracked=tracked,
                         rounds_complete=tracked == len(rnd["players"]))
            stats[f"map_{rnd['map_id']}"] += 1
            print(f"{name}: {tracked}/{len(rnd['players'])} Spieler, {len(rnd['events'])} Kills, {len(rows)} Beispiele")
    (out / "summary.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
