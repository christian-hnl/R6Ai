"""CLI: python -m r6data [Replay-Ordner ...] [--out replays/human] [--new-only]

Mit --new-only werden nur Runden verarbeitet, die noch nicht in <out>/imported.json stehen; neue
Beispiele werden an samples.jsonl angehängt und summary.json fortgeschrieben. So lassen sich nach
jedem Spielabend nur die neuen Replays übernehmen, auch wenn Siege alte Replays inzwischen gelöscht hat.
"""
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
    ap.add_argument("--new-only", action="store_true",
                    help="nur Runden, die noch nicht in <out>/imported.json stehen; an vorhandene Daten anhängen")
    args = ap.parse_args()
    files = sorted(f for s in args.src or DEFAULT for f in Path(s).rglob("*.rec"))
    if not files:
        raise SystemExit("Keine .rec-Dateien gefunden. Ordner als Argument angeben.")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stats: Counter = Counter()
    known = load_manifest(out) if args.new_only else {}
    todo = [f for f in files if source_key(f) not in known]
    fails = 0
    if args.new_only:
        print(f"{len(files)} Replay-Runden gefunden, {len(todo)} davon neu")
        summary = out / "summary.json"
        if summary.exists():
            stats.update(json.loads(summary.read_text(encoding="utf-8")))
    with open(out / "samples.jsonl", "a" if args.new_only else "w", encoding="utf-8") as sf:
        for f in todo:
            try:
                rnd = build_round(parse(str(f)))
            except ReplayError as e:
                fails += 1
                if not args.new_only:              # unlesbare Runden beim nächsten Lauf erneut versuchen
                    stats["rounds_failed"] += 1
                print(f"übersprungen: {f.name}: {e}")
                continue
            match = hashlib.sha1(f.parent.name.encode()).hexdigest()[:8]
            name = f"{match}-r{rnd['round'] + 1:02d}"
            (out / f"{name}.json").write_text(json.dumps(rnd, separators=(",", ":")), encoding="utf-8")
            known[source_key(f)] = name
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
    (out / "imported.json").write_text(json.dumps(dict(sorted(known.items())), indent=1), encoding="utf-8")
    print(json.dumps(stats, indent=2))
    print(f"NEU: {len(todo) - fails} Runden verarbeitet")


def source_key(f: Path) -> str:
    """Eindeutiger Name einer Replay-Runde, unabhängig vom Speicherort: Match-Ordner/Datei."""
    return f"{f.parent.name}/{f.name}"


def load_manifest(out: Path) -> dict:
    """Bereits verarbeitete Runden: {Match-Ordner/Datei.rec: Name der Runden-JSON}."""
    path = out / "imported.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


if __name__ == "__main__":
    main()
