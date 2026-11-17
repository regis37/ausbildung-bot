#!/usr/bin/env bash
set -euo pipefail

echo "== system updates"
sudo apt-get update -q
sudo DEBIAN_FRONTEND=noninteractive apt-get -y -q -o Dpkg::Options::=--force-confold upgrade
sudo DEBIAN_FRONTEND=noninteractive apt-get -y -q autoremove

echo "== free memory: stop the firmware updater (useless on a virtual machine)"
sudo systemctl disable --now fwupd-refresh.timer >/dev/null 2>&1 || true
sudo systemctl stop fwupd >/dev/null 2>&1 || true
sudo systemctl mask fwupd >/dev/null

echo "== 2 GB swap file"
if ! sudo swapon --show | grep -q /swapfile; then
    sudo fallocate -l 2G /swapfile
    sudo chmod 600 /swapfile
    sudo mkswap /swapfile >/dev/null
    sudo swapon /swapfile
fi
grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/90-swappiness.conf >/dev/null
sudo sysctl -q -p /etc/sysctl.d/90-swappiness.conf

echo "== Python virtual environments"
sudo DEBIAN_FRONTEND=noninteractive apt-get -y -q install python3.10-venv

echo "== Caddy (HTTPS reverse proxy) from its official repository"
if ! command -v caddy >/dev/null; then
    sudo DEBIAN_FRONTEND=noninteractive apt-get -y -q install debian-keyring debian-archive-keyring apt-transport-https curl gnupg
    curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key | sudo gpg --batch --yes --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt | sudo tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null
    sudo apt-get update -q
    sudo DEBIAN_FRONTEND=noninteractive apt-get -y -q install caddy
fi

echo "== firewall: open 80 and 443 before the final REJECT rule, keep it after a reboot"
for port in 80 443; do
    if ! sudo iptables -C INPUT -p tcp -m state --state NEW -m tcp --dport "$port" -j ACCEPT 2>/dev/null; then
        line=$(sudo iptables -L INPUT --line-numbers -n | awk '$2 == "REJECT" {print $1; exit}')
        sudo iptables -I INPUT "${line:-1}" -p tcp -m state --state NEW -m tcp --dport "$port" -j ACCEPT
    fi
done
sudo netfilter-persistent save >/dev/null

echo "== done"
free -h
[ -f /var/run/reboot-required ] && echo "REBOOT REQUIRED" || true
