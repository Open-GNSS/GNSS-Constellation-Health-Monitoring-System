#!/usr/bin/env bash
# The server's setup, updates and undo, run for real in a throwaway Debian 12 container (the server's own system) under
# a real systemd:   bash tests/server_dry_run.sh        (needs Docker; KEEP=1 leaves the container for a look)
# Run by .github/workflows/server-dry-run.yml on every pull request that changes server/. "GitHub" is a local bare copy
# of this checkout, so the test can push commits to it. The tunnel is a stand-in (tests/dry_run_tunnel.py) that carries
# connections as cloudflared does; a visitor asks for the dashboard through it five times a second from start to end.
# What GitHub says of each commit's tests comes from a stand-in too (tests/dry_run_github.py): passed, unless a step says otherwise.
# It proves, in order: setup moves a running single dashboard to two copies; an update; open pages stay on the old copy;
# a commit whose tests run, fail or never started, and GitHub not answering; versions that fail, slow down or grow only
# after visitors are on them, and the step back; one that fails together with the version before it; the updater
# killed on the way back and before the console restarts; other scores; a
# console that does not start;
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
STATE=/var/lib/opengnss-update
one_turn() { systemctl reset-failed opengnss-update 2>/dev/null; systemctl start opengnss-update > /tmp/update.log 2>&1; local ok=$?; journalctl -u opengnss-update -n 60 --no-pager >> /tmp/update.log; return $ok; }   # one run of the updater
no_score() { grep -q "NOT READY: Home has no score" <(journalctl "_SYSTEMD_INVOCATION_ID=$(systemctl show -P InvocationID opengnss-update)" --no-pager); }
turn() { one_turn && return; no_score && echo "     no score on the new copy: the updater runs again, as its timer would" && one_turn; }   # a file on the net was not read just then
update() { turn || return; while [ -f $STATE/watch ]; do turn || return; done; }   # and those that watch the new copy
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
    mkdir -p /etc/opengnss; touch /etc/opengnss/console-secrets.toml   # so that there is a console too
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
    check "the console runs" systemctl is-active -q opengnss-console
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
    sed -i 's/^AGAIN_SECONDS=60 /AGAIN_SECONDS=3 /' /usr/local/sbin/opengnss-update

    step "an update; a page left open stays on the copy it was opened on"
    systemd-run -q --collect --unit=reader "$APP/current/.venv/bin/python" /src/tests/dry_run_visitor.py read; sleep 3
    one=$(version 1)
    while sleep 0.05; do if [ "$(live)" = b ] && [ "$(limit b)" != infinity ]; then echo limited; fi; done > /tmp/limited & watcher=$!
    turn || fail "update exited non-zero"; kill "$watcher"
    check "visitors never got a copy with a processor limit" test ! -s /tmp/limited
    check "new visitors get version 1" test "$(served) $(live)" = "version 1 b"
    check "every page was opened first" bash -c 'for page in home overview station_keeping geometry news master_map world_map library; do grep -q "OK: $page " /tmp/update.log || exit 1; done'
    check "the open page is still connected" systemctl is-active -q reader
    check "current moved" test "$(readlink -f $APP/current)" = "$APP/releases/$one"
    check "both may use the whole processor, the one they left too" test "$(limit a) $(limit b)" = "infinity infinity"
    check "if memory runs out, the copy they left goes before the one they get" test "$(kill_score a) $(kill_score b)" = "0 -500"
    runuser -u opengnss -- sh -c "echo 0 >/proc/$(systemctl show -P MainPID opengnss-dashboard@b)/oom_score_adj"   # as an update cut short leaves it
    for look in 1 2; do
        turn || fail "look $look"
        grep -q "look $look of 3 at $one" /tmp/update.log || fail "the log does not name look $look"
        check "look $look: the old copy still runs" test "$(running) $(live)" = "opengnss-dashboard@a.service opengnss-dashboard@b.service b"
    done
    turn || fail "look 3"
    check "after the third the old copy stops, and the release counts as watched" test "$(running) $(cat $STATE/watched) $(ls $STATE/watch 2>/dev/null)" = "opengnss-dashboard@b.service 1 "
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
    version 1 > /dev/null; update || fail "back to version 1"
    check "nobody was refused" nobody_refused

    # From here the versions do what /tmp/trouble/<their title> says when their library page is opened, or /tmp/trouble/all
    mkdir /tmp/trouble
    push_commit "trouble on demand" "cat >> views/library.py" >/dev/null <<'TROUBLE'

import re as _re, sys as _sys, time as _time, pathlib as _path
_title = _re.search('page_title="([^"]*)"', _path.Path("dashboard.py").read_text())[1]
for _file in (_path.Path("/tmp/trouble") / _title, _path.Path("/tmp/trouble/all")):
    _does = _file.read_text().strip() if _file.exists() else ""
    if _does == "fail":
        raise RuntimeError("dry run: trouble")
    if _does == "slow":
        _time.sleep(11)
    if _does == "grow":
        _sys.modules["ballast"] = b"x" * 400_000_000
TROUBLE
    push_commit "and on the news page" "sed -n '/^import re as _re/,\$p' views/library.py | sed 's|/ _title,|/ (_title + \".news\"),|; s|, _path.Path(\"/tmp/trouble/all\")|,|' >> views/news.py" >/dev/null
    second_look() { (until grep -q "looking again" <(journalctl -u opengnss-update -n 3 --no-pager); do sleep 0.1; done; "$@") & helper=$!; }   # runs this between the two looks of a run
    good=$(version 1a); update || fail "version 1a"
    held() { cat $STATE/hold 2>/dev/null; }
    goes_live() { turn || fail "$1 did not go live"; test "$(served)" = "version $1" || fail "visitors do not get $1"; }
    back_on() {   # version, its commit, what the log must say, what this shows: visitors went back to it from $bad
        if turn; then fail "$4: no alert"; fi
        grep -q "Visitors are back on $2" /tmp/update.log && grep -q "$3" /tmp/update.log || fail "$4: the log does not say so"
        check "$4: visitors are back on version $1, and the console too" test "$(served) $(readlink -f $APP/current) $(tail -n 1 $STATE/console-release)" = "version $1 $APP/releases/$2 $APP/releases/$2"
        check "no release goes live until a person says so" test "$(held)" = "$bad"
        check "the console answers" curl -fs -o /dev/null http://127.0.0.1:8502/_stcore/health
        rm -f /tmp/trouble/*
    }

    step "a version that fails once visitors are on it, among the first ten: only a report"
    echo 9 > $STATE/watched
    version 1b >/dev/null; goes_live 1b; echo fail > "/tmp/trouble/version 1b"
    if turn; then fail "it did not alert"; fi
    grep -q "I would have gone back from .* to $good" /tmp/update.log && grep -q "dry run: trouble" /tmp/update.log || fail "the log does not say so"
    check "visitors stay on it, nothing is held, and it is watched on" test "$(served) $(running) $(held) $(ls $STATE/watch) $(cat $STATE/watched)" = "version 1b opengnss-dashboard@a.service opengnss-dashboard@b.service  $STATE/watch 9"
    rm /tmp/trouble/*; update || fail "the other looks"
    check "after the third look it counts" test "$(running) $(cat $STATE/watched)" = "opengnss-dashboard@$(live).service 10"
    good=$(version 1c); update || fail "version 1c"

    step "a version that fails once visitors are on it, after the first ten"
    bad=$(version 1d); goes_live 1d
    echo fail > "/tmp/trouble/version 1d"; second_look rm "/tmp/trouble/version 1d"
    turn || fail "one failure was enough"; wait $helper
    check "a failure that passes changes nothing" test "$(served) $(held)" = "version 1d "
    echo fail > "/tmp/trouble/version 1d"; echo fail > "/tmp/trouble/version 1c.news"   # another page of the version before
    back_on 1c "$good" "dry run: trouble" "two failures"

    step "another bad commit after the step back"
    next=$(version 1e); echo fail > "/tmp/trouble/version 1e"
    for _ in 1 2; do turn || fail "waiting is no failure"; done
    grep -q "waits: visitors went back from $bad" /tmp/update.log || fail "the log does not say why"
    check "it is held: visitors stay on version 1c, on one copy" test "$(served) $(running) $(ls -d "$APP/releases/$next" 2>/dev/null)" = "version 1c opengnss-dashboard@$(live).service "
    rm /tmp/trouble/*
    push_commit "names another"$'\n\n'"Clears-rollback: $next" true >/dev/null; turn || fail "waiting is no failure"
    check "a line that names another commit does not let it through" test "$(served) $(held)" = "version 1c $bad"
    push_commit "mended"$'\n\n'"* Clears-rollback: ${bad:0:12}" true >/dev/null; goes_live 1e
    check "a commit with the line does" test -z "$(held)"
    update; good=$(basename "$(readlink -f "$APP/copy-$(live)")")
    check "nobody was refused" nobody_refused

    step "a version that slows down once visitors are on it; the old copy had to stop early for lack of memory"
    bad=$(version 1f); goes_live 1f
    sed -i 's/^LOW_MB=100 /LOW_MB=99999999 /' /usr/local/sbin/opengnss-update
    turn || fail "too little memory is no failure of the version"
    check "the old copy is stopped, visitors stay" test "$(served) $(running) $(held)" = "version 1f opengnss-dashboard@$(live).service "
    sed -i 's/^LOW_MB=99999999 /LOW_MB=100 /' /usr/local/sbin/opengnss-update
    echo slow > "/tmp/trouble/version 1f"; back_on 1e "$good" "library took 11.* s in the version before" "a slow page, the old copy started again"
    clear() { push_commit "mended"$'\n\n'"Clears-rollback: $bad" true; }

    step "a version that takes ever more memory"
    clear >/dev/null; update || fail "after the slow one"; good=$(basename "$(readlink -f "$APP/copy-$(live)")")
    bad=$(version 1g); goes_live 1g
    echo grow > "/tmp/trouble/version 1g"; back_on 1f "$good" "it holds .* MB of memory" "much more memory"

    step "a source that fails in both versions"
    clear >/dev/null; update || fail "after the one that grew"
    version 1h >/dev/null; goes_live 1h; echo fail > /tmp/trouble/all
    old=$([ "$(live)" = a ] && echo b || echo a); systemctl restart "opengnss-dashboard@$old"   # as after a reboot: cold, and with its limit
    test "$(limit "$old")" = 1s || fail "the old copy has no limit to lift"
    for look in 1 2 3; do
        if turn; then fail "no alert"; fi
        grep -q "going back may not help" /tmp/update.log || fail "the log does not say so"
        check "look $look: visitors stay, nothing is held, and the old copy was judged without a processor limit" test "$(served) $(held) $(limit "$old")" = "version 1h  $([ $look = 3 ] && limit "$old" || echo infinity)"
    done
    check "then the watch is over" test "$(running) $(ls $STATE/watch 2>/dev/null)" = "opengnss-dashboard@$(live).service "
    rm /tmp/trouble/*; update || fail "with the source back"

    step "failures that are not the version's, and an old copy that was stopped halfway"
    live_commit() { basename "$(readlink -f "$APP/copy-$(live)")"; }
    good=$(live_commit); bad=$(version 1k); goes_live 1k
    echo fail > "/tmp/trouble/version 1k"; second_look mv "/tmp/trouble/version 1k" "/tmp/trouble/version 1k.news"
    if turn; then turned=well; else turned=alerted; fi; wait $helper
    check "one page fails and a minute later another: nothing changes" test "$turned $(served) $(held)" = "well version 1k "
    rm /tmp/trouble/*; systemctl stop "opengnss-dashboard@$([ "$(live)" = a ] && echo b || echo a)"
    echo fail > "/tmp/trouble/version 1k"; back_on 1h "$good" "dry run: trouble" "the old copy had stopped, its link was there"
    clear >/dev/null; update || fail "after 1k"
    version 1l >/dev/null; goes_live 1l; echo grow > /tmp/trouble/all
    if turn; then turned=well; else turned=alerted; fi
    check "both copies take more memory: nothing changes" test "$turned $(served) $(held)" = "well version 1l "
    rm /tmp/trouble/*; update || fail "after 1l"

    step "the updater is killed on the way"
    installed=/usr/local/sbin/opengnss-update; cp -p $installed /tmp/whole
    good=$(live_commit); bad=$(version 1m); goes_live 1m; echo fail > "/tmp/trouble/version 1m"
    sed -i '/^go_back() {/,/^}/ s/^ *send_visitors .*/&\n    kill -9 $$/' $installed; grep -q 'kill -9' $installed || fail "the test did not change the updater"
    turn || true; cp -p /tmp/whole $installed
    check "killed on the way back: visitors are back already" test "$(served)" = "version 1l"
    back_on 1l "$good" "cut short on the way" "the next run finishes it"
    sed -i 's/^COPY_NEEDS_MB=300 /COPY_NEEDS_MB=99999999 /' $installed; clear >/dev/null; turn || fail "no room"; cp -p /tmp/whole $installed
    check "a commit that clears it, but has no room yet: it stays held" test "$(served) $(held)" = "version 1l $bad"
    goes_live 1m; check "once that is live, nothing is held" test -z "$(held)"; update || fail "after 1m"
    next=$(version 1n); was=$(main_pid opengnss-console)
    sed -i 's/^swap_link "$release_dir" "$CURRENT_LINK"$/&; kill -9 $$/' $installed; grep -q 'kill -9' $installed || fail "the test did not change the updater"
    turn || true; cp -p /tmp/whole $installed; turn || fail "the run after"
    check "killed before the console restarts: the next run restarts it" test "$(served) $(tail -n 1 $STATE/console-release) $([ "$(main_pid opengnss-console)" != "$was" ] && echo new)" = "version 1n $APP/releases/$next new"
    sed -i 's/ [0-9]*$/ 3/' $STATE/watch   # as if the third look had been cut short
    turn || fail "after the look that was cut short"
    check "a third look that was cut short ends the watch: newer versions need not wait for good" test "$(running) $(ls $STATE/watch 2>/dev/null)" = "opengnss-dashboard@$(live).service "

    step "a commit whose tests fail, on top of one that is skipped"
    version 1o > $STATE/skip-commit; untested=$(version 1p); echo failure > "/tmp/checks/$untested"
    turn || fail "it alerted at once"; touch -d "61 minutes ago" $STATE/waiting
    if turn; then turned=well; else turned=alerted; fi
    check "after an hour it alerts" test "$turned $(served)" = "alerted version 1n"
    rm "/tmp/checks/$untested"; update || fail "with its tests passed"
    check "then it goes live" test "$(served)" = "version 1p"
    good=$(live_commit)

    step "a version whose scores are others"
    version 1i >/dev/null; other=$(push_commit "other scores" "printf '\n\n_true = whole\n\n\ndef whole(system, parts):\n    said = _true(system, parts)\n    return {**said, \"score\": said[\"score\"] - 10} if system == \"GPS\" else said\n' >> ui/system_summary.py")
    if turn; then fail "it went live"; fi
    grep -q "scores differ from those visitors see: GPS from" /tmp/update.log || fail "the log does not name the score"
    check "visitors stay" test "$(served) $(running)" = "version 1p opengnss-dashboard@$(live).service"
    push_commit "meant so"$'\n\n'"Clears-rollback: $other" true >/dev/null; goes_live 1i
    check "a commit that says the scores are meant lets them through" test ! -e $STATE/scores-refused
    update; echo 0 > $STATE/watched
    push_commit "the scores as they were" "git checkout -q $other~1 -- ui/system_summary.py" >/dev/null; turn || fail "among the first ten it only reports"
    grep -q "its scores differ: GPS from" /tmp/update.log || fail "it does not report"
    check "among the first ten it only reports" test "$(ls -A $STATE/scores-refused 2>/dev/null)$(cat $STATE/watch | wc -l)" = 1
    update; rm -rf $STATE/failures

    step "a console that does not start"
    was=$(readlink -f $APP/current)
    broken=$(push_commit "no console" "git rm -qf admin.py")
    if turn; then fail "it reported success"; fi
    check "it is back on the commit before, and answers" bash -c "[ \"\$(readlink -f $APP/current)\" = $was ] && curl -fs -o /dev/null http://127.0.0.1:8502/_stcore/health"
    check "the commit is skipped, the dashboard untouched" test "$(cat $STATE/skip-commit) $(served)" = "$broken version 1i"
    rm $STATE/skip-commit; sed -i 's/^    restart_console$/    kill -9 $$/' $installed; grep -q 'kill -9' $installed || fail "the test did not change the updater"
    turn || true; cp -p /tmp/whole $installed
    test "$(basename "$(readlink -f $APP/current)")" = "$broken" || fail "it was not killed while the console restarted"
    if turn; then fail "no alert after the cut"; fi
    check "killed while it does not start: the next run puts it back, and skips the commit" test "$(readlink -f $APP/current) $(cat $STATE/skip-commit) $(ls $STATE/console-pending 2>/dev/null)" = "$was $broken "
    check "and it answers" curl -fs -o /dev/null http://127.0.0.1:8502/_stcore/health
    push_commit "the console is back" "git checkout -q $broken~1 -- admin.py" >/dev/null; update || fail "with the console back"
    check "the next one is taken" test "$(basename "$(readlink -f $APP/current)")" = "$(git -C /srv/origin.git rev-parse main)"
    [ "$(live)" = a ] || { version 1j >/dev/null; update; }
    version 1 >/dev/null; update || fail "back to version 1"   # on copy b, as the steps below expect
    check "nobody was refused in any of them" nobody_refused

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
    version 2 >/dev/null; turn || fail "the first"
    two=$(version 3); turn || fail "the second"
    check "the second waits while the first is watched" test "$(served)" = "version 2"
    update || fail "the second"
    check "then visitors get it" test "$(served) $(live)" = "version 3 b"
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
    [ "$(live) $(running)" = "b opengnss-dashboard@b.service" ] || fail "the step before left $(live), $(running)"
    ln -s "$(readlink "$APP/copy-b")" $APP/copy-a; chown -h opengnss-deploy: $APP/copy-a; systemctl start opengnss-dashboard@a
    rm $APP/copy-a; version 3b >/dev/null; update || fail "update"
    check "visitors get the new version, not what the lost copy ran" test "$(served) $(live)" = "version 3b a"
    version 3 >/dev/null; update || fail "back to version 3"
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
