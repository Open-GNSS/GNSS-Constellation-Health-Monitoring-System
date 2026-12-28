#!/usr/bin/env bash
# Keep one sparse local copy of the private orbit history and atomically publish validated snapshots.
set -euo pipefail

STATE_DIR=/var/lib/opengnss-history
ARCHIVE_DIR="$STATE_DIR/archive"
STAGING_DIR="$STATE_DIR/staging"
CURRENT_LINK="$STATE_DIR/current"
REMOTE=git@github.com:Open-GNSS/GNSS-Constellation-Health-Monitoring-System-archive.git
SPARSE_PATH=orbits/space-track-history
APP_CURRENT=/opt/opengnss/current
HC_BASE_URL=https://hc-ping.com

LOG_FILE=$(mktemp /tmp/opengnss-history.XXXXXX.log)
HC_SENT=0
HEALTHCHECKS_KEY=""
stage_dir=""
published=0

cleanup_history() {
    rm -f "$LOG_FILE"
    if [ -n "$stage_dir" ] && [ "$published" -eq 0 ] && [ -d "$stage_dir" ]; then
        rm -rf "$stage_dir"
    fi
}
trap cleanup_history EXIT
exec > >(tee -a "$LOG_FILE") 2>&1

if [ -n "${CREDENTIALS_DIRECTORY:-}" ] && [ -f "$CREDENTIALS_DIRECTORY/healthchecks-key" ]; then
    HEALTHCHECKS_KEY=$(tr -d '[:space:]' <"$CREDENTIALS_DIRECTORY/healthchecks-key")
fi

hc_ping() {   # mode, body
    [ -n "$HEALTHCHECKS_KEY" ] || return 0
    [ "$(uname -n)" = opengnss ] || return 0   # another machine writes to its own log only: the free plan's checks are used up
    local mode=$1
    local body=$2
    local url="$HC_BASE_URL/$HEALTHCHECKS_KEY/server-history"
    if [ "$mode" = fail ]; then
        printf "%s\n" "$body" | curl -fsS --max-time 10 --data-binary @- "$url/fail?create=1" >/dev/null || true
    else
        curl -fsS --max-time 10 "$url?create=1" >/dev/null || true
    fi
}

fail_history() {   # message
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
    hc_ping fail "opengnss-history exited with $code"$'\n'"$tail_lines"
    HC_SENT=1
    exit "$code"
}
trap on_error ERR

prune_old_snapshots() {   # current snapshot dir, previous snapshot dir
    local current_snapshot=$1
    local previous_snapshot=$2
    local -a snapshots=()
    while IFS= read -r path; do
        snapshots+=("$path")
    done < <(find "$STAGING_DIR" -mindepth 1 -maxdepth 1 -type d -print | xargs -r ls -1dt)

    if [ "${#snapshots[@]}" -eq 0 ]; then
        return 0
    fi

    if [ -n "$previous_snapshot" ] && [ -d "$previous_snapshot" ] && [[ "$previous_snapshot" == "$STAGING_DIR/"* ]]; then
        seen_previous=0
        for path in "${snapshots[@]}"; do
            if [ "$path" = "$current_snapshot" ]; then
                continue
            fi
            if [ "$path" = "$previous_snapshot" ]; then
                seen_previous=1
                continue
            fi
            [ "$seen_previous" -eq 0 ] && continue
            rm -rf "$path"
        done
        return 0
    fi

    for path in "${snapshots[@]}"; do
        [ "$path" = "$current_snapshot" ] && continue
        rm -rf "$path"
    done
}

if [ -z "${CREDENTIALS_DIRECTORY:-}" ] || [ ! -f "$CREDENTIALS_DIRECTORY/archive-key" ]; then
    fail_history "Missing archive read key at \$CREDENTIALS_DIRECTORY/archive-key."
fi
if [ ! -x "$APP_CURRENT/.venv/bin/python" ]; then
    fail_history "Missing release venv at $APP_CURRENT/.venv/bin/python."
fi

export GIT_SSH_COMMAND="ssh -i $CREDENTIALS_DIRECTORY/archive-key -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"

mkdir -p "$STAGING_DIR"

if [ ! -d "$ARCHIVE_DIR/.git" ]; then
    git clone --quiet --depth 1 --filter=blob:none --sparse "$REMOTE" "$ARCHIVE_DIR"
fi
git -C "$ARCHIVE_DIR" remote set-url origin "$REMOTE"
git -C "$ARCHIVE_DIR" sparse-checkout set "$SPARSE_PATH"
git -C "$ARCHIVE_DIR" fetch --quiet --depth 1 --filter=blob:none origin
git -C "$ARCHIVE_DIR" remote set-head origin -a >/dev/null 2>&1 || true
DEFAULT_REF=$(git -C "$ARCHIVE_DIR" symbolic-ref --quiet refs/remotes/origin/HEAD || true)
if [ -z "$DEFAULT_REF" ]; then
    fail_history "Could not determine origin default branch."
fi
DEFAULT_BRANCH=${DEFAULT_REF#refs/remotes/origin/}
git -C "$ARCHIVE_DIR" checkout --quiet -B "$DEFAULT_BRANCH" "origin/$DEFAULT_BRANCH"
git -C "$ARCHIVE_DIR" reset --hard "origin/$DEFAULT_BRANCH" >/dev/null

stage_dir="$STAGING_DIR/$(date -u +%Y%m%dT%H%M%S).$$"
mkdir -p "$stage_dir/orbits"
cp -a "$ARCHIVE_DIR/$SPARSE_PATH" "$stage_dir/orbits/space-track-history"

live_target=$(readlink -f "$CURRENT_LINK" 2>/dev/null || true)
"$APP_CURRENT/.venv/bin/python" - "$stage_dir/orbits/space-track-history" "${live_target:+$live_target/orbits/space-track-history}" <<'PY'
import json
import sys
from datetime import datetime, timezone
from pathlib import Path


def parse_time(raw):
    if not isinstance(raw, str):
        return None
    text = raw.replace("Z", "+00:00")
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def load_summary(path):
    if path.stat().st_size == 0:
        raise RuntimeError(f"{path.name}: empty file")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise RuntimeError(f"{path.name}: invalid JSON ({error})") from error
    satellites = data.get("satellites")
    if not isinstance(satellites, dict):
        raise RuntimeError(f"{path.name}: satellites map missing")
    newest = None
    for rows in satellites.values():
        if not isinstance(rows, list):
            raise RuntimeError(f"{path.name}: satellite rows must be a list")
        for row in rows:
            if not isinstance(row, dict):
                raise RuntimeError(f"{path.name}: history row is not an object")
            moment = parse_time(row.get("EPOCH"))
            if moment and (newest is None or moment > newest):
                newest = moment
    if newest is None:
        newest = parse_time(data.get("timestamp"))
    if newest is None:
        raise RuntimeError(f"{path.name}: newest record time missing")
    return len(satellites), newest


candidate_dir = Path(sys.argv[1])
live_dir = Path(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] else None
candidate_files = sorted(candidate_dir.glob("*_gp_history.json"))
if not candidate_files:
    raise RuntimeError("No *_gp_history.json files in candidate snapshot")

candidate_stats = {path.name: load_summary(path) for path in candidate_files}
if live_dir and live_dir.exists():
    for live_file in sorted(live_dir.glob("*_gp_history.json")):
        name = live_file.name
        if name not in candidate_stats:
            raise RuntimeError(f"{name}: missing in candidate snapshot")
        live_sat_count, live_newest = load_summary(live_file)
        candidate_sat_count, candidate_newest = candidate_stats[name]
        if candidate_sat_count < live_sat_count:
            raise RuntimeError(
                f"{name}: satellite count shrank ({candidate_sat_count} < {live_sat_count})"
            )
        if candidate_newest < live_newest:
            raise RuntimeError(
                f"{name}: newest record moved backwards ({candidate_newest} < {live_newest})"
            )
PY

tmp_link="$STATE_DIR/.current.next.$$"
ln -sfn "$stage_dir" "$tmp_link"
mv -Tf "$tmp_link" "$CURRENT_LINK"
published=1
prune_old_snapshots "$stage_dir" "$live_target"

hc_ping ok ""
HC_SENT=1
echo "history snapshot published from $(basename "$stage_dir")"
