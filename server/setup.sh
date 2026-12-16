#!/usr/bin/env bash
# One-time setup of the OpenGNSS server: a Google Compute Engine e2-micro (always-free tier) running Debian 12.
# Safe to run again. See docs/infrastructure.md for creating the machine and the tunnel. Run as root:
#   sudo bash setup.sh <tunnel-id>
# Before it runs, copy in:
#   /etc/cloudflared/<tunnel-id>.json      the tunnel's credentials (from `cloudflared tunnel create`)
#   /etc/opengnss/dashboard.env            the dashboard's settings (see server/opengnss-dashboard.service)
#   /etc/opengnss/console-secrets.toml     optional: the console's secrets.toml; without it the console stays off
# The checkout and its virtual environment belong to opengnss-deploy; each app runs as its own user and can only read them.
set -euo pipefail
TUNNEL_ID=${1:?usage: setup.sh <tunnel-id>}
REPO=https://github.com/Open-GNSS/GNSS-Constellation-Health-Monitoring-System.git
APP=/opt/opengnss

apt-get update -q
apt-get install -y -q git python3-venv curl unattended-upgrades   # unattended-upgrades applies security fixes daily

# 1 GB of memory holds both apps; swap takes a spike instead of the out-of-memory killer
if [ ! -f /swapfile ]; then
    fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
    echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# No update may run while the checkout changes hands; the timer starts again at the end.
if [ -f /etc/systemd/system/opengnss-update.timer ]; then   # absent only on a first setup
    systemctl stop opengnss-update.timer opengnss-update.service
fi

id opengnss >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/opengnss --shell /usr/sbin/nologin opengnss
id opengnss-console >/dev/null 2>&1 \
    || useradd --system --home-dir /var/lib/opengnss-console --shell /usr/sbin/nologin opengnss-console
id opengnss-deploy >/dev/null 2>&1 \
    || useradd --system --create-home --home-dir /var/lib/opengnss-deploy --shell /usr/sbin/nologin opengnss-deploy
install -d -o opengnss-console -g opengnss-console -m 700 /var/lib/opengnss-console /var/lib/opengnss-console/.streamlit

install -d -o opengnss-deploy -g opengnss-deploy "$APP"
[ -d "$APP/.git" ] || runuser -u opengnss-deploy -- git clone -q "$REPO" "$APP"
[ -d "$APP/server" ] || cp -r "$(dirname "$(readlink -f "$0")")" "$APP/server"   # before server/ is on main
chown -R opengnss-deploy:opengnss-deploy "$APP"
chmod -R go-w "$APP"
runuser -u opengnss-deploy -- python3 -m venv "$APP/.venv"
runuser -u opengnss-deploy -- "$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"
runuser -u opengnss-deploy -- "$APP/.venv/bin/python" -m compileall -q "$APP" >/dev/null || true   # the apps cannot write __pycache__ themselves

install -d -m 700 /etc/opengnss
touch /etc/opengnss/dashboard.env
chmod 600 /etc/opengnss/*
if [ -f /etc/opengnss/console-secrets.toml ]; then
    install -o opengnss-console -g opengnss-console -m 600 /etc/opengnss/console-secrets.toml \
        /var/lib/opengnss-console/.streamlit/secrets.toml
fi

visudo -cf "$APP/server/opengnss-deploy.sudoers"
install -m 440 -o root -g root "$APP/server/opengnss-deploy.sudoers" /etc/sudoers.d/opengnss-deploy
rm -f /var/lib/opengnss/skip-commit /var/lib/opengnss-update/skip-commit   # a person re-applying clears any skipped commit

install -m 755 "$APP/server/update.sh" /usr/local/sbin/opengnss-update
install -m 755 "$APP/server/history-pull.sh" /usr/local/sbin/opengnss-history-pull
# A running dashboard keeps its old unit (and environment) until it restarts. Restarting drops open pages for a
# few seconds, so it happens only when the dashboard's own unit changed, and only if it was already running.
cmp -s "$APP/server/opengnss-dashboard.service" /etc/systemd/system/opengnss-dashboard.service && dashboard_unit_same=1 || dashboard_unit_same=0
cp "$APP"/server/*.service "$APP"/server/*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now opengnss-dashboard opengnss-update.timer opengnss-history.timer
if [ "$dashboard_unit_same" = 0 ] && systemctl is-active -q opengnss-dashboard; then
    systemctl restart opengnss-dashboard
fi

if [ ! -f /etc/opengnss/archive-read-key ]; then
    echo "Create /etc/opengnss/archive-read-key with: ssh-keygen -t ed25519 -N \"\" -f /etc/opengnss/archive-read-key, then add /etc/opengnss/archive-read-key.pub as a read-only deploy key on Open-GNSS/GNSS-Constellation-Health-Monitoring-System-archive."
fi

# The tunnel comes before the optional console, so a console that fails to start cannot keep the dashboard offline
if ! command -v cloudflared >/dev/null; then
    curl -fsSL -o /tmp/cloudflared.deb https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb
    dpkg -i /tmp/cloudflared.deb
fi
# Restarting the tunnel drops every open page for a few seconds, so it restarts only when its settings changed.
sed "s/TUNNEL_ID/$TUNNEL_ID/g" "$APP/server/cloudflared.yml" > /etc/cloudflared/config.yml.new
if [ ! -f /etc/systemd/system/cloudflared.service ]; then
    mv /etc/cloudflared/config.yml.new /etc/cloudflared/config.yml
    cloudflared service install
elif cmp -s /etc/cloudflared/config.yml.new /etc/cloudflared/config.yml; then
    rm /etc/cloudflared/config.yml.new
else
    mv /etc/cloudflared/config.yml.new /etc/cloudflared/config.yml
    systemctl restart cloudflared
fi

if [ -f /var/lib/opengnss-console/.streamlit/secrets.toml ]; then
    systemctl enable opengnss-console && systemctl restart opengnss-console || echo "the console did not start" >&2
fi
systemctl --no-pager status opengnss-dashboard cloudflared | grep -E "Active|●"
