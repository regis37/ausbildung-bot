#!/usr/bin/env bash
set -euo pipefail

ARCHIVE="${1:?usage: install.sh <release.tar.gz>}"
APP=/opt/ausbildung-bot
VENV=/opt/ausbildung-venv
DATA=/srv/ausbildung-bot
SERVICE_USER=ausbildung
PYTHON="$VENV/bin/python"

if systemctl is-active --quiet ausbildung-auto.service; then
    echo "An automatic run is in progress: deploy again when it is finished (systemctl status ausbildung-auto)."
    exit 1
fi

echo "== service account and data folders"
id "$SERVICE_USER" >/dev/null 2>&1 || sudo useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin "$SERVICE_USER"
sudo mkdir -p "$DATA"/{data,candidates,templates,documents,letters,output,backups}
sudo chown -R "$SERVICE_USER:$SERVICE_USER" "$DATA"
sudo chmod -R o-rwx "$DATA"

echo "== code: unpack the new release next to the current one, then swap"
sudo rm -rf "$APP.new"
sudo mkdir -p "$APP.new"
sudo tar -xzf "$ARCHIVE" -C "$APP.new"

echo "== Python packages"
[ -x "$PYTHON" ] || sudo python3 -m venv "$VENV"
if id deploy >/dev/null 2>&1; then
    # Once setup-deploy-user.sh has run, the venv belongs to the deploy account: never run its Python as root.
    sudo runuser -u deploy -- env HOME=/var/lib/ausbildung-deploy "$PYTHON" -m pip install -q --disable-pip-version-check --only-binary :all: -r "$APP.new/requirements.txt"
else
    sudo "$PYTHON" -m pip install -q --upgrade pip
    sudo "$PYTHON" -m pip install -q -r "$APP.new/requirements.txt"
fi

echo "== master key for the mailbox passwords (outside the data folder, so not in its backups)"
sudo install -d -m 750 -o root -g "$SERVICE_USER" /etc/ausbildung-bot
if ! sudo test -f /etc/ausbildung-bot/master.key; then
    sudo "$PYTHON" -c "from cryptography.fernet import Fernet; import sys; sys.stdout.write(Fernet.generate_key().decode())" | sudo tee /etc/ausbildung-bot/master.key >/dev/null
    echo "master key created"
fi
sudo chown root:"$SERVICE_USER" /etc/ausbildung-bot/master.key
sudo chmod 640 /etc/ausbildung-bot/master.key

sudo rm -rf "$APP.old"
[ -d "$APP" ] && sudo mv "$APP" "$APP.old"
sudo mv "$APP.new" "$APP"

echo "== database"
if ! sudo test -f "$DATA/data/bot.db"; then
    sudo -u "$SERVICE_USER" env AUSBILDUNG_BOT_ROOT="$DATA" bash -c "cd '$APP' && '$PYTHON' -c 'from ausbildung_bot import storage; storage.SqliteStorage().close()'"
    echo "empty database created"
fi

sudo install -m 755 "$APP/deploy/ausbildung-bot" /usr/local/bin/ausbildung-bot
if id deploy >/dev/null 2>&1; then sudo install -o root -g root -m 755 "$APP/deploy/ausbildung-deploy" /usr/local/sbin/ausbildung-deploy; fi

echo "== systemd services and timers"
sudo install -m 644 "$APP"/deploy/systemd/* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ausbildung-backup.timer >/dev/null
sudo systemctl enable ausbildung-web.service >/dev/null
sudo systemctl restart ausbildung-web.service
# an enabled timer picks up a changed schedule only when restarted
if systemctl is-enabled --quiet ausbildung-auto.timer 2>/dev/null; then sudo systemctl restart ausbildung-auto.timer; fi

echo "== Caddy"
sudo install -m 644 "$APP/deploy/Caddyfile" /etc/caddy/Caddyfile
sudo -u caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1 || sudo -u caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
sudo systemctl reload caddy

for attempt in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null http://127.0.0.1:8000/login && break; sleep 1; done
systemctl is-active ausbildung-web.service
curl -s -o /dev/null -w "local check: HTTP %{http_code}\n" http://127.0.0.1:8000/login
echo "automatic runs: $(systemctl is-enabled ausbildung-auto.timer 2>/dev/null || echo disabled)"
rm -f "$ARCHIVE"
