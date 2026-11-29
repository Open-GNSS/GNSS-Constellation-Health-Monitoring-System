#!/usr/bin/env bash
# Run by opengnss-update.timer every 5 minutes, as root (installed as /usr/local/sbin/opengnss-update).
# Moves /opt/opengnss to the newest main and restarts only the apps a change can affect. If the dashboard is not
# healthy within a minute of a restart, the server goes back to the commit that was running and skips the bad commit
# until main moves past it, so a broken push never takes the dashboard down for more than a minute.
set -euo pipefail
APP=/opt/opengnss
SKIP=/var/lib/opengnss/skip-commit
cd "$APP"
as() { runuser -u opengnss -- "$@"; }

healthy() {
    for _ in $(seq 30); do
        curl -fsS -o /dev/null http://127.0.0.1:8501/_stcore/health && return 0
        sleep 2
    done
    return 1
}

move_to() {   # commit, list of changed files
    as git reset -q --hard "$1"
    if grep -qx requirements.txt <<<"$2"; then as .venv/bin/pip install -q -r requirements.txt; fi
}

as git fetch -q origin main
old=$(as git rev-parse HEAD)
new=$(as git rev-parse origin/main)
[ "$old" = "$new" ] && exit 0
[ -f "$SKIP" ] && [ "$(cat "$SKIP")" = "$new" ] && exit 0
changed=$(as git diff --name-only "$old" "$new")

if ! move_to "$new" "$changed"; then
    move_to "$old" "$changed"
    echo "$new" > "$SKIP"
    echo "could not install $new's requirements; staying on $old" >&2
    exit 1
fi

# The paths the dashboard never reads: a change only there leaves the dashboard running.
if grep -vqE '^(docs/|tests/|console/|admin\.py$|cloudflare/|server/)|\.md$' <<<"$changed"; then
    systemctl restart opengnss-dashboard
    if ! healthy; then
        move_to "$old" "$changed"
        systemctl restart opengnss-dashboard
        echo "$new" > "$SKIP"
        echo "dashboard unhealthy on $new; rolled back to $old" >&2
        exit 1
    fi
fi
if systemctl is-enabled -q opengnss-console && grep -vqE '^(tests/|cloudflare/)' <<<"$changed"; then
    systemctl restart opengnss-console
fi
if grep -q '^server/' <<<"$changed"; then   # the next run uses the new units and this script's new version
    install -m 755 server/update.sh /usr/local/sbin/opengnss-update
    cp server/*.service server/*.timer /etc/systemd/system/
    systemctl daemon-reload
fi
