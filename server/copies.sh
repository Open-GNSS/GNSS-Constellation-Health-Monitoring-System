#!/usr/bin/env bash
# Puts dashboard.opengnss.org on two copies, or back on one. Installed as /usr/local/sbin/opengnss-copies; run as root.
#   opengnss-copies two    an update starts the new version beside the old one (server/setup.sh runs this)
#   opengnss-copies one    the undo: the single service on port 8501, as before. Updates stay off until setup runs again
# Visitors are served all the way through: what takes over is started and opened first, then the tunnel moves to it.
set -euo pipefail

APP_ROOT=/opt/opengnss
LIVE_LINK="$APP_ROOT/live.sock"
CONFIG=/etc/cloudflared/config.yml
SPARE_TUNNEL=127.0.0.1:20299   # where the second tunnel process says whether it is connected
ONE_URL=http://127.0.0.1:8501
LIVE_URL=http://127.0.0.1:8500   # passes on to live.sock (server/opengnss-live.service)

socket_of() { echo "/run/opengnss-dashboard-$1/app.sock"; }
as_deploy() { runuser -u opengnss-deploy -- "$@"; }

open_pages() {   # address, options
    as_deploy "$APP_ROOT/current/.venv/bin/python" "$APP_ROOT/current/scripts/open_pages.py" "$@"
}

goes_last() {   # service. If memory runs out during the move, the one visitors are on goes after the one starting
    { echo -900 >"/proc/$(systemctl show -P MainPID "$1")/oom_score_adj"; } 2>/dev/null || true
}

pass_on() {   # Home is opened through the address the tunnel gets, over a WebSocket as a browser does, before it moves there
    systemctl enable -q --now opengnss-live.socket && open_pages "$LIVE_URL" --home-only
}

stop_spare_tunnel() { systemctl stop opengnss-spare-tunnel 2>/dev/null || true; }

move_tunnel() {   # to the settings in $CONFIG.new. A second tunnel process carries visitors while the first restarts
    [ -f "$CONFIG.new" ] || return 0
    if cmp -s "$CONFIG.new" "$CONFIG"; then rm -f "$CONFIG.new"; return 0; fi
    stop_spare_tunnel
    systemd-run -q --collect --unit=opengnss-spare-tunnel "$(command -v cloudflared)" --no-autoupdate \
        --config "$CONFIG.new" --metrics "$SPARE_TUNNEL" --grace-period 5s tunnel run || return 1
    local connected=0
    for _ in $(seq 30); do
        curl -fs -o /dev/null "http://$SPARE_TUNNEL/ready" && { connected=1; break; }
        sleep 1
    done
    if [ "$connected" = 0 ]; then
        stop_spare_tunnel
        echo "the second tunnel process did not connect; the tunnel is unchanged (journalctl -u opengnss-spare-tunnel)" >&2
        return 1
    fi
    cp -p "$CONFIG" "$CONFIG.before" || { stop_spare_tunnel; return 1; }
    if ! cp "$CONFIG.new" "$CONFIG" || ! systemctl restart cloudflared; then
        cp -p "$CONFIG.before" "$CONFIG"
        systemctl restart cloudflared || true
        stop_spare_tunnel
        echo "the tunnel did not start with the new settings; it is back on the old ones" >&2
        return 1
    fi
    stop_spare_tunnel
    rm -f "$CONFIG.new"
}

stop_two() { systemctl disable -q --now opengnss-live.socket opengnss-live.service opengnss-dashboard@a opengnss-dashboard@b; }

two() {
    goes_last opengnss-dashboard   # stopped once the tunnel has moved
    systemctl enable -q opengnss-dashboard@a opengnss-dashboard@b
    if [ -L "$LIVE_LINK" ]; then   # on two copies already, or a setup was cut short on the way
        local live
        live=$(basename "$(dirname "$(readlink "$LIVE_LINK")")" | sed 's/dashboard-/dashboard@/')
        # is-active too: systemd calls it a success when it skips a copy that has no release to run
        if ! systemctl start "$live" || ! systemctl is-active -q "$live" || ! systemctl reload "$live"; then
            echo "$live does not run; nothing else was changed (sudo opengnss-copies one, then setup again)" >&2
            return 1
        fi
        pass_on
        move_tunnel
        systemctl disable -q --now opengnss-dashboard
        return
    fi
    as_deploy ln -sfn "$(readlink -f "$APP_ROOT/current")" "$APP_ROOT/copy-a"
    if systemctl start opengnss-dashboard@a && open_pages "$(socket_of a)" --beside "$ONE_URL" \
        && systemctl reload opengnss-dashboard@a \
        && as_deploy ln -sfn "$(socket_of a)" "$LIVE_LINK" && systemctl reload opengnss-dashboard@a && pass_on \
        && move_tunnel; then
        systemctl disable -q --now opengnss-dashboard
        return
    fi
    stop_two
    rm -f "$LIVE_LINK" "$APP_ROOT/copy-a"
    echo "visitors stay on the single dashboard: the new copy or the tunnel failed (see above)" >&2
    return 1
}

stay() {
    systemctl disable -q --now opengnss-dashboard
    echo "visitors stay on the copy they are on; updates are off (run server/setup.sh to turn them on)" >&2
}

one() {
    systemctl disable -q --now opengnss-update.timer
    systemctl stop opengnss-update.service
    # A copy left from the last update is not serving new visitors: its memory goes to the one starting
    local copy
    for copy in a b; do
        if [ "$(readlink "$LIVE_LINK" || true)" = "$(socket_of "$copy")" ]; then
            goes_last "opengnss-dashboard@$copy"
        else
            systemctl stop "opengnss-dashboard@$copy"
        fi
    done
    systemctl enable -q --now opengnss-dashboard
    for _ in $(seq 120); do
        curl -fs -o /dev/null "$ONE_URL/_stcore/health" && break
        sleep 0.5
    done
    curl -fsS -o /dev/null "$ONE_URL/_stcore/health" || { stay; return 1; }
    # Home is worked out before visitors arrive, for as long as the copy they are on still answers
    if as_deploy curl -fs --max-time 5 -o /dev/null --unix-socket "$LIVE_LINK" http://dashboard/_stcore/health; then
        open_pages "$ONE_URL" --home-only --page-timeout 30 || true
    fi
    sed "s|$LIVE_URL|$ONE_URL|" "$CONFIG" >"$CONFIG.new"
    move_tunnel || { stay; return 1; }
    stop_two
    rm -f "$LIVE_LINK" "$APP_ROOT/copy-a" "$APP_ROOT/copy-b"
    echo "One dashboard on $ONE_URL. Updates are off; run server/setup.sh to turn them and the two copies on again."
}

case "${1:-}" in
    one | two) "$1" ;;
    *) echo "usage: opengnss-copies one|two" >&2; exit 2 ;;
esac
