#!/usr/bin/env bash
# Keep one sparse local copy of the private orbit history so the dashboard reads files only from disk.
set -euo pipefail

STATE_DIR=/var/lib/opengnss-history
ARCHIVE_DIR="$STATE_DIR/archive"
REMOTE=git@github.com:Open-GNSS/GNSS-Constellation-Health-Monitoring-System-archive.git
SPARSE_PATH=orbits/space-track-history

if [ -z "${CREDENTIALS_DIRECTORY:-}" ] || [ ! -f "$CREDENTIALS_DIRECTORY/archive-key" ]; then
    echo "Missing archive read key at \$CREDENTIALS_DIRECTORY/archive-key." >&2
    exit 1
fi

export GIT_SSH_COMMAND="ssh -i $CREDENTIALS_DIRECTORY/archive-key -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"

if [ ! -d "$ARCHIVE_DIR/.git" ]; then
    # First run: clone only the history folder and no extra blobs.
    git clone --quiet --depth 1 --filter=blob:none --sparse "$REMOTE" "$ARCHIVE_DIR"
    git -C "$ARCHIVE_DIR" sparse-checkout set "$SPARSE_PATH"
    exit 0
fi

# Later runs: fetch and hard-reset to the archive repository's default branch.
git -C "$ARCHIVE_DIR" remote set-url origin "$REMOTE"
git -C "$ARCHIVE_DIR" sparse-checkout set "$SPARSE_PATH"
git -C "$ARCHIVE_DIR" fetch --quiet --depth 1 --filter=blob:none origin
git -C "$ARCHIVE_DIR" remote set-head origin -a >/dev/null 2>&1 || true
DEFAULT_REF=$(git -C "$ARCHIVE_DIR" symbolic-ref --quiet refs/remotes/origin/HEAD || true)
if [ -z "$DEFAULT_REF" ]; then
    echo "Could not determine origin default branch." >&2
    exit 1
fi
DEFAULT_BRANCH=${DEFAULT_REF#refs/remotes/origin/}
git -C "$ARCHIVE_DIR" checkout --quiet -B "$DEFAULT_BRANCH" "origin/$DEFAULT_BRANCH"
git -C "$ARCHIVE_DIR" reset --hard "origin/$DEFAULT_BRANCH" >/dev/null
