#!/usr/bin/env bash
# Run by opengnss-update.timer every 5 minutes, as opengnss-deploy (installed as /usr/local/sbin/opengnss-update).
# Moves /opt/opengnss to the newest main and restarts only the apps a change can affect. If the dashboard is not
# healthy within a minute of a restart, the server goes back to the commit that was running and skips the bad commit
# until main moves past it, so a broken push never takes the dashboard down for more than a minute.
# Main can no longer change what runs as root; changes under server/ are applied by a person with setup.sh.
set -euo pipefail
APP=/opt/opengnss
SKIP=/var/lib/opengnss-update/skip-commit
cd "$APP"

healthy() {
    for _ in $(seq 30); do
        curl -fsS -o /dev/null http://127.0.0.1:8501/_stcore/health && return 0
        sleep 2
    done
    return 1
}

move_to() {   # commit, list of changed files
    git reset -q --hard "$1"
    if grep -qx requirements.txt <<<"$2"; then .venv/bin/pip install -q -r requirements.txt; fi
    .venv/bin/python -m compileall -q . >/dev/null || true   # the apps cannot write __pycache__ themselves
}

git fetch -q origin main
old=$(git rev-parse HEAD)
new=$(git rev-parse origin/main)
[ "$old" = "$new" ] && exit 0
[ -f "$SKIP" ] && [ "$(cat "$SKIP")" = "$new" ] && exit 0
changed=$(git diff --name-only "$old" "$new")

if ! move_to "$new" "$changed"; then
    move_to "$old" "$changed"
    echo "$new" > "$SKIP"
    echo "could not install $new's requirements; staying on $old" >&2
    exit 1
fi

if grep -q '^server/' <<<"$changed"; then
    echo "server/ changed in $new: apply it by hand with: sudo bash /opt/opengnss/server/setup.sh <tunnel-id> (it does not restart the dashboard: restart it yourself if its unit changed)" >&2
fi

# The paths the dashboard never reads: a change only there leaves the dashboard running.
if grep -vqE '^(docs/|tests/|console/|admin\.py$|cloudflare/|server/)|\.md$' <<<"$changed"; then
    if ! sudo -n /usr/bin/systemctl restart opengnss-dashboard || ! healthy; then
        move_to "$old" "$changed"
        sudo -n /usr/bin/systemctl restart opengnss-dashboard || true
        echo "$new" > "$SKIP"
        echo "dashboard unhealthy on $new; rolled back to $old" >&2
        exit 1
    fi
fi
if systemctl is-enabled -q opengnss-console && grep -vqE '^(tests/|cloudflare/)' <<<"$changed"; then
    sudo -n /usr/bin/systemctl restart opengnss-console || echo "console did not restart on $new" >&2
fi
