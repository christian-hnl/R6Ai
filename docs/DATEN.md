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
