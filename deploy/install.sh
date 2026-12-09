#!/usr/bin/env bash
# R6Ai auf einem Linux-Server einrichten (Debian/Ubuntu, systemd).
#
#   curl -fsSL https://raw.githubusercontent.com/christian-hnl/R6Ai/main/deploy/install.sh | sudo bash
#   (oder im Repo: sudo deploy/install.sh)
#
# Einstellungen über Umgebungsvariablen:
#   DOMAIN=r6.hnl-dev.com   Adresse des Dashboards
#   AUTH=1                  Passwortschutz (Benutzer R6_USER, Passwort R6_PASS; leer = wird erzeugt)
#   LEAGUE=1                zusätzlich Taktik-Netz-Training auf allen freien Kernen
#   EMAIL=                  E-Mail für Let's Encrypt (optional)
#   WEB=auto                auto | nginx | caddy | none (none = nur 127.0.0.1:8765)
#
# Beliebig oft ausführbar: aktualisiert Code, Dienste und Webserver-Konfiguration.
set -euo pipefail

DOMAIN=${DOMAIN:-r6.hnl-dev.com}
AUTH=${AUTH:-1}
R6_USER=${R6_USER:-r6}
R6_PASS=${R6_PASS:-}
LEAGUE=${LEAGUE:-1}
EMAIL=${EMAIL:-}
WEB=${WEB:-auto}
REPO=${REPO:-https://github.com/christian-hnl/R6Ai.git}
BASE=/opt/r6ai
APP=$BASE/app
STATE=/var/lib/r6ai

say() { printf '\n== %s\n' "$*"; }
die() { printf '\nFEHLER: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "bitte mit sudo/root ausführen"
command -v systemctl >/dev/null || die "systemd wird benötigt"

if command -v apt-get >/dev/null; then PKG=apt
elif command -v dnf >/dev/null; then PKG=dnf
else die "nur apt (Debian/Ubuntu) oder dnf (Fedora/RHEL) werden unterstützt"; fi
pkg_install() {
    if [ $PKG = apt ]; then DEBIAN_FRONTEND=noninteractive apt-get install -y -q "$@" >/dev/null
    else dnf install -y -q "$@" >/dev/null; fi
}

say "Pakete (git, python3, venv)"
[ $PKG = apt ] && apt-get update -q >/dev/null
pkg_install git python3 $([ $PKG = apt ] && echo python3-venv) openssl curl
python3 - <<'PY' || die "Python 3.10 oder neuer wird benötigt"
import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)
PY

say "Benutzer und Code ($APP)"
id r6ai >/dev/null 2>&1 || useradd --system --home-dir "$STATE" --shell /usr/sbin/nologin r6ai
mkdir -p "$BASE" "$STATE"
chown r6ai:r6ai "$STATE"
if [ -d "$APP/.git" ]; then
    git -C "$APP" fetch -q origin main && git -C "$APP" reset -q --hard origin/main
else
    git clone -q --depth 50 --branch main "$REPO" "$APP"
fi
echo "Stand: $(git -C "$APP" log -1 --format='%h %s')"
[ -x "$BASE/venv/bin/python" ] || python3 -m venv "$BASE/venv"
"$BASE/venv/bin/pip" install -q --upgrade pip
"$BASE/venv/bin/pip" install -q -r "$APP/requirements.txt"

say "systemd-Dienste (niedrigste Priorität)"
for u in r6ai.slice r6ai-dashboard.service r6ai-league.service r6ai-update.service r6ai-update.timer; do
    install -m 644 "$APP/deploy/$u" /etc/systemd/system/$u
done
chmod +x "$APP/deploy/update.sh"
# Ab systemd 252 gibt es echte Leerlauf-cgroups (cpu.idle=1): noch stärker als CPUWeight=1.
SDV=$(systemctl --version | awk 'NR==1{print $2}' | tr -dc 0-9)
if [ "${SDV:-0}" -ge 252 ]; then
    for u in r6ai.slice r6ai-dashboard.service r6ai-league.service; do
        mkdir -p /etc/systemd/system/$u.d
        printf '[%s]\nCPUWeight=idle\n' "$([ "${u##*.}" = slice ] && echo Slice || echo Service)" \
            > /etc/systemd/system/$u.d/10-idle.conf
    done
    echo "systemd $SDV: CPUWeight=idle aktiv"
else
    echo "systemd $SDV: CPUWeight=1 (idle-cgroups erst ab 252)"
fi
systemctl daemon-reload
systemctl enable -q --now r6ai-dashboard.service r6ai-update.timer
systemctl restart r6ai-dashboard.service
if [ "$LEAGUE" = 1 ]; then
    systemctl enable -q --now r6ai-league.service
else
    systemctl disable -q --now r6ai-league.service 2>/dev/null || true
fi

# ------------------------------------------------------------------ Webserver
listener_on() { ss -ltnpH "( sport = :$1 )" 2>/dev/null | head -1; }
if [ "$WEB" = auto ]; then
    if systemctl is-active -q nginx 2>/dev/null; then WEB=nginx
    elif systemctl is-active -q caddy 2>/dev/null; then WEB=caddy
    elif [ -n "$(listener_on 80)$(listener_on 443)" ]; then
        die "Port 80/443 belegt von: $(listener_on 80) $(listener_on 443)
Den Reverse-Proxy bitte selbst auf http://127.0.0.1:8765 zeigen lassen (Beispiele in $APP/deploy/README.md)
und dann mit WEB=none erneut ausführen."
    else WEB=caddy; fi
fi

if [ "$AUTH" = 1 ] && [ "$WEB" != none ]; then
    PASSFILE=$STATE/dashboard-passwort.txt
    if [ -z "$R6_PASS" ] && [ -f "$PASSFILE" ]; then R6_PASS=$(cat "$PASSFILE"); fi
    if [ -z "$R6_PASS" ]; then R6_PASS=$(openssl rand -base64 18 | tr -dc 'A-Za-z0-9' | head -c 16); fi
    umask 077; printf '%s' "$R6_PASS" > "$PASSFILE"; umask 022
fi

case "$WEB" in
nginx)
    say "nginx für $DOMAIN"
    CONF=/etc/nginx/conf.d/r6ai.conf
    AUTHCONF=""
    if [ "$AUTH" = 1 ]; then
        printf '%s:%s\n' "$R6_USER" "$(openssl passwd -apr1 "$R6_PASS")" > /etc/nginx/r6ai.htpasswd
        chmod 640 /etc/nginx/r6ai.htpasswd
        chgrp www-data /etc/nginx/r6ai.htpasswd 2>/dev/null || chgrp nginx /etc/nginx/r6ai.htpasswd 2>/dev/null \
            || chmod 644 /etc/nginx/r6ai.htpasswd
        AUTHCONF="auth_basic \"R6Ai\"; auth_basic_user_file /etc/nginx/r6ai.htpasswd;"
    fi
    # Eine von certbot erweiterte Datei nicht überschreiben (das Passwort steckt in der htpasswd-Datei)
    if ! grep -q "managed by Certbot" "$CONF" 2>/dev/null; then
        sed -e "s/__DOMAIN__/$DOMAIN/g" -e "s|#__AUTH__|$AUTHCONF|" "$APP/deploy/nginx-r6ai.conf" > "$CONF"
    fi
    nginx -t -q && systemctl reload nginx
    if ! grep -q "managed by Certbot" "$CONF"; then
        command -v certbot >/dev/null || pkg_install certbot python3-certbot-nginx || true
        if command -v certbot >/dev/null; then
            certbot --nginx -n --agree-tos --redirect -d "$DOMAIN" \
                $([ -n "$EMAIL" ] && echo "-m $EMAIL" || echo "--register-unsafely-without-email") \
                || echo "HINWEIS: Zertifikat fehlgeschlagen (zeigt $DOMAIN schon auf diesen Server?). Später: certbot --nginx -d $DOMAIN"
        fi
    fi
    ;;
caddy)
    say "Caddy für $DOMAIN (HTTPS automatisch)"
    if ! command -v caddy >/dev/null; then
        pkg_install caddy || die "Caddy konnte nicht installiert werden (WEB=nginx versuchen)"
        # Frisch installiert: die Beispielseite auf :80 ersetzen, damit HTTP sauber auf HTTPS umleitet
        printf '# Verwaltet von R6Ai deploy/install.sh\nimport conf.d/*\n' > /etc/caddy/Caddyfile
    fi
    mkdir -p /etc/caddy/conf.d
    grep -q 'import conf.d/\*' /etc/caddy/Caddyfile 2>/dev/null || printf '\nimport conf.d/*\n' >> /etc/caddy/Caddyfile
    AUTHBLOCK=""
    if [ "$AUTH" = 1 ]; then
        AUTHBLOCK="basic_auth {
        $R6_USER $(caddy hash-password --plaintext "$R6_PASS")
    }"
        # ältere Caddy-Versionen (< 2.8) kennen nur "basicauth"
        caddy version | grep -qE '^v2\.[0-7]\.' && AUTHBLOCK=${AUTHBLOCK/basic_auth/basicauth}
    fi
    cat > /etc/caddy/conf.d/r6ai <<EOF
$DOMAIN {
    encode gzip
    $AUTHBLOCK
    reverse_proxy 127.0.0.1:8765
}
EOF
    caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null
    systemctl enable -q --now caddy
    systemctl reload caddy
    ;;
none) say "Kein Webserver eingerichtet: Dashboard läuft auf 127.0.0.1:8765" ;;
*) die "WEB=$WEB unbekannt" ;;
esac

say "Prüfen"
for i in $(seq 1 30); do curl -fsS -o /dev/null http://127.0.0.1:8765/api/state && break; sleep 2; done
curl -fsS -o /dev/null http://127.0.0.1:8765/api/state && echo "Dashboard antwortet lokal" || echo "WARNUNG: Dashboard antwortet (noch) nicht: journalctl -u r6ai-dashboard"
systemctl --no-pager --lines=0 status r6ai-dashboard r6ai-league 2>/dev/null | grep -E '●|Active:' || true
echo
echo "Fertig: https://$DOMAIN"
if [ "$AUTH" = 1 ] && [ "$WEB" != none ]; then
    echo "Login: $R6_USER / Passwort steht in $STATE/dashboard-passwort.txt (sudo cat ...)"
fi
