# Daten: was es gibt, was erlaubt ist, was fehlt

## Maps
Maps werden als Raum-Graph beschrieben (Räume, Verbindungen, Sites). Keine Ubisoft-Assets
(Geometrie, Texturen, Dateien) kopieren oder extrahieren. Ein Layout-Graph aus eigenem
Wissen über ein Gebäude ist eine eigene Abstraktion. `maps/lagerhaus.json` ist frei erfunden.

## Rang-Statistiken (aggregiert)
Öffentlich gibt es nur grobe Kennzahlen pro Rang, z. B. K/D, Winrate, Headshot-Quote.
Diese eignen sich zum **Kalibrieren** der Profile: Simulator so lange tunen, bis die
Bots eines Rangs ähnliche Aggregate erzeugen (`Match.play()` liefert sie).
Bisher ist **nichts davon kalibriert**: alle Werte in `profiles.py` sind Schätzungen.
Kein Massen-Scraping einzelner Spielerprofile (Nutzungsbedingungen, Datenschutz).

## Verhalten (Imitation Learning, „wie Tesla Autopilot“)
Bewegungs- und Entscheidungsdaten pro Rang gibt es nicht öffentlich. Die realistische
Quelle sind **eigene Match-Replays**: Siege speichert sie lokal, Open-Source-Parser
(z. B. r6-dissect) lesen daraus Positionen, Kills und Rundenverlauf. Mehr Daten nur von
Mitspielern, die ihre Replays freiwillig geben. Vor einer kommerziellen Nutzung
(z. B. Verkauf) rechtlich prüfen lassen, ob die Nutzung von Replay-Daten erlaubt ist.

Geplantes Format: pro Runde eine Folge von Zuständen (Raum je Spieler, HP, bekannte Gegner,
Zeit) und Entscheidungen (nächster Zielraum, halten/laufen). Dasselbe Format schreibt
der Simulator bereits als Replay (`--replay`), damit Bot- und Menschen-Runden direkt
vergleichbar sind.

## Was der Simulator heute liefert (Schätz-Profile, 150 Runden je Paarung, Testmap)

| Angriff vs. Verteidigung | Angriffs-Winrate |
|---|---|
| Gold vs. Gold | ~49 % |
| Champion vs. Champion | ~52 % |
| Diamond vs. Gold | ~94 % |
| Gold vs. Diamond | ~11 % |
| Copper vs. Copper (HS-Quote der Kills) | ~35 % |
| Champion vs. Champion (HS-Quote der Kills) | ~60 % |

Noch unrealistisch: kurze Runden (~45 s Action) und wenige Plants (9–25 %).

## Eigene Replays importieren (`r6data/`)
`python -m r6data` (Python 3.14+ oder `pip install zstandard`) liest die lokalen `MatchReplay`-Ordner und
schreibt nach `replays/human/` (nicht eingecheckt): pro Runde eine JSON mit Positionen, Blickrichtung und Kills
sowie `samples.jsonl` mit „Situation → was hat der Mensch getan“ für r6brain. Ohne Namen und Konto-IDs.

Stand 08.12.2026 abends: 115 Runden, 24 Matches, rund 98.000 Beispiele (Spieler mal Sekunde). In den meisten Runden sind
alle Spieler zugeordnet. Grenzen: kein Rang in den Daten, keine Schüsse, Gadgets oder Plants.
Das Format kann sich mit jeder Siege-Season ändern. Siege behält nur die letzten Matches: wer mehr Daten
sammeln will, importiert nach jeder Session neu (`python -m r6data`), die alten Runden bleiben in `replays/human`.

`python -m r6data.train_tempo` lernt daraus den Bewegungsrhythmus (`r6brain/tempo_human.json`, nur
zusammengefasste Wahrscheinlichkeiten). Auf ungesehenen Matches sagt das Modell das Tempo der nächsten Sekunde
besser voraus als reine Häufigkeiten (Fehler 1,33 statt 1,56). Da die Daten keinen Rang enthalten, gilt der
Rhythmus für alle Ränge gleich. Noch nicht gelernt: Wege, Zielräume und Zeitpunkt des Angriffs.

`python -m r6data.viewer` schreibt die Chalet-Runden als Replays für `tools/viewer.html`.

`python -m r6data.train_motion` lernt daraus das Bewegungsnetz (`r6brain/motion_human.json`, nur Netzgewichte und
zusammengefasste Häufigkeiten): Tempo in m/s, Stehenbleiben, Blick und Drehung pro Sekunde. Es steuert die
Bewegung der Bots direkt. Aus den Daten geeicht sind auch die Lauftempi des Simulators (Sprint 4,2 bis 4,7 m/s).
Details und Messung im Simulator: `docs/LERNEN.md`.

`python -m r6data.behavior replays/human` misst, wie Menschen in diesen Runden spielen (32 Kennzahlen: Rennen und
Stehen, Stop and Go, Drehung, Blick gegen Laufrichtung, Abstand im Team, Lage bei jedem Kill). Mit `--save` landen die
zusammengefassten Zahlen in `r6data/behavior_human.json` (keine Rohdaten); `python -m r6sim.humanlike --detail` stellt
die Bots daneben. Ergebnisse und was daraus gebaut wurde: `docs/R6_VERHALTEN_RECHERCHE.md`, Abschnitt 10.

### Automatischer Import nach jedem Spielabend
Siege speichert jede Runde selbst als `.rec` unter `…\Tom Clancy's Rainbow Six Siege\MatchReplay\Match-…\`
(Einstellung „Match Replay“ muss an sein) und löscht ältere Matches nach einiger Zeit wieder. Deshalb gilt:

- **Dauerhafter Speicher** ist `C:\Users\chris\Desktop\GameDesign\r6-trainingsdaten\` auf dem PC: Runden-JSONs,
  `samples.jsonl`, `summary.json`, `imported.json` (Merkliste: welche `Match-…/…-Rxx.rec` schon verarbeitet ist)
  und unter `rohdaten\` eine Kopie jeder Original-Replay-Datei, damit ein besserer Parser sie später neu lesen kann.
- `python -m r6data <MatchReplay> --out replays/human --new-only` verarbeitet nur Runden, die noch nicht in
  `imported.json` stehen, hängt an `samples.jsonl` an und schreibt `summary.json` fort. Unlesbare Runden (z. B.
  eine gerade laufende) werden nicht gemerkt und beim nächsten Lauf erneut versucht.
- Ein geplanter Claude-Task (täglich abends) holt die neuen Replays vom PC, importiert sie, sichert alles zurück
  in den GameDesign-Ordner, trainiert `python -m r6data.train_motion replays/human` neu und übernimmt das
  neue `r6brain/motion_human.json` per PR nach `main`, wenn die Tests grün sind. Der PC muss dafür an sein und
  die Claude-Desktop-App laufen; verpasste Abende holt der nächste Lauf nach, solange Siege die Replays noch hat.
