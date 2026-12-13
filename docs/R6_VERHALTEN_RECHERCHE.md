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

## 10. Messung an eigenen Replays: so spielen Menschen wirklich (Stand 08.12.2026)

Quelle: 73 eigene Runden aus 13 Matches (rund 68.000 Spielersekunden, 525 Kills, davon 481 auswertbar),
Position und Blickrichtung mit 5 Bildern pro Sekunde. Alles in der Spalte „Menschen“ ist **[B] gemessen**, aber
mit Grenzen: ein Rangbereich (die Lobbys des Nutzers), kein Rang in den Daten, keine Schüsse, kein Lehnen, keine
Haltung, kein Blick nach oben oder unten, Karten unbekannt. Die Bot-Spalten stammen aus Simulator-Runden auf
Lagerhaus und Chalet, alle Ränge gemischt: „vorher“ = `main` mit Fadenkreuz-Umbau (PR 33, 80 Runden), „jetzt“ =
nach dem Umbau aus 10.2 (240 Runden). Entfernungen hängen von der Karte ab und sind nur grob vergleichbar.

Nachmessen: `python -m r6data.behavior replays/human` (Menschen, mit `--save` als Referenz
`r6data/behavior_human.json`) und `python -m r6sim.humanlike --detail` (Bots daneben).

### 10.1 Kennzahlen

| Messgröße | Menschen | Bots vorher | Bots jetzt |
|---|---|---|---|
| Angreifer erste 30 s: rennt | 28.8 % | 2.5 % | 7.9 % |
| Angreifer erste 30 s: steht | 29.3 % | 71.0 % | 62.9 % |
| rennt (ab 3,8 m/s), Angriff | 13.7 % | 4.0 % | 7.2 % |
| rennt, Verteidigung | 8.1 % | 5.1 % | 3.9 % |
| steht, Angriff | 34.4 % | 50.3 % | 48.3 % |
| steht, Verteidigung | 43.3 % | 37.7 % | 40.8 % |
| Steh-Phase Median | 0.4 s | 1.25 s | 0.75 s |
| Stehzeit in Phasen ab 10 s | 30.5 % | 50.8 % | 33.5 % |
| Laufstück Median | 1 s | 3 s | 1.5 s |
| Wechsel Stehen/Laufen pro Minute | 31.9 | 15.1 | 26.6 |
| im Stand ohne Drehung | 92.4 % | 57.6 % | 80.7 % |
| Drehung im Stand, 95 % | 5 °/s | 89.4 °/s | 103.1 °/s |
| Drehung in Bewegung, Median | 15 °/s | 18.33 °/s | 20.63 °/s |
| schnelle Drehungen pro Minute | 8.99 | 10.4 | 12.73 |
| seitwärts bei Sprinttempo | 0.1 % | 17.6 % | 6.2 % |
| läuft rückwärts | 7.0 % | 14.5 % | 12.5 % |
| nächster Mitspieler, Angriff | 9.9 m | 5.49 m | 6.51 m |
| nächster Mitspieler, Verteidigung | 9.07 m | 5.1 m | 4.98 m |
| Kill-Entfernung Median | 8.86 m | 6.04 m | 6.29 m |
| Kills unter 5 m | 15.9 % | 39.1 % | 36.7 % |
| Kills über Etagen | 8.7 % | 0.2 % | 0.2 % |
| Fadenkreuz-Abstand 2 s vor Kill | 14.38 ° | 22.84 ° | 20.84 ° |
| … 1 s vorher | 5.79 ° | 5.86 ° | 5.65 ° |
| … 0,5 s vorher | 2.42 ° | 0.25 ° | 1.88 ° |
| Opfer schaut zum Killer | 75.0 % | 61.6 % | 62.8 % |
| Opfer von hinten erwischt | 13.5 % | 12.2 % | 12.4 % |
| Killer lief schnell (Sekunde davor) | 12.9 % | 33.6 % | 26.3 % |
| Killer stand | 36.8 % | 34.8 % | 36.1 % |
| Killer stirbt binnen 5 s | 7.8 % | 15.0 % | 11.9 % |
| nächster Kill binnen 3 s | 19.5 % | 34.8 % | 31.3 % |
| Rundendauer Median | 130.8 s | 102.12 s | 102 s |
| Bilder mit Höhenwechsel | 2.3 % | 0.1 % | 0.0 % |

Gegenproben: Die Blickrichtung im Stand ist echt und nicht eingefroren (Killer, die 2 s standen, lagen beim Kill
1,7° neben dem Opfer und hatten in 57 % der Fälle vorher nachgezogen). Wer steht, hält also wirklich den Winkel.
Bei 4 bis 5 m/s schauen Menschen zu 78 % genau nach vorn und nie zur Seite: Sprinten geht nur vorwärts. Bei
1 bis 3 m/s sind 38 bis 44 % der Bewegung seitlich (Strafen um Ecken). 87 % der Killer standen oder gingen langsam.

### 10.2 Was daraus gebaut wurde

| Verhalten | Umsetzung | Wo |
|---|---|---|
| Winkel halten | Wer steht, setzt seinen Haltepunkt nur noch selten neu (`HOLD_XH_KEEP`) und zieht erst nach, wenn das Ziel mehr als ~6° wandert (`HOLD_DEADBAND`) | `Round._aim_yaw` |
| Sprint nur vorwärts | Ab `SPRINT_LOOK` (3,6 m/s) oder wenn Sprint gewollt ist, geht der Blick zum nächsten Wegpunkt; der Blick führt die Bewegung (`Round._ahead`) | `Round._aim_yaw` |
| Rückwärts nur langsam | Je schneller, desto enger darf der Blick von der Laufrichtung abweichen (180° bei 1,5 m/s, 95° ab 2,5 m/s) | `Round._aim_yaw` |
| Anlaufen | Aus dem Stand braucht es einen Moment bis zum Höchsttempo (`ACCEL` 9 m/s²) | `Round._walk` |
| Stop and Go | Kurze Halte an Türen und Ecken (`CORNER_PAUSE`) und mitten im langsamen Gehen (`WALK_PAUSE`), wenn es nicht eilt; kleine Bewegungen am Ort als kurze Schritte mit Pausen (`TAP_SPEED`) statt Dauerkriechen | `Round._move`, `Round._drift` |
| Anlauf zum Gebäude | 70 % der Angreifer (`OPEN_RUN`) laufen gleich zum Eingang und drohnen dort weiter („droht am Eingang“), draußen wechseln sie alle 5 bis 12 s den Platz (`OUT_MOVE`) | `Brain._prep_attack`, `Round._drift` |
| Vor dem Schuss bremsen | Auf einen bekannten Gegner im Nachbarraum geht niemand schneller als 2 m/s zu (`CONTACT_SPEED`); wer schießend nachrückt, höchstens 1,9 m/s (`FIGHT_SPEED`) | `Brain._human_tempo`, `Round._move` |
| Zielen ist nie exakt | Kleiner Restfehler beim Nachführen, bei guten Spielern kleiner (`AIM_WOBBLE`, nur Blick, nicht die Trefferrechnung) | `Round._aim_yaw` |
| Abstand im Team | Beim Aufstellen mindestens 4 m zum nächsten Mitspieler, wenn der Raum es hergibt (`MATE_GAP`) | `Round._drift` |

Die Spielstärke blieb dabei gleich: Angriff gewinnt 43,9 % statt 43,3 % (je 2.000 Runden, 5 Ränge, 2 Karten;
einzelne Felder schwanken um ±7 Punkte).

### 10.3 Was offen bleibt und warum

- **Anlauf (rennt 8 % statt 29 %):** Die Spawns der beiden Karten liegen 0 bis 20 m vom Gebäude, in den echten
  Runden sind es rund 40 bis 60 m. Ohne größere Außenflächen in den Karten gibt es nichts zu rennen.
- **Kill-Entfernung und Kills über Etagen:** Bots kämpfen näher (6,3 statt 8,9 m) und fast nie durch Boden oder
  Decke (0,2 statt 8,7 %). Das ist Taktik und Karte (lange Linien, vertikales Spiel), keine Bewegungsfrage.
- **Höhenwechsel:** Menschen sind viel öfter auf Treppen und am Seil (2,3 % der Bilder, Bots unter 0,1 %).
- **Gefechte ballen sich:** nächster Kill binnen 3 s 31 % statt 19,5 %; Killer läuft noch in 26 % statt 13 %.
- **Abstand der Verteidiger:** 5 m statt 9 m, die Site-Räume der Karten sind dafür zu klein bzw. alle sitzen in
  denselben Räumen.
- **Drehen im Stand:** 81 % statt 92 % der Bilder ohne Drehung; der Rest sind Wechsel des gehaltenen Winkels.

### 10.4 Zweiter Umbau: näher an den Menschen (10.12.2026)

Ziel: Bots so nah wie möglich an die gemessenen Menschen. Gemessen mit `python -m r6sim.humanlike --detail
--rounds 240`, das jetzt hinter jeder Kennzahl den **Abstand** zum Menschen zeigt (0 = gleich, 1 = völlig
daneben; relativ zum Menschenwert, bei Anteilen mit 5 Prozentpunkten Sockel) und am Ende den mittleren Abstand.

**Messfehler behoben:** Der Simulator zählt die Höhe in Etagen, die echten Runden in Metern. Die Bot-Seite
rechnet jetzt in Meter um (`r6sim/humanlike.py`). Vorher galten Kills über Etagen erst ab 1,5 Etagen
Unterschied: Die alten 0,2 % „Kills über Etagen“ und 0,0 % „Höhenwechsel“ waren ein Messartefakt. Richtig
gemessen liegen die Bots bei 14 % bzw. 1,1 %.

| Messgröße | Menschen | Bots vorher (richtig gemessen) | Bots jetzt |
|---|---|---|---|
| Angreifer erste 30 s: rennt | 28.8 % | 13.4 % | 20.4 % |
| Angreifer erste 30 s: steht | 29.3 % | 61.0 % | 48.0 % |
| steht, Angriff | 34.4 % | 47.5 % | 39.3 % |
| Steh-Phase Median | 0.4 s | 0.75 s | 0.5 s |
| Laufstück Median | 1 s | 1.5 s | 1.25 s |
| Wechsel Stehen/Laufen pro Minute | 31.9 | 25.7 | 30.3 |
| im Stand ohne Drehung | 92.4 % | 80.5 % | 90.5 % |
| Drehung im Stand, 95 % | 5 °/s | 100.8 °/s | 45.8 °/s |
| seitwärts bei Sprinttempo | 0.1 % | 4.7 % | 0.0 % |
| Kills unter 5 m | 15.9 % | 29.8 % | 27.1 % |
| Fadenkreuz-Abstand 1 s vor Kill | 5.79 ° | 4.51 ° | 5.6 ° |
| Killer lief schnell (Sekunde davor) | 12.9 % | 24.0 % | 11.1 % |
| Killer stirbt binnen 5 s | 7.8 % | 11.6 % | 10.3 % |
| **mittlerer Abstand (32 Kennzahlen)** | 0 | **0.415** | **0.300** |
| **Kennzahlen innerhalb von 20 %** | 32 | **9** | **14** |

Was gebaut wurde (Regler in `r6sim/sim.py` bzw. `r6brain/brain.py`):

| Verhalten | Umsetzung |
|---|---|
| Im Stand in einem Zug schwenken | Wer steht, dreht nicht mehr langsam über mehrere Ticks hinüber, sondern schwenkt sofort auf den neuen Winkel (`Round._aim_yaw`) |
| Neuer Winkel mit Schritt | Muss im Stand mehr als ~30° umgeschwenkt werden (`TURN_STEP`), macht der Bot dabei einen kleinen Schritt zur Seite und schaut währenddessen schon auf den neuen Winkel (`Agent.shift_until`, `shift_aim`, `Round._drift`) |
| Winkel länger halten | Haltepunkt wird seltener neu gesetzt (`HOLD_XH_KEEP` 8 → 20 s), Haltewinkel ohne neue Info 4 bis 9 s (`WATCH_KEEP`), fremde Info dreht ihn frühestens nach 4 s wieder (`WATCH_INFO_GAP`), eigene Geräusche sofort |
| Kein Seitwärts-Sprint | Liegt der nächste Wegpunkt mehr als ~57° neben dem Blick (`SIDE_OFF`), höchstens 3,4 m/s (`SIDE_SPEED`), bis gedreht ist (`Round._walk`); der Blick schaut so weit voraus, wie der Bot im nächsten Tick kommt (`Round._ahead`) |
| Duell mit angelegter Waffe | Wer hält und einen Gegner im Bild hat, nimmt Deckung oder Platz nur noch mit `FIGHT_SPEED` ein; pro Gegner swingt ein Teil offensiv mit vollem Tempo (`SWING` + 0,4 × overpeek) |
| Winkel mit Abstand halten | Halter suchen ihren Platz mindestens `HOLD_DEEP` (5 m) vom bewachten Durchgang entfernt, wenn der Raum es hergibt |
| Angreifer am Anfang in Bewegung | `OPEN_RUN` 0,7 → 0,9, Platzwechsel draußen alle 2,5 bis 7 s (`OUT_MOVE`), Einzelgänger laufen zu ihrem Eingang statt am Spawn zu warten |

Spielstärke: Angriff gewinnt 45,2 % statt 42,1 % (je 960 Runden, alle Ränge, beide Karten, gleiche Seeds;
das Rauschen liegt bei etwa ±3 Punkten).

Weiter offen: Drehen im Stand (95-%-Wert 46 statt 5 °/s; der Rest sind Bots, die bewusst lautlos stehen und
trotzdem auf neue Info umschwenken), Gefechte ballen sich (nächster Kill binnen 3 s 31 statt 19,5 %),
Verteidiger rennen selten (3 statt 8 %) und stehen zu dicht (5,4 statt 9 m), Kills über Etagen jetzt zu oft
(13 statt 9 %), Rundendauer 98 statt 131 s, Anlauf weiterhin durch die kurzen Wege von den Spawns begrenzt.

---

## 11. Zielen und Bewegung: ergänzende Recherche (08.12.2026)

### 11.1 Wie Menschen mit der Maus zielen

| Befund | Status |
|---|---|
| Eine Zielbewegung besteht aus Reaktionszeit, einer schnellen Hauptbewegung, Korrekturen und dem Klick. Gute Spieler unterscheiden sich vor allem bei Korrekturen und Klick (Zusammenhang mit Leistung r = 0,76 und 0,87), kaum bei der Hauptbewegung (r = −0,09). | [B] Q27 |
| Mit Übung (20 Runden) sinkt die Zeit bis zum Treffer um 317 ms: Reaktion −70 ms, Korrekturen −134 ms, Klick −72 ms, Hauptbewegung nur −14 ms. | [B] Q27 |
| Fitts-Gesetz im Aim-Trainer: 35 ms + 243 ms pro Bit Schwierigkeit (weiter weg oder kleiner = länger). | [B] Q27 |
| Die Streuung ist in der Weite 2,1- bis 2,5-mal größer als in der Richtung: Menschen treffen die Richtung, landen aber zu kurz oder zu weit. Zu kurz ist der Normalfall (Unterschießen, dann korrigieren). | [B] Q27, Q28 |
| Häufigster Fehlschuss (48 %): das Fadenkreuz war schon auf dem Ziel, der Klick kam zu spät. | [B] Q27 |
| Profis (32 Spieler, davon 18 aus Siege): die Besseren reagieren schneller und schießen schon während der Bewegung („Swipe“) statt erst nach dem Anhalten; bei kleinen Zielen wird langsamer und mit Unterschießen gezielt. | [B] Q28 |
| Spannweite der reinen Zielleistung (7.174 Spieler): 1,2 bis 4,9 Treffer pro Sekunde, Mittel 2,7; die zehn Besten liegen bei 6,25. Trefferquote dabei im Mittel 86 %. | [B] Q29 |
| Fadenkreuz auf Kopfhöhe dort halten, wo der Gegner erscheint, sodass es sich fast nicht bewegen muss. | [P] Q30 |

Folgerung für `r6sim/aim.py` und `crosshair.py` [S]: Rang nicht über die Reaktionszeit trennen (wie schon in
Abschnitt 5), sondern über (a) Abstand des Fadenkreuzes zum Ziel beim Kontakt, (b) Zahl und Dauer der
Korrekturen, (c) Klick-Verzögerung. Zielzeit nach Fitts aus Winkelabstand und Zielgröße rechnen, Fehler
überwiegend in der Weite, erster Schuss tendenziell zu kurz. Zwischen Mittel und Spitze liegt bei der reinen
Zielleistung etwa Faktor 2.

### 11.2 Spielmechanik, die das Verhalten erklärt

| Befund | Status |
|---|---|
| Tempo: 3-Speed etwa 5 m/s, 2-Speed 90 % davon, 1-Speed 75 %; mit Schild 62 bis 71 %. | [P] Q26 (Fan-Wiki, „etwa“); 5,05 m/s Höchsttempo in den eigenen Replays [B] |
| Anlegen (ADS) seit Y9S1: Pistole 240 ms, Schrotflinte 340, MP 460, Sturmgewehr und DMR 520, LMG 560; Visier ohne Vergrößerung 5 % schneller, Laser 10 %. Aus dem Sprint dauert es länger. | [B] Q31 |
| Ubisofts Begründung: schnelles Peeken war zu stark, Winkel halten oder umsetzen soll sich wieder lohnen. | [B] Q31 |
| Swing (weit und schnell um die Ecke) nutzt den Vorteil des Peekers: er sieht zuerst. | [P] Q32 |
| Peek-Arten (aus CS und Valorant, nur das Prinzip): Jiggle (kurz raus, jedes Mal etwas weiter), weiter Swing bei bekanntem Gegner, Duck-Peek gegen vorgezieltes Kopfniveau; vor dem Schuss anhalten. | [P] Q33 |
| Winkel von weiter hinten halten: kleinere Silhouette, dafür kleineres Schussfenster. | [P] Q34 |

Folgerung [S]: Wer rennt, braucht bis zum ersten gezielten Schuss etwa eine halbe Sekunde länger. Das erklärt
die Messung aus 10.1 (87 % der Killer stehen oder gehen langsam) und sollte im Kampfmodell als Zuschlag gelten.

### 11.3 Was sich nicht belegen ließ

- Zahlen pro Rang zu Fadenkreuz-Abstand, Zeit bis zum ersten Treffer oder Peek-Dauer: für Siege öffentlich
  nicht gefunden. Für CS gibt es solche Werte bei Leetify, die Tabellen waren aber nicht abrufbar. Rangwerte
  bleiben deshalb [S].
- Lehnen, Ducken und Hinlegen pro Sekunde: steht nicht in den Replays (kein Parser dafür).
- Hörweiten von Schritten in Metern: keine belastbare Quelle.

---

## 12. Teamtaktik: Push von mehreren Seiten (10.12.2026)

Wunsch: Die Bots sollen als Team taktischer spielen, von mehreren Seiten pushen, Kreuzfeuer, Utility vor dem Push.

**Gefundener Fehler:** Die fünf Angreifer haben Site und Taktik bisher jeder für sich gewürfelt (gleicher
Team-Zufall, aber eigene Rang-Variante und Persönlichkeit). Ergebnis: im selben Team spielte einer `vertical`,
der nächste `split`. Jetzt gibt es eine Absprache (`squad`, ein Dict je Team in `r6sim/sim.py`): Platz 0 ist der
Ansager, seine Site, Taktik und sein Angriffsplan gelten für alle. Ohne `squad` plant jeder wie bisher für sich.

**Angriffsplan** (`r6brain/teamplan.py`, `Brain._lane_play`) [B: Grundprinzip aus R6-Guides; S: Zahlen geschätzt]:
- Eingänge in die Site (Tür, Fenster, offen, Treppe) mit Bereitstellungsraum davor, erreichbar ohne durch die
  Site zu laufen, Laufzeit vom nächsten Spawn (inkl. Abseilen).
- 1 bis 3 Gruppen: schwache Teams meist eine (Pulk durch eine Tür), gute meist zwei, bei `split` auch drei.
  Der zweite Eingang liegt möglichst in anderer Richtung oder auf anderer Etage.
- Jede Gruppe geht zu ihrem Eingang (Weg um die Site herum), hält den Winkel, drohnt den Raum dahinter und wartet,
  bis alle Seiten bereit sind (sieht sie an den Positionen der Mitspieler). Gute Teams warten bis ~16 s aufeinander,
  schwache ~5 s, beim Rush kürzer. Dann gehen alle zusammen rein: Entry mit Flash/Frag vorweg, die anderen
  0,6-1,8 s dahinter (Trade-Abstand). Eine geplante Sprengwand am eigenen Eingang geht vor.
- Im Execute laufen Angreifer draußen nicht mehr zu ihrem Platz am Gebäude zurück, wenn sie kurz anhalten
  (Flash, Lauschen): das hat Gruppen vorher bis zu 25 s vor dem Fenster aufgehalten.
- Nach dem Plant (und beim Decken des Planters) verteilen sie sich auf verschiedene Räume: Kreuzfeuer auf den Defuser.

**Messung** (`python -m r6sim.teamplay --rounds 800`, gleiche Seeds, main vorher gegen neu):

| Kennzahl | vorher | neu | Platin-Champion vorher | neu |
|---|---|---|---|---|
| Site von 2+ Seiten betreten | 41,8 % | 43,8 % | 36,0 % | 41,2 % |
| Angriff gewinnt | 46,1 % | 49,0 % | 43,5 % | 49,0 % |
| Drohne in der Site vor dem Betreten | 67,3 % | 66,1 % | 67,9 % | 67,4 % |
| Kreuzfeuer bei Verteidiger-Tod | 55,3 % | 56,1 % | 51,9 % | 52,3 % |
| Abstand 1. zu 2. Angreifer in der Site (Median) | 5,5 s | 6,0 s | 6,0 s | 5,8 s |

Menschlichkeit (`python -m r6sim.humanlike --detail --rounds 160`): mittlerer Abstand 0,306 -> 0,310, weiterhin
14 von 32 Kennzahlen innerhalb von 20 % (im Rauschen, keine Kennzahl kippt).

**Offen:** Die Wirkung auf "mehrere Seiten" ist kleiner als der Plan (Platin+ plant in ~80 % der Runden zwei
Seiten): Gruppen verlieren Spieler vor dem Execute, Einzelgänger (bis 1,75 pro Runde bei Copper) und Sprengwände
verwischen das Bild. Verteidiger spielen noch ohne abgesprochenes Kreuzfeuer (nächster Schritt: zwei Anker
halten denselben Eingang aus zwei Räumen).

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
- Q26 Tempo- und Panzerklassen (Fan-Wiki): https://tomclancy.wiki.gg/wiki/Rainbow_Six:Armor_and_Speed
- Q27 Kinematik des Zielens (Listman u. a., bioRxiv 2023, „Kinematic markers of skill in first-person shooter video games“): https://www.biorxiv.org/content/10.1101/2023.02.27.530169.full.pdf
- Q28 Zielverhalten von 32 Profis, davon 18 aus Siege (Frontiers in Human Neuroscience 2022): https://www.frontiersin.org/journals/human-neuroscience/articles/10.3389/fnhum.2022.979293/full
- Q29 7.174 Aim-Lab-Spieler, Gridshot (Frontiers in Human Neuroscience 2021): https://www.frontiersin.org/journals/human-neuroscience/articles/10.3389/fnhum.2021.777779/full
- Q30 Fadenkreuz-Platzierung (Aimlabs): https://aimlabs.com/articles/aimlabs/a-quick-explainer-on-crosshair-placement/
- Q31 Ubisoft Y9S1 Designer's Notes (ADS-Zeiten): https://www.ubisoft.com/en-us/game/rainbow-six/siege/news-updates/3jBlCdtRBQx2sCjmY2umNu/y9s1-designers-notes
- Q32 Swing in Siege: https://theglobalgaming.com/gaming/swinging-meaning-rainbow-six-siege
- Q33 Peek-Arten (Valorant, Dignitas 2021; nur Prinzipien): https://dignitas.gg/articles/positioning-and-movement-101-the-dos-and-don-ts-of-peeking-and-holding-angles
- Q34 Peeken und Winkel halten (CS:GO, Dignitas; nur Prinzipien): https://dignitas.gg/articles/the-mechanics-of-peeking-and-how-to-hold-an-angle

Hinweis: BoostRoom verkauft Boosting/Coaching; deren Zeitangaben sind Faustregeln, keine Messwerte.
