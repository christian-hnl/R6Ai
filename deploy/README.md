# R6Ai auf einem Server (r6.hnl-dev.com)

Ein Befehl richtet alles ein (Debian/Ubuntu mit systemd, Python ≥ 3.10):

```bash
curl -fsSL https://raw.githubusercontent.com/christian-hnl/R6Ai/main/deploy/install.sh | sudo bash
# Varianten: sudo DOMAIN=r6.hnl-dev.com AUTH=0 LEAGUE=0 WEB=nginx bash install.sh
```

Was danach läuft:

| Dienst | Aufgabe |
|---|---|
| `r6ai-dashboard` | `python -m r6sim.train`: Live-Dashboard auf 127.0.0.1:8765 + Dauer-Training (Strategie-Lernen, 1 Kern). Lernstand in `/var/lib/r6ai/training.json`. |
| `r6ai-league` | `python -m r6sim.league` auf allen freien Kernen, Blöcke von 4 h, startet sich selbst neu. Ergebnis nur in `/var/lib/r6ai/tactic_weights_server.json` (Kandidat, wird **nicht** automatisch ins Repo übernommen). |
| `r6ai-update.timer` | täglich 04:30: `main` holen, Dienste nur bei Änderungen neu starten. |
| Caddy oder nginx | HTTPS für `r6.hnl-dev.com` → 127.0.0.1:8765, optional Passwortschutz. |

## Niedrigste Priorität

Beide Rechendienste liegen in `r6ai.slice` und laufen mit

- `CPUSchedulingPolicy=idle` (SCHED_IDLE): bekommt CPU nur, wenn sonst niemand rechnen will,
- `CPUWeight=idle` (ab systemd 252, sonst `CPUWeight=1`) und `Nice=19`,
- `IOSchedulingClass=idle`, `IOWeight=1`: Festplatte nur im Leerlauf,
- `MemoryHigh`/`MemoryMax` (zusammen höchstens 50 % RAM) und `OOMScoreAdjust=1000`: bei Speichernot wird R6Ai zuerst beendet.

Gemessen (4 Kerne): allein 18 Trainingsrunden in 20 s; mit Volllast auf allen Kernen praktisch 0, und die Last lief genauso schnell wie ohne R6Ai.
Folge: ist der Server voll ausgelastet, reagiert auch das Dashboard nur noch sehr langsam (gleicher Prozess).

## Bedienung

```bash
systemctl status r6ai-dashboard r6ai-league
journalctl -u r6ai-league -f              # Lernfortschritt der Liga
sudo systemctl stop r6ai-league           # Liga anhalten (disable = auch nach Neustart aus)
sudo /opt/r6ai/app/deploy/update.sh       # sofort aktualisieren
sudo cat /var/lib/r6ai/dashboard-passwort.txt
```

Läuft schon ein anderer Reverse-Proxy (Docker/Traefik, Apache …), bricht `install.sh` vor dem Webserver-Teil ab.
Dann den Proxy selbst auf `http://127.0.0.1:8765` zeigen lassen und mit `WEB=none` erneut ausführen.
