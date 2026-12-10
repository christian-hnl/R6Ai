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

### Qualitäts-Pass (`tools/blender_lookdev.py`)

```
blender --python tools/blender_lookdev.py -- maps/chalet_approx.json ../R6Ai_Chalet/chalet_v3.blend
```

Baut den Blockout und wendet übliche Best Practices für Spiel-Level an:

| Thema | Umsetzung | Warum |
|---|---|---|
| Normalen | Würfel mit Normalen nach außen (vorher zeigten alle nach innen) | Engines blenden Rückseiten aus, Licht stimmt nur so |
| Benennung | `COL_*`, `SM_*`, `MAT_*`, `LGT_*`, `CAM_*` | Unity/Unreal ordnen Meshes und Materialien sauber zu |
| Kanten | Bevel 1,5 cm mit „Harden Normals“ + Weighted-Normal-Modifier, nicht destruktiv | Kanten fangen Licht, Flächen bleiben plan |
| Materialien | prozedurales PBR (Putz, Holzbohlen, Dielen, Beton, Schnee, Schindeln, Metall) in Weltkoordinaten mit Box-Projektion | keine UV-Nähte, gleiche Kachelgröße überall, keine fremden Assets |
| Rauheit/Bump | leichte Variation aus Rauschen | kein Plastik-Look |
| Licht | physikalischer Himmel + Sonne (weicher Schatten), AgX, EEVEE mit Raytracing, warmes Flächenlicht je Raum | glaubwürdiger Kontrast innen/außen |
| Lichtsonde | Volumen-Sonde über dem Haus, gebacken | ohne sie leuchtet der Himmel in EEVEE auch innen (Räume blau und flach) |
| Export | `export_fbx()`: Modifier angewendet, 1 m, Y oben, −Z vorne, nur Meshes | Unity-Import ohne Drehen/Skalieren |

Prüf-Kameras: `CAM_Aussen_SO`, `CAM_Aussen_NW`, `CAM_Fassade`, `CAM_Innen`, `CAM_Treppe`.
Für echte Fotoqualität später: CC0-Texturen von ambientCG oder Poly Haven als Bildtexturen statt der
prozeduralen Muster, und Trim-Sheets für Zierleisten (Lizenz im Ordner vermerken).

## Sculta (ohne Blender, in der Cloud)

[Sculta](https://github.com/wrong-nebula/sculta) (GPL-3.0, reines Rust, 3,5 MB) baut aus demselben Generator
ein `.glb` der ganzen Map und Vorschaubilder, ohne GPU und ohne Blender. Es wird nur als externes Programm
aufgerufen, nicht in dieses Repo kopiert.

```
cargo install --git https://github.com/wrong-nebula/sculta sculta-cli   # oder ohne Rust: npx -y sculta-3d
python tools/sculta_chalet.py maps/chalet_approx.json --out build/chalet
```

Ergebnis in 0,4 s: `build/chalet.glb` (1288 Teile, Hierarchie Etage/Material/Objekt, PBR-Farben, Meter,
lädt in three.js, Blender, Unity, Godot) und Vorschauen `build/chalet_{iso,top,quad,haus_so,haus_nw}.png`.
`--bevel 0.015` fast Kanten an wie der Blender-Lookdev, `--lint` schreibt Sculta's Kontaktgraph.
`tests/test_sculta_export.py` prüft die Umrechnung immer und baut das GLB, wenn `sculta` (oder `SCULTA_BIN`) da ist.

Was Sculta hier kann und was nicht:

| Gut | Grenzen |
|---|---|
| GLB-Export und Prüfbilder ohne PC/Blender, auch in CI | keine Bildtexturen, kein Licht/Schatten-Setup: nur Farbe, Rauheit, Metall je Material |
| jeder Quader wird als wasserdicht geprüft (`WT=ok NM=0`) | Vorschaubilder sind technische Ansichten mit Kantenlinien, keine Schönbilder |
| echte Booleans/Fasen möglich (Türlöcher ausschneiden, Kanten brechen) | `--lint` meldet beim Blockout ~2000 gewollte Überlappungen (Boden in Wand usw.), als Fehlerprüfung zu laut |

Das 3D-Dashboard (`tools/arena.js`) bleibt bei seinen eigenen Quadern: es braucht jedes Wandstück einzeln für
Zerstörung und Löcher, und seine prozeduralen Texturen sind detaillierter als das, was Sculta exportiert.
Für Schönbilder bleibt `tools/blender_lookdev.py` zuständig.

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
