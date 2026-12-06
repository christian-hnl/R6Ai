# Geräusche im Dashboard

Alle Geräusche im Trainings-Dashboard (`tools/sound.js`) werden zur Laufzeit im Browser mit der
Web-Audio-API erzeugt: weißes Rauschen, Oszillatoren, Filter und Hüllkurven. Es gibt **keine
Audiodateien** und keine Samples. Nichts ist aus Rainbow Six Siege oder einem anderen Spiel
extrahiert, aufgenommen oder nachgebaut; die Klänge sind eigene, generische Synthese
(Schritte, Schüsse, Explosionen, Holz, Hydraulik, Drohnenmotor, Pieptöne).

Bewegung: Gehen/Rennen/Sprinten sind Schritte (Holzboden bzw. Kies/Schnee draußen), Schleichen und
vorsichtiges Gehen ein leises Abrollen mit Stoffgeräusch, Liegen/Kriechen ein Schleifen mit Ellbogen und
leise klappernder Ausrüstung. Hinhocken, Hinlegen und Aufstehen haben ein kurzes Stoff- bzw.
Aufprallgeräusch. Wer bewusst still steht (Bewegungsart `still`), macht keinen Ton.
Zerstörung: Einschüsse in Wände/Böden klingen nach splitterndem Gips, Nahkampf nach Holz.

Lizenz: wie der Rest dieses Repositorys (eigene Arbeit). Keine Fremdlizenzen nötig.

Bedienung: Knopf „Ton“ unter der 3D-Ansicht oder Taste `M`, daneben die Lautstärke.
Der Zuhörer sitzt beim verfolgten Spieler (Verfolgen, Ego-Sicht), sonst an der Kamera.
Wände zwischen Quelle und Zuhörer dämpfen den Klang und machen ihn dumpfer.
