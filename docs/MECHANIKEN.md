# Spielmechaniken: Vorbild gegen Simulator (Lückenanalyse)

Stand: 2026-12-08. Diese Liste vergleicht die Mechaniken des Vorbilds (taktischer 5-gegen-5-Shooter
mit Bombe, Zerstörung und Aufklärung) mit dem, was `r6sim` heute abbildet, und legt fest, in welcher
Reihenfolge der Rest gebaut wird.

**Regeln für den Nachbau**

- Nachgebaut wird die *Mechanik*, nie Inhalte: eigene Namen, eigene Zahlen, keine Operator-Kopien,
  keine Assets, Sounds oder ausgelesenen Spieldaten.
- Jede Zahl ist markiert: **[B]** belegt (Quelle in `R6_VERHALTEN_RECHERCHE.md`), **[P]** plausibel
  (allgemein bekannte Regel, hier nicht Zeile für Zeile nachgeprüft), **[S]** geschätzt (eigener Wert).
- Die KI (`r6brain`) sieht neue Mechaniken nur über `Observation`/`Action` (`r6brain/interface.py`).
  Waffen- und Schadenstabellen liegen im Simulator (`r6sim/weapons.py`), nicht im Brain.

Status: ✅ vorhanden · 🟡 vereinfacht vorhanden · ❌ fehlt · ⛔ bewusst nicht (gehört einem anderen Thread
oder wäre eine Inhaltskopie)

## 1. Runde und Match

| Mechanik | Status | Im Simulator | Lücke |
|---|---|---|---|
| Aktionsphase 3:00, Plant 7 s, Defuse 7 s, Zünder 45 s [B] | ✅ | `ROUND_TIME`, `PLANT_TIME`, `DEFUSE_TIME`, `FUSE_TIME` | – |
| Siegbedingungen (Eliminierung, Zeit, Detonation, Defuse) | ✅ | `Round.outcome` | – |
| Vorbereitungsphase 45 s [B] | ✅ neu | wird gespielt (`Round._setup`, `_prep_step`): Verteidiger starten in der Site, laufen zu jeder Aufgabe und brauchen Zeit dafür (verstärken 5 s [P]; Loch, Schussloch, Draht, Schild, Barrikade 1,5 bis 3 s [S], `PREP_WORK`); was bis zum Start nicht fertig ist, fehlt. Barrikaden sind eine Team-Liste, die nimmt, wer fertig und in der Nähe ist. Angreifer fahren je eine echte Drohne (`Brain.prep_drone`: Suchreihenfolge, Startverzögerung und Tempo nach Rang [S]); Info und Site-Fund sind genau das, was die Drohnen sehen; Verteidiger schießen sie ab; überlebende Drohnen bleiben als Kamera liegen | Angreifer wählen den Spawn erst nach der Drohnenphase [S]; Verteidiger jagen Drohnen nicht gezielt; die Aufgabenreihenfolge ist Regel, nicht gelernt |
| Site-Wahl, Spawn-Wahl | ✅ | `Brain.setup`; im Match ist eine eben gewonnene Site für das Team gesperrt [S] | Site wird gewürfelt, nicht vom Team gewählt; Angreifer kennen sie nur, wenn eine Drohne sie gefunden hat |
| Match-Format (Seitenwechsel nach 3, Sieg bei 4, Verlängerung bis 3 Runden) [P] | ✅ neu | `r6sim/match.py: play_match`, dieselben 10 Spieler, Tilt über das Match | Verlängerung vereinfacht [S]; Training und Scorecard nutzen weiter Einzelrunden |
| Operator-Wahl/Bann-Phase | ❌ | – | erst sinnvoll mit Fähigkeiten (Paket 4) |
| Freundbeschuss | 🟡 | nur Granaten und Sprengladung | Kugeln treffen keine Mitspieler |

## 2. Bewegung

| Mechanik | Status | Im Simulator | Lücke |
|---|---|---|---|
| Sprint, Laufen, Gehen, Schleichen | ✅ | `SPEED`, `LOUD` | – |
| Hocken, Liegen, Lehnen | ✅ | `Action.stance`, `Action.lean`, wirkt auf Treffer und Entdecken | Lehnen verschiebt die Sichtlinie nicht geometrisch |
| Körperbau: schnell und dünn bis langsam und zäh [P] | ✅ neu | `weapons.BUILDS` (100/110/125 HP [P], Tempo- und Lärmfaktor [S]) | – |
| Abseilen (Rappel) | 🟡 | Zeit- und Lärmkosten für Fenster im Obergeschoss; man steigt stetig die Fassade hoch und ist bis zum Einstieg draußen (`Agent.transit`) | kein Hängen am Fenster, kein Kopfüber-Peek |
| Über Hindernisse/Fenster springen (Vault) | 🟡 | Kosten pro Durchgang (`CROSS_COST`) | – |
| Leitern, Luken fallen lassen | ✅ | `oneway`-Links; Leitern, Luken und Geländestufen werden stetig überwunden (`Agent.transit`, `TRANSIT_SPEED`, `TRANSIT_FLOOR` [S]), niemand springt mehr von Punkt zu Punkt | – |
| Bewegungsgeräusche, Stillstehen | ⛔ | Thread „Zerstörbare Wände und Bewegungssounds“ | – |

## 3. Waffen und Schaden

| Mechanik | Status | Im Simulator | Lücke |
|---|---|---|---|
| Kopftreffer tötet sofort [P] | ✅ | Trefferzone Kopf im Zielmodell (`r6sim/aim.py`) | – |
| Schaden pro Waffe, Feuerrate | ✅ neu | `weapons.WEAPONS` (6 Klassen, alle Werte [S]) | – |
| Schadensabfall über Distanz | ✅ neu | `Weapon.falloff` | – |
| Arm/Bein weniger Schaden | ✅ | Trefferzone Beine, `LIMB_FACTOR` 0,75 [S] | Arme sind keine eigene Zone |
| Magazin, Nachladen, Ersatzmagazine | ✅ neu | `Agent.ammo`, `Action.reload`, automatisches Nachladen bei leerem Magazin | Nachladen lässt sich nicht mittendrin abbrechen und fortsetzen |
| Zweitwaffe, Waffenwechsel | ✅ neu | Pistole, `Action.weapon`, `SWAP_TIME` [S] | – |
| Anlegen (ADS), Sprint-Verzögerung | ✅ neu | `Round._ads`: aus dem Laufen/Sprint später schussbereit | Hüftfeuer als eigene Wahl fehlt |
| Rückstoß | ✅ neu | jeder Schuss hebt das Fadenkreuz (`RECOIL_KICK` mal `Weapon.recoil`), der Spieler zieht je nach Können einen Teil gegen (`aim.control`), lange Salven streuen mehr [S] | kein festes Muster je Waffe |
| Schrot | 🟡 | ein Schuss mit breiter Garbe (`SHOT_CONE`), Schaden stark distanzabhängig, Kopf tötet nur ganz nah | keine einzelnen Kugeln |
| Durchschuss durch weiche Wände, Böden, Decken, Barrikaden, Luken | ✅ neu | echte Schussbahn `Destruction.trace`: jede Fläche kostet Schaden je nach Material und Waffe (`MATERIALS`, `Weapon.wall`, `PENETRATION`) [S], harte und verstärkte Flächen halten; KI entscheidet über `Action.wallbang` | kein Durchschuss durch Körper oder Möbel |
| Fadenkreuz und Trefferzonen | ✅ neu | `r6sim/aim.py`: jeder Schuss hat einen Einschlagpunkt aus Zielpunkt (Kopf oder Körper, `Action.aim`), Zielfehler (groß nach einem Schwenk, klein beim Vorzielen, wird nachgeführt), Rückstoß und Streuung (Laufen, Sprint, Blendung). Getroffen ist, was dort vom Gegner zu sehen ist: Haltung, Deckung und Lehnen ändern die Fläche; Entfernung wirkt über den Winkelfehler. Alle Zahlen [S], auf die bisherigen Trefferquoten der Rang-Profile bei 8 m eingestellt | Winkelfehler sind bewusst groß (sie stehen für alles Unsaubere im echten Gefecht); kein Zielen auf bewegte Ziele mit Vorhalt |
| Zeitauflösung im Gefecht | ✅ neu | jeder Schuss hat seinen Zeitpunkt (Reaktionszeit und Feuerrate ungerundet), Sichtkontakt entsteht irgendwann im Tick; wer zuerst trifft, gewinnt; Trade nur innerhalb `TRADE_WINDOW` 30 ms [S] | Bewegung und Wahrnehmung laufen weiter in Ticks von 0,25 s |
| Schalldämpfer | ✅ neu | `weapons.suppressed_for`: rund ein Drittel der Spieler (wer gern leise spielt [S]), nicht auf der Schrotflinte. Der Schuss ist nur einen Raum weit zu hören statt zwei (`SUPPRESSOR_LOUD`), der Getroffene bekommt keine Trefferrichtung und findet den Schützen 0,25 s später (`SUPPRESSOR_BLIND`) [S]; am Schaden ändert er nichts [P] | die KI wählt ihn nicht selbst (hängt an der Persönlichkeit) |
| Visiere, Griffe, Mündungsbremsen | ❌ | – | Paket 5 |
| Nahkampf | ✅ neu | `Action.melee`: auf Armlänge (`MELEE_RANGE` 1,6 m, Schlag 0,4 s [S]) tötet ein Schlag [P], auch mit leerem Magazin oder mitten im Nachladen; Bots schlagen zu, wenn die Waffe leer ist und der Gegner direkt vor ihnen steht (rund 0,7 % der Kills) | kein Schlag von hinten auf Ahnungslose; Löcher schlagen wie bisher |

## 4. Gesundheit

| Mechanik | Status | Im Simulator | Lücke |
|---|---|---|---|
| Am Boden (DBNO), einmal pro Runde [P] | ✅ neu | `Round._down`: 20 HP [P], verblutet nach 25 s [S], kriecht | Wunde zuhalten (langsamer verbluten) fehlt |
| Wiederbeleben [P] | ✅ neu | `Action.revive`, 3 s [S], danach 20 HP [P] | – |
| Letzter Spieler geht nicht zu Boden; liegt das ganze Team, ist die Runde vorbei [P] | ✅ neu | `Round._bleed`, `outcome` | – |
| Heilen über Fähigkeiten, Zusatz-HP | ❌ | – | Paket 4 |

## 5. Zerstörung

| Mechanik | Status | Im Simulator | Lücke |
|---|---|---|---|
| Weiche Wände sprengen, Luken, Verstärken (10 pro Team) | ✅ | `destroyed`, `reinforced`, `_try_breach` | – |
| Teilweise Zerstörung: Einschusslöcher, Nahkampf, Granate, Ladung, jedes Loch mit Lage und Größe | ✅ | `r6sim/destruction.py` (`Hole`), Sicht und Schüsse nur durchs Loch, Durchsteigen erst ab Mindestgröße | Holzständer in der Wand bleiben nicht einzeln stehen |
| Rotations- und Schusslöcher (Murder-Holes) | ✅ | `Action.destroy`, `Action.peek`, im Spiel `Action.open_wall` | – |
| Schrotflinte öffnet Wände schnell | ✅ neu | `_open_wall` mit Schrot: nach wenigen Schüssen ein Durchstieg [S] | Bots nutzen es nur beim Sichtloch |
| Wallbangs: Schadensreduktion nach Material, mehrere Flächen hintereinander | ✅ neu | `Destruction.trace`, `pierce_factor`; Wand 1,0 · Barrikade 0,5 · Luke 1,2 · Boden 1,5 (Dicke [S]); 1 bis 3 Flächen je Waffenklasse [S] | – |
| Nachziehen hinter die Wand, Zurückschießen bei Treffer durch die Wand | ✅ neu | `Brain._wallbang` (Rate nach Rang-Wert `wallbang`), Trefferlage aus der echten Schussbahn | – |
| Böden/Decken von oben oder unten durchschießen (Vertikalspiel) | ✅ neu | Schussbahn über eine Etage, Einschüsse werden zu Bodenlöchern mit Sichtlinie; `Action.open_wall {"floor": …}` | Böden lassen sich nicht zum Durchsteigen öffnen (wie im Vorbild: Balken bleiben), harte Böden nur per Map-Schlüssel `hard_floor` |
| Luken: sprengen, verstärken, weiche Luke zerschießen | ✅ | `hatch`-Links, `HATCH_BREAK_HITS` [S] | von unten öffnen nur per Beschuss |
| Barrikaden an Türen/Fenstern | ✅ | `barricades`; Einschüsse machen Sichtlöcher (`BAR_PEEK_HITS`), viele Einschüsse oder eine Granate zerstören sie, Nahkampf wie bisher | – |
| Barrikade wieder aufbauen | ✅ neu | `Action.barricade` (2,5 s [S], hörbar), Verteidiger tun es je nach Rang, wenn es ruhig ist | Angreifer verbarrikadieren nicht |
| Sprengladung: Wirkung hinter der Wand nach Abstand, auch auf Mitspieler | ✅ neu | `_breach_blast` (`BREACH_DMG`, `BREACH_REACH`) [S]; Ansetzen ist nebenan zu hören | Ladung lässt sich nicht abschießen |
| Harter Durchbruch | ✅ | `hard_breach` (2 Ladungen [S]): 3,5 s, die ganze Zeit laut, wenig Druck dahinter. Teamspiel `Brain._hard_breach_play`: Platz 2 trägt die Ladung, Platz 3 das EMP, beide gehen an dieselbe verstärkte Site-Wand; die KI nennt mit `Action.via` genau die Wand (vorher nahm der Bot die Tür daneben) | wird noch selten gespielt (rund 0,2 pro Runde bei Champion), weil gute Teams spät reingehen und der Weg zur Wand oft im Gefecht endet |
| Schall durch Öffnungen | ✅ neu | `Round._hear`: offene Türen und Löcher tragen weiter, verstärkte und harte Wände dämpfen, auch nach oben und unten; Schritte nebenan leiser hinter verstärkten Wänden (`_muffle`) [S] | Richtung bleibt der Raum, nicht die Öffnung |

## 6. Aufklärung

| Mechanik | Status | Im Simulator | Lücke |
|---|---|---|---|
| Angreifer-Drohnen (2 pro Spieler), abschießbar, Drohnenlöcher | ✅ | `Drone`, `_drones_step` | eine der zwei Drohnen fährt in der Vorbereitung; geparkte Drohnen sind Kameras für Tote und lassen sich weiterfahren |
| Verteidiger-Kameras (fest), abschießbar | ✅ neu | `Layout.cameras` (Map-Schlüssel `cameras` oder feste Auswahl), `Round._cams_step`, `Action.observe` | Kamera sieht ihren ganzen Raum statt eines Sichtkegels |
| Kugelsichere Kamera | ✅ neu | `armor_cam` (1 Stück): steht an einer Site-Tür und zeigt den Raum davor, sieht durch Rauch [P], ist von vorn kaum zu zerstören (`ARMOR_CAM_SHOT`) [S]; EMP legt sie wie alle Kameras 15 s lahm | sieht den ganzen Raum statt eines Kegels; Granaten zerstören sie nicht |
| Werfbare Kameras | ❌ | – | Fähigkeit einzelner Operator |
| Markieren/Scannen auf Kamera (Gegner wird fürs Team sichtbar) | ✅ neu | lebender Beobachter markiert fürs ganze Team (`cam_spot`) | Angreifer merken nicht, dass sie markiert wurden |
| Ping, Callouts | ✅ | `Action.callouts` mit Rang-Verzögerung | gelber Ping auf einen Punkt (ohne Gegner) fehlt |
| Sichtfeld: man sieht nur, was vor einem liegt | ✅ neu | `Round._fov`: volle Wahrnehmung bis 50° neben der Blickrichtung, bis 80° abfallend, dahinter nichts (`FOV_FULL`, `FOV_EDGE`, `FOV_RIM`) [S]; Kontakt verliert sich 1 s nach dem Wegdrehen (`FOV_KEEP`) [S]; von hinten getroffen: erst umdrehen (`TURN_FLICK`), dann reagieren; `Action.face` lenkt den Blick, auf Geräusche drehen ist eine gelernte Entscheidung (`face_sound`); beim Betreten eines Raums werden Ecken gecheckt | Kein senkrechtes Sichtfeld, Kameras und Drohnen sehen weiter rundum; wohin man beim Halten schaut (`_watch`), ist noch Regel statt gelernt |
| Geräusche als Info (Schritte, Schüsse, Breach, Plant, Defuse) | ✅ erweitert | `heard` mit Geräuschart (`EnemyInfo.kind`: step, crawl, shot, breach, barricade, hole, climb, rappel, wire, trap, alarm, melee, gadget, build), `plant_heard`, `defuse_heard`. Wer still steht, hört am meisten, eigener Lärm überdeckt (`LISTEN`, `LISTEN_STILL`, `LISTEN_FIGHT`); Rennen und Sprinten trägt einen Raum weiter (`STEP_FAR`). Wie gut jemand hört und ortet, hängt am Rang-Wert `sound` [S] | Richtung nur als Raum; die Gegner-ID kommt mit (ein Mensch weiß nicht, wer da läuft) |
| Gedächtnis: letzte bekannte Positionen, Geräusche, geprüfte Räume, neue Löcher | ✅ neu | `r6brain/memory.py`: Gefahrenkarte pro Raum, verblasst mit `memory_s` und verteilt sich auf Nachbarräume, selbst leer gesehene Räume gelten als sauber, Killfeed löscht Tote (`Observation.dead_enemies`). Steuert Vorzielen (`_watch`), Laufwege (`_danger`), Roamer und Clear-Ziel; Entscheidung `listen` (stehen und lauschen, schleichen, weiter) | Gesehene Geräte der Gegner werden nicht gemerkt; das Taktik-Netz kennt `listen` noch nicht (spielt den Prior) |
| Tote geben Info (Zuschauen über Kameras und geparkte Drohnen) | ✅ neu | tote Verteidiger auf Kameras, tote Angreifer auf geparkten Drohnen; sagen je nach Rang an (`callout_rate`) | – |
| Auf die Kamera schauen macht verwundbar | ✅ neu | `Agent.observing`: sieht mit eigenen Augen kaum etwas, `CAM_AWAY` 0,5 s später schussbereit [S] | – |

## 7. Bombe

| Mechanik | Status | Im Simulator | Lücke |
|---|---|---|---|
| Defuser tragen, fallen lassen, aufnehmen | ✅ | `has_defuser`, `defuser_room` | – |
| Plant nur in der Site, abbrechbar, hörbar | ✅ | `Action.plant`, `planting_room` | – |
| Defuse am gelegten Defuser, abbrechbar, hörbar | ✅ | `Action.defuse` | Defuser zerstören statt entschärfen (Animation gleich): identisch |
| Zwei Bombenräume pro Site | ✅ | `site["rooms"]` | – |

## 8. Gadgets und Fähigkeiten (als Kategorien, keine Operator-Kopien)

| Kategorie | Status | Im Simulator | Lücke |
|---|---|---|---|
| Blendgranate, Splittergranate, Rauch | ✅ | `_effects` | Rauch füllt ganze Räume statt einer Wolke |
| Sprengladung, harter Durchbruch | ✅ | `breach`, `hard_breach` | – |
| Stacheldraht, tragbarer Schild, Impact-Granate | ✅ | `wires`, `shield_room`, `impact` | – |
| Zweit-Gadget: jeder nimmt genau eines | ✅ neu | `personality.ATTACK_GADGETS` (Blend-, Rauch-, Splittergranate, Richtmine) und `DEFEND_GADGETS` (Draht, Schild, Impact, Wurfladung, Annäherungsmelder, Panzerkamera), Häufigkeit [S] | Sichtblocker für Drohnen fehlt; die Wahl hängt an der Persönlichkeit, nicht an Map und Site |
| Wurfladung (Verteidiger) | ✅ neu | `c4` (1 Stück): in den Nachbarraum geworfen und nach 1,6 s gezündet (`C4_DELAY`), aber nur, wenn der Werfer dann noch steht [P]. Schaden nach Abstand zum Einschlag (voll bis 1,3 m, nichts ab 4,2 m), Deckung halbiert, der Wurf streut je nach Können, und wer das Piepen bemerkt, springt weg [S]. Reißt Wände und Luken wie eine starke Granate auf. Wann geworfen wird, ist eine gelernte Entscheidung (`c4`): Gewohnheit beim Plant fast immer, bei zwei Gegnern meist, bei einem selten. Im Schnitt rund 0,2 Kills pro Wurf | kein Wurf durch Boden oder Decke, kein Vorlegen und späteres Zünden |
| Richtmine (Angreifer) | ✅ neu | `claymore` (2 Stück): an eine Innentür des eigenen Raums gelegt (2 s, nach weiteren 1,5 s scharf [P]), wenn man im Gebäude Stellung bezieht; löst nur bei Verteidigern aus (70 bis 140 Schaden [S]). Wer den Laser sieht, schießt sie weg; der Besitzer hört beides und weiß, dass jemand kommt. Gelernte Entscheidung `claymore` | löst selten aus (rund 0,03 pro Runde), weil Roamer selten genau diese Tür nehmen; keine Richtung, kein Legen an Fenstern |
| Annäherungsmelder (Verteidiger) | ✅ neu | `alarm` (2 Stück): in der Vorbereitung an Türen vor der Site; piept, wenn ein Angreifer durchgeht, und jeder Verteidiger in Hörweite (`ALARM_RANGE`) weiß, wo. Wer ihn vorher sieht, schießt ihn weg [S] | – |
| Fallen an Durchgängen (Schaden, Betäuben) | ✅ neu | `trap` (50 Schaden [S]) und `stun_trap` (2,5 s benommen, 1,2 s aufgehalten [S]) an Türen und Fenstern; wer sie bemerkt (Rang, langsam gehen, von der Drohne gesehen), schießt sie weg; der Besitzer hört das Auslösen | keine Verlangsamungs- oder Giftfalle; Fallen an Wänden/Böden fehlen |
| Störsender, Strom auf Wänden | ✅ neu | `jammer`: die Ladung zündet nicht (bleibt erhalten); `shock`: zerstört die Ladung, 10 Schaden [S]. Beide wirken nur an der Wand, an der sie hängen. Das Team merkt es (gescheiterter Versuch oder Drohne) über `Observation.denied` | Störsender stört keine Drohnen; Granaten-Abfänger fehlt |
| Gadgets zerstören (Schuss, EMP) | ✅ neu | Angreifer im Raum des Geräts schießen es ab (`_devices_step`, hörbar); `emp` (2 Stück, Platz 3) legt Geräte im Raum und an seinen Wänden 15 s lahm [P] | Spezialmunition, Zerstören durch Sprengstoff fehlt |
| Aufklärungs-Fähigkeiten (Puls, Schritte lesen, Wand-Scan) | ❌ | – | Paket 4 |
| Heilen/Aufputschen | ❌ | – | Paket 4 |
| Ballistischer Schild in der Hand | ❌ | – | Paket 5 |

## Reihenfolge (nach Wirkung auf realistisches Training)

1. **Paket 1 (dieser Stand): Waffenmodell, Körperbau, am Boden und Wiederbeleben.** Jedes Gefecht
   läuft darüber; ohne Magazin, Distanz und DBNO lernen die Bots falsche Duelle.
2. **Paket 2 (fertig): Verteidiger-Kameras und Info-Spiel.** Verteidiger wissen im Vorbild viel früher,
   wo gepusht wird; Tote geben weiter Info.
3. **Paket 3 (fertig):** Seitenwechsel, Punkte, Verlängerung, gespielte Vorbereitungsphase.
4. **Paket 4 (größtenteils fertig): Gadget-Kategorien.** Fallen, Abwehr gegen den harten Durchbruch, EMP,
   Wurfladung, Richtmine, Annäherungsmelder und Panzerkamera sind da. Offen: Heilen und Aufklärungs-Fähigkeiten.
5. **Paket 5 (begonnen): Aufsätze und Schild.** Der Schalldämpfer ist da. Offen: Visiere, Griffe, Schild in der Hand.
6. **Paket 6 (fertig): Vertikales Spiel** über die Schussbahn durch Böden und Decken (Zerstörungs-Thread).

**Was am 8. Dezember 2026 noch fehlt** (nach Wirkung auf das Training geordnet): Fähigkeiten einzelner Operator als
Kategorien (Heilen, Aufklärung, Schild in der Hand), Freundbeschuss durch Kugeln, Wurfladung durch Boden und
Decke, Visiere und Griffe, Sichtblocker für Drohnen, Operator-Wahl und Bann. Bewegung und Wahrnehmung laufen
weiter in Ticks von 0,25 s, nur das Gefecht hat eine feine Zeitachse. Fast alle Zahlen sind eigene Schätzwerte [S].

## Kalibrierung

Stellschrauben im Simulator (die Rang-Profile im Brain bleiben unverändert):

- `aim.SIGMA_LO` / `aim.SIGMA_HI`: Gesamtfehler des Zielens für die schwächste und stärkste Zielgenauigkeit.
  Eingestellt so, dass im Stand auf 8 m die Trefferquoten der Profile herauskommen (Copper rund 24 %,
  Champion rund 40 %).
- `aim.BODY_AIM` und die Kopfbreite in `aim.BODY`: bestimmen den Headshot-Anteil der Kills. Wie oft ein
  Spieler auf den Kopf zielt, entscheidet die KI (`aim`, Vorgabe nach Rang-Wert `crosshair`).
- Schrotflinte nur bei höchstens einem Verteidiger; sie verliert sonst fast jedes Duell auf Distanz.
- „Erstes Gefecht“ in der Scorecard ist der erste Spieler am Boden oder tot.

Früher gab es stattdessen `weapons.HS_CAL` und `LIMB_SHARE` (Würfeln pro Schuss); beide sind entfallen.

## Schnittstelle (neu in Paket 1)

`Observation`: `weapon`, `weapon_class`, `ammo`, `mag`, `primary_ammo`, `reloading`;
`AgentView.downed`, `AgentView.max_hp`; `EnemyInfo.downed`, `EnemyInfo.dist` (nur bei Sichtkontakt).
`Action`: `reload`, `weapon` (`primary`/`secondary`), `revive` (ID eines Mitspielers am Boden).

Replay: Ereignisse `down`, `revive`, `reload`; `kill.weapon` kann `bleed` sein; pro Frame `down`
(IDs am Boden) und `ammo` (`{id: [hand, schuss, lädt_nach]}`); `loadouts[id]` zusätzlich
`weapon_name`, `secondary`, `build`, `max_hp`. Alte Viewer überspringen unbekannte Felder.

**Paket 2/3:** `Observation.cameras`, `Action.observe`. Replay: `cameras` (ID, Raum, Position),
Ereignisse `cam_spot`, `camera_destroyed`, pro Frame `observing`.

**Zerstörung (Thread „Zerstörung und Wallbangs“, 2026-12-07):** `Observation.barricades`;
`Action.wallbang` (`{"id", "room", "sure"}`: ohne Sicht dorthin schießen, wo man den Gegner vermutet),
`Action.barricade` (Link-Key einer Tür/eines Fensters am eigenen Raum). Replay: `wallbang` mit Schussbahn
(`x, y, z` nach `x2, y2, z2`, `through`: durchschlagene Flächen, `n`: Kugeln), `kill.through` (Kill durch
eine Fläche), `barricade.how` (`melee`/`shot`/`blast`), `barricade_hole`, `barricade_up`.

**Sichtfeld (2026-12-07):** `Action.face` (Nachbarraum oder eigener Raum: dorthin schauen bzw. umsehen, auch
im Laufen). Gelernte Entscheidung `face_sound` (`turn`/`ignore`). Scorecard mit Sichtfeld: 81 von 94
(vorher 78), Gewichte noch nicht neu trainiert.

**Vorbereitungsphase (2026-12-07):** `Brain.prep_drone()` (Plan für die Drohne in der Vorbereitung).
Replay: `prep` (`duration`, `frames` mit t von -45 bis 0: Verteidiger `[id, x, y, z, Raum, Tätigkeit]` und
Drohnen), Ereignis `prep` zusätzlich `undone` (nicht geschaffte Aufgaben) und `drones_lost`, `setup.site_found`;
Ereignisse aus der Vorbereitung stehen bei `t` 0 und tragen die echte Zeit in `prep_t`. Scorecard: 79 von 94
(vorher 81, Unterschied liegt im Rauschen von rund ±4 Punkten Angriffs-Winrate je Zelle).

**Positionssprünge (2026-12-07):** Bots sprangen an Leitern, beim Abseilen, an der Stufe Campfire/Patio, mitten auf
Treppen und (seit dem Bewegungsnetz) an Wegpunkten: 101 Sprünge in 20 Gold-Runden je Map, jetzt 0
(`tests/test_jumps.py`). Die Dachleiter im Lagerhaus hing an einem 28 m entfernten Außenbereich und führt jetzt
von der Gasse aufs Dach. Wer auf der Treppe hält, bleibt auf den Stufen stehen. Replay unverändert.

**Gadgets (2026-12-07):** `Action.devices` (nur `setup()`), `Action.via` (Link-Key für den nächsten Raumwechsel),
`Observation.denied`, `AgentView.slot`, `Brain.setup(..., gadgets=)`. Feste Rollen nach Platz im Team [S]:
Verteidiger 0 Störsender, 1 Strom, 2 Sprengfalle, 3 Betäubungsfalle (je 2); Angreifer 2 harter Durchbruch (2),
3 EMP (2). Replay: Ereignisse `device` (`kind`, Position), `device_destroyed`, `breach_denied` (`how`), `trap`;
`prep.devices`. Gelernte Entscheidung `emp` (`throw`/`keep`).

**Standard-Ausrüstung (2026-12-07):** `Action.melee` (Gegner-ID), `Action.gadget` mit `c4` (Nachbarraum) und
`claymore` (`room`, optional `link`), `Action.devices` kennt zusätzlich `alarm` und `armor_cam`. Gelernte
Entscheidungen `c4` (`throw`/`keep`) und `claymore` (`place`/`keep`). Replay: Ereignis `blast` (`kind` `c4`, Ort),
`alarm`, `device` auch nach Rundenstart (`kind` `claymore`) und für die Panzerkamera (`kind` `armor_cam`, `watch`),
`trap.kind` kann `claymore` sein, `kill.weapon` kann `c4`, `claymore` oder `melee` sein, `loadouts[id].suppressed`,
`cameras[].armored` (Panzerkameras stehen hinter den festen Kameras der Map in der Liste).
Welche Standard-Gadgets es im Vorbild gibt und wie sie grundsätzlich funktionieren, wurde nachgeschlagen (siehe
Quellen); alle Zahlen hier sind eigene Schätzwerte. Abgleich: Die erste Fassung der Wurfladung war viel zu
tödlich. Eine Messung je Gadget (800 Champion-Runden je Variante) zeigte, dass die Wurfladung den Angriff rund 5
Punkte Siegquote kostet und die Richtmine rund 4 (weil dafür Blendgranaten fehlen); Melder und Panzerkamera sind
unauffällig. Danach Wurfladung seltener und schwächer (rund 0,14 Kills pro Runde bei Champion), Richtmine seltener.
Scorecard: 74 von 94 (Lagerhaus 36, Chalet 38; vorher 78). Die Angriffs-Siegquote liegt im Mittel 2 Punkte höher
als vorher, im Lagerhaus in den mittleren Rängen jetzt eher über dem Band: Verteidiger haben seltener Draht und
Schild dabei. Der Unterschied liegt im Rauschen der Scorecard, ist aber eher ein Rückschritt als ein Gewinn.

**Training (2026-12-08):** Das Taktik-Netz kann jetzt auch `face_sound`, `aim`, `emp`, `c4` und `claymore` lernen.
Ein neues Training auf diesem Stand (18.700 Runden) brachte gegen die reinen Regeln +1,2 Punkte Siegquote (im
Messfehler) und eine schlechtere Scorecard (70 statt 74 von 94: mehr Rush, weniger Kopfschüsse, kürzere Runden).
Es wurde deshalb **nicht übernommen**; aktiv bleibt das bisherige Netz, die neuen Entscheidungen folgen der
Gewohnheit des Rangs. Einzelheiten in `LERNEN.md`.

**Kampfmodell (2026-12-07):** `Action.aim` (`head`/`body`), gelernte Entscheidung `aim`. Replay unverändert.
Scorecard mit dem neuen Kampfmodell: 78 von 94 (Lagerhaus 41, Chalet 37; vorher 79, Unterschied im Rauschen),
Headshot-Anteil in 15 von 16 Rang/Map-Kombinationen im Zielband, ohne dass er noch direkt eingestellt wird: Er
ergibt sich aus Zielpunkt, Zielfehler und Trefferfläche. Gewichte noch nicht neu trainiert.

## Quellen zum Nachprüfen der [P]-Regeln

- Lebenspunkte je Rüstungsklasse, DBNO: https://rainbowsix.fandom.com/wiki/Down_But_Not_Out,
  https://tomclancy.wiki.gg/wiki/Rainbow_Six:Armor_and_Speed
- Schaden an Gliedmaßen und Durchschuss: https://rainbowsix.fandom.com/wiki/Bullet_Penetration,
  Ubisoft-Entwicklerblog „Limb Penetration System“
- Ranglisten-Format: https://rainbowsix.fandom.com/wiki/Ranked
- Liste der Standard-Gadgets beider Seiten (Stand Februar 2026):
  https://siege.gg/news/what-are-the-best-gadgets-in-rainbow-six-siege
- Richtmine (Laser, Scharfschalten, löst nur bei Verteidigern aus): https://rainbowsix.fandom.com/wiki/Claymore/Siege

Diese Seiten wurden als Fundstellen notiert, die Zahlen im Simulator stammen nicht daraus.
