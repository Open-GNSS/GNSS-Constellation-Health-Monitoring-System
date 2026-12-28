#!/usr/bin/env bash
# The server's setup, updates and undo, run for real in a throwaway Debian 12 container (the server's own system) under
# a real systemd:   bash tests/server_dry_run.sh        (needs Docker; KEEP=1 leaves the container for a look)
# Run by .github/workflows/server-dry-run.yml on every pull request that changes server/. "GitHub" is a local bare copy
# of this checkout, so the test can push commits to it. The tunnel is a stand-in (tests/dry_run_tunnel.py) that carries
# connections as cloudflared does; a visitor asks for the dashboard through it five times a second from start to end.
# What GitHub says of each commit's tests comes from a stand-in too (tests/dry_run_github.py): passed, unless a step says otherwise.
# It proves, in order: setup moves a running single dashboard to two copies; an update; open pages stay on the old copy;
# a commit whose tests run, fail or never started, and GitHub not answering;
# Home opened on the hour; what passes visitors on is killed; two updates at once; too little memory, and still too little after the one restart;
# a new copy that lost a score; a page that fails; a version that does not start; a reboot in the middle of a switch; a
# tunnel that does not connect; the undo, and back again. Visitors are refused only during the restart for memory, the
# reboot, and for the moment in which what passes them on was killed.
set -euo pipefail

if [ "${1:-}" != inside ]; then
    src=$(cd "$(dirname "$0")/.." && git rev-parse --show-toplevel)
    git_dir=$(git -C "$src" rev-parse --path-format=absolute --git-common-dir)   # a worktree keeps its history elsewhere
    box=$(docker run -d --privileged --cgroupns=private --tmpfs /run --tmpfs /run/lock -e container=docker \
        -v "$src":/src:ro -v "$git_dir":"$git_dir":ro debian:12 sh -c \
        'command -v /sbin/init || { apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq systemd-sysv dbus git sudo curl python3 python3-venv unattended-upgrades; } >/dev/null; exec /sbin/init')
    [ -n "${KEEP:-}" ] && echo "container $box" || trap 'docker rm -fv "$box" >/dev/null' EXIT
    up() { for _ in $(seq 300); do docker exec "$box" systemctl is-system-running 2>/dev/null | grep -qE "running|degraded" && return; sleep 1; done; echo "systemd did not start" >&2; exit 1; }
    up; docker exec "$box" bash /src/tests/server_dry_run.sh inside before
    docker kill "$box" >/dev/null && docker start "$box" >/dev/null   # the power goes, without a word
    up; docker exec "$box" bash /src/tests/server_dry_run.sh inside after
    exit
fi

fail() { echo "DRY RUN FAILED: $*" >&2; [ -f /tmp/update.log ] && tail -25 /tmp/update.log >&2; journalctl -n 30 --no-pager >&2; exit 1; }
check() { local what=$1; shift; if "$@"; then echo "ok   $what"; else fail "$what"; fi; }
step() { echo "== $* ($(date +%T))"; }

APP=/opt/opengnss
push_commit() {   # message, a command run in a work copy; prints the new commit
    rm -rf /tmp/w && git clone -q /srv/origin.git /tmp/w
    (cd /tmp/w && eval "$2" && git add -A && git commit -q --allow-empty -m "$1" && git push -q origin main)
    git -C /srv/origin.git rev-parse main
}
version() { push_commit "version $1" "sed -i 's/page_title=\"[^\"]*\"/page_title=\"version $1\"/' dashboard.py"; }
served() { "$APP/current/.venv/bin/python" /src/tests/dry_run_visitor.py title; }   # the version a new visitor gets
update() { systemctl reset-failed opengnss-update 2>/dev/null; systemctl start opengnss-update > /tmp/update.log 2>&1; local ok=$?; journalctl -u opengnss-update -n 30 --no-pager >> /tmp/update.log; return $ok; }
live() { readlink "$APP/live.sock" | sed 's|.*dashboard-\(.\)/.*|\1|'; }
running() { systemctl list-units --state=active,reloading --plain --no-legend 'opengnss-dashboard*' | awk '{print $1}' | sort | xargs; }
visitor() { systemd-run -q --collect --unit=visitor "$(readlink -f "$APP/current/.venv/bin/python" || echo python3)" /src/tests/dry_run_visitor.py watch; }
kill_score() { cat "/proc/$(systemctl show -P MainPID "opengnss-dashboard@$1")/oom_score_adj"; }   # higher goes first
limit() { systemctl show -P CPUQuotaPerSecUSec "opengnss-dashboard@$1"; }   # processor time a copy may use in a second
no_failure_counted() { ! ls /var/lib/opengnss-update/failures/* 2>/dev/null | grep -v no-room; }
main_pid() { systemctl show -P MainPID "$1"; }
refused_for() { awk '/refused/ {split($1, t, ":"); s = t[1] * 3600 + t[2] * 60 + t[3]; if (!first) first = s; last = s} END {print first ? last - first + 1 : 0}' /tmp/visitor.log; }   # seconds
nobody_refused() { systemctl is-active -q visitor && [ -s /tmp/visitor.log ] && ! grep refused /tmp/visitor.log | tail -3 | grep . ; }
setup() { sed "s|^REPO=.*|REPO=/srv/origin.git|" /src/server/setup.sh > /tmp/setup.sh; bash /tmp/setup.sh dry-tunnel "$1" > /tmp/setup.log 2>&1; }

if [ "$2" = before ]; then
    install -m 755 /src/tests/dry_run_tunnel.py /usr/local/bin/cloudflared
    mkdir -p /etc/cloudflared
    touch /swapfile   # the server already has swap; a container may not turn it on

    git config --system --add safe.directory '*'
    git config --global user.email dry@run && git config --global user.name "dry run"
    COMMIT=$(git -C /src rev-parse HEAD)
    git init -q --bare /srv/origin.git
    git -C /src push -q /srv/origin.git "$COMMIT:refs/heads/main"   # works from a detached pull request checkout too
    git -C /srv/origin.git symbolic-ref HEAD refs/heads/main
    # What is under test is this folder as it stands, committed or not
    COMMIT=$(push_commit "under test" "tar -C /src --exclude=.git --exclude=__pycache__ -c . | tar -x; sed -i 's|^API = .*|API = \"http://127.0.0.1:9100\"|' server/tested_commit.py; sed -i 's/CPUQuota=10%%/CPUQuota=100%%/' 'server/opengnss-dashboard@.service'")   # a new copy's limit, wider here: every update would take minutes

    systemd-run -q --unit=github python3 /src/tests/dry_run_github.py

    step "the server as it is today: one dashboard on port 8501, the tunnel on it"
    useradd --system --create-home --home-dir /var/lib/opengnss --shell /usr/sbin/nologin opengnss
    useradd --system --create-home --home-dir /var/lib/opengnss-deploy --shell /usr/sbin/nologin opengnss-deploy
    mkdir -p $APP/releases $APP/venvs /var/lib/opengnss-history/archive/orbits/space-track-history
    git -C /srv/origin.git archive --prefix="$COMMIT/" "$COMMIT" | tar -x -C $APP/releases
    venv=$APP/venvs/$(sha256sum "$APP/releases/$COMMIT/requirements.txt" | cut -d' ' -f1)
    python3 -m venv "$venv" && "$venv/bin/pip" install -q -r "$APP/releases/$COMMIT/requirements.txt" 2>/dev/null
    ln -s "$venv" "$APP/releases/$COMMIT/.venv"; ln -s "$APP/releases/$COMMIT" $APP/current
    chown -Rh opengnss-deploy:opengnss-deploy $APP
    cp /src/server/opengnss-dashboard.service /etc/systemd/system/
    sed 's/TUNNEL_ID/dry-tunnel/; s|127.0.0.1:8500|127.0.0.1:8501|' /src/server/cloudflared.yml > /etc/cloudflared/config.yml
    systemctl daemon-reload; systemctl enable -q --now opengnss-dashboard; cloudflared service install 2>/dev/null
    until curl -fs -o /dev/null http://127.0.0.1:9000/_stcore/health; do sleep 1; done
    visitor; sleep 1; systemctl restart opengnss-dashboard; sleep 6
    check "a plain restart, as updates were until now, refuses visitors ($(grep -c refused /tmp/visitor.log) times)" grep -q refused /tmp/visitor.log
    curl -fs -o /dev/null http://127.0.0.1:9000/_stcore/health || fail "the dashboard did not come back"
    systemctl stop visitor; rm /tmp/visitor.log; visitor

    step "setup moves it to two copies"
    setup "$COMMIT" || { tail -40 /tmp/setup.log; fail "setup exited non-zero"; }
    systemctl stop opengnss-update.timer   # updates run when this test says so
    release=$APP/releases/$COMMIT
    check "one copy runs, the single dashboard is stopped" test "$(running)" = "opengnss-dashboard@a.service"
    check "it is protected if memory runs out, and may use the whole processor" test "$(kill_score a) $(limit a)" = "-500 infinity"
    check "the tunnel opens the address that passes on to the link" grep -q "service: http://127.0.0.1:8500" /etc/cloudflared/config.yml
    check "what passes visitors on goes last if memory runs out" test "$(cat "/proc/$(systemctl show -P MainPID opengnss-live)/oom_score_adj")" = -900
    check "the settings before are kept" grep -q "service: http://127.0.0.1:8501" /etc/cloudflared/config.yml.before
    check "a visitor gets it" test "$(served)" = "GNSS Health Monitor"
    check "nobody was refused" nobody_refused
    check "the second tunnel process is gone" bash -c '! systemctl is-active -q opengnss-spare-tunnel'
    check "the venv is marked ready" test -f "$release/.venv/.ready"
    check "update.sh installed from the reviewed commit" cmp -s /usr/local/sbin/opengnss-update "$release/server/update.sh"
    check "history-pull.sh installed from the reviewed commit" cmp -s /usr/local/sbin/opengnss-history-pull "$release/server/history-pull.sh"
    check "history current published" test -L /var/lib/opengnss-history/current
    deploy() { runuser -u opengnss-deploy -- sudo -n "$@" >/dev/null 2>&1; }
    check "the deploy user cannot run a root shell" bash -c '! runuser -u opengnss-deploy -- sudo -n /bin/bash -c id >/dev/null 2>&1'
    for refused in "stop cloudflared" "restart opengnss-dashboard" "enable opengnss-dashboard@a" "start opengnss-dashboard@c" "stop opengnss-dashboard@a opengnss-dashboard@b" "reload cloudflared"; do
        # shellcheck disable=SC2086
        if deploy /usr/bin/systemctl $refused; then fail "the deploy user may '$refused'"; fi
    done
    echo "ok   the deploy user may start, stop and reload only the two copies"
    tunnel=$(systemctl show -P MainPID cloudflared)
    setup "$COMMIT" || fail "setup a second time"; systemctl stop opengnss-update.timer
    check "setup again changes nothing for visitors" test "$(running) $(live)" = "opengnss-dashboard@a.service a"
    check "and leaves the tunnel alone" test "$(systemctl show -P MainPID cloudflared)" = "$tunnel"
    systemctl start opengnss-dashboard; systemctl stop opengnss-dashboard@a   # as a setup cut short may leave it
    systemctl stop visitor; mv $APP/copy-a $APP/copy-a.away
    if setup "$COMMIT"; then fail "setup reported success with a copy that does not run"; fi
    systemctl stop opengnss-update.timer; mv $APP/copy-a.away $APP/copy-a
    check "with a copy that does not run, setup leaves the single dashboard serving" curl -fs -o /dev/null http://127.0.0.1:8501/_stcore/health
    setup "$COMMIT" || fail "setup after one cut short"; systemctl stop opengnss-update.timer
    check "a setup cut short is finished by the next" test "$(running) $(served)" = "opengnss-dashboard@a.service GNSS Health Monitor"
    rm /tmp/visitor.log; visitor

    step "an update; a page left open stays on the copy it was opened on"
    systemd-run -q --collect --unit=reader "$APP/current/.venv/bin/python" /src/tests/dry_run_visitor.py read; sleep 3
    one=$(version 1)
    while sleep 0.05; do if [ "$(live)" = b ] && [ "$(limit b)" != infinity ]; then echo limited; fi; done > /tmp/limited & watcher=$!
    update || fail "update exited non-zero"; kill "$watcher"
    check "visitors never got a copy with a processor limit" test ! -s /tmp/limited
    check "new visitors get version 1" test "$(served) $(live)" = "version 1 b"
    check "every page was opened first" bash -c 'for page in home overview station_keeping geometry news master_map world_map library; do grep -q "OK: $page " /tmp/update.log || exit 1; done'
    check "the open page is still connected" systemctl is-active -q reader
    check "current moved" test "$(readlink -f $APP/current)" = "$APP/releases/$one"
    check "both may use the whole processor, the one they left too" test "$(limit a) $(limit b)" = "infinity infinity"
    check "if memory runs out, the copy they left goes before the one they get" test "$(kill_score a) $(kill_score b)" = "0 -500"
    runuser -u opengnss -- sh -c "echo 0 >/proc/$(systemctl show -P MainPID opengnss-dashboard@b)/oom_score_adj"   # as an update cut short leaves it
    update || fail "an update with nothing new exited non-zero"
    check "the next run stops the old copy" test "$(running)" = "opengnss-dashboard@b.service"
    check "nothing new: visitors stay" test "$(served) $(live)" = "version 1 b"
    check "a protection that was missed is put right" test "$(kill_score b)" = -500

    check "nobody was refused" nobody_refused

    step "a commit that is not tested"
    waits() {   # what for, words the log must have. The run changes nothing and does not alert
        update || fail "$1: it alerted at once"
        grep -q "$2" /tmp/update.log || fail "$1: the log does not say '$2'"
        check "$1: visitors stay, no second copy" test "$(served) $(live) $(running) $(readlink -f $APP/current)" = "version 1 b opengnss-dashboard@b.service $APP/releases/$one"
    }
    mkdir -p /tmp/checks; untested=$(version untested)
    echo running > "/tmp/checks/$untested"; waits "its tests run" "tests have not ended"
    touch -d "61 minutes ago" /var/lib/opengnss-update/waiting
    if update; then fail "it waited over an hour without an alert"; fi
    grep -q "waiting for over 60 minutes" /tmp/update.log || fail "the alert does not say so"
    check "after an hour it alerts, and visitors still stay" test "$(served) $(live) $(running)" = "version 1 b opengnss-dashboard@b.service"
    rm /var/lib/opengnss-update/waiting
    echo failure > "/tmp/checks/$untested"; waits "its tests failed" "tests ended with failure"
    echo none > "/tmp/checks/$untested"; waits "it has no tests at all" "it has no tests"
    echo part > "/tmp/checks/$untested"; waits "one of the four checks is missing" "not tested by workers (clock)"
    touch /tmp/github-down; waits "GitHub does not say" "GitHub did not say"; rm /tmp/github-down
    mv /srv/origin.git /srv/away.git; waits "GitHub does not give out main" "does not give out main"; mv /srv/away.git /srv/origin.git
    readme=$(push_commit "a readme, which starts no tests" "echo >> README.md"); echo none > "/tmp/checks/$readme"
    waits "a readme on top of it" "is not tested yet"
    check "none of them was built" bash -c "! ls -d $APP/releases/$untested $APP/releases/$readme 2>/dev/null | grep ."
    rm "/tmp/checks/$untested"; update || fail "with its tests passed"
    check "once its tests pass it goes live, though the readme after it has none" test "$(served) $(basename "$(readlink -f $APP/current)")" = "version untested $untested"
    check "nothing waits any more" test ! -e /var/lib/opengnss-update/waiting
    update; check "a readme alone is nothing to wait for" test ! -e /var/lib/opengnss-update/waiting
    version 1 > /dev/null; update || fail "back to version 1"; update
    check "nobody was refused" nobody_refused

    step "Home is opened on the hour, but never while the updater measures the memory"
    systemctl stop opengnss-ready.timer   # here only when asked
    systemctl start opengnss-ready || fail "it did not open Home"
    check "on its own, it opens Home" test "$(systemctl show -P Result opengnss-ready)" = success
    mkdir -p /run/systemd/system/opengnss-ready.service.d /run/systemd/system/opengnss-update.service.d
    printf '[Service]\nExecStart=\nExecStart=/bin/sleep 3\n' | tee /run/systemd/system/opengnss-ready.service.d/slow.conf > /run/systemd/system/opengnss-update.service.d/slow.conf
    systemctl daemon-reload
    systemctl start --no-block opengnss-update; sleep 1; systemctl start opengnss-ready || true
    check "while the updater runs, it skips its turn" test "$(systemctl show -P Result opengnss-ready) $(systemctl show -P ActiveState opengnss-update)" = "exec-condition activating"
    systemctl start opengnss-update   # joins the one that runs
    systemctl start --no-block opengnss-ready; sleep 1; systemctl start --no-block opengnss-update; sleep 1
    check "the updater waits while it runs" test "$(systemctl show -P ActiveState opengnss-ready opengnss-update | xargs)" = "activating inactive"
    sleep 2; check "and goes on when it has ended" test "$(systemctl show -P ActiveState opengnss-ready opengnss-update | xargs)" = "inactive activating"
    systemctl start opengnss-update; rm -r /run/systemd/system/opengnss-ready.service.d /run/systemd/system/opengnss-update.service.d; systemctl daemon-reload

    step "what passes visitors on stops"
    rm -f /tmp/visitor.log
    for _ in $(seq 8); do   # more often than systemd's own limit, after which it would give up
        was=$(main_pid opengnss-live); kill -9 "$was"
        until now=$(main_pid opengnss-live); [ "$now" != 0 ] && [ "$now" != "$was" ]; do sleep 0.05; done
    done
    check "killed eight times in a row, it is back at once" test "$(served) $(cat "/proc/$(main_pid opengnss-live)/oom_score_adj")" = "$(served) -900"
    systemctl stop opengnss-live 2>/dev/null
    check "stopped by hand, the next visitor starts it" test "$(served)" = "version 1"
    echo "     visitors refused meanwhile: $(cat /tmp/visitor.log 2>/dev/null | grep -c refused)"; sleep 1; rm -f /tmp/visitor.log

    step "two updates in quick succession"
    version 2 >/dev/null; update || fail "the first"
    two=$(version 3); update || fail "the second"
    check "visitors get the second" test "$(served) $(live)" = "version 3 b"
    check "the release visitors are on is kept" test -d "$APP/releases/$two"

    step "no room for a second copy"
    room=$(version 3a); sed -i 's/^COPY_NEEDS_MB=300 /COPY_NEEDS_MB=99999999 /' /usr/local/sbin/opengnss-update
    was=$(main_pid opengnss-dashboard@b)
    for turn in first second; do
        update || fail "the $turn refusal sent an alert"
        grep -q "no room for a second copy" /tmp/update.log || fail "the log does not say why"
    done
    check "twice: no alert, no second copy, visitors' copy untouched" test "$(served) $(live) $(running) $(main_pid opengnss-dashboard@b)" = "version 3 b opengnss-dashboard@b.service $was"
    check "nobody was refused" nobody_refused
    update || fail "the third refusal sent an alert"
    now=$(main_pid opengnss-dashboard@b); sleep 1
    check "the third time that copy starts anew, on the version it ran" test "$(served) $(live) $(running) $([ "$now" != "$was" ] && echo new)" = "version 3 b opengnss-dashboard@b.service new"
    echo "     visitors were refused for $(refused_for) s"; rm -f /tmp/visitor.log
    check "it is protected again if memory runs out, and may use the whole processor" test "$(kill_score b) $(limit b)" = "-500 infinity"
    if update; then fail "still no room afterwards: no alert"; fi
    grep -q "was restarted once for it already" /tmp/update.log || fail "the alert does not say so"
    check "still no room afterwards: an alert, no second restart" test "$(served) $(main_pid opengnss-dashboard@b)" = "version 3 $now"
    check "it does not count against the version" no_failure_counted
    systemctl stop opengnss-dashboard@b; if update; then fail "still no room"; fi
    check "a restart cut short is finished by the next run" test "$(served) $(running)" = "version 3 opengnss-dashboard@b.service"
    sleep 1; rm -f /tmp/visitor.log
    sed -i 's/^COPY_NEEDS_MB=99999999 /COPY_NEEDS_MB=300 /' /usr/local/sbin/opengnss-update; update || fail "with room again"
    check "with room again, the next run goes on" test "$(served) $(basename "$(readlink -f $APP/copy-a)")" = "version 3a $room"

    step "a new copy with no score where visitors see one"
    push_commit "no score" "printf '\n\n_whole = summary\n\n\ndef summary(name, params=None):\n    if name == \"GPS\":\n        raise MissingInput([])\n    return _whole(name, params)\n' >> ui/scores.py" >/dev/null
    if update; then fail "it reported success"; fi
    grep -q "NOT READY: Home has no score for .*GPS" /tmp/update.log || fail "the log does not say which score"
    check "visitors stay on the scored one" test "$(served) $(live) $(running)" = "version 3a a opengnss-dashboard@a.service"
    check "it does not count against the version" no_failure_counted
    push_commit "scores again" "git revert -n HEAD" >/dev/null; version 3 >/dev/null; update || fail "update"
    check "with its scores, it takes over" test "$(served) $(live)" = "version 3 b"

    step "a copy that runs without its link (an update killed while stopping it)"
    rm $APP/copy-a; version 3b >/dev/null; update || fail "update"
    check "visitors get the new version, not what the lost copy ran" test "$(served) $(live)" = "version 3b a"
    version 3 >/dev/null; update || fail "back to version 3"; update
    check "and the one after works too" test "$(served) $(live) $(running)" = "version 3 b opengnss-dashboard@b.service"

    step "only documents change"
    docs=$(push_commit "documents" "echo >> docs/infrastructure.md"); update || fail "update"
    check "no new copy" test "$(running) $(live)" = "opengnss-dashboard@b.service b"
    check "current moved" test "$(readlink -f $APP/current)" = "$APP/releases/$docs"

    step "a version with a page that fails, three times"
    broken=$(push_commit "a page that fails" "printf '\nraise RuntimeError(\"dry run: broken page\")\n' >> views/library.py")
    for time in 1 2 3; do
        if update; then fail "it reported success"; fi
        grep -q "dry run: broken page" /tmp/update.log || fail "the page's error is not in the log"
        check "try $time: visitors stay on version 3, the failed copy is stopped" test "$(served) $(live) $(running)" = "version 3 b opengnss-dashboard@b.service"
    done
    check "it is skipped from now on" grep -qx "$broken" /var/lib/opengnss-update/skip-commit
    update || fail "a skipped version should end quietly"
    check "current did not move" test "$(readlink -f $APP/current)" = "$APP/releases/$docs"

    step "a version that does not start"
    push_commit "does not start" "git revert -n HEAD; git rm -qf dashboard.py" >/dev/null
    before=$(date +%s); if update; then fail "it reported success"; fi
    check "visitors stay on version 3" test "$(served) $(live) $(running)" = "version 3 b opengnss-dashboard@b.service"
    check "it is given up at once, not after the time limit ($(($(date +%s) - before)) s)" test $(($(date +%s) - before)) -lt 60
    check "nobody was refused since the restart for memory" nobody_refused

    step "a reboot in the middle of a switch"
    push_commit "back to a good one" "git checkout -q HEAD~1 -- dashboard.py" >/dev/null; version 4 >/dev/null
    systemctl start --no-block opengnss-update
    until [ "$(running)" = "opengnss-dashboard@a.service opengnss-dashboard@b.service" ]; do sleep 0.2; done
    check "the new copy is up, visitors are not on it yet" test "$(live)" = b
    sleep 1; check "if memory ran out now, the new copy would go first" test "$(kill_score a) $(kill_score b)" = "0 -500"
    check "the new copy has a processor limit, visitors' copy has none" test "$(limit a) $(limit b)" = "1s infinity"
    exit   # the power goes here, the update cut off
fi

APP_CURRENT=$(readlink -f $APP/current)
step "after the reboot"
systemctl stop opengnss-update.timer opengnss-update.service
systemd-run -q --unit=github python3 /src/tests/dry_run_github.py   # it does not come back by itself
until curl -fs -o /dev/null http://127.0.0.1:9000/_stcore/health; do sleep 0.5; done
rm -f /tmp/visitor.log; visitor
check "visitors get the version they were on" test "$(served) $(live)" = "version 3 b"
update || fail "the update after the reboot"
check "the next run finishes the update" test "$(served) $(live)" = "version 4 a"
check "nothing half-made is left" bash -c "! ls -d $APP/*.next.* 2>/dev/null | grep ."

step "a tunnel that does not connect"
touch /tmp/tunnel-refuses
if /usr/local/sbin/opengnss-copies one >/tmp/one.log 2>&1; then fail "the undo reported success without a tunnel"; fi
check "visitors stay where they were, on the only dashboard running" test "$(served) $(live) $(running)" = "version 4 a opengnss-dashboard@a.service"
check "had memory run out during it, the single dashboard would have gone first" test "$(kill_score a)" = -900
rm /tmp/tunnel-refuses

step "the undo"
before=$(date +%s); /usr/local/sbin/opengnss-copies one > /tmp/one.log 2>&1 || { cat /tmp/one.log; fail "the undo"; }
check "it took less than a minute ($(($(date +%s) - before)) s)" test $(($(date +%s) - before)) -lt 60
check "one dashboard, as before" test "$(running)" = "opengnss-dashboard.service"
check "the tunnel is back on port 8501" grep -q "service: http://127.0.0.1:8501" /etc/cloudflared/config.yml
check "a visitor gets it" test "$(served)" = "version 4"
check "and nothing is left on port 8500" bash -c '! curl -fs -o /dev/null http://127.0.0.1:8500/_stcore/health'
check "updates are off" bash -c '! systemctl is-enabled -q opengnss-update.timer'

step "and back to two copies"
setup "$(git -C /srv/origin.git rev-parse main)" || { tail -40 /tmp/setup.log; fail "setup after the undo"; }
systemctl stop opengnss-update.timer
check "two copies again" test "$(running) $(live) $(limit a)" = "opengnss-dashboard@a.service a infinity"
check "nobody was refused since the reboot" nobody_refused

step "a new server, with nothing on it"
systemctl disable -q --now opengnss-live.socket opengnss-live opengnss-dashboard@a opengnss-dashboard@b cloudflared visitor opengnss-history.timer 2>/dev/null || true
rm -rf $APP /etc/cloudflared/config.yml* /etc/systemd/system/cloudflared.service /etc/systemd/system/opengnss-*; systemctl daemon-reload
setup "$(git -C /srv/origin.git rev-parse main)" || { tail -40 /tmp/setup.log; fail "setup on a new server"; }
check "it serves" test "$(served) $(running)" = "version 4 opengnss-dashboard@a.service"
echo "DRY RUN PASSED"
