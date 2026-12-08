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
    python -m r6sim.impact                         # wie viel hängt an jeder Entscheidung (Obergrenze fürs Lernen)
    python -m r6sim.humanlike --compare            # Bewegung gegen echte Runden messen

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

## Neu (7. Dezember 2026): Prüfung von PR 18, Bewegung direkt vom Netz, besseres Taktik-Training

### Was an PR 18 falsch oder schwach war

1. **Die Bots liefen langsamer, als sie sollten.** Im Simulator blieb jeder Zwischenpunkt eines Laufwegs einen
   Tick lang "hängen": Wer rennen sollte (4,5 m/s), kam im Schnitt auf 3,1 m/s. Das war der eigentliche Grund für
   "Bots rennen 3 % statt 20 %", nicht dass die Regeln das Tempo festlegen. Behoben in `Round._walk`/`_move`.
2. **Die Tempo-Stufen passten nicht zu echten Spielern.** In deinen Replays sprintet niemand schneller als rund
   4,7 m/s; der Simulator hatte Sprint 5,6 und Rennen 4,5 m/s. Jetzt aus den Daten geeicht (4,6 / 3,9 / 2,8 / 1,7 / 1,1).
3. **Der Kill-Timer startete bei Rundenbeginn.** Der Bot zählte sich selbst nicht mit und glaubte deshalb ab
   Sekunde 0, gerade sei jemand gestorben. Das Bewegungsnetz bekam also dauerhaft "kurz nach einem Kill".
4. **Beim Halten liefen die Bots ständig quer durch den Raum** (alle paar Sekunden ein neuer Zufallsplatz, im
   Mittel 1 m/s). Menschen stehen in 45 % der Sekunden am Ort wirklich still.
5. **PPO rechnete mit der falschen Wahrscheinlichkeit.** Beim Sammeln wird 5 % zufällig gewählt, beim Lernen wurde
   das nicht berücksichtigt: seltene Optionen (Gewohnheit 3 %) galten sofort als "zu weit verändert" und wurden
   nicht mehr gelernt. Behoben (`ppo_update(..., explore=...)`).
6. **Jede Entscheidung bekam nur das Rundenergebnis gutgeschrieben**, zehn Bots und hunderte Entscheidungen für
   ein einziges Sieg/Niederlage. Jetzt GAE über die Entscheidungen eines Bots (`tactic.advantages`): es zählt,
   wie sich die geschätzte Siegchance bis zu den nächsten Entscheidungen verändert.

### Bewegungsnetz v2: stufenlos und in jeder Lage (`r6brain/motion.py`)

Daten: 51 eigene Runden aus 9 Matches, rund 48.000 Beispiele (Spieler mal Sekunde). Zwei Netze, zusammen
rund 25.000 Gewichte:

- **Tempo in m/s** (kein Klassen-Raster mehr), auch am Ort: steht der Spieler still oder bewegt er sich ein Stück?
- **Blick und Drehung**, abhängig vom gewählten Tempo (wer sprintet, schaut nach vorn; wer langsam seitlich
  geht, schaut weg).
- Neue Eingaben: Tempo der letzten drei Sekunden, ob man unterwegs ist, Abstand zum nächsten bekannten Gegner.

Die Regeln sagen jetzt nur noch, **wohin** es geht und wann es eilt (Plant decken, Defuse stoppen, Restzeit).
Tempo, Stehenbleiben, kleine Bewegungen am Ort (auch in welche Richtung relativ zum Blick) und der Blick beim
Laufen kommen vom Netz (`Action.speed_ms`, `Action.look`). Im Gefecht gelten weiter die Regeln, weil die
Replays keine Schüsse enthalten.

Kreuzvalidierung über ganze Matches (Fehler auf ungesehenen Matches, kleiner ist besser):

| | Netz | Markov-Kette | reine Häufigkeit |
|---|---|---|---|
| Tempo | **1,600** | 1,661 | 2,163 |
| Blick | **1,731** | 1,833 | 1,999 |
| Drehung | **1,233** | 1,435 | 1,628 |

Messung im Simulator (`python -m r6sim.humanlike --compare --rounds 160 --human replays/human`, Abstand der
Verteilungen zu den echten Runden, Jensen-Shannon, 0 = gleich):

| | Tempo gesamt | Tempo unterwegs | Tempo am Ort | Blick | Drehung | Mittel |
|---|---|---|---|---|---|---|
| main vor dieser Arbeit (80 Runden) | 0,075 | 0,109 | 0,043 | 0,045 | 0,002 | 0,055 |
| jetzt ohne Netz (nur Regeln) | 0,088 | 0,132 | 0,044 | 0,050 | 0,002 | 0,063 |
| **jetzt mit Bewegungsnetz** | **0,024** | **0,042** | **0,007** | **0,009** | 0,008 | **0,018** |
| zusammen mit dem neuen main (Zerstörung, Stillstehen), ohne Netz | 0,062 | 0,069 | 0,084 | 0,095 | 0,014 | 0,065 |
| **zusammen mit dem neuen main, mit Netz (51 Runden)** | **0,025** | **0,022** | **0,016** | **0,011** | 0,009 | **0,017** |

Der Abstand zu echten Runden ist also auf rund ein Drittel gefallen. Ehrlich, was noch nicht passt:

- Bots **rennen unterwegs in 11 % der Sekunden** (ab 3,5 m/s), Menschen in 23 %. Das Netz will öfter rennen, aber
  die Regeln unterbrechen Laufwege häufiger als Menschen (warten, lauschen, Gefechte), und nach jedem Stopp
  startet das Netz langsam.
- Bots **stehen in 42 % der Sekunden still**, Menschen in 28 %; unterwegs sind sie 34 % der Zeit, Menschen 45 %.
- Der Blick weicht im Mittel 59° von der Laufrichtung ab (Mensch 54°, mit dem Blick-Netz aus PR 18 waren es 78°).
- Die Messung vergleicht Verteilungen, nicht ob eine einzelne Bewegung taktisch sinnvoll ist.
- Mit Netz entscheidet das Netz, wann ein Bot am Ort still steht; die Rang-Regel dafür (gute Spieler stehen
  öfter still) gilt nur noch ohne Netz, weil die Replays keinen Rang enthalten.

### Wie viel hängt an jeder Entscheidung? (`python -m r6sim.impact`)

Neu: Eine Seite wählt bei einer Entscheidung **immer** dieselbe Option, alles andere bleibt. Der Abstand zwischen
bester und schlechtester Option ist die Obergrenze dessen, was Lernen dort holen kann (Diamond, 200 Runden je
Option, Messfehler rund ±10 Punkte beim Abstand):

| Entscheidung | Siegquote je Option | Abstand |
|---|---|---|
| Duell (Verteidiger) | annehmen 63 %, nachsetzen 40 %, Sichtlinie brechen 32 % | 31 |
| Duell (Angreifer) | annehmen 54 %, nachsetzen 44 %, brechen 30 % | 24 |
| Winkel halten oder swingen | halten 61 %, swingen 39 % | 23 |
| Verteidiger-Taktik | default 56 %, retake 54 %, stack 52 %, roam_heavy 43 % | 13 |
| Planten | warten 53 %, planten 45 %, jagen 42 % | 11 |
| Angriffs-Timing, Routen, Rückkehr der Roamer, Retake, Defuse | alle Optionen gleich | 0 bis 4 |

Das erklärt PR 18: Die neue Entscheidung "Route" und das Timing haben im Simulator **keinen messbaren Einfluss**
auf den Sieg, dort kann kein Verfahren etwas lernen. Echtes Signal gibt es bei Duellen, beim Halten und bei der
Verteidiger-Taktik.

### Taktik-Netz neu trainiert

28.800 Runden (75 Minuten, 4 Kerne) mit den Korrekturen oben. Je Rang 240 Testrunden, beide Seiten, gleiche Seeds:

| Rang | Netz gegen Regeln | PR 18 (alte Messung) |
|---|---|---|
| Copper | +2,7 pp | +0,4 |
| Silver | +0,8 pp | +1,7 |
| Gold | +3,5 pp | −1,2 |
| Diamond | +2,3 pp | +0,4 |
| Champion | +1,5 pp | −0,4 |
| Mittel | **+2,2 pp** | +0,2 |

Ehrlich: Das ist ein kleiner Gewinn an der Grenze der Messbarkeit (Messfehler im Mittel rund ±1,5 bis 2 pp),
aber in allen fünf Rängen im Plus. Das Netz hat gelernt, was die Einfluss-Messung zeigt (Winkel eher halten statt
swingen, weniger roam_heavy). Das alte lineare Modell kommt im selben Test auf +3,2 pp: Das größere Netz ist
also **nicht besser** als das kleine Modell. Der Abstand zu den Gewohnheiten (KL) liegt bei 0,025 statt 0,01.
"Immer das Duell annehmen" brächte laut Einfluss-Messung mehr, der Deckel (höchstens 2 Logits, mal Rationalität
des Rangs) hält die Bots aber absichtlich nahe an menschlichen Gewohnheiten.

### Scorecard

`python -m r6sim.bench --per-map --rounds 120` (gleiche Seeds):

| | Lagerhaus | Chalet | Summe |
|---|---|---|---|
| PR 18 (alter Simulator) | 42 von 47 | 36 von 47 | 78 von 94 |
| aktueller main ohne diese Arbeit (mit Zerstörung, Waffen, Stillstehen) | 33 von 47 | 40 von 47 | 73 von 94 |
| **jetzt (main plus diese Arbeit)** | 38 von 47 | 37 von 47 | **75 von 94** |

Ehrlich: 75 gegen 73 ist **kein messbarer Unterschied** (einzelne Werte schwanken bei 120 Runden um ±4,5 pp).
Die Scorecard misst Rundenstatistik, nicht Bewegung; die neue Bewegung hat sie also nicht verschlechtert, aber
auch nicht verbessert. Rundenlänge und erstes Gefecht passen in allen 16 Rang/Map-Kombinationen. Außerhalb:
Plant-Versuche bei Bronze bis Gold zu häufig, die Angriffs-Siegquote in 8 von 16 Kombinationen knapp daneben.
Nach dieser Messung kam noch das Sichtfeld (PR 25) dazu; damit sind Tests und Bewegungsmessung wiederholt
(Abstand 0,017 mit Netz, 0,060 ohne), die Scorecard nicht.
Das Taktik-Netz wurde vor dem Zusammenführen trainiert und gemessen; seine +2,2 pp gelten für den Simulator
ohne die neuen Mechaniken (Zerstörung, Waffenmodell) und sind dort noch nicht nachgemessen.

### Was als Nächstes am meisten bringt

1. **Mehr eigene Replays.** 51 Runden reichen für Tempo und Blick, nicht für Wege und Positionen: Dafür müsste
   man die Maps kennen (nur Chalet ist nachgebaut, davon gibt es 6 echte Runden). Jede Session auf Chalet hilft
   am meisten. Siege behält nur die letzten Matches, also regelmäßig `python -m r6data` laufen lassen.
2. **Wege und Positionen imitieren** (wo halten Menschen, welche Räume betreten sie wann), sobald genug
   Chalet-Runden da sind. Das wäre der Schritt weg von den Regel-Laufwegen.
3. **Regeln seltener unterbrechen lassen** (weniger Warten und Lauschen aus den Regeln, mehr aus dem Netz), damit
   das gelernte Tempo voll durchschlägt.
4. **Taktik dort lernen, wo Signal ist** (Duelle, Halten, Setup) mit feineren Merkmalen statt weiterer
   Entscheidungen ohne Einfluss; längeres Training über Nacht.

## Neu (8. Dezember 2026): Training auf dem neuen Simulator

Seit dem letzten Training kamen Sichtfeld, gespielte Vorbereitungsphase, Gadgets (Störsender, Strom, EMP, Fallen,
Wurfladung, Richtmine, Annäherungsmelder, Panzerkamera), das feine Kampfmodell und der Nahkampf dazu (PR 25 bis
30). Die alten Gewichte passten nicht mehr zum Simulator, und fünf neue Entscheidungen konnte das Taktik-Netz gar
nicht lernen, weil sein Vokabular sie nicht kannte.

### Was sich am Lernen geändert hat

- **Vokabular erweitert** (`r6brain/tactic.py`): neue Entscheidungen `face_sound` (auf ein Geräusch drehen),
  `aim` (Kopf oder Körper), `emp`, `c4` (Wurfladung werfen), `claymore` (Richtmine legen). Neue Einträge hängen
  hinten an; eine ältere Gewichtsdatei wird beim Laden verlustfrei übernommen (`_widen`: bekannte Spalten wandern
  an ihren Platz, neue starten bei 0). Bisher fiel das Netz bei jeder Vokabular-Änderung stillschweigend auf das
  lineare Modell zurück. Ein Test prüft jetzt, dass jede Entscheidung einer echten Runde im Vokabular steht.
- **Wie oft welche Entscheidung fällt** (je Runde, Gold und Champion): Geräusch 87, Swing 61, Zielpunkt 18,
  Duell 18, Rotieren 17, Route 14, Wurfladung 5, alles andere 5 oder seltener. Die beiden häufigsten stellen also
  rund zwei Drittel aller Lernbeispiele.

### Ergebnis

Lineares Modell: neu von null, 3.840 Runden (12 Minuten). Taktik-Netz: auf den alten Gewichten weitertrainiert,
18.700 neue Runden (55 Minuten, 4 Kerne, rund 5 Runden pro Sekunde; insgesamt 47.500). Die Cloud-Umgebung
startete nach 43 Minuten neu; der gespeicherte Stand wurde fortgesetzt, die Liga begann dabei ohne ältere
Schnappschüsse. Messung: gleicher Rang, gleiche Seeds, je Rang 160 Runden, Gewinn in Prozentpunkten Siegquote
gegen die reinen Regeln (Mittel aus Angriff und Verteidigung).

| Rang | Taktik-Netz | lineares Modell | Netz gegen lineares Modell |
|---|---|---|---|
| Copper | +0,9 | +2,2 | 51,2 % |
| Silver | +4,4 | +1,6 | 50,9 % |
| Gold | −2,2 | +1,9 | 54,7 % |
| Diamond | +1,9 | +1,6 | 50,0 % |
| Champion | +1,2 | −2,5 | 46,3 % |
| Mittel | **+1,2** | +1,0 | 50,6 % |

Ehrlich: **Das ist kein messbarer Gewinn.** Der Messfehler liegt im Mittel bei rund ±2 Punkten, je Rang bei rund
±4. Die neuen Gewichte passen zum Simulator und kennen alle Entscheidungen, aber die Bots spielen damit nicht
nachweisbar besser als mit den Rang-Regeln allein. Das deckt sich mit den früheren Läufen (+0,2 und +2,2) und mit
der Einfluss-Messung oben: Viel Signal steckt nur in wenigen Entscheidungen, und der Deckel (höchstens 2 Logits,
mal Rationalität des Rangs) hält die Bots absichtlich nahe an menschlichen Gewohnheiten. Der Abstand zu den
Gewohnheiten (KL) stieg im Training von 0,016 auf 0,039; das Netz verschiebt also etwas, nur zahlt es sich nicht
messbar aus.

### Scorecard und Entscheidung: das neue Netz wird nicht übernommen

`python -m r6sim.bench --per-map` auf demselben Simulator (main nach PR 30):

| | Lagerhaus | Chalet | Summe |
|---|---|---|---|
| bisheriges Taktik-Netz (28.800 Runden, vor den neuen Mechaniken trainiert) | 36 von 47 | 38 von 47 | **74 von 94** |
| neu trainiertes Taktik-Netz (47.500 Runden) | 37 von 47 | 33 von 47 | 70 von 94 |

Das neue Netz gewinnt nicht messbar öfter, entfernt die Bots aber von den Zielwerten echter Spieler. Was es
gelernt hat (mittlere Wahl bei voller Rationalität, Gold und Diamond, in Klammern die Gewohnheit aus den Regeln):
Angreifer rushen in 47 % der Runden (23 %), Verteidiger stacken in 54 % (18 %), gezielt wird in 31 % der
Duelle auf den Kopf (41 %), die Wurfladung fliegt doppelt so oft. Folgen in der Scorecard: Das erste Gefecht
kommt früher (Gold Lagerhaus nach 37 s statt 51 s), Runden sind in fünf Rang/Map-Kombinationen der mittleren
Ränge zu kurz (vorher in einer), der Headshot-Anteil liegt von Platin bis Champion in sechs von acht
Kombinationen unter dem Band (vorher in zwei), und auf Chalet gewinnt der Angriff von Gold bis Diamond nur noch
34 bis 39 % (vorher 39 bis 48 %; Rush läuft in den Stack). Besser wurde nur die Angriffs-Siegquote im Lagerhaus
(7 statt 3 von 8 im Band). Vier Punkte Unterschied in der Summe liegen für sich genommen im Rauschen der
Scorecard; die Verschiebungen bei Headshots, Rundenlänge und erstem Gefecht sind aber systematisch und gehen in
die falsche Richtung.

Deshalb bleibt **das bisherige Netz aktiv**. Es wird beim Laden auf das neue Vokabular umgesetzt und spielt die
fünf neuen Entscheidungen nach der Gewohnheit des Rangs. Geprüft: Mit dem neuen Code und dem bisherigen Netz
verlaufen Runden Ereignis für Ereignis identisch zu main, die 74 von 94 gelten also weiter. Übernommen wird nur
das neue lineare Modell (`policy_weights.json`); es ist Ersatz, falls keine Netz-Datei da ist, und Gegner in der
Liga, im normalen Spiel also nicht aktiv. Das nicht übernommene Netz liegt zum Nachsehen in den Projektdateien
(`r6ai-training-2026-12-08/`), nicht im Repository.

### Was daraus folgt

1. **Mehr Training derselben Art bringt voraussichtlich nichts.** Drei Läufe mit 28.800, 38.000 und 47.500
   Runden landen alle im Messfehler.
2. **Nur auf Sieg zu lernen zieht die Bots von menschlichem Verhalten weg.** Self-Play findet Moden (Rush gegen
   Stack), die sich gegenseitig jagen, statt besser zu werden. Wer weiter per Self-Play lernen will, braucht
   eine stärkere Bindung an die Gewohnheit (höheres `l2_shift` oder kleinerer Deckel) und sollte Entscheidungen,
   an denen eine geeichte Statistik hängt (Zielpunkt und Headshot-Anteil, Taktik und Rundenlänge), ganz vom
   Lernen ausnehmen. Die Scorecard gehört dann als Abbruchkriterium ins Training, nicht erst dahinter.
3. **Aussichtsreicher** sind Imitation aus echten Runden für Wege, Positionen und Taktikwahl, sobald mehr eigene
   Replays da sind, und ein Lernziel, das näher am Geschehen liegt als Sieg oder Niederlage der Runde (gewonnene
   Duelle, verhinderter Plant). Die sehr häufige Geräusch-Entscheidung sollte im Training geringer zählen.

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
