# Echtes R6-Spielerverhalten nach Rang: Recherche und Bot-Parameter

Stand: 2026-12-03. Zweck: Grundlage, damit `r6brain` sich wie echte Spieler eines Rangs verhält
(keine Bots, die herumstehen oder ohne Grund durch Wände schießen).

**Kennzeichnung jeder Aussage:**
- **[B] belegt**: steht so in einer genannten Quelle (offiziell, Studie oder Datensatz).
- **[P] plausibel**: Guides, Pro-/Coach-Aussagen, Community-Konsens; keine harten Daten.
- **[S] geschätzt**: eigene Ableitung für den Simulator, muss kalibriert werden.

Wichtige Lücke vorweg: Es gibt **keine öffentlichen, belastbaren Aggregate pro Rang** für K/D,
Headshot-Quote, Plant-Rate, Rundenlänge oder Entry-Erfolg. Ubisoft hat 2017 Rohdaten mit Feldern
wie `endRoundReason`, `roundDuration`, `skillRank` veröffentlicht [B, Quelle 3], aber die
Zahlen daraus stehen nur in Grafiken. Alle Rang-Kurven unten sind deshalb [S], aber an belegten
Ankern festgemacht.

---

## 1. Harte Spielregeln (für den Simulator, nicht rangabhängig)

| Regel | Wert | Status |
|---|---|---|
| Vorbereitungsphase | 45 s | [B] Q4, Q10, Q11 |
| Aktionsphase Ranked | 3:00 (Quick Match 2:45) | [B] Q4, Q10 (eine ältere Quelle nennt 3:30, Q11; die neueren Quellen gehen vor) |
| Defuser legen / entschärfen | je 7 s (seit Y4S3, vorher 5 s) | [B] Q12 |
| Defuser-Countdown nach Plant | 45 s | [B] Q4 |
| Drohnen je Angreifer | 2 (Twitch, Flores mehr); Prep-Drohne, die überlebt, ist in der Aktion weiter nutzbar | [B] Q10 |
| Verteidiger außerhalb des Gebäudes | nach 2 s für Angreifer markiert | [B] Q11 |
| Durchschuss | alles außer Metall/Beton/Verstärkung ist durchschießbar, auch Möbel | [B] Q8 |
| Schaden durch Wand | 30–50 % weniger | [P] Q9 (ohne Beleg) |
| Gliedmaßen-Durchschuss | Arm/Hand ohne Durchschuss 75 % Schaden; voller Durchschuss trifft Dahinterstehenden mit −30 % | [B] Q8 |
| Kopftreffer | ein Treffer tötet | [B] Q7 |
| Ranked-Match | erster mit 4 Runden, bei 3:3 Verlängerung bis 5 | [B] Q11 |

---

## 2. Wer spielt wo: Rangverteilung

R6 Tracker, PC, alle Regionen, November 2026 [B, Q1]:

| Copper | Bronze | Silver | Gold | Platinum | Emerald | Diamond | Champion |
|---|---|---|---|---|---|---|---|
| 5,7 % | 14,5 % | 21,7 % | 26,3 % | 21,2 % | 8,0 % | 2,0 % | 0,7 % |

Durchschnittsspieler: Gold 3–4. (Ubisofts eigene Zahl von Nov. 2025 war deutlich tiefer:
Durchschnitt Bronze 1, nur Spieler mit 10+ Matches [B, Q1]. Ubisofts Y10S4-Grafik aus den
Y11S1 Designer's Notes, PC: Copper 26,9 %, Bronze 29,6 %, Silver 18,2 %, Gold 11,0 %, Platinum 7,0 %,
Emerald 5,0 %, Diamond 2,0 %, Champion 0,4 % [B, Q24]. Tracker-Daten zählen nur Spieler, die dort
nachgeschaut werden, und sind deshalb nach oben verschoben.)

**Zu R6 Tracker & Co.:** Diese Seiten zeigen einzelne Profile und Bestenlisten, aber keine
Durchschnittswerte pro Rang (geprüft: r6.tracker.network, r6tracker.org, siegeradar.com,
seigetracker.com). Einziger zusätzlicher Anker: Median-K/D der Top 100 lag am 19.10.2026 bei
1,43 (PC) und 1,34 (Konsole) [B, Q24]. Pro-Rang-Mittelwerte selbst zu erzeugen hieße, massenhaft
Einzelprofile abzurufen; das ist ausgeschlossen (Nutzungsbedingungen, Datenschutz, docs/DATEN.md).

**Für den Simulator:** Wenn zufällige Lobbys erzeugt werden, nach dieser Verteilung ziehen.
Gold ist der „Normalfall“, gegen den man Verhalten zuerst glaubwürdig macht.

---

## 3. Statistiken pro Rang und was man damit kalibriert

### 3.1 K/D ist kein guter Rang-Unterscheider
Weil Matchmaking Gleichstarke zusammenbringt, liegt die K/D **in jedem Rang im Mittel bei ~1,0**
[P, Q5: „average around 1.0“, Climber 1,2–1,3, Champion/Pro 1,5–1,6 über tausende Runden].
Eine Tabelle „Copper 0,6, Champion 1,6“ wäre also falsch.

**Kalibrierziel stattdessen:** gleicher Rang gegen gleichen Rang ≈ K/D 1,0 und ~50 % Winrate;
ein Spieler, der eine Stufe über seiner Lobby liegt, ≈ K/D 1,2–1,3; zwei bis drei Ränge
darüber ≈ 1,5+. Das passt zu dem, was `Match.play()` schon misst (docs/DATEN.md).

### 3.2 Angriff vs. Verteidigung
Ubisoft hat mehrfach berichtet, dass das Angriffs-/Verteidigungsverhältnis je Saison schwankt
und je Site gemessen wird („Win Delta“) [B, Q2, Q3]. Feste Zahlen dazu sind nicht öffentlich.
**Ziel [S]:** 45–55 % Angriffs-Winrate bei gleichem Rang, auf Low-Elo eher Verteidigervorteil
(Angreifer laufen unvorbereitet rein), auf High-Elo näher an 50 %.

### 3.3 Kills pro Runde, Gadget-Nutzung
- Verteidiger liegen bei ~0,74–0,8+ Kills pro Runde (Frost 0,74; Jäger, Pulse, Bandit > 0,8;
  ranked 2017) [B, Q2].
- Fuze setzte vor dem Buff im Schnitt „unter 2“ von 3 Cluster Charges pro Runde ein [B, Q3].
  → Echte Spieler **nutzen ihr Gadget nicht vollständig**; Bots sollten das auch nicht tun.
- Oryx: in 17–22 % der Runden wurde der Dash gar nicht benutzt [B, Q3].
- Top-Spieler vs. Casual: Gadget-Effizienz-Unterschiede liegen oft nur bei ein paar Prozentpunkten
  [B, Q3]. Der große Rang-Unterschied steckt also eher in **Entscheidungen und Timing** als im
  Gadget selbst.

### 3.4 Headshot-Anteil der Kills
Kein öffentliches Aggregat pro Rang. Erfahrungswert aus Profilen/Community: niedrige Ränge
unter 40 %, hohe 50–60 % [P/S]. Der Simulator liefert heute 35 % (Copper) und 60 % (Champion);
das passt als Ziel.

### 3.5 Rundenlänge (Rückrechnung)
Direkte Messwerte zur Rundenlänge sind nicht öffentlich. Rückrechnung aus belegten Eckdaten:
- Ranked-Match dauert 15–30 min, meist 4–9 Runden [P, Q25: siege.gg, ohne Datenquelle].
- Pro Runde fallen außerhalb der Aktion an: 45 s Prep [B, Q4] plus Operator-Auswahl und
  Rundenende/Übergang, zusammen grob 30–45 s [S].
- Typisch ~22 min bei ~7 Runden ≈ 3:10 pro Runde gesamt → **Aktionsphase im Mittel ≈ 1:40–2:00** [S].

Daraus Zielwerte für den Simulator [S] (Aktionsphase, Median):

| Copper | Bronze | Silver | Gold | Plat | Emerald | Diamond | Champion |
|---|---|---|---|---|---|---|---|
| 80 s | 90 s | 95 s | 105 s | 115 s | 120 s | 130 s | 135 s |

Begründung der Steigung: niedrige Ränge suchen das Gefecht früh und Runden enden schnell durch
Elimination; hohe Ränge drohnen, verzögern (Roamer 45–90 s, Q13) und spielen bis zur Endphase
(Plant meist in der letzten Minute) [P, Q13, Q16]. Anteil Runden bis Zeitablauf oder mit Plant in
der letzten Minute steigt mit dem Rang. Erster Kill im Mittel etwa 25–45 s (niedrig) bis 50–80 s
(hoch) nach Aktionsstart [S, passt zur Tabelle in Abschnitt 8].

**Folgerung:** Ein Simulator-Median von ~60 s ist rund **halb so lang** wie echt. Hebel: erstes
Gefecht später (Abschnitt 8), Roamer verzögern länger, Angreifer clearen Außenbereich und drohnen
vor jedem Raum, Plant-Execute erst ab ~1:00 Restzeit.

---

## 4. Rundenablauf: Entscheidungen mit Timing

Rundenphasen aus Community-/Coach-Sicht [P, Q14, Q16]:
- **Früh (3:00–2:00):** Info sammeln, Roamer finden, Raum nehmen.
- **Mitte (2:00–0:50):** Druck aufbauen, Plant vorbereiten, Rotationen erzwingen.
- **Spät (0:50–0:00):** zusammenziehen und umwandeln (Plant oder Elimination).

Champion-Zitat zur größten Rang-Lücke: „Emerald und darunter spielen, als hätten sie
1 Minute Timer statt 3“ [P, Q16]. Plat-Zitat: „Gold versteckt den Körper schlecht und
quick-peekt nicht, Plat schon“ [P, Q16]. „Plat zielt nicht besser, weiß aber, worauf und wann“ [P, Q16].

### 4.1 Angriff

| Entscheidung | Verhalten hoher Rang | Verhalten niedriger Rang | Status |
|---|---|---|---|
| Prep-Drohne | Drohne so parken, dass sie die ganze Runde Info gibt; Prep nicht verschwenden | Drohne rumfahren, früh verlieren oder gar nicht drohnen | [P] Q10 |
| Vor dem Betreten | Raum/Ecken vorher drohnen; gelbe statt rote Pings, damit der Gegner nicht gewarnt wird | Raum ohne Info betreten („entry with no info“) | [P] Q10, Q16 |
| Erste Aktion | Roamer jagen/abschneiden, Außenbereich sichern, Flanke decken | sofort Richtung Site | [P] Q15 |
| Tempo | geduldig, erste 1:30 kein unnötiges Gefecht | erstes Gefecht in den ersten 20–40 s | [P] Q16 / [S] |
| Execute | „Raum nehmen → kurz stabilisieren → mit Info weiter“; schneller, wenn Gegner zwei Bedrohungen gleichzeitig beantworten muss | einzeln nacheinander rein, kein Trade | [P] Q14 |
| Plant | erst wenn Site gecleared oder 2+ Mitspieler den Planter decken; meist in der letzten Minute | Plant oft vergessen, Runde endet durch Elimination oder Zeit | [P] Q14 / [S] |
| Plant-Ort | „offen“ wenn Überzahl, „sicher“ (schwer zu verweigern) bei Unterzahl | erster erreichbarer Platz | [P] Q17 (Valorant-Guide, übertragbar) |
| Post-Plant | Kreuzfeuer auf den Defuser, nicht auf einen Winkel stapeln, ein Spieler für die Flanke; in den ersten ~5 s nach Plant kein Solo-Swing | jagen, Defuser ignorieren | [P] Q17 |
| Defuser verweigern | auf den Entschärfer schießen, sobald er anfängt (7 s Fenster); bei Unterzahl Defuse-Denial mit Gadget/Wandschuss | Zeit läuft aus, niemand schaut auf den Defuser | [B] Q12 (7 s) / [P] Q17 |

### 4.2 Verteidigung

| Entscheidung | Verhalten hoher Rang | Verhalten niedriger Rang | Status |
|---|---|---|---|
| Rollen | mind. 1 Anker, der in den letzten 30–40 s am stärksten ist; Roamer verzögern | alle gehen roamen oder alle sitzen auf der Site | [P] Q18 |
| Roaming | flach roamen (Übergänge, Treppen), immer **2 Fluchtwege**, sofort umpositionieren, wenn entdeckt | tief roamen, nach Entdeckung stehen bleiben, sterben | [P] Q13 |
| Roam-Erfolg | 40–90 s Angreiferzeit verbrennen; 45–60 s Verzögerung + überleben reicht | – | [P] Q13 |
| Roamer-Rückkehr | Rückweg bis spätestens ~1:00 Restzeit, früher wenn Site zusammenbricht | nie zurück | [P] Q13, Q18 |
| Winkel | 1 bedrohte Linie = sicher, 2 = mit Deckung ok, 3+ = umpositionieren | offen in der Raummitte stehen | [P] Q14 |
| Kreuzfeuer | zwei Verteidiger, nicht von einer Tür aus beide sichtbar | „Hero-Angles“ allein | [P] Q14, Q18 |
| Kameras | kurz checken → entscheiden → zurück zum Winkel; alle 20–30 s | auf Kamera kleben, während Gegner reinläuft | [P] Q18, Q19 |
| Rotation | rotieren bei bestätigtem Commit (mehrere Gegner + Gadgets), nicht bei einem Schritt; eher zu früh als zu spät | zu spät, einzeln | [P] Q14, Q17, Q18 |
| Endphase | „20 Sekunden, lass sie kommen“: nicht rausswingen | zu früh rausswingen | [P] Q18 |
| Retake | gemeinsam, Ankunft max. ~3 s auseinander, Countdown; erst nahe Gefahr, dann Defuser-Bereich | einer nach dem anderen | [P] Q17 |

---

## 5. Bewegung und Gefecht

| Thema | Regel | Status |
|---|---|---|
| Lean | im Zielen jederzeit in jeder Haltung möglich, auch liegend; Zweck: Körper reduzieren, Kopf bleibt Risiko | [B] Q7 |
| Crouch-/Lean-Spam | Spieler spammen Ducken/Lehnen im Gefecht, um den Kopf schwer treffbar zu machen; Ubisoft hat das als Problem bestätigt | [B] Q6 |
| Quick-/Jiggle-Peek | ab Plat üblich, Gold zeigt den Körper lang | [P] Q16 |
| Erstes Swingen | „wenn du sicher bist, dass jemand um die Ecke ist, swing zuerst“ (Diamond-Rat) | [P] Q16 |
| Prone | selten; v. a. Verteidiger für Off-Angles / Unterwinkel durch Löcher, eher mittlere bis hohe Ränge | [S] |
| Wallbang / Prefire | nur auf **weiche** Wände, und nur mit Info: Drohnen-Ping, Live-Reveal, Gadget-Markierung oder Geräusch; Kopfhöhe ~1,5 m | [P] Q9 |
| Stillstand | Halten ist ok, aber mit Fadenkreuz auf der erwarteten Tür/Linie; ohne Ziel stehen ist kein menschliches Verhalten | [P] Q14 |

### Reaktionszeiten

| Wert | Quelle |
|---|---|
| Human-Benchmark-Median 273 ms (Mittel 284 ms, 81 Mio. Klicks) | [B] Q20 |
| Literatur-Bänder: Nicht-Gamer 350, durchschnittlicher Gamer 300, guter 250, Elite 150–200 ms | [B] Q21 (Tabelle aus Literatur) |
| Eigene Studie: niedrig ~350 ms, hoch ~325 ms (Unterschied klein, nicht signifikant) | [B] Q21 |
| Zweite Wahlmöglichkeit +~50 % Reaktionszeit, drei Optionen ≈ doppelt | [B] Q21 |
| Sensomotorische Verzögerung 150–200 ms (~40 ms Wahrnehmung, ~100 ms Motorik) | [B] Q22 |
| Aim-Trainer-Median (Ziel finden + klicken) 400 ms | [B] Q20 |

**Folgerung:** Reine Reaktion unterscheidet Ränge kaum (~25–60 ms). Der Unterschied entsteht
durch **Vorzielen (Crosshair-Placement)** und **Erwartung**: wer den Winkel schon hält, spart
Zielweg und Entscheidungszeit. Das passt zu `crosshair` und `expected` in `human.py`.

---

## 6. Kommunikation

| Regel | Status |
|---|---|
| Kurze Calls: „Twitch und Ash im Keller“, „Bandit-Kabel zerstört“ | [P] Q23 |
| Bestätigt vs. vermutet trennen | [P] Q19 |
| Während des Entries still sein | [P] Q19 |
| Tote Spieler geben weiter Info (Kameras, Zuschauen) | [P] Q19 |
| Info nach ~30 s neu rufen, wenn der Gegner noch dort ist | [P] Q23 |
| Information soll die nächste Aktion ändern | [P] Q17 |

---

## 7. Typische Fehler nach Rang (für bewusst eingebaute Schwächen)

| Rang | typische Fehler | Status |
|---|---|---|
| Copper–Bronze | ohne Drohne rein, kein Plant-Plan, Gefecht sofort suchen, Gadget nicht oder falsch, auf Kamera kleben, alle roamen, Roamer kommt nie zurück, sprayen auf Geräusch | [P] Q16 / [S] |
| Silver–Gold | Entry ohne Info, Lurken ohne Zweck, Gadget zu spät, Flanken jagen statt Kreuzfeuer halten, Körper beim Peek zu lange sichtbar, zu frühes Rausswingen | [P] Q16 |
| Platinum–Emerald | spielt zu schnell („1-Minuten-Timer“), Kreuzfeuer/Refrag selten, Rotationen spät | [P] Q16 |
| Diamond–Champion | wenig Fehler; Risiko durch Übermut (Hero-Peeks), aber Trades, Timing, Defuse-Denial sitzen | [P] Q14, Q18 / [S] |

---

## 8. Parameter-Vorschlag pro Rang für `r6brain`

Bestehende Felder (`profiles.py`) mit Vorschlag; neue Felder sind mit **neu** markiert.
Werte zwischen Copper und Champion; der Bot-Thread interpoliert wie bisher.

| Feld | Copper | Bronze | Silver | Gold | Plat | Emerald | Diamond | Champion | Basis |
|---|---|---|---|---|---|---|---|---|---|
| `reaction_ms` (Median, unerwartet) | 360 | 345 | 330 | 310 | 290 | 270 | 250 | 230 | [B] Q20–22 Bänder, [S] Verteilung |
| Choice-Malus (2 Optionen / 3+) **neu** | ×1,5 / ×2,0 | | | | | | | ×1,3 / ×1,6 | [B] Q21, [S] Skalierung |
| Erstes Gefecht Angriff, Sekunden nach Aktionsstart **neu** | 20 | 25 | 30 | 40 | 55 | 65 | 80 | 90 | [P] Q16, [S] |
| Prep-Drohne sinnvoll geparkt (Anteil) **neu** | 0,15 | 0,25 | 0,35 | 0,45 | 0,6 | 0,7 | 0,8 | 0,9 | [P] Q10, [S] |
| Raum vor Betreten gedrohnt (Anteil) **neu** | 0,1 | 0,15 | 0,25 | 0,35 | 0,5 | 0,6 | 0,7 | 0,8 | [P] Q10, Q16, [S] |
| Plant-Versuch, wenn möglich (Anteil Runden) **neu** | 0,2 | 0,25 | 0,3 | 0,4 | 0,5 | 0,55 | 0,65 | 0,75 | [S] |
| Plant nur mit Deckung ≥ 1 Mitspieler **neu** | 0,1 | 0,2 | 0,3 | 0,4 | 0,6 | 0,7 | 0,8 | 0,9 | [P] Q17, [S] |
| Defuse-Denial priorisiert **neu** | 0,2 | 0,3 | 0,4 | 0,5 | 0,65 | 0,75 | 0,85 | 0,95 | [P] Q17, [S] |
| `roam_return_s` (Restzeit) | 15 | 25 | 35 | 45 | 55 | 60 | 60 | 65 | [P] Q13 (~1:00) |
| Roamer überhaupt zurück (Anteil) **neu** | 0,3 | 0,4 | 0,5 | 0,6 | 0,7 | 0,8 | 0,85 | 0,9 | [S] |
| Rotation erst bei bestätigtem Commit (Gegner gesehen ≥ 2) **neu** | 0,2 | 0,3 | 0,4 | 0,5 | 0,6 | 0,7 | 0,8 | 0,9 | [P] Q17, Q18 |
| `rotation_delay_s` | 16 | 14 | 12 | 10 | 8 | 6 | 5 | 4 | wie bisher, [S] |
| Kamera-Check-Intervall s **neu** | 60 | 50 | 45 | 40 | 35 | 30 | 25 | 20 | [P] Q18 (20–30 s) |
| Endphase nicht rausswingen (letzte 20 s) **neu** | 0,2 | 0,3 | 0,35 | 0,45 | 0,6 | 0,7 | 0,8 | 0,9 | [P] Q18 |
| Retake-Gruppierung max. Abstand s **neu** | 10 | 9 | 8 | 6 | 5 | 4 | 3 | 3 | [P] Q17 (~3 s) |
| Trade-Fenster s **neu** | 3,5 | 3,0 | 2,8 | 2,4 | 2,0 | 1,8 | 1,5 | 1,2 | [P] Q17 (1–2 s ideal) |
| Quick-/Jiggle-Peek statt Lang-Peek **neu** | 0,05 | 0,1 | 0,15 | 0,25 | 0,5 | 0,6 | 0,75 | 0,85 | [P] Q16 |
| Crouch-/Lean-Spam im Duell **neu** | 0,05 | 0,1 | 0,2 | 0,3 | 0,4 | 0,45 | 0,5 | 0,5 | [B] Q6, [S] Anteile |
| Wallbang nur mit Info ≤ 3 s alt **neu** | Regel gilt immer | | | | | | | | [P] Q9 |
| Wallbang-Neigung, wenn Info vorhanden **neu** | 0,05 | 0,08 | 0,12 | 0,2 | 0,3 | 0,4 | 0,5 | 0,6 | [S] |
| Gadget-Einsatzquote **neu** | 0,35 | 0,45 | 0,5 | 0,55 | 0,6 | 0,65 | 0,7 | 0,75 | [B] Q3 (Fuze < 2/3), [S] |
| `callout_rate` | 0,2 | 0,3 | 0,4 | 0,5 | 0,65 | 0,75 | 0,85 | 0,92 | wie bisher |
| Headshot-Anteil der Kills (Kalibrierziel) | 0,33 | 0,37 | 0,41 | 0,45 | 0,49 | 0,53 | 0,56 | 0,60 | [P/S] |

### Harte Verhaltensregeln (rangunabhängig, gegen „steht rum“ und „schießt durch Wände“)
1. **Kein Schuss ohne Grund:** Schießen nur bei Sichtlinie, oder durch weiche Wand mit Info
   (eigener/team Ping, Drohne, Gadget-Reveal, Geräusch) die höchstens ~3 s alt ist. Nie durch
   Metall/Beton/Verstärkung [B Q8, P Q9].
2. **Stehen nur mit Zweck:** Ein Bot darf stillstehen, wenn er einen Winkel auf eine erwartete
   Tür/Linie hält, eine Kamera/Drohne bedient, plantet/entschärft oder auf einen Trade-Partner
   wartet. Sonst spätestens nach 2–6 s eine Aktion (Position wechseln, Winkel ändern, drohnen).
   Mikrobewegung (kleiner Strafe/Lean-Wechsel) alle 2–6 s beim Halten [S].
3. **Roamer mit zwei Fluchtwegen**, nach Entdeckung sofort umsetzen [P Q13].
4. **Angreifer betreten keinen Raum ohne Info**, außer Zeitdruck (< 0:50) oder Rang-Fehlerquote
   oben greift [P Q10, Q16].
5. **Plant-Pflicht in der Endphase:** Ab ~0:45 Restzeit priorisiert der Defuser-Träger den Plant,
   wenn er lebt [P Q16; Timer B].
6. **Nach Plant:** Angreifer gehen in Kreuzfeuer auf den Defuser, nicht jagen; Verteidiger
   retaken gemeinsam [P Q17].

---

## 9. Was fehlt und wie man es schließt
- Echte Rang-Aggregate zu Plant-Rate, Rundenlänge, Entry-Erfolg: **nicht öffentlich**. Beste
  Quelle bleiben eigene Replays (r6-dissect), siehe docs/DATEN.md.
- Kalibrier-Reihenfolge [S]: (1) Gold vs. Gold auf 50 % / K/D 1,0; (2) Rang-Abstand über
  K/D-Bänder aus 3.1; (3) Headshot-Anteil; (4) Plant-Rate und Rundenlänge als Plausibilitäts-Check
  (hohe Ränge: längere Runden, mehr Plants).

---

## Quellen
- Q1 Rangverteilung (R6 Tracker Nov. 2026, Ubisoft Nov. 2025): https://esportstales.com/rainbow-six-siege/seasonal-rank-distribution-and-percentage-of-players
- Q2 Ubisoft Data Peek, Win Rates/Operatoren (2017): https://www.ubisoft.com/en-us/game/rainbow-six/siege/news-updates/7CPV8zY5aVur3RgQKhqIZj/blackbeard-op-analyzing-win-rates-of-operators-and-impact-of-balancing
- Q3 Ubisoft Data Peek, Datenfelder (2017): https://www.ubisoft.com/en-us/game/rainbow-six/siege/news-updates/2fQ8bGRr6SlS7B4u5jpVt1/introduction-to-the-data-peek-velvet-shell-statistics ; Y5S2.3 Designer's Notes (Top vs. Casual): https://www.ubisoft.com/en-us/game/rainbow-six/siege/news-updates/2RwInbeBeHq6BT4LkWywha/y5s23-designers-notes
- Q4 Rundentimer, Map Control: https://guildorder.com/games/r6/wiki/map-control-and-callouts
- Q5 K/D-Bänder (ohne Quellenangabe): https://kd-calculator.com/games/r6-siege-kd-calculator/ ; https://seigetracker.com/r6-kd-ratio-explained/
- Q6 Crouch-/Lean-Spam: https://www.pcgamer.com/ubisoft-targets-rainbow-six-sieges-crouch-and-lean-spam-for-future-fix
- Q7 Ubisoft „Cover and Lean“: https://www.ubisoft.com/en-us/game/rainbow-six/siege/news-updates/4MERFPCTtVYWfVgtrZX6iu/behind-the-wall-series-cover-and-lean
- Q8 Durchschuss: https://rainbowsix.fandom.com/wiki/Bullet_Penetration
- Q9 Wallbang-Meta: https://siege.gg/news/the-wallbang-meta-mastering-common-pre-fire-spots-in-the-2026-map-pool
- Q10 Drohnen und Angriff: https://siege.gg/news/how-to-drone-in-rainbow-six-siege ; https://siege.gg/news/how-to-attack-in-rainbow-six-siege
- Q11 Einführung, Matchregeln: https://siege.gg/news/1199-an-introduction-to-rainbow-six-siege
- Q12 Defuse 5→7 s: https://www.ubisoft.com/en-us/game/rainbow-six/siege/news-updates/2kDV7ML3jnzN21IqIK96rQ/preseason-designers-notes-y4s3
- Q13 Roaming: https://boostroom.com/blog/rainbow-six-siege-roaming-guide-how-to-waste-time-and-survive ; https://exputer.com/guides/rainbow-six-siege-how-to-play-roamers/
- Q14 Winkel, Rotation, Timing: https://boostroom.com/blog/r6s-advanced-tips-angles-rotations-timing-and-game-sense
- Q15 Anker: https://boostroom.com/blog/r6s-anchoring-guide-how-to-hold-objective-better
- Q16 r/SiegeAcademy „How to hit Plat“ (Community-Meinungen): https://reddit.birdcat.cafe/r/SiegeAcademy/comments/1kzlrla/how_to_hit_plat
- Q17 Post-Plant und Retake (Valorant-Guides; nur Prinzipien übernommen, keine Valorant-Zeiten): https://boostroom.com/blog/post-plant-guide-best-positioning-timing-and-utility-to-secure-the-round ; https://boostroom.com/blog/retake-guide-how-to-re-take-sites-with-teamplay-even-in-solo-queue
- Q18 Verteidiger-Guide: https://boostroom.com/blog/r6s-defender-guide-how-to-hold-sites-like-a-better-player
- Q19 Kommunikation: https://guildorder.com/games/r6/wiki/communication-and-intel-discipline
- Q20 Reaktionszeit Human Benchmark: https://insider-gaming.com/what-is-reaction-time-and-does-it-make-you-better-at-cs2-or-valorant/
- Q21 Reaktionszeit-Studie (Jiang, Kundu, Claypool, CHI PLAY '20): https://web.cs.wpi.edu/~claypool/papers/reaction-time/paper.pdf
- Q22 NVIDIA Latenz/FPS-Aufgaben (SIGGRAPH Asia '19): https://research.nvidia.com/sites/default/files/pubs/2019-11_Latency-of-30/FPS_Tasks_sa2019_AuthorVersion.pdf
- Q24 Ubisoft-Rangverteilung Y10S4 und Top-100-K/D: https://siegeradar.com/guides/r6-rank-distribution
- Q25 Match- und Rundenlänge: https://siege.gg/news/3265-how-long-does-a-rainbow-six-siege-game-last
- Q23 Kommunikation (Dignitas, 2019): https://dignitas.gg/articles/communication-tips-in-rainbow-six-siege

Hinweis: BoostRoom verkauft Boosting/Coaching; deren Zeitangaben sind Faustregeln, keine Messwerte.
