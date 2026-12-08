# Chalet-Map: Darstellung, Leitern, Werkzeuge, Engine

## Was der Generator jetzt baut (`r6sim/blockout.py`)

Alles hier ist **nur Darstellung**: Wandsegmente, Durchgänge und Zellen für den Simulator bleiben
unverändert (Ausnahme: Leitern, siehe unten).

- **Geschlossene Ecken:** Waagrechte Wandläufe werden an freien Enden um eine halbe Wandstärke
  verlängert. Vorher waren 98 von 157 Wandecken offen (Spalt von 10 x 10 cm), jetzt eine (eine Öffnung,
  die genau an der Ecke liegt).
- **Kein Streifen zwischen den Etagen:** Außenwände reichen über die Deckenplatte bis zur nächsten Etage.
- **Dach und Kellerdecke:** Über jeder Zelle ohne Raum darüber liegt eine Platte (`roof`), auch unter
  der Terrasse über dem Weinkeller.
- **Gelände (`terrain`):** massiver Boden rund ums Haus statt einzelner dünner Platten. Die Seeseite
  liegt eine Etage tiefer, das freie Gelände fällt dorthin in Terrassen ab. Unter Rampen (Garageneinfahrt)
  liegt ein zusammenhängender Graben.
- **Treppen:** Unterplatte, einzelne Stufen (ca. 18 cm), Handläufe beidseitig, Geländer um das
  Treppenloch oben (außer an der Austrittsseite).
- **Leitern:** Holme und Sprossen, steil (gut 70°), oben 1 m über die Kante.
- **Außenverkleidung:** Außenwände tragen `exterior` und `out` (Seite nach außen), damit Viewer und
  Blender innen Putz und außen Holz zeigen können.

## Leitern im Simulator

- Man geht zum Fuß der Leiter, klettert dann senkrecht (hoch 1 m/s, runter 1,7 m/s, plus 0,5 s Auf-
  und Absteigen) und steigt oben am Ende ab.
- Auf der Leiter: kein Schuss, kein Nahkampf; das Klettern ist in den Nachbarräumen zu hören.
- Niemand steigt auf eine Leiter, solange er einen Gegner vor sich hat.
- Replays: Ereignis `climb` (`dir` up/down) und pro Frame `climb: {id: [raumA, raumB, dir]}`. Der
  3D-Viewer dreht die Figur zur Leiter und nimmt die Waffe weg.
- Wegkosten für Bots: Leiter 4,5 (vorher 3,0).

## Spawns

Die vier Angreifer-Außenbereiche reichen jetzt weit hinaus. Gemessen: Angreifer starten 26 bis 55 m
vom Haus (vorher 10 bis 20 m).

## Texturen

Alle Texturen werden im Viewer per Code erzeugt (`tools/arena.js`, `TEXDEF`): Putz, Holzbohlen,
Dielen, Beton, Schnee, Fels, Kies, Holz. Keine fremden Bilddateien, also keine Lizenzfragen.
Wer echte Fotos will: nur CC0 (z. B. ambientCG, Poly Haven) und die Quelle im Commit nennen.
`createArena(...).setTextured(false)` schaltet zurück auf den grauen Blockout.

## Blender

Der offizielle Blender-MCP (Blender Lab, ab Blender 5.1) ist angebunden. In Blender:

```python
import sys, json; R = r"C:/Users/chris/Desktop/GameDesign/R6Ai_repo"; sys.path[:0] = [R, R + "/tools"]
import blender_blockout; blender_blockout.place(json.load(open(R + "/maps/chalet_approx.json", encoding="utf-8")), "Chalet")
```

oder `blender --python tools/blender_blockout.py -- maps/chalet_approx.json`.

## Engine: Empfehlung

**Für das Ziel dieses Repos (Bots trainieren) ist keine Engine nötig.** Simulator und three.js-Viewer
reichen, und alles läuft weiter ohne Installation.

Wenn du die Map selbst spielen oder sehr schön sehen willst: **Unity** (HDRP). Grund: deine
Pipeline Blender → FBX → Unity HDRP läuft schon (Butzemann-Projekt), du musst nichts Neues lernen.
`r6brain` hängt nur an `r6brain/interface.py` und kann per Socket an eine Engine angebunden werden.
Zerstörung wie im Vorbild: weiche Wände als Raster aus kleinen Kacheln (z. B. 10 x 10 cm), die
einzeln verschwinden; dieselbe Lochlogik wie `r6sim/destruction.py`. Godot 4 wäre die freie,
leichtere Alternative; Unreal (Chaos) ist für vorgefertigte Brüche gut, für frei platzierte
Löcher aufwendiger.

### Was du selbst tun musst, wenn du in eine Engine willst

1. Unity Hub öffnen, ein neues HDRP-Projekt `R6Ai_Unity` anlegen (oder das bestehende nutzen).
2. In Blender `chalet_v2.blend` öffnen, Collection „Chalet v2 (Blockout)“ als FBX exportieren
   (Scale 1, „Apply Transform“), in Unity unter `Assets/Maps` ablegen.
3. Mir Bescheid geben: dann baue ich den Socket-Bot (Python ↔ Unity) und die Kachel-Zerstörung.
