# Gelernte Entscheidungen: Self-Play mit menschlichen Grenzen

Stand: Dezember 2026. Dieses Dokument beschreibt, was die Bots lernen, was nicht, und wie man es prüft.

## Idee

Die Bots haben zwei Schichten:

1. **Gewohnheiten des Rangs (Prior).** Die Regeln in `r6brain/brain.py` mit den Rang-Werten aus
   `docs/R6_VERHALTEN_RECHERCHE.md`: Was tut ein Spieler dieses Rangs typischerweise?
2. **Spielverständnis (gelernt).** `r6brain/policy.py` schätzt für jede Entscheidung aus Self-Play,
   welche Option die Runde eher gewinnt, und verschiebt die Wahl in diese Richtung.

Gewählt wird nie einfach "das Beste", sondern verrauscht wie ein Mensch:

    Logit(Option) = log(Prior) + Rationalität × 10 × (geschätzte Siegchance − Durchschnitt)

Die **Rationalität** ist der Rang-Regler: Copper ≈ 0,1 (folgt fast nur Gewohnheiten), Champion ≈ 1,0
(spielt, was gewinnt). Tilt senkt sie. Der gelernte Anteil ist gedeckelt (höchstens 2 Logits), ein starker
Prior bleibt also auch beim Champion sichtbar. Timing wird nur als Tendenz gelernt (früher / normal /
später), sonst lernen die Bots im Self-Play, einfach immer zu rushen.

## Menschliche Grenzen

- Die Policy sieht nur 16 Merkmale aus der `Observation` und dem eigenen Gedächtnis des Bots
  (Restzeit, lebende Mitspieler/Gegner, eigene HP, bekannte Gegner in der Nähe, Mitspieler in der
  Nähe, Defuser, Weg zur Site, bis zu drei Merkmale der jeweiligen Entscheidung). Keine echten
  Gegnerpositionen.
- Mechanik bleibt begrenzt: Reaktionszeit, Streuung, Rückstoß, Wahrnehmung über Sicht, Geräusche,
  Drohnen und Callouts (`r6brain/human.py`, `r6sim/sim.py`).
- Gelernt wird also: Was gewinnt für einen Spieler **mit** diesen Grenzen?

## Was gelernt wird

| Entscheidung | Optionen |
|---|---|
| `atk_plan`, `def_plan` | Team-Taktik (rush, default, split, vertical, fake / default, stack, roam_heavy, retake) |
| `atk_go` | früher, normal oder später vom Spawn losgehen (das Timing selbst kommt vom Rang) |
| `atk_execute` | früher, normal oder später auf die Site gehen |
| `plant` | planten, auf Deckung warten oder weiter Gefechte suchen |
| `plant_contact` | beim Planten Gegner gesehen: weiterplanten oder kämpfen |
| `fight` | Duell annehmen, nachsetzen oder Sichtlinie brechen |
| `def_rotate`, `roam_return` | rotieren bzw. als Roamer zurückkommen |
| `def_swing` | Winkel halten oder rausswingen |
| `retake`, `defuse` | allein reingehen oder auf den Partner warten; sofort defusen oder erst clearen |

Modell: pro Entscheidung und Option eine logistische Regression (32 Gewichte: 16 Merkmale, jeweils
einmal direkt und einmal mal Rang-Stärke). Lernsignal: Hat das Team die Runde gewonnen?
Die Gewichte liegen in `r6brain/policy_weights.json` (nur Zahlen).

## Benutzen

    python -m r6sim.selfplay --minutes 20          # neu trainieren
    python -m r6sim.selfplay --minutes 10 --resume # weitertrainieren
    python -m r6sim.selfplay --eval-only           # gelernt gegen reine Regeln messen
    python -m r6sim.bench                          # Scorecard gegen die Recherche-Zielwerte
    python -m r6sim.bench --rules                  # dasselbe ohne gelernte Entscheidungen

In eigenem Code: `Round(..., policies={"attack": False})` schaltet das Gelernte für ein Team ab,
`policies={"attack": DecisionPolicy.load(pfad)}` nimmt eigene Gewichte.

## Grenzen (ehrlich)

- **Optionen bleiben vorgegeben.** Auch das Taktik-Netz (PPO) wählt zwischen Optionen, die die Regeln anbieten
  (jetzt inklusive alternativer Routen); es erfindet keine neuen Taktiken. Siehe Abschnitt "Neu (6. Dezember 2026)".
- **Self-Play optimiert Siege im Simulator, nicht Menschlichkeit.** Menschlich bleibt es durch den
  Prior und die Grenzen. Ob es menschlich *aussieht*, zeigen die Scorecard und das Zuschauen im
  Dashboard, nicht die Siegquote.
- **Die Zielwerte sind überwiegend Schätzungen**, weil es pro Rang keine öffentlichen Aggregate gibt.
- **Zwei Maps.** Die Merkmale sind map-unabhängig, getestet ist die Übertragung auf neue Maps nicht.
- Bekannte Abweichungen: Hohe Ränge warten lange am Spawn, bevor sie ins Gebäude gehen (echte
  Teams nehmen früher Map Control), und geplantet wird in zu wenigen Runden, weil die meisten Runden
  vorher durch Eliminierung enden.

## Neu (6. Dezember 2026): größere Modelle, echte Daten, Self-Play-Liga

### Woher die Daten kommen (ehrlich)

- **Echte Siege-Replays fremder Spieler oder Profi-Matches gibt es nicht öffentlich** in nutzbarer Form;
  Ubisoft gibt keine Positionsdaten heraus, und Tracker-Seiten zu scrapen verbietet sich (siehe `DATEN.md`).
- **Genutzt werden deine eigenen Replays** (`python -m r6data`, 35 Runden aus 7 Matches, 5 Bilder/s,
  Position und Blickrichtung aller 10 Spieler, Kills). Das sind rund 20.000 Beispiele "Lage -> was tat der
  Mensch in der nächsten Sekunde". Ohne Rang, ohne Lehnen und ohne Schüsse.
- Für Taktik gibt es keine echten Daten. Dort lernen die Bots aus **Self-Play**, gestartet von den
  Regel-Experten (Rang-Gewohnheiten aus der Recherche).

### Bewegungsnetz aus echten Runden (`r6brain/motion.py`, Imitation Learning)

Neuronales Netz (17 Eingaben, 2×64, rund 6.000 Gewichte) sagt pro Sekunde Tempo (stehen bis sprinten) und
Blickabweichung von der Laufrichtung voraus, aus Seite, Zeit, Zeit seit dem letzten Kill, eigenem Tempo,
lebenden Spielern und Abstand zu Mitspielern. Ersetzt die Markov-Kette aus `tempo.py`.

    python -m r6data.train_motion replays/human

Kreuzvalidierung über ganze Matches (Fehler auf ungesehenen Matches, kleiner ist besser):

| | Netz | Markov-Kette | reine Häufigkeit |
|---|---|---|---|
| Tempo | **1,320** | 1,353 | 1,564 |
| Blick | **1,578** | 1,633 | 1,719 |

Messung im Simulator (`python -m r6sim.humanlike --compare`, 80 Runden, Abstand der Verteilungen zu den
echten Runden, Jensen-Shannon, 0 = gleich):

| | Tempo | Blick | Blick im Mittel |
|---|---|---|---|
| Mensch | – | – | 55° |
| Bots mit Markov-Kette (vorher) | 0,059 | 0,037 | 57° |
| Bots mit Netz für Tempo (jetzt Standard) | 0,065 | 0,038 | 56° |
| Bots mit Netz für Tempo und Blick | 0,066 | 0,039 | 78° |

Ehrlich: Das Netz sagt echte Menschen besser voraus, im Simulator wird die Bewegung dadurch aber **nicht
messbar menschlicher**. Der Grund ist strukturell: Bots rennen in 3 % der Sekunden, Menschen in 20 %, weil
die Regeln (Laufwege, Türen, Vorsicht) das Tempo meist selbst festlegen und das Netz nur unterwegs mitredet.
Den gelernten Blick haben wir abgeschaltet (`USE_MOTION_LOOK`), weil die Bots damit weiter wegschauen als
Menschen; Schnittstelle (`Action.look`) und Engine-Umsetzung bleiben für später.

### Taktik-Netz mit PPO in einer Self-Play-Liga (`r6brain/tactic.py`, `r6sim/league.py`)

- Ein gemeinsames Netz für alle Entscheidungen (rund 33.000 Gewichte statt rund 1.000 im linearen Modell):
  Lage (32 Merkmale), welche Entscheidung, welche Option, Merkmale der Option.
- Neue Entscheidung **Route**: bis zu drei verschiedene Wege zum Ziel (kürzester, zwei Umwege), mit Umweg,
  Anteil draußen und bekannter Gefahr als Merkmale. Gewohnheit: schwache Spieler nehmen fast immer den
  kürzesten Weg, gute variieren.
- Gewählt wird weiter menschlich: `Logit = log(Prior) + Rationalität × 2 × tanh(Netz)`. Ein untrainiertes
  Netz spielt exakt wie die Regeln.
- Training: PPO (Policy-Gradient mit Wert-Netz als Vergleich), Gegner aus einer Liga: das Netz selbst,
  frühere Stände, reine Regeln, das alte lineare Modell.

      python -m r6sim.league --minutes 90          # trainieren
      python -m r6sim.league --eval-only           # messen

Ergebnis nach rund 38.000 Runden (je Rang 120 Testrunden, beide Seiten, gleiche Seeds):

| Rang | Netz gegen Regeln | lineares Modell gegen Regeln | Netz gegen lineares Modell |
|---|---|---|---|
| Copper | +0,4 pp | −0,4 pp | 49,6 % |
| Silver | +1,7 pp | −0,8 pp | 53,3 % |
| Gold | −1,2 pp | +1,2 pp | 50,4 % |
| Diamond | +0,4 pp | −3,8 pp | 47,9 % |
| Champion | −0,4 pp | −4,2 pp | 47,1 % |
| Mittel | **+0,2 pp** | −1,6 pp | 49,7 % |

Ehrlich: **kein messbarer Gewinn** (Messfehler im Mittel rund ±2 pp, je Rang rund ±4,5). Das Netz hat sich
kaum von den Gewohnheiten entfernt (KL-Abstand zum Prior rund 0,01). Wahrscheinliche Gründe: Der Ausgang
einer Runde hängt im Simulator vor allem an Gefechten und Mechanik, nicht an diesen Entscheidungen; das
Lernsignal (nur Sieg/Niederlage pro Runde) ist sehr verrauscht; und der Deckel hält die Bots absichtlich
nahe an menschlichen Gewohnheiten.

### Scorecard

`python -m r6sim.bench --per-map --rounds 120` (gleiche Seeds wie vorher):

| | Lagerhaus | Chalet | Summe |
|---|---|---|---|
| vorher (main, 6. Dezember) | 39 von 47 | 31 von 47 | **70 von 94** |
| jetzt (Bewegungsnetz Tempo, Routenwahl, Taktik-Netz) | 42 von 47 | 36 von 47 | **78 von 94** |

Besser: Rundenlänge liegt jetzt in allen 16 Rang/Map-Kombinationen im Zielband (vorher 13), weil Bots über
Umwege und mit menschlicherem Tempo laufen; Plant-Versuche hoher Ränge passen öfter. Schlechter: Auf Chalet
gewinnt der Angriff in Copper, Gold, Platin und Emerald zu selten (31–43 % statt ab 40/45 %). Ein Teil der +8
ist Rauschen (bei 120 Runden je Rang schwanken einzelne Werte um ±4,5 pp); ein erster Lauf mit
eingeschaltetem Blick-Netz ergab 75 von 94.

### Was es bräuchte, damit "extrem menschlich" wirklich messbar wird

1. **Viel mehr echte Runden**, idealerweise mit Rang: 35 Runden reichen für Tempo, nicht für Wege und Taktik.
   Jede weitere eigene Session hilft (`python -m r6data`, dann `train_motion`).
2. **Die Bewegung direkter ans Netz geben** (Tempo nicht nur unterwegs, sondern auch Wege und Halten), dann
   kann das Gelernte auch im Simulator durchschlagen.
3. **Dichteres Lernsignal** für Taktik (z. B. Zwischenbelohnungen für Info, Trades, Plant), deutlich mehr
   Runden (über Nacht) oder Imitation aus echten Rundenverläufen, sobald genug Daten da sind.

## Messwerte (5. Dezember 2026, nach Geometrie- und Setup-Fixes)

Mitgelieferte Gewichte: 8.000 Self-Play-Runden auf beiden Maps (Chalet v3 und neues Lagerhaus), neu
trainiert, weil sich Laufwege, Sicht draußen, Abseilen und Setup geändert haben.

- **Gelernt gegen reine Regeln** (je 120 Runden): im Mittel etwa ±1 Prozentpunkt, also im Rauschen
  (Messfehler je Rang rund ±6). Ein messbarer Lerneffekt ist mit diesem kleinen linearen Modell derzeit
  nicht nachweisbar; mehr Runden (z. B. über Nacht `--resume`) oder ein reicheres Modell wären nötig.
- **Scorecard** (`python -m r6sim.bench`, 120 Runden je Rang und Map): Lagerhaus 37 von 47, Chalet 29 von 47.
  Die Angriffs-Siegquote liegt jetzt in 12 von 16 Rang/Map-Kombinationen im Zielband (vorher 7).
  Schlechter geworden: Auf Chalet sind Runden der unteren Ränge etwas zu kurz und der Headshot-Anteil zu
  hoch (Außenwände blockieren jetzt Sicht und Wege, Gefechte finden näher statt). Plant-Versuche bei
  Bronze bis Gold bleiben zu häufig.

## Messwerte (4. Dezember 2026, ältere Geometrie)

Mitgelieferte Gewichte: rund 15.000 Self-Play-Runden, 1,1 Mio. Entscheidungen, beide Maps, alle Ränge.

- **Gelernt gegen reine Regeln** (gleicher Rang, gleiche Seeds, je 240 Runden für Copper, Silver, Gold,
  Diamond, Champion): gelernte Angreifer gewinnen im Schnitt etwa 3 Prozentpunkte mehr, gelernte
  Verteidiger etwa 2,5. Pro Rang schwankt das zwischen −1 und +9 (Messfehler je Rang rund ±4).
  Der Effekt ist also echt, aber klein.
- **Scorecard** (`python -m r6sim.bench --rounds 240`): 36 von 47 Werten im Zielband. Rundenlänge und
  Headshot-Anteil passen in fast allen Rängen, erster Kill und K/D gegen den Rang darunter meist.
  Außerhalb: Angriffs-Winrate in fünf Rängen (34–45 % statt 40/45–55 %), Plant-Versuche bei Bronze bis
  Gold zu häufig.
- Ein erster Trainingslauf hat gezeigt, warum der Deckel nötig ist: Mit frei gelerntem Timing gingen
  hohe Ränge nach 30 Sekunden rein, weil das im Simulator gewinnt. Das sah nicht mehr nach hohem Rang aus.
