#!/usr/bin/env bash
# Run by opengnss-update.timer every 5 minutes, as opengnss-deploy (installed as /usr/local/sbin/opengnss-update).
# Builds an immutable release for origin/main, smoke-renders all pages, atomically flips /opt/opengnss/current, then
# restarts only apps that need it. If the dashboard fails health after the switch, it rolls back and skips that commit.
set -euo pipefail

APP_ROOT=/opt/opengnss
REPO_DIR="$APP_ROOT/repo"
RELEASES_DIR="$APP_ROOT/releases"
VENV_ROOT="$APP_ROOT/venvs"
CURRENT_LINK="$APP_ROOT/current"
SKIP_FILE=/var/lib/opengnss-update/skip-commit
SMOKE_FAIL_DIR=/var/lib/opengnss-update/smoke-failures
SMOKE_FAIL_LIMIT=3
DASHBOARD_RELEASE_FILE=/var/lib/opengnss-update/dashboard-release
CONSOLE_RELEASE_FILE=/var/lib/opengnss-update/console-release
SMOKE_PAGE_TIMEOUT=120
HEALTH_URL=http://127.0.0.1:8501/_stcore/health
HEALTH_WAIT_SECONDS=60
KEEP_RELEASES=3
HC_BASE_URL=https://hc-ping.com
ORBIT_HISTORY_DIR=${ORBIT_HISTORY_DIR:?ORBIT_HISTORY_DIR must be set by opengnss-update.service}

LOG_FILE=$(mktemp /tmp/opengnss-update.XXXXXX.log)
HC_SENT=0
HEALTHCHECKS_KEY=""

trap 'rm -f "$LOG_FILE"' EXIT
exec > >(tee -a "$LOG_FILE") 2>&1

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

healthy() {
    local checks=$((HEALTH_WAIT_SECONDS / 2))
    for _ in $(seq "$checks"); do
        curl -fsS -o /dev/null "$HEALTH_URL" && return 0
        sleep 2
    done
    return 1
}

atomic_current_switch() {   # target release dir
    local target=$1
    local temp_link="$APP_ROOT/.current.next.$$"
    ln -sfn "$target" "$temp_link"
    mv -Tf "$temp_link" "$CURRENT_LINK"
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

smoke_release_pages() {   # release dir
    local release_dir=$1
    (
        cd "$release_dir"
        ORBIT_HISTORY_DIR="$ORBIT_HISTORY_DIR" "$release_dir/.venv/bin/python" "$release_dir/scripts/smoke_pages.py" \
            --page-timeout "$SMOKE_PAGE_TIMEOUT" "$release_dir"
    )
}

smoke_failure_count_file() {   # commit sha
    local commit=$1
    printf "%s/%s.count\n" "$SMOKE_FAIL_DIR" "$commit"
}

record_smoke_failure() {   # commit sha
    local commit=$1
    local count_file
    count_file=$(smoke_failure_count_file "$commit")
    local count=0
    mkdir -p "$SMOKE_FAIL_DIR"
    if [ -f "$count_file" ]; then
        count=$(cat "$count_file")
    fi
    count=$((count + 1))
    printf "%s\n" "$count" >"$count_file"
    printf "%s\n" "$count"
}

clear_smoke_failure() {   # commit sha
    local commit=$1
    rm -f "$(smoke_failure_count_file "$commit")"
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
    for state_file in "$DASHBOARD_RELEASE_FILE" "$CONSOLE_RELEASE_FILE"; do
        [ -f "$state_file" ] || continue
        while IFS= read -r recorded_release; do
            if [[ "$recorded_release" == "$RELEASES_DIR/"* ]] && [ -d "$recorded_release" ]; then
                keep["$recorded_release"]=1
            fi
        done <"$state_file"
    done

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

cd "$REPO_DIR"
git fetch -q origin main

new_commit=$(git rev-parse origin/main)
[ -f "$SKIP_FILE" ] && [ "$(cat "$SKIP_FILE")" = "$new_commit" ] && exit 0

old_release=$(readlink -f "$CURRENT_LINK" 2>/dev/null || true)
old_commit=""
[ -n "$old_release" ] && old_commit=$(basename "$old_release")
[ -n "$old_commit" ] && [ "$old_commit" = "$new_commit" ] && exit 0
previous_release="$old_release"

if [ -n "$old_commit" ]; then
    changed=$(git diff --name-only "$old_commit" "$new_commit")
else
    changed=$(git show --pretty="" --name-only "$new_commit")
fi

release_dir=$(ensure_release_dir "$new_commit")
ensure_release_venv "$release_dir"
if ! smoke_release_pages "$release_dir"; then
    smoke_failures=$(record_smoke_failure "$new_commit")
    if [ "$smoke_failures" -ge "$SMOKE_FAIL_LIMIT" ]; then
        echo "$new_commit" > "$SKIP_FILE"
        cleanup_releases "$old_release" "$previous_release"
        fail_update "smoke render failed for $new_commit (attempt $smoke_failures/$SMOKE_FAIL_LIMIT); skipping this commit and staying on ${old_commit:-none}"
    fi
    cleanup_releases "$old_release" "$previous_release"
    fail_update "smoke render failed for $new_commit (attempt $smoke_failures/$SMOKE_FAIL_LIMIT); staying on ${old_commit:-none} and retrying"
fi
clear_smoke_failure "$new_commit"

if grep -q '^server/' <<<"$changed"; then
    echo "server/ changed in $new_commit: apply by hand with sudo bash /opt/opengnss/repo/server/setup.sh <tunnel-id> <commit>." >&2
fi

restart_dashboard=0
if [ -z "$changed" ] || grep -vqE '^(docs/|tests/|console/|admin\.py$|cloudflare/|server/)|\.md$' <<<"$changed"; then
    restart_dashboard=1
fi

restart_console=0
if systemctl is-enabled -q opengnss-console && { [ -z "$changed" ] || grep -vqE '^(tests/|cloudflare/)' <<<"$changed"; }; then
    restart_console=1
fi

atomic_current_switch "$release_dir"

if [ "$restart_dashboard" -eq 1 ]; then
    record_service_release "$DASHBOARD_RELEASE_FILE" "$release_dir"
    if ! sudo -n /usr/bin/systemctl restart opengnss-dashboard || ! healthy; then
        if [ -n "$previous_release" ] && [ -d "$previous_release" ]; then
            atomic_current_switch "$previous_release"
            record_service_release "$DASHBOARD_RELEASE_FILE" "$previous_release"
        fi
        sudo -n /usr/bin/systemctl restart opengnss-dashboard || true
        echo "$new_commit" > "$SKIP_FILE"
        fail_update "dashboard unhealthy on $new_commit; rolled back to ${old_commit:-previous release}"
    fi
fi

if [ "$restart_console" -eq 1 ]; then
    record_service_release "$CONSOLE_RELEASE_FILE" "$release_dir"
    if sudo -n /usr/bin/systemctl restart opengnss-console; then
        :
    else
        echo "console did not restart on $new_commit" >&2
    fi
fi

rm -f "$SKIP_FILE"
cleanup_releases "$release_dir" "$previous_release"
hc_ping ok ""
HC_SENT=1
