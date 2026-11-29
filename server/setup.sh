#!/usr/bin/env bash
# One-time setup of the OpenGNSS server: a Google Compute Engine e2-micro (always-free tier) running Debian 12.
# Safe to run again. See docs/infrastructure.md for creating the machine and the tunnel. Run as root:
#   sudo bash setup.sh <tunnel-id>
# Before it runs, copy in:
#   /etc/cloudflared/<tunnel-id>.json      the tunnel's credentials (from `cloudflared tunnel create`)
#   /etc/opengnss/dashboard.env            the dashboard's settings (see server/opengnss-dashboard.service)
#   /etc/opengnss/console-secrets.toml     optional: the console's secrets.toml; without it the console stays off
set -euo pipefail
TUNNEL_ID=${1:?usage: setup.sh <tunnel-id>}
REPO=https://github.com/SumanthVarma798/GNSS-Constellation-Health-Monitoring-System.git
APP=/opt/opengnss

apt-get update -q
apt-get install -y -q git python3-venv curl unattended-upgrades   # unattended-upgrades applies security fixes daily

# 1 GB of memory holds both apps; swap takes a spike instead of the out-of-memory killer
if [ ! -f /swapfile ]; then
    fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
    echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

id opengnss >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/opengnss --shell /usr/sbin/nologin opengnss
[ -d "$APP/.git" ] || git clone -q "$REPO" "$APP"
[ -d "$APP/server" ] || cp -r "$(dirname "$(readlink -f "$0")")" "$APP/server"   # before server/ is on main
chown -R opengnss: "$APP"
runuser -u opengnss -- python3 -m venv "$APP/.venv"
runuser -u opengnss -- "$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"

install -d -m 700 /etc/opengnss
touch /etc/opengnss/dashboard.env
chmod 600 /etc/opengnss/*
install -d -o opengnss -m 700 /var/lib/opengnss-console /var/lib/opengnss-console/.streamlit
if [ -f /etc/opengnss/console-secrets.toml ]; then
    install -o opengnss -m 600 /etc/opengnss/console-secrets.toml /var/lib/opengnss-console/.streamlit/secrets.toml
fi

install -m 755 "$APP/server/update.sh" /usr/local/sbin/opengnss-update
cp "$APP"/server/*.service "$APP"/server/*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now opengnss-dashboard opengnss-update.timer
if [ -f /var/lib/opengnss-console/.streamlit/secrets.toml ]; then systemctl enable --now opengnss-console; fi

if ! command -v cloudflared >/dev/null; then
    curl -fsSL -o /tmp/cloudflared.deb https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb
    dpkg -i /tmp/cloudflared.deb
fi
sed "s/TUNNEL_ID/$TUNNEL_ID/g" "$APP/server/cloudflared.yml" > /etc/cloudflared/config.yml
if [ -f /etc/systemd/system/cloudflared.service ]; then systemctl restart cloudflared; else cloudflared service install; fi
systemctl --no-pager status opengnss-dashboard cloudflared | grep -E "Active|●"
