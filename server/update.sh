#!/usr/bin/env bash
# Run by opengnss-update.timer every 5 minutes, as opengnss-deploy (installed as /usr/local/sbin/opengnss-update).
# Builds an immutable release for the newest commit of main whose tests have passed (server/tested_commit.py). If that
# changes the dashboard, starts it as a second copy beside the one visitors are on, opens every page there, and only then
# points /opt/opengnss/live.sock at it: new visitors get the new copy, open pages stay on the old one. A copy that fails is
# stopped and no visitor sees it. While GitHub does not answer, or nothing newer is tested, everything stays as it is.
# The old copy runs on for the next three runs, about 15 minutes. Each looks at the new one; if it fails twice and the old
# one does not, visitors go back to the old one, and no release goes live until a person lets one through (go_back).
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
COMPARE=/usr/local/sbin/opengnss-compare-copies
WATCH_FILE=/var/lib/opengnss-update/watch   # while a release is new: it, the release before it, the console's before it, the memory of the one before in MB, looks so far
WATCHED_FILE=/var/lib/opengnss-update/watched   # how many releases have been watched to the end
HOLD_FILE=/var/lib/opengnss-update/hold     # the commit visitors went back from. While it is there, no release goes live
SCORES_FILE=/var/lib/opengnss-update/scores-refused   # commits that did not go live because their scores differed
LOOKS=3             # one each run, 5 minutes apart
REPORT_ONLY=10      # for this many releases it only says that it would have gone back
AGAIN_SECONDS=60    # a failure counts when it is still there after this long
LOOK_TIMEOUT=120    # seconds for one page in a look
WARM_TIMEOUT=600    # seconds for Home once before a look, not judged: a copy that restarted by itself works it out anew
LOW_MB=100          # less free memory than this, and the old copy stops early
CONSOLE_PENDING=/var/lib/opengnss-update/console-pending   # while the console is to restart: the release it ran before
CONSOLE_URL=http://127.0.0.1:8502
CONSOLE_SECONDS=60  # the console must answer within this long after a restart
NOT_READY=3         # scripts/open_pages.py: nothing failed, but a page took too long or a score visitors see is missing
KEEP_RELEASES=3
HC_BASE_URL=https://hc-ping.com

LOG_FILE=$(mktemp /tmp/opengnss-update.XXXXXX.log)
SEEN=$(mktemp -d /tmp/opengnss-update.XXXXXX)   # what the page checker printed: new, before
HC_SENT=0
HEALTHCHECKS_KEY=""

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
    [ "$(uname -n)" = opengnss ] || url+="-$(uname -n)"   # another machine has a check of its own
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

on_exit() {   # not a trap on ERR: bash keeps that out of functions, so a command that fails in one would end this in silence
    local code=$?
    if [ "$code" -ne 0 ] && [ "$HC_SENT" -eq 0 ]; then
        hc_ping fail "opengnss-update exited with $code"$'\n'"$(tail -n 40 "$LOG_FILE" || true)"
    fi
    rm -rf "$LOG_FILE" "$SEEN"
    pass_on_last_words
}
trap on_exit EXIT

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
    check_pages "$live_release" "$copy" || return   # the checker of the version visitors are on
    check_pages "$release_dir" "$copy" --home-only --beside "$(socket_of "$live")" || return   # its own knows how its Home shows a score
    same_scores "$copy" "$release_dir" || return
    sudo -n /usr/bin/systemctl reload "opengnss-dashboard@$copy" || return "$NOT_READY"   # its processor limit goes before visitors come
}

check_pages() {   # release whose checker looks, copy it looks at, options
    "$1/.venv/bin/python" "$1/scripts/open_pages.py" "$(socket_of "$2")" "${@:3}"
}

cleared() {   # commits not live yet that a later one lets through with a line of its message: "Clears-rollback: <commit>"
    local range named
    range="$(basename "$live_release")..$new_commit"
    for named in $(git log --format=%B "$range" | sed -nE 's/^[ *-]*Clears-rollback: *([0-9a-f]{7,40}) *$/\1/p'); do
        git rev-list "$range" | grep "^$named" || true
    done
}

watched_before() { cat "$WATCHED_FILE" 2>/dev/null || echo 0; }   # releases

score_rule() { sed -nE 's/^RULE = "([^"]+)".*/\1/p' "$1/ui/satellite_score.py"; }   # release dir

same_scores() {   # copy, its release: Home gives about the scores visitors see now. The checker is that of the version they are on
    local rule
    rule=$(score_rule "$2")
    if [ -n "$rule" ] && [ "$rule" != "$(score_rule "$live_release")" ]; then echo "the score rule has a new name: the scores may differ"; return 0; fi
    if [ -f "$SCORES_FILE" ] && grep -qxFf "$SCORES_FILE" <<<"$(cleared)"; then echo "a commit lets the other scores through"; return 0; fi
    local look
    for look in first second; do
        [ "$look" = first ] || sleep "$AGAIN_SECONDS"   # one of them may just have read newer data
        if ! check_pages "$live_release" "$live" --home-only >"$SEEN/before" 2>&1; then
            echo "Home of the version visitors are on does not open: no scores to compare with"; return 0
        fi
        check_pages "$live_release" "$1" --home-only >"$SEEN/new" 2>&1 || { local result=$?; refused=""; cat "$SEEN/new"; return "$result"; }
        refused=$("$COMPARE" scores "$SEEN/new" "$SEEN/before") && { refused=""; return 0; }
    done
    if [ "$(watched_before)" -lt "$REPORT_ONLY" ]; then
        echo "its scores differ: $refused"
        hc_ping fail "I would not have let $new_commit go live, but for the first $REPORT_ONLY releases I only report. Its scores differ from those visitors saw: $refused"
        refused=""; return 0
    fi
    refused="its scores differ from those visitors see: $refused. If they should, merge a commit whose message has the line: Clears-rollback: $new_commit"
    echo "$new_commit" >>"$SCORES_FILE"
    return 1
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
    { [ -f "$state_file" ] && tail -n 1 "$state_file"; printf "%s\n" "$release_dir"; } >"$tmp_file" || return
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

free_mb() { awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo; }

memory_mb() {   # copy: what its process holds, in memory and swapped out. 0 when it does not run
    local mb
    mb=$(awk '/^Vm(RSS|Swap):/ {kb += $2} END {print int(kb / 1024)}' "/proc/$(systemctl show -P MainPID "opengnss-dashboard@$1")/status" 2>/dev/null) || mb=0
    echo "${mb:-0}"
}

send_visitors() {   # copy: from now on new visitors get it
    swap_link "$(socket_of "$1")" "$LIVE_LINK"
    settle a
    settle b
}

restart_console() {   # it answers in time, or this ends with 1
    sudo -n /usr/bin/systemctl restart opengnss-console || return 1
    local until=$((SECONDS + CONSOLE_SECONDS))
    while [ "$SECONDS" -lt "$until" ]; do
        curl -fs --max-time 5 -o /dev/null "$CONSOLE_URL/_stcore/health" && return 0
        sleep 1
    done
    return 1
}

signs() {   # a look at the copy visitors are on, and what the old copy printed if it was asked. What speaks against the first, a line each: its name, a tab, the words
    local restarts holds limit=$before_mb
    "$COMPARE" signs "$@"
    restarts=$(systemctl show -P NRestarts "opengnss-dashboard@$live")
    if [ "$restarts" -ge 2 ] && { [ $# -eq 1 ] || [ "$(systemctl show -P NRestarts "opengnss-dashboard@$spare")" -lt 2 ]; }; then   # once may be chance
        printf "restarts\tit restarted by itself %s times\n" "$restarts"
    fi
    holds=$(cat "$1.mb")
    if [ $# -gt 1 ] && [ "$(memory_mb "$spare")" -gt "$limit" ]; then limit=$(memory_mb "$spare"); fi
    if [ "$limit" -gt 0 ] && [ $((holds * 2)) -gt $((limit * 3)) ]; then
        printf "memory\tit holds %s MB of memory, the version before %s MB\n" "$holds" "$limit"
    fi
}

warm() {   # copy
    check_pages "$before" "$1" --home-only --page-timeout "$WARM_TIMEOUT" >/dev/null 2>&1 || true
}

look() {   # opens every page of the copy visitors are on, and writes down its signs
    local result=0
    check_pages "$before" "$live" --page-timeout "$LOOK_TIMEOUT" >"$SEEN/new" 2>&1 || result=$?
    memory_mb "$live" >"$SEEN/new.mb"
    cat "$SEEN/new"
    signs "$SEEN/new" >"$SEEN/signs"
    if [ "$result" -ne 0 ] && [ ! -s "$SEEN/signs" ]; then printf "checker\tthe page checker ended with %s\n" "$result" >"$SEEN/signs"; fi
}

only_also_in() {   # file with signs: of the signs now, those that are in it too stay
    awk -F '\t' 'NR == FNR {first[$1]; next} $1 in first' "$SEEN/$1" "$SEEN/signs" >"$SEEN/both"
    mv -f "$SEEN/both" "$SEEN/signs"
}

write_whole() {   # file, words. In one step and on the disk, then its name too: a power cut leaves all of it or what was there before
    printf "%s\n" "$2" >"$1.next"
    sync "$1.next"
    mv -f "$1.next" "$1"
    sync "${1%/*}"
}

write_watch() {   # looks so far
    write_whole "$WATCH_FILE" "$watched $before $console_before $before_mb $1"
}

end_watch() {   # the release has been watched to the end: the old copy may go
    write_whole "$WATCHED_FILE" $(($(watched_before) + 1))
    rm -f "$WATCH_FILE"
}

watch() {   # one look at a new release. It returns when the watch is over and the release stays
    write_watch $((looks + 1))   # first: a look that ends this script every time must not keep new commits waiting for good
    local new_name before_name says result=0
    new_name=$(basename "$watched") before_name=$(basename "$before")
    echo "look $((looks + 1)) of $LOOKS at $new_name"
    if [ -L "$APP_ROOT/copy-$spare" ] && [ "$(free_mb)" -lt "$LOW_MB" ]; then   # two copies are too many: no fault of the version
        echo "$(free_mb) MB free: copy $spare stops early; it starts again if visitors have to go back"
        stop_copy "$spare" || true
    fi
    warm "$live"
    look
    if [ -s "$SEEN/signs" ]; then
        echo "it may have failed: $(cut -f 2 "$SEEN/signs" | paste -s -d ';' -); looking again in $AGAIN_SECONDS s"
        mv -f "$SEEN/signs" "$SEEN/first"
        mv -f "$SEEN/new" "$SEEN/earlier"
        mv -f "$SEEN/new.mb" "$SEEN/earlier.mb"
        sleep "$AGAIN_SECONDS"
        look
        only_also_in first
        cp "$SEEN/signs" "$SEEN/both-looks"
    fi
    if [ -s "$SEEN/signs" ]; then   # the same signs in the version before: if it has them too, a source is the cause
        says="$(cut -f 2 "$SEEN/signs" | paste -s -d ';' -)."
        swap_link "$before" "$APP_ROOT/copy-$spare"
        sudo -n /usr/bin/systemctl start "opengnss-dashboard@$spare" || true   # nothing happens to one that runs
        settle "$spare"   # its processor limit goes: it has one if it started again since, by itself too
        warm "$spare"
        check_pages "$before" "$spare" --page-timeout "$LOOK_TIMEOUT" >"$SEEN/before" 2>&1 || result=$?
        [ "$result" -le 1 ] || echo "TOO SLOW: checker ended with $result" >>"$SEEN/before"   # the pages it did not reach are not known
        cat "$SEEN/before"
        if grep -q '^checker' "$SEEN/signs"; then
            [ "$result" -eq 0 ] || : >"$SEEN/signs"
        elif grep -q '^OK: home ' "$SEEN/before"; then   # another page of it may fail: that is no reason to stay
            signs "$SEEN/earlier" "$SEEN/before" >"$SEEN/first"   # each look by itself has to be worse than it
            signs "$SEEN/new" "$SEEN/before" >"$SEEN/signs"
            only_also_in both-looks
            only_also_in first
        else
            : >"$SEEN/signs"
        fi
        if [ -s "$SEEN/signs" ]; then says="$(cut -f 2 "$SEEN/signs" | paste -s -d ';' -)."; fi
        # where only slowness or memory is the question, another page of it may fail, if all of them were opened
        if [ ! -s "$SEEN/signs" ] && { { [ "$result" -eq 0 ] && ! grep -q '^restarts' "$SEEN/both-looks"; } ||
            { grep -q '^OK: home ' "$SEEN/before" && ! grep -q '^TOO SLOW' "$SEEN/before" && ! grep -qvE $'^memory\t|^([^\t]+)\t\\1 took ' "$SEEN/both-looks"; }; }; then
            echo "the version before is no better: no fault of the release"
        elif [ -s "$SEEN/signs" ] && [ "$(watched_before)" -ge "$REPORT_ONLY" ]; then
            go_back "$spare"
        else
            if [ "$looks" -ge $((LOOKS - 1)) ]; then end_watch; stop_copy "$spare" || true; fi
            [ -s "$SEEN/signs" ] || fail_update "$new_name may have failed, but the version before it fails too, or could not be checked, so going back may not help: visitors stay. $says"
            fail_update "I would have gone back from $new_name to $before_name, but for the first $REPORT_ONLY releases I only report. Visitors stay on $new_name. $says"
        fi
    fi
    [ "$looks" -ge $((LOOKS - 1)) ] || exit 0   # new commits wait until the watch is over
    end_watch
    hc_ping ok ""   # an earlier look may have alerted
}

go_back() {   # copy with the version before. Visitors get it, and no release after it goes live until a person lets one through
    write_whole "$HOLD_FILE" "$(basename "$watched")"   # first: cut short after this, the next run does all of it again
    send_visitors "$1"
    swap_link "$console_before" "$CURRENT_LINK"
    start_console "$console_before" || says+=" The console does not answer on $(basename "$console_before")."
    end_watch
    fail_update "Visitors are back on $(basename "$before"), from $(basename "$watched"). Why: $says No release goes live until a commit is merged whose message has the line: Clears-rollback: $(basename "$watched")"
}

start_console() {   # release dir "current" names, where a console is installed
    systemctl is-enabled -q opengnss-console || return 0
    record_service_release "$CONSOLE_RELEASE_FILE" "$1" || fail_update "$CONSOLE_RELEASE_FILE cannot be written: the console is not restarted, the next run tries again"
    restart_console
}

console_or_back() {   # release "current" names, the one the console ran before: it answers on the first, or goes back
    local says
    if start_console "$1"; then rm -f "$CONSOLE_PENDING"; return 0; fi
    basename "$1" >"$SKIP_FILE"   # the console is tried again with the next commit
    swap_link "$2" "$CURRENT_LINK"
    says="It is back on $(basename "$2")."
    start_console "$2" || says="$(basename "$2"), which it ran before, does not answer either."
    rm -f "$CONSOLE_PENDING"
    fail_update "the console did not answer within $CONSOLE_SECONDS s on $(basename "$1"). $says The dashboard is not affected"
}

copy_running() {   # release dir: the copy that has it, or nothing
    local copy
    for copy in "$live" "$spare"; do
        [ "$(readlink -f "$APP_ROOT/copy-$copy")" != "$1" ] || { echo "$copy"; return; }
    done
}

case "$(readlink "$LIVE_LINK" || true)" in
    "$(socket_of a)") live=a spare=b ;;
    "$(socket_of b)") live=b spare=a ;;
    *) fail_update "$LIVE_LINK does not name a copy of the dashboard: run server/setup.sh" ;;
esac

sudo -n /usr/bin/systemctl start "opengnss-dashboard@$live" || echo "copy $live, which visitors are on, does not start" >&2   # in case make_room was cut short; nothing happens to one that runs
settle "$live"   # in case the last run was cut short right after its switch

if [ -f "$CONSOLE_PENDING" ]; then   # the last run was cut short between the console's new release and its restart
    console_before=$(cat "$CONSOLE_PENDING")
    [ -d "$console_before" ] || console_before=$(readlink -f "$CURRENT_LINK")
    console_or_back "$(readlink -f "$CURRENT_LINK")" "$console_before"
fi
if [ -f "$WATCH_FILE" ]; then
    read -r watched before console_before before_mb looks <"$WATCH_FILE" || true
    back_on=$(copy_running "$before")
    if [ -n "$back_on" ] && [ -f "$HOLD_FILE" ] && [ "$(cat "$HOLD_FILE")" = "$(basename "$watched")" ]; then
        says="the log of the run before says; it was cut short on the way."
        sudo -n /usr/bin/systemctl start "opengnss-dashboard@$back_on" || fail_update "copy $back_on, with the version before, does not start: visitors stay for now"
        go_back "$back_on"
    fi
    # Not when the switch was cut short, or a person has put visitors elsewhere since, or the last look was cut short
    if [ "${looks:-0}" -lt "$LOOKS" ] && [ "$(readlink -f "$APP_ROOT/copy-$live")" = "$watched" ] && [ -d "$before" ]; then watch; fi
    rm -f "$WATCH_FILE"
fi
# The copy visitors left, once the new one has been watched, or one whose start was cut short (a reboot): its time is up
if [ -L "$APP_ROOT/copy-$spare" ]; then
    stop_copy "$spare"
fi

old_release=$(readlink -f "$CURRENT_LINK")
live_release=$(readlink -f "$APP_ROOT/copy-$live")

cd "$REPO_DIR"
timeout 120 git fetch -q origin main || keep_waiting "GitHub does not give out main"
new_commit=$(git rev-list --first-parent -n 100 origin/main | "$TESTED_COMMIT" "$(basename "$live_release")" "$(basename "$old_release")") \
    || keep_waiting "no newer commit of main is known to be tested"
untested=$(git diff --name-only "$new_commit" origin/main | grep -vE "$NO_TESTS" || true)
on_hold=0 stays="" nothing_newer="nothing newer is tested"   # why this commit changes nothing
[ "$new_commit" != "$(basename "$old_release")" ] || stays=$nothing_newer
if [ -f "$SKIP_FILE" ] && [ "$(cat "$SKIP_FILE")" = "$new_commit" ]; then stays="$new_commit is skipped"; fi
if [ -f "$HOLD_FILE" ]; then
    held=$(cat "$HOLD_FILE")
    if git merge-base --is-ancestor "$held" "$(basename "$live_release")"; then
        rm -f "$HOLD_FILE"   # a later release is live already; the run that let it through was cut short
    elif ! grep -qx "$held" <<<"$(cleared)"; then
        on_hold=1
        stays="$new_commit waits: visitors went back from $held. A commit lets releases go on with the line: Clears-rollback: $held"
    fi
fi
if [ "$on_hold" -eq 1 ]; then keep_waiting "$stays"; fi   # it alerts again until a person has decided
if [ -n "$untested" ] && [ -n "$stays" ]; then
    keep_waiting "$(git rev-parse --short=8 origin/main) is not tested yet, or its tests failed; $stays"
fi
stop_waiting
if [ -n "$stays" ] && [ "$stays" != "$nothing_newer" ]; then echo "$stays" >&2; exit 0; fi

# Compared with what each app runs, so an update cut short between the two is finished by the next run
since_live=$(git diff --name-only "$(basename "$live_release")" "$new_commit")
since_current=$(git diff --name-only "$(basename "$old_release")" "$new_commit")
update_dashboard=0
if grep -vqE '^(docs/|tests/|console/|admin\.py$|cloudflare/|server/)|\.md$' <<<"$since_live"; then
    [ -n "$since_live" ] && update_dashboard=1
fi
if [ "$update_dashboard" -eq 0 ] && [ "$(basename "$old_release")" = "$new_commit" ]; then
    hc_ping ok ""   # every quiet run says so: a day without a release is not an updater that has stopped
    exit 0
fi

release_dir=$(ensure_release_dir "$new_commit")
ensure_release_venv "$release_dir"

if grep -q '^server/' <<<"$since_current"; then
    echo "server/ changed in $new_commit: apply by hand with sudo bash /opt/opengnss/repo/server/setup.sh <tunnel-id> <commit>." >&2
fi

if [ "$update_dashboard" -eq 1 ]; then
    # Neither no room nor not ready counts against the version: visitors stay where they are and the next run tries again
    has_mb=$(free_mb)
    if [ "$has_mb" -lt "$COPY_NEEDS_MB" ]; then
        refusals=$(record_failure "$new_commit.no-room")
        no_room="no room for a second copy: $has_mb MB free, it needs $COPY_NEEDS_MB (refusal $refusals of $new_commit); visitors stay on $(basename "$live_release")"
        [ "$refusals" -le "$FAIL_LIMIT" ] || fail_update "$no_room. Copy $live was restarted once for it already"
        echo "$no_room" >&2
        if [ "$refusals" -eq "$FAIL_LIMIT" ]; then make_room; fi
        exit 0
    fi
    result=0
    refused=""   # why, when it is not a page that failed
    start_copy "$spare" "$release_dir" || result=$?
    if [ "$result" -ne 0 ]; then
        stop_copy "$spare" || true
        [ "$result" -ne "$NOT_READY" ] || fail_update "$new_commit is not ready; visitors stay on $(basename "$live_release")"
        failures=$(record_failure "$new_commit")
        [ "$failures" -ge "$FAIL_LIMIT" ] && echo "$new_commit" > "$SKIP_FILE"
        cleanup_releases "$old_release" "$live_release"
        fail_update "${refused:-a page of $new_commit failed} (attempt $failures of $FAIL_LIMIT, then it is skipped); visitors stay on $(basename "$live_release")"
    fi
    rm -f "$FAIL_DIR/$new_commit.count" "$FAIL_DIR/$new_commit.no-room.count"
    # Before the switch: cut short after it, the next run still knows what to watch and where to go back to
    watched=$release_dir before=$live_release console_before=$old_release before_mb=$(memory_mb "$live")
    write_watch 0
    send_visitors "$spare"
fi
rm -f "$HOLD_FILE"   # only now that a commit which clears it is live
[ "$update_dashboard" -eq 0 ] || rm -f "$SCORES_FILE"

if grep -vqE '^(tests/|cloudflare/)' <<<"$since_current"; then write_whole "$CONSOLE_PENDING" "$old_release"; fi
swap_link "$release_dir" "$CURRENT_LINK"
if [ -f "$CONSOLE_PENDING" ]; then console_or_back "$release_dir" "$old_release"; fi

rm -f "$SKIP_FILE"
cleanup_releases "$release_dir" "$old_release"
hc_ping ok ""
HC_SENT=1
