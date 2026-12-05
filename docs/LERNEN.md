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

- **Kein tiefes Reinforcement Learning.** Es ist ein kleines lineares Modell über Entscheidungen,
  die die Regeln vorgeben. Die Bots erfinden keine neuen Taktiken; sie lernen, vorhandene Optionen
  zur richtigen Zeit zu wählen.
- **Self-Play optimiert Siege im Simulator, nicht Menschlichkeit.** Menschlich bleibt es durch den
  Prior und die Grenzen. Ob es menschlich *aussieht*, zeigen die Scorecard und das Zuschauen im
  Dashboard, nicht die Siegquote.
- **Die Zielwerte sind überwiegend Schätzungen**, weil es pro Rang keine öffentlichen Aggregate gibt.
- **Zwei Maps.** Die Merkmale sind map-unabhängig, getestet ist die Übertragung auf neue Maps nicht.
- Bekannte Abweichungen: Hohe Ränge warten lange am Spawn, bevor sie ins Gebäude gehen (echte
  Teams nehmen früher Map Control), und geplantet wird in zu wenigen Runden, weil die meisten Runden
  vorher durch Eliminierung enden.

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
