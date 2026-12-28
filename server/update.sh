#!/usr/bin/env bash
# Run by opengnss-update.timer every 5 minutes, as opengnss-deploy (installed as /usr/local/sbin/opengnss-update).
# Builds an immutable release for the newest commit of main whose tests have passed (server/tested_commit.py). If that
# changes the dashboard, starts it as a second copy beside the one visitors are on, opens every page there, and only then
# points /opt/opengnss/live.sock at it: new visitors get the new copy, open pages stay on the old one until the next run
# stops it. A copy that fails is stopped and no visitor sees it. While GitHub does not answer, or nothing newer is
# tested, everything stays as it is.
set -euo pipefail

APP_ROOT=/opt/opengnss
REPO_DIR="$APP_ROOT/repo"
RELEASES_DIR="$APP_ROOT/releases"
VENV_ROOT="$APP_ROOT/venvs"
CURRENT_LINK="$APP_ROOT/current"    # the release the console runs
LIVE_LINK="$APP_ROOT/live.sock"     # the socket of the copy visitors get (opengnss-live.service opens it)
SKIP_FILE=/var/lib/opengnss-update/skip-commit
FAIL_DIR=/var/lib/opengnss-update/failures
FAIL_LIMIT=3
CONSOLE_RELEASE_FILE=/var/lib/opengnss-update/console-release
COPY_NEEDS_MB=300   # free memory before a second copy starts: what one takes at its peak, this script, and a margin
TESTED_COMMIT=/usr/local/sbin/opengnss-tested-commit
WAITING_FILE=/var/lib/opengnss-update/waiting   # made when a commit began to wait for its tests, or GitHub stopped answering
WAIT_MINUTES=60     # after this long it alerts; the tests take about 7
NO_TESTS='^(README\.md$|registry/README\.md$|CLAUDE\.md$|\.lavish/|\.claude/)'   # .github/workflows/tests.yml: no run for these
NOT_READY=3         # scripts/open_pages.py: nothing failed, but a page took too long or a score visitors see is missing
KEEP_RELEASES=3
HC_BASE_URL=https://hc-ping.com

LOG_FILE=$(mktemp /tmp/opengnss-update.XXXXXX.log)
HC_SENT=0
HEALTHCHECKS_KEY=""

trap 'rm -f "$LOG_FILE"; pass_on_last_words' EXIT
exec > >(tee -a "$LOG_FILE") 2>&1
TEE_PID=$!

pass_on_last_words() {   # systemd ends tee with this script: without the wait, the line that says why was lost at times
    exec >&- 2>&-
    for _ in {1..20}; do kill -0 "$TEE_PID" 2>/dev/null || return 0; sleep 0.1; done   # 2 seconds at most
}

if [ -n "${CREDENTIALS_DIRECTORY:-}" ] && [ -f "$CREDENTIALS_DIRECTORY/healthchecks-key" ]; then
    HEALTHCHECKS_KEY=$(tr -d '[:space:]' <"$CREDENTIALS_DIRECTORY/healthchecks-key")
fi

hc_ping() {   # mode, body
    [ -n "$HEALTHCHECKS_KEY" ] || return 0
    local mode=$1
    local body=$2
    local url="$HC_BASE_URL/$HEALTHCHECKS_KEY/server-update"
    if [ "$mode" = fail ]; then
        printf "%s\n" "$body" | curl -fsS --max-time 10 --data-binary @- "$url/fail?create=1" >/dev/null || true
    else
        curl -fsS --max-time 10 "$url?create=1" >/dev/null || true
    fi
}

fail_update() {   # message
    local message=$1
    local tail_lines
    tail_lines=$(tail -n 40 "$LOG_FILE" || true)
    echo "$message" >&2
    hc_ping fail "$message"$'\n'"$tail_lines"
    HC_SENT=1
    exit 1
}

on_error() {
    local code=$?
    [ "$HC_SENT" -eq 1 ] && exit "$code"
    local tail_lines
    tail_lines=$(tail -n 40 "$LOG_FILE" || true)
    hc_ping fail "opengnss-update exited with $code"$'\n'"$tail_lines"
    HC_SENT=1
    exit "$code"
}
trap on_error ERR

keep_waiting() {   # why. Visitors keep what they have; the next run looks again
    [ -f "$WAITING_FILE" ] || touch "$WAITING_FILE"
    if waited_too_long; then fail_update "waiting for over $WAIT_MINUTES minutes: $1. Visitors stay on $(basename "$live_release")"; fi
    echo "$1; visitors stay on $(basename "$live_release")" >&2
    exit 0
}

waited_too_long() { [ -n "$(find "$WAITING_FILE" -mmin "+$WAIT_MINUTES" 2>/dev/null)" ]; }

stop_waiting() {   # after an alert, it also says that all is well again
    if waited_too_long; then hc_ping ok ""; fi
    rm -f "$WAITING_FILE"
}

swap_link() {   # target, link: in one step, so nothing ever finds the link missing
    ln -sfn "$1" "$2.next.$$"
    mv -Tf "$2.next.$$" "$2"
}

socket_of() {   # copy
    printf "/run/opengnss-dashboard-%s/app.sock\n" "$1"
}

start_copy() {   # copy, release dir: it runs that release, every page opens and Home scores what visitors see scored
    local copy=$1
    local release_dir=$2
    stop_copy "$copy" && swap_link "$release_dir" "$APP_ROOT/copy-$copy" || return 1   # one that runs would not start anew
    sudo -n /usr/bin/systemctl start "opengnss-dashboard@$copy" || return 1
    "$release_dir/.venv/bin/python" "$release_dir/scripts/open_pages.py" "$(socket_of "$copy")" --beside "$(socket_of "$live")" || return
    sudo -n /usr/bin/systemctl reload "opengnss-dashboard@$copy" || return "$NOT_READY"   # its processor limit goes before visitors come
}

stop_copy() {   # copy. Its link goes last: while the link is there, the next run stops the copy again
    sudo -n /usr/bin/systemctl stop "opengnss-dashboard@$1" && rm -f "$APP_ROOT/copy-$1"
}

ensure_release_dir() {   # commit sha
    local commit=$1
    local release_dir="$RELEASES_DIR/$commit"
    [ -d "$release_dir" ] && { printf "%s\n" "$release_dir"; return 0; }

    local staging="$RELEASES_DIR/.release-$commit.$$"
    rm -rf "$staging"
    mkdir -p "$staging"
    git -C "$REPO_DIR" archive "$commit" | tar -x -C "$staging"
    mv "$staging" "$release_dir"
    printf "%s\n" "$release_dir"
}

venv_works() {   # venv dir: its Streamlit launcher runs
    "$1/bin/streamlit" version >/dev/null 2>&1
}

ensure_release_venv() {   # release dir
    local release_dir=$1
    local req_hash
    req_hash=$(sha256sum "$release_dir/requirements.txt" | awk '{print $1}')
    local venv_dir="$VENV_ROOT/$req_hash"
    # A venv cannot be moved (its launchers name its path), so it is built where it lives and marked ready only once
    # it can start Streamlit. One that exists unmarked is checked: kept if it works, rebuilt if not.
    if [ ! -f "$venv_dir/.ready" ]; then
        if [ -d "$venv_dir" ] && venv_works "$venv_dir"; then
            touch "$venv_dir/.ready"
        else
            rm -rf "$venv_dir"
            python3 -m venv "$venv_dir"
            "$venv_dir/bin/pip" install -q -r "$release_dir/requirements.txt"
            venv_works "$venv_dir" || fail_update "the venv for $req_hash cannot start Streamlit"
            touch "$venv_dir/.ready"
        fi
    fi
    ln -sfn "$venv_dir" "$release_dir/.venv"
    "$release_dir/.venv/bin/python" -m compileall -q "$release_dir" >/dev/null || true
}

record_failure() {   # commit sha; prints how many times it has failed
    local count_file="$FAIL_DIR/$1.count"
    mkdir -p "$FAIL_DIR"
    local count=0
    [ -f "$count_file" ] && count=$(cat "$count_file")
    count=$((count + 1))
    printf "%s\n" "$count" | tee "$count_file"
}

record_service_release() {   # state file, release dir
    local state_file=$1
    local release_dir=$2
    local state_dir
    state_dir=$(dirname "$state_file")
    local tmp_file="$state_dir/.${state_file##*/}.tmp.$$"
    # The last two releases this service was started on: a crash or a failed restart between two records leaves the
    # one it may still be running in the list, so cleanup never deletes it.
    { [ -f "$state_file" ] && tail -n 1 "$state_file"; printf "%s\n" "$release_dir"; } >"$tmp_file"
    mv -f "$tmp_file" "$state_file"
}

cleanup_releases() {   # live dir, previous dir
    local live_dir=$1
    local previous_dir=$2
    local -a releases=()
    while IFS= read -r path; do
        releases+=("$path")
    done < <(find "$RELEASES_DIR" -mindepth 1 -maxdepth 1 -type d -print | xargs -r ls -1dt)

    local -A keep=()
    local kept=0
    for path in "${releases[@]}"; do
        if [ "$kept" -lt "$KEEP_RELEASES" ]; then
            keep["$path"]=1
            kept=$((kept + 1))
        fi
    done
    [ -n "$live_dir" ] && keep["$live_dir"]=1
    [ -n "$previous_dir" ] && keep["$previous_dir"]=1
    if [ -n "$live_dir" ]; then
        local seen_live=0
        for path in "${releases[@]}"; do
            if [ "$seen_live" -eq 1 ]; then
                keep["$path"]=1
                break
            fi
            [ "$path" = "$live_dir" ] && seen_live=1
        done
    fi
    while IFS= read -r running_release; do   # what the two copies and the console run
        if [[ "$running_release" == "$RELEASES_DIR/"* ]] && [ -d "$running_release" ]; then
            keep["$running_release"]=1
        fi
    done < <(readlink -f "$APP_ROOT/copy-a" "$APP_ROOT/copy-b"; cat "$CONSOLE_RELEASE_FILE" 2>/dev/null)

    local -A keep_venvs=()
    for path in "${!keep[@]}"; do
        [ -d "$path" ] || continue
        release_venv=$(readlink -f "$path/.venv" 2>/dev/null || true)
        if [[ "$release_venv" == "$VENV_ROOT/"* ]] && [ -d "$release_venv" ]; then
            keep_venvs["$release_venv"]=1
        fi
    done

    for path in "${releases[@]}"; do
        [ -n "${keep[$path]:-}" ] && continue
        rm -rf "$path"
    done

    local -a venvs=()
    while IFS= read -r path; do
        venvs+=("$path")
    done < <(find "$VENV_ROOT" -mindepth 1 -maxdepth 1 -type d -print)

    for path in "${venvs[@]}"; do
        [ -n "${keep_venvs[$path]:-}" ] && continue
        rm -rf "$path"
    done
}

settle() {   # if memory runs out, the copy visitors are on goes last (the unit's ExecReload)
    sudo -n /usr/bin/systemctl reload "opengnss-dashboard@$1" || echo "copy $1: who goes first if memory runs out is not settled; the next run tries again" >&2
}

make_room() {   # what the last run could not start for lack of memory: the copy visitors are on has grown, so it starts anew
    echo "restarting copy $live on $(basename "$live_release") to make room; visitors are refused until it answers"
    sudo -n /usr/bin/systemctl stop "opengnss-dashboard@$live" || true
    sudo -n /usr/bin/systemctl start "opengnss-dashboard@$live" || fail_update "copy $live did not start again; the next run tries again"
    settle "$live"
}

case "$(readlink "$LIVE_LINK" || true)" in
    "$(socket_of a)") live=a spare=b ;;
    "$(socket_of b)") live=b spare=a ;;
    *) fail_update "$LIVE_LINK does not name a copy of the dashboard: run server/setup.sh" ;;
esac

# The copy visitors left at the last switch, or one whose start was cut short (a reboot): its time is up
if [ -L "$APP_ROOT/copy-$spare" ]; then
    stop_copy "$spare"
fi
sudo -n /usr/bin/systemctl start "opengnss-dashboard@$live" || echo "copy $live, which visitors are on, does not start" >&2   # in case make_room was cut short; nothing happens to one that runs
settle "$live"   # in case the last run was cut short right after its switch

old_release=$(readlink -f "$CURRENT_LINK")
live_release=$(readlink -f "$APP_ROOT/copy-$live")

cd "$REPO_DIR"
timeout 120 git fetch -q origin main || keep_waiting "GitHub does not give out main"
new_commit=$(git rev-list --first-parent -n 100 origin/main | "$TESTED_COMMIT" "$(basename "$live_release")" "$(basename "$old_release")") \
    || keep_waiting "no newer commit of main is known to be tested"
untested=$(git diff --name-only "$new_commit" origin/main | grep -vE "$NO_TESTS" || true)
skipped=$(cat "$SKIP_FILE" 2>/dev/null || true)
if [ -n "$untested" ] && { [ "$new_commit" = "$(basename "$old_release")" ] || [ "$new_commit" = "$skipped" ]; }; then
    keep_waiting "$(git rev-parse --short=8 origin/main) is not tested yet, or its tests failed"
fi
stop_waiting
[ -f "$SKIP_FILE" ] && [ "$(cat "$SKIP_FILE")" = "$new_commit" ] && exit 0

# Compared with what each app runs, so an update cut short between the two is finished by the next run
since_live=$(git diff --name-only "$(basename "$live_release")" "$new_commit")
since_current=$(git diff --name-only "$(basename "$old_release")" "$new_commit")
update_dashboard=0
if grep -vqE '^(docs/|tests/|console/|admin\.py$|cloudflare/|server/)|\.md$' <<<"$since_live"; then
    [ -n "$since_live" ] && update_dashboard=1
fi
[ "$update_dashboard" -eq 0 ] && [ "$(basename "$old_release")" = "$new_commit" ] && exit 0

release_dir=$(ensure_release_dir "$new_commit")
ensure_release_venv "$release_dir"

if grep -q '^server/' <<<"$since_current"; then
    echo "server/ changed in $new_commit: apply by hand with sudo bash /opt/opengnss/repo/server/setup.sh <tunnel-id> <commit>." >&2
fi

if [ "$update_dashboard" -eq 1 ]; then
    # Neither no room nor not ready counts against the version: visitors stay where they are and the next run tries again
    free_mb=$(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo)
    if [ "$free_mb" -lt "$COPY_NEEDS_MB" ]; then
        refusals=$(record_failure "$new_commit.no-room")
        no_room="no room for a second copy: $free_mb MB free, it needs $COPY_NEEDS_MB (refusal $refusals of $new_commit); visitors stay on $(basename "$live_release")"
        [ "$refusals" -le "$FAIL_LIMIT" ] || fail_update "$no_room. Copy $live was restarted once for it already"
        echo "$no_room" >&2
        if [ "$refusals" -eq "$FAIL_LIMIT" ]; then make_room; fi
        exit 0
    fi
    result=0
    start_copy "$spare" "$release_dir" || result=$?
    if [ "$result" -ne 0 ]; then
        stop_copy "$spare" || true
        [ "$result" -ne "$NOT_READY" ] || fail_update "$new_commit is not ready; visitors stay on $(basename "$live_release")"
        failures=$(record_failure "$new_commit")
        [ "$failures" -ge "$FAIL_LIMIT" ] && echo "$new_commit" > "$SKIP_FILE"
        cleanup_releases "$old_release" "$live_release"
        fail_update "a page of $new_commit failed (attempt $failures of $FAIL_LIMIT, then it is skipped); visitors stay on $(basename "$live_release")"
    fi
    rm -f "$FAIL_DIR/$new_commit.count" "$FAIL_DIR/$new_commit.no-room.count"
    swap_link "$(socket_of "$spare")" "$LIVE_LINK"
    settle "$spare"
    settle "$live"
fi

swap_link "$release_dir" "$CURRENT_LINK"

if systemctl is-enabled -q opengnss-console && grep -vqE '^(tests/|cloudflare/)' <<<"$since_current"; then
    record_service_release "$CONSOLE_RELEASE_FILE" "$release_dir"
    sudo -n /usr/bin/systemctl restart opengnss-console || echo "console did not restart on $new_commit" >&2
fi

rm -f "$SKIP_FILE"
cleanup_releases "$release_dir" "$old_release"
hc_ping ok ""
HC_SENT=1
