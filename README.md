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
python -m pytest -q
```

Nur Python 3.10+ und die Standardbibliothek (pytest für die Tests).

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
- **Gedächtnis & Team:** Infos werden vergessen, Callouts kommen verzögert und nicht immer.
- **Entscheidungen:** Rauschen statt perfekter Wahl, Rotationen mit Verzögerung, Roamer kehren
  je nach Rang früh oder zu spät zurück, schwache Spieler chasen und überpeeken, starke halten
  Trade-Abstand, clearen Räume und spielen Post-Plant mit Sichtlinie auf den Defuser.
- **Deckung:** Objekte aus der Map (Betten, Schneemobil, Theke, Regale ...) geben niedrige oder hohe Deckung. Gute Spieler halten Winkel fast immer hinter Deckung, schwache stehen oft offen im Raum.
- **Individualität:** Jeder Bot bekommt eine eigene Variante seines Rang-Profils.

### Rang-Profile

`r6brain/profiles.py`, Ränge Copper bis Champion. **Die Werte sind Schätzungen**, siehe
[docs/DATEN.md](docs/DATEN.md), wie sie mit echten Daten kalibriert werden sollen.

## Nächste Schritte

1. Weitere Maps als Layout-Graph ergänzen. `maps/chalet_approx.json` ist ein **ungefährer** Chalet-Graph nur fürs private Training (nicht ins Produkt). `tools/blender_blockout.py` baut aus jeder Map-JSON einen Graubox-Blockout in Blender (zerstörbare Wände in eigener Collection).
2. Replay-Import aus eigenen Matches (siehe `docs/DATEN.md`).
3. Imitation Learning: Rotations- und Positionsentscheidungen aus Replays lernen.
4. Menschlichkeits-Test: Klassifikator soll Bot- und Menschen-Runden nicht unterscheiden können.
