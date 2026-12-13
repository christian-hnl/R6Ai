# R6Ai – menschlich wirkende Bots für einen R6-artigen Taktik-Shooter

Bots, die sich wie echte Spieler eines bestimmten Rangs verhalten: mit Reaktionszeit,
vergessener Info, späten Rotationen, Überpeeks, Zögern, unperfekten Wegen und
unterschiedlichem Teamplay. Läuft in einem eigenen Offline-Simulator.

> Nicht für den Einsatz in echten Rainbow-Six-Siege-Matches gedacht.

## Schnellstart

```bash
python -m r6sim --atk gold --def gold --rounds 200      # Statistik über viele Runden
python -m r6sim --atk diamond --def silver --rounds 200 # Rang-Unterschiede testen
python -m r6sim --atk platinum --def platinum --replay replay.json
# dann tools/viewer.html im Browser öffnen und replay.json laden
python -m r6sim.train                                   # Training + Live-Dashboard auf http://localhost:8765
python -m r6sim.bench                                   # Scorecard: Bots gegen die Recherche-Zielwerte
python -m r6sim.selfplay --minutes 20                   # Entscheidungen per Self-Play neu trainieren (lineares Modell)
python -m r6sim.league --minutes 90                     # Taktik-Netz per PPO-Self-Play-Liga trainieren
python -m r6data.train_motion replays/human             # Bewegungsnetz aus eigenen Replays lernen
python -m r6sim.humanlike --compare                     # Bewegung der Bots gegen echte Runden messen
python -m r6sim.impact                                  # Einfluss jeder Entscheidung auf die Siegquote
python -m r6sim.teamplay --rounds 400                   # Teamtaktik messen: Push von mehreren Seiten, Execute-Timing
python -m pytest -q
```

Python 3.10+ und NumPy (für die neuronalen Netze in `r6brain/nn.py`; `pip install numpy`), pytest für die Tests.

## Aufbau

| Paket | Aufgabe | Portabel? |
|---|---|---|
| `r6brain/` | Die KI: Rang-Profile, menschliche Mechanik, Entscheidungen | Ja, kennt keinen Simulator |
| `r6sim/` | Grafikloser 5v5-Simulator (Sicht, Geräusche, Gefechte, Plant/Defuse) | Testumgebung |
| `maps/` | Maps als Raum-Graph (JSON) | Ja |
| `tools/viewer.html` | Replay-Viewer zum Zuschauen | – |

Die einzige Verbindung zwischen KI und Spiel ist `r6brain/interface.py`:
Die Engine füllt pro Tick eine `Observation` und führt die zurückgegebene
`Action` aus. Eine andere Engine (Unity, Unreal, eigene) kann `r6brain` damit
direkt nutzen. `HumanModel` liefert Reaktionszeit und Trefferwahrscheinlichkeit,
die eine Engine mit echtem Zielen als Vorgabe für ihren Aim-Controller nehmen kann.

### Was den Bot „menschlich“ macht

- **Mechanik:** Reaktionszeit (lognormal, mit gelegentlichen „Wo kam der her?“-Momenten),
  Treffer- und Headshot-Chance, Malus beim Schießen im Laufen, Rückstoß bei langen Salven,
  Vorteil beim Halten erwarteter Winkel.
- **Wahrnehmung:** Gegner werden nicht sofort bemerkt; Schritte hört man durch Wände und Böden.
- **Gedächtnis & Team:** Jeder Bot führt eine Gefahrenkarte (`r6brain/memory.py`): wo er wen zuletzt gesehen
  oder gehört hat, welche Räume er selbst geprüft hat, wo ein neues Loch ist. Alles verblasst je nach Rang.
  Callouts kommen verzögert und nicht immer.
- **Hören:** Geräusche haben eine Art (Schritte, Schüsse, Sprengung, Barrikade ...). Gute Spieler orten sie
  genauer, bleiben stehen und lauschen, zielen auf den Durchgang vor oder schleichen weiter.
- **Entscheidungen:** Rauschen statt perfekter Wahl, Rotationen mit Verzögerung, Roamer kehren
  je nach Rang früh oder zu spät zurück, schwache Spieler chasen und überpeeken, starke halten
  Trade-Abstand, clearen Räume und spielen Post-Plant mit Sichtlinie auf den Defuser.
- **Deckung:** Objekte aus der Map (Betten, Schneemobil, Theke, Regale ...) geben niedrige oder hohe Deckung. Gute Spieler halten Winkel fast immer hinter Deckung, schwache stehen oft offen im Raum.
- **Persönlichkeit:** Jeder Bot hat Lieblingsrolle, Aggression, Geduld, Lurk-Neigung, Ego, Kreativität,
  Bewegungsstil (schleicht/sprintet, hockt, liegt, lehnt), Lieblings-Gadget und Tilt (Frust über mehrere Runden).
- **Bewegung & Haltung:** Sprinten, Laufen, Gehen, Schleichen, Hocken, Liegen, Lehnen, jeweils mit Wirkung auf
  Lärm, Tempo, Sichtbarkeit und Treffer.
- **Gadgets (generisch):** Drohne, Breach-Ladung, Hard Breach, Flash, Rauch, Frag, Stacheldraht, Schild, Impact
  (Rotationslöcher). Gute Spieler setzen sie gezielt ein, schwache werfen auch mal ins Leere oder ins eigene Team.
- **Taktiken:** Angriff rush / default / split / vertical / fake, Verteidigung default / stack / roam_heavy / retake,
  Häufigkeit je nach Rang. Dazu eigene Ideen einzelner Bots: Spawnpeek, Off-Angle, Lurk, Flankenwache.
- **Push von mehreren Seiten:** Das Team hat einen Ansager (Platz 0), dessen Site und Taktik alle übernehmen.
  Der Angriffsplan (`r6brain/teamplan.py`) teilt das Team in ein bis drei Gruppen, jede mit eigenem Eingang
  in die Site (andere Richtung oder Etage). Jede Gruppe stellt sich dort auf, drohnt den Raum dahinter und
  wartet, bis die anderen Seiten bereit sind; dann gehen alle zusammen rein, der Entry mit Flash vorweg, die
  anderen mit Trade-Abstand. Nach dem Plant verteilen sie sich für ein Kreuzfeuer auf den Defuser. Gute Teams
  teilen sich öfter auf und warten länger aufeinander, schwache gehen als Pulk durch eine Tür.
- **Individualität:** Jeder Bot bekommt eine eigene Variante seines Rang-Profils.

### Gelernte Entscheidungen (Self-Play mit menschlichen Grenzen)

Die Regeln sagen, was ein Spieler dieses Rangs gewöhnlich tut. Dazu lernt `r6brain/policy.py` aus
Self-Play, welche Option in welcher Lage Runden gewinnt (losgehen oder weiter drohnen, Execute, planten
oder auf Deckung warten, Duell annehmen oder Sichtlinie brechen, rotieren, Retake ...). Der Rang
bestimmt, wie stark ein Bot dem Gelernten folgt: Copper spielt fast nur nach Gewohnheit, Champion
spielt, was gewinnt. Mechanik und Wahrnehmung bleiben menschlich begrenzt. Details, Befehle und
Grenzen: [docs/LERNEN.md](docs/LERNEN.md).

`python -m r6sim.bench` misst alle Ränge gegen die Zielwerte der Recherche (Angriffs-Winrate,
Rundenlänge, Plant-Versuche, Headshot-Anteil, erster Kill, K/D gegen den Rang darunter).

### Mechaniken im Simulator

- **Zerstörung (`r6sim/destruction.py`):** weiche Wände und Böden bekommen echte Löcher mit Lage, Breite
  und Höhe. Kugeln machen kleine Einschüsse (viele an einer Stelle ein Sichtloch, nie einen Durchgang),
  Nahkampf reißt pro Schlag mehr heraus (ab ~4 Schlägen durchsteigbar), Granaten machen große Löcher und
  öffnen Luken, Sprengladung/Hard Breach öffnen ~2 m. Sicht und Schüsse gehen nur durchs Loch, als
  Linie von Auge zu Auge (stehen 1,6 m, hocken 1,1 m, liegen 0,35 m): wer hinter einem Kopfhöhen-Loch
  liegt, bleibt unsichtbar. Durchgehen erst ab Kriechgröße, der Weg führt genau durchs Loch. Bodenlöcher
  (Granaten, Vertikalspiel von oben) geben Sicht zwischen den Etagen. Verstärkte Wände halten alles
  außer Hard Breach. Dazu Rotationslöcher der Verteidiger (Impact), Schusslöcher, Barrikaden, Luken.
- **Zeit nutzen:** Angreifer stehen nicht bis zur Uhr am Spawn: Drohne weiterfahren, zum Eingang
  vorrücken, dort Sichtlöcher schießen und dann rein. Vor dem Execute öffnen gute Spieler Wände zur Site
  oder schießen von oben ein Loch in den Boden (Vertikalspiel).
- **Stillstehen:** Beim Halten eines Winkels stehen Bots oft bewusst still (Bewegungsart `still`): keine
  Korrekturschritte, keine Geräusche. Kleine Korrekturen beim Halten sind leise (wie vorsichtiges
  Gehen), Kriechen im Liegen ebenso.
- **Setup der Verteidiger:** Das Team teilt 10 Verstärkungen auf (2 pro Spieler): zuerst Site-Wände nach
  außen, dann Luken über der Site, dann Wände der Ankerräume; Wände zwischen zwei Site-Räumen bleiben offen.
  Anker öffnen Rotationslöcher per Impact oder Nahkampf. Schwache Teams lassen Verstärkungen liegen.
- **Breacher:** Angreifer mit Sprengladung oder Hard Breach planen einen eigenen Eingang durch eine Site-Wand
  (Hard Breach für verstärkte Wände). Gute Teams öffnen die Site fast immer, schwache laufen durch die Tür.
- **Waffen:** eigene, generische Waffen (`r6sim/weapons.py`: Sturmgewehr, MP, Schrotflinte, lMG,
  Schützengewehr, Pistole) mit Schaden, Feuerrate, Magazin, Nachladen, Anlegen aus dem Laufen und
  Schadensabfall über Distanz. Bots laden nach, greifen bei leerem Magazin zur Pistole und haben je
  nach Rolle einen leichten, mittleren oder schweren Körperbau (100/110/125 Lebenspunkte, Tempo).
- **Am Boden:** ein tödlicher Körpertreffer wirft einen Spieler einmal pro Runde nur zu Boden; er
  kriecht, verblutet ohne Hilfe und kann von einem Mitspieler wiederbelebt werden.
- **Kameras:** feste Kameras der Verteidiger (`cameras` in der Map-Datei oder feste Auswahl). Wer lebt,
  schaut beim Halten zwischendurch drauf und ist dabei verwundbar; Tote schauen weiter zu und sagen an
  (Angreifer über geparkte Drohnen). Angreifer schießen Kameras ab.
- **Match:** `r6sim/match.py` spielt ein ganzes Match mit Seitenwechsel, Sieg bei 4 und Verlängerung.
- Die ganze Liste, was vom Vorbild schon abgebildet ist und was noch fehlt: `docs/MECHANIKEN.md`.
- Map-Darstellung (Ecken, Dach, Gelände, Treppen, Leitern, Texturen), Blender, Sculta-Modell (`tools/sculta_chalet.py`: GLB ohne Blender, kein Teil steckt in einem anderen, Standardmodell des 3D-Dashboards in `maps/models/`) und Engine-Empfehlung: `docs/MAP_UND_ENGINE.md`.
- **Abseilen:** Fenster im Obergeschoss sind von außen nur per Abseilen erreichbar (kostet Zeit, ist hörbar).
- **Drohnen:** fahren wirklich vom Spieler Raum für Raum zum Ziel, passen unter Tür-Barrikaden und
  durch Drohnenlöcher, melden gesehene Gegner ans Team und können abgeschossen werden.
- **Replay:** Waffe und Gadgets pro Spieler (`loadouts`), Lehnen pro Frame, Blickrichtung (`yaw`), Drohnen, Wahrnehmung pro Bot (`perc`) und Loch-Ereignisse mit
  Koordinaten, damit das Dashboard alles zeigen kann.
- Drohnenlöcher stehen in der Map-Datei unter `drone_holes`; fehlt der Eintrag, sitzt an etwa jeder
  zweiten Wand eines (fest pro Map).

### Training & Dashboard

`python -m r6sim.train` startet Self-Play über alle Ränge (Lagerhaus + Chalet) und öffnet
unter http://localhost:8765 ein Dashboard im Stil einer Turnier-Übertragung:

- **Live aus dem Training (oben):** läuft durchgehend. Featured-Serie (first to 4, erfundene
  Teamnamen) mit Scoreboard, Lineups, Kill-Feed und einer **3D-Arena**: Übersicht (drehen, zoomen),
  Spieler verfolgen, Ego-Sicht des Bots, frei laufen (WASD). Etagen-Schnitt, X-Ray durch Wände,
  Pause, Tempo, Zeitleiste, Vollbild, 2D-Radar. Spieler per Klick oder über das Lineup auswählen.
- **Runden anschauen:** Archiv mit Highlights (Ace, Clutch 1v3+), allen Featured-Runden und
  Stichproben. Jede Runde öffnet sich als Replay im selben 3D-Viewer. Weil der Simulator
  deterministisch ist, wird eine ausgewählte Runde mit gleichem Seed einfach erneut aufgezeichnet.
- **Lernfortschritt:** Winrate pro Rang über die Zeit, Lernkurve, gelernte Pläne, Ticker.

Die 3D-Ansicht lädt three.js von jsDelivr (Internet nötig); ohne Internet bleibt die 2D-Karte.
Die 3D-Geometrie kommt aus demselben Generator wie der Blender-Blockout (`tools/blockout_geometry.py`).

Was dabei gelernt wird (`r6brain/learn.py`): pro Map, Rang und Seite ein Bandit über
Team-Pläne (Angriff: Tempo × Split, Verteidigung: Anzahl Roamer). Ausgeführt werden die
Pläne weiter von menschlich wirkenden Bots des jeweiligen Rangs. Die Lernkurve misst den
gelernten Plan gegen die ungelernte Standardwahl mit gleichen Seeds. Der Lernstand liegt in
`runs/training.json` und wird beim nächsten Start fortgesetzt (`--fresh` fängt neu an).

### Rang-Profile

`r6brain/profiles.py`, Ränge Copper bis Champion. **Die Werte sind Schätzungen**, siehe
[docs/DATEN.md](docs/DATEN.md), wie sie mit echten Daten kalibriert werden sollen.

## Nächste Schritte

1. Weitere Maps als Layout-Graph ergänzen. `maps/chalet_approx.json` ist ein Chalet-Nachbau nur fürs private Training (nicht ins Produkt): Wände, Türen, Fenster, weiche Wände, Luken und Treppen sind einzeln von Grundriss-Bildern abgelesen (`tools/chalet_from_plans.py`, 0,05 m/px, Raster 0,5 m); geschätzt sind noch einige Raumnamen und die Zuordnung der Spawns. Genaue Maps nutzen `"exact": true` mit Raumumriss (`poly`), festen Positionen (`at`), mehreren Verbindungen pro Raumpaar (`tag`) und offenen Übergängen (`open`), siehe `r6sim/blockout.py`. `tools/blender_blockout.py` baut aus jeder Map-JSON einen Graubox-Blockout in Blender (zerstörbare Wände in eigener Collection).
2. Replay-Import aus eigenen Matches (siehe `docs/DATEN.md`).
3. Imitation Learning: Rotations- und Positionsentscheidungen aus Replays lernen.
4. Menschlichkeits-Test: Klassifikator soll Bot- und Menschen-Runden nicht unterscheiden können.
