#!/usr/bin/env bash
# One-time setup of the `deploy` account, run by hand from the ubuntu account:
#   sudo bash /opt/ausbildung-bot/deploy/setup-deploy-user.sh
# Running it again is safe: it also reinstalls deploy/ausbildung-deploy after a change.
#
# The deploy account can do one thing only: run /usr/local/sbin/ausbildung-deploy through sudo
# (deploy, rollback or status). It has no password and no shell access: its SSH keys, added in
# authorized_keys by the ubuntu account, all carry a forced command.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run it with sudo."; exit 1; }

HERE=$(cd "$(dirname "$0")" && pwd)
DEPLOY_USER=deploy
DEPLOY_HOME=/var/lib/ausbildung-deploy
VENV=/opt/ausbildung-venv

echo "== account $DEPLOY_USER"
if ! id "$DEPLOY_USER" >/dev/null 2>&1; then
    useradd --system --create-home --home-dir "$DEPLOY_HOME" --shell /bin/sh "$DEPLOY_USER"
fi
passwd -l "$DEPLOY_USER" >/dev/null   # no password login; SSH keys still work

echo "== deploy script (root, read-only for everybody else)"
install -o root -g root -m 755 "$HERE/ausbildung-deploy" /usr/local/sbin/ausbildung-deploy

echo "== sudo rule: that script and nothing else"
rule=$(mktemp)
cat > "$rule" <<EOF
# Managed by deploy/setup-deploy-user.sh
$DEPLOY_USER ALL=(root) NOPASSWD: /usr/local/sbin/ausbildung-deploy deploy, /usr/local/sbin/ausbildung-deploy rollback, /usr/local/sbin/ausbildung-deploy status
EOF
visudo -cf "$rule" >/dev/null
install -o root -g root -m 440 "$rule" /etc/sudoers.d/ausbildung-deploy
rm -f "$rule"

echo "== Python packages are installed as $DEPLOY_USER, never as root"
chown -R "$DEPLOY_USER:$DEPLOY_USER" "$VENV"

echo "== SSH keys: owned by root, so the account cannot add keys of its own"
install -d -o root -g root -m 755 "$DEPLOY_HOME/.ssh"
[ -f "$DEPLOY_HOME/.ssh/authorized_keys" ] || install -o root -g root -m 644 /dev/null "$DEPLOY_HOME/.ssh/authorized_keys"
echo "keys: $(grep -c '^[^#]' "$DEPLOY_HOME/.ssh/authorized_keys" || true)"

echo "== check"
sudo -u "$DEPLOY_USER" sudo -n /usr/local/sbin/ausbildung-deploy status
echo "Done. The deploy keys are added in $DEPLOY_HOME/.ssh/authorized_keys (next step)."
