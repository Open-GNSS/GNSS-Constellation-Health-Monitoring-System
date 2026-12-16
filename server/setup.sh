#!/usr/bin/env bash
# One-time setup of the OpenGNSS server: a Google Compute Engine e2-micro (always-free tier) running Debian 12.
# Safe to run again. See docs/infrastructure.md for creating the machine and the tunnel. Run as root:
#   sudo bash setup.sh <tunnel-id> <commit>
# Before it runs, copy in:
#   /etc/cloudflared/<tunnel-id>.json      the tunnel's credentials (from `cloudflared tunnel create`)
#   /etc/opengnss/dashboard.env            the dashboard's settings (see server/opengnss-dashboard.service)
#   /etc/opengnss/console-secrets.toml     optional: the console's secrets.toml; without it the console stays off
# setup.sh is the only root entrypoint; deploy jobs remain non-root.
set -euo pipefail
TUNNEL_ID=${1:?usage: setup.sh <tunnel-id> <commit>}
SETUP_COMMIT=${2:?usage: setup.sh <tunnel-id> <commit>}
REPO=https://github.com/Open-GNSS/GNSS-Constellation-Health-Monitoring-System.git
APP_ROOT=/opt/opengnss
REPO_DIR="$APP_ROOT/repo"
RELEASES_DIR="$APP_ROOT/releases"
VENV_ROOT="$APP_ROOT/venvs"
CURRENT_LINK="$APP_ROOT/current"
DEPLOY_USER=opengnss-deploy
DEPLOY_GROUP=opengnss-deploy
UPDATE_STATE_DIR=/var/lib/opengnss-update
DASHBOARD_RELEASE_FILE="$UPDATE_STATE_DIR/dashboard-release"
CONSOLE_RELEASE_FILE="$UPDATE_STATE_DIR/console-release"
SETUP_SOURCE_ROOT=$(mktemp -d /tmp/opengnss-setup-source.XXXXXX)

cleanup_setup_source() {
    rm -rf "$SETUP_SOURCE_ROOT"
    systemctl start opengnss-update.timer 2>/dev/null || true   # a failed setup must not leave updates stopped
}
trap cleanup_setup_source EXIT

record_service_release() {   # state file, release dir
    local state_file=$1
    local release_dir=$2
    { [ -f "$state_file" ] && tail -n 1 "$state_file"; printf "%s\n" "$release_dir"; } >"$state_file.tmp"   # last two, as update.sh
    mv -f "$state_file.tmp" "$state_file"
    chown "$DEPLOY_USER:$DEPLOY_GROUP" "$state_file"
    chmod 644 "$state_file"
}

stop_update_unit() {   # unit name
    local unit=$1
    local output=""
    if output=$(systemctl stop "$unit" 2>&1); then
        return 0
    fi
    if grep -qi "not loaded" <<<"$output"; then
        return 0
    fi
    printf "%s\n" "$output" >&2
    return 1
}

apt-get update -q
apt-get install -y -q git python3-venv curl unattended-upgrades   # unattended-upgrades applies security fixes daily

# 1 GB of memory holds both apps; swap takes a spike instead of the out-of-memory killer
if [ ! -f /swapfile ]; then
    fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
    echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# No update may run while the checkout changes hands; the timer starts again at the end.
stop_update_unit opengnss-update.timer
stop_update_unit opengnss-update.service

id opengnss >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/opengnss --shell /usr/sbin/nologin opengnss
id opengnss-console >/dev/null 2>&1 \
    || useradd --system --home-dir /var/lib/opengnss-console --shell /usr/sbin/nologin opengnss-console
id "$DEPLOY_USER" >/dev/null 2>&1 \
    || useradd --system --create-home --home-dir /var/lib/opengnss-deploy --shell /usr/sbin/nologin "$DEPLOY_USER"
install -d -o opengnss-console -g opengnss-console -m 700 /var/lib/opengnss-console /var/lib/opengnss-console/.streamlit

install -d -o "$DEPLOY_USER" -g "$DEPLOY_GROUP" "$APP_ROOT" "$RELEASES_DIR" "$VENV_ROOT"
chmod -R go-w "$APP_ROOT"

if [ ! -d "$REPO_DIR/.git" ]; then
    if [ -d "$APP_ROOT/.git" ]; then
        runuser -u "$DEPLOY_USER" -- git clone -q "$APP_ROOT" "$REPO_DIR"
    else
        runuser -u "$DEPLOY_USER" -- git clone -q "$REPO" "$REPO_DIR"
    fi
fi
runuser -u "$DEPLOY_USER" -- git -C "$REPO_DIR" remote set-url origin "$REPO"

if ! runuser -u "$DEPLOY_USER" -- git -C "$REPO_DIR" cat-file -e "$SETUP_COMMIT^{commit}" >/dev/null 2>&1; then
    runuser -u "$DEPLOY_USER" -- git -C "$REPO_DIR" fetch -q origin "$SETUP_COMMIT" || true
fi
if ! runuser -u "$DEPLOY_USER" -- git -C "$REPO_DIR" cat-file -e "$SETUP_COMMIT^{commit}" >/dev/null 2>&1; then
    echo "Commit $SETUP_COMMIT is not available in $REPO_DIR." >&2
    exit 1
fi
# Root installs its files from its own fetch of the reviewed commit, never from the deploy user's checkout (and git
# refuses a root command in a checkout another user owns).
git init -q "$SETUP_SOURCE_ROOT/git"
git -C "$SETUP_SOURCE_ROOT/git" fetch -q --depth 1 "$REPO" "$SETUP_COMMIT"
git -C "$SETUP_SOURCE_ROOT/git" archive FETCH_HEAD server | tar -x -C "$SETUP_SOURCE_ROOT"
SOURCE_DIR="$SETUP_SOURCE_ROOT/server"
if [ ! -f "$SOURCE_DIR/opengnss-dashboard.service" ]; then
    echo "Could not locate server/ in commit $SETUP_COMMIT." >&2
    exit 1
fi

target_commit="$SETUP_COMMIT"
release_dir="$RELEASES_DIR/$target_commit"
if [ ! -d "$release_dir" ]; then
    release_tmp="$RELEASES_DIR/.release-$target_commit.$$"
    runuser -u "$DEPLOY_USER" -- mkdir -p "$release_tmp"
    runuser -u "$DEPLOY_USER" -- bash -lc "set -euo pipefail; git -C '$REPO_DIR' archive '$target_commit' | tar -x -C '$release_tmp'"
    runuser -u "$DEPLOY_USER" -- mv "$release_tmp" "$release_dir"
fi

req_hash=$(sha256sum "$release_dir/requirements.txt" | awk '{print $1}')
venv_dir="$VENV_ROOT/$req_hash"
# Built where it lives (a venv cannot be moved) and marked ready only once Streamlit starts from it, as update.sh does
if [ ! -f "$venv_dir/.ready" ]; then
    if ! { [ -d "$venv_dir" ] && runuser -u "$DEPLOY_USER" -- "$venv_dir/bin/streamlit" version >/dev/null 2>&1; }; then
        runuser -u "$DEPLOY_USER" -- rm -rf "$venv_dir"
        runuser -u "$DEPLOY_USER" -- python3 -m venv "$venv_dir"
        runuser -u "$DEPLOY_USER" -- "$venv_dir/bin/pip" install -q -r "$release_dir/requirements.txt"
        runuser -u "$DEPLOY_USER" -- "$venv_dir/bin/streamlit" version >/dev/null
    fi
    runuser -u "$DEPLOY_USER" -- touch "$venv_dir/.ready"
fi
runuser -u "$DEPLOY_USER" -- ln -sfn "$venv_dir" "$release_dir/.venv"
runuser -u "$DEPLOY_USER" -- "$release_dir/.venv/bin/python" -m compileall -q "$release_dir" >/dev/null || true

current_target=$(readlink -f "$CURRENT_LINK" 2>/dev/null || true)
if [ "$current_target" != "$release_dir" ]; then
    current_tmp="$APP_ROOT/.current.next.$$"
    runuser -u "$DEPLOY_USER" -- ln -sfn "$release_dir" "$current_tmp"
    runuser -u "$DEPLOY_USER" -- mv -Tf "$current_tmp" "$CURRENT_LINK"
fi

if [ -d "$APP_ROOT/.venv" ] && [ ! -L "$APP_ROOT/.venv" ]; then
    echo "Legacy venv preserved at $APP_ROOT/.venv while services switch to /opt/opengnss/current." >&2
    echo "After both apps restart on the new layout, remove it manually with: sudo rm -rf $APP_ROOT/.venv" >&2
fi

install -d -m 700 /etc/opengnss
install -d -o "$DEPLOY_USER" -g "$DEPLOY_GROUP" -m 755 "$UPDATE_STATE_DIR"
touch /etc/opengnss/dashboard.env
touch /etc/opengnss/healthchecks-key
chmod 600 /etc/opengnss/*
if [ -f /etc/opengnss/console-secrets.toml ]; then
    install -o opengnss-console -g opengnss-console -m 600 /etc/opengnss/console-secrets.toml \
        /var/lib/opengnss-console/.streamlit/secrets.toml
fi

visudo -cf "$SOURCE_DIR/opengnss-deploy.sudoers"
install -m 440 -o root -g root "$SOURCE_DIR/opengnss-deploy.sudoers" /etc/sudoers.d/opengnss-deploy
rm -f /var/lib/opengnss/skip-commit /var/lib/opengnss-update/skip-commit   # a person re-applying clears any skipped commit

install -m 755 "$SOURCE_DIR/update.sh" /usr/local/sbin/opengnss-update
install -m 755 "$SOURCE_DIR/history-pull.sh" /usr/local/sbin/opengnss-history-pull
# A running dashboard keeps its old unit (and environment) until it restarts. Restarting drops open pages for a
# few seconds, so it happens only when the dashboard's own unit changed, and only if it was already running.
cmp -s "$SOURCE_DIR/opengnss-dashboard.service" /etc/systemd/system/opengnss-dashboard.service && dashboard_unit_same=1 || dashboard_unit_same=0
systemctl is-active -q opengnss-dashboard && dashboard_was_active=1 || dashboard_was_active=0
cp "$SOURCE_DIR"/*.service "$SOURCE_DIR"/*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now opengnss-dashboard opengnss-history.timer
systemctl enable opengnss-update.timer
if [ "$dashboard_was_active" = 0 ] && systemctl is-active -q opengnss-dashboard; then
    record_service_release "$DASHBOARD_RELEASE_FILE" "$release_dir"
fi
if [ "$dashboard_unit_same" = 0 ] && systemctl is-active -q opengnss-dashboard; then
    systemctl restart opengnss-dashboard
    record_service_release "$DASHBOARD_RELEASE_FILE" "$release_dir"
fi

if [ ! -L /var/lib/opengnss-history/current ] && [ -d /var/lib/opengnss-history/archive/orbits/space-track-history ]; then
    ln -sfn /var/lib/opengnss-history/archive /var/lib/opengnss-history/current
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
sed "s/TUNNEL_ID/$TUNNEL_ID/g" "$SOURCE_DIR/cloudflared.yml" > /etc/cloudflared/config.yml.new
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
    if systemctl enable opengnss-console && systemctl restart opengnss-console; then
        record_service_release "$CONSOLE_RELEASE_FILE" "$release_dir"
    else
        echo "the console did not start" >&2
    fi
fi
systemctl start opengnss-update.timer
systemctl --no-pager status opengnss-dashboard cloudflared | grep -E "Active|●" || true   # a report, never a failure
