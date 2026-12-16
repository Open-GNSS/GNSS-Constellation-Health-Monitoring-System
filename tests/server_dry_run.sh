#!/usr/bin/env bash
# The server's setup and update, run for real in a throwaway Debian 12 container (the server's own system):
#   docker run --rm -v "$PWD":/src debian:12 bash /src/tests/server_dry_run.sh
# Run by .github/workflows/server-dry-run.yml on every pull request that changes server/. systemctl is a stub that
# logs; cloudflared is a stub; "GitHub" is a local bare copy of this checkout, so the test can push commits to it.
# It proves, in order: setup migrates a live checkout to releases; a new commit is built, smoke-rendered and switched
# to; a commit that leaves the dashboard unhealthy rolls back; a commit whose pages fail never goes live; nothing
# running is deleted. Any failed check exits non-zero.
set -euo pipefail

fail() { echo "DRY RUN FAILED: $*" >&2; exit 1; }
check() { local what=$1; shift; if "$@"; then echo "ok   $what"; else fail "$what"; fi; }

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq >/dev/null
apt-get install -y -qq git sudo curl python3 python3-venv systemd unattended-upgrades >/dev/null

# Stubs, after apt so a package cannot replace them
cat > /usr/bin/systemctl <<'STUB'
#!/bin/bash
echo "systemctl $*" >> /var/log/systemctl.log
case "$1" in is-active|is-enabled) exit 0;; esac
exit 0
STUB
chmod 755 /usr/bin/systemctl
printf '#!/bin/sh\nexit 0\n' > /usr/local/bin/cloudflared && chmod 755 /usr/local/bin/cloudflared
mkdir -p /etc/cloudflared /etc/systemd/system && touch /etc/systemd/system/cloudflared.service /etc/cloudflared/config.yml
touch /swapfile   # the server already has swap; a container may not turn it on

# "GitHub": a bare copy of this checkout; main is the commit under test
git config --system --add safe.directory /srv/origin.git   # the stand-in for GitHub is root-owned; every user reads it
git config --global --add safe.directory '*'
git config --global user.email dry@run && git config --global user.name "dry run"
COMMIT=$(git -C /src rev-parse HEAD)
git init -q --bare /srv/origin.git
git -C /src push -q /srv/origin.git "$COMMIT:refs/heads/main"   # works from a detached pull request checkout too
git -C /srv/origin.git symbolic-ref HEAD refs/heads/main
push_commit() {   # message, a command run in a work copy; prints the new commit
    rm -rf /tmp/w && git clone -q /srv/origin.git /tmp/w
    (cd /tmp/w && eval "$2" && git add -A && git commit -qm "$1" && git push -q origin main)
    git -C /srv/origin.git rev-parse main
}

# The live server before this change: /opt/opengnss is a checkout of main owned by the deploy user
useradd --system --create-home --home-dir /var/lib/opengnss-deploy --shell /usr/sbin/nologin opengnss-deploy
git clone -q /srv/origin.git /opt/opengnss && chown -R opengnss-deploy:opengnss-deploy /opt/opengnss
mkdir -p /var/lib/opengnss-history/archive/orbits/space-track-history
mkdir -p /srv/h/_stcore && echo ok > /srv/h/_stcore/health
(cd /srv/h && python3 -m http.server 8501 -b 127.0.0.1 >/dev/null 2>&1 &)

sed "s|^REPO=.*|REPO=/srv/origin.git|" /src/server/setup.sh > /tmp/setup.sh   # the only change: where "GitHub" is
echo "== setup.sh <tunnel> $COMMIT"
bash /tmp/setup.sh dry-tunnel "$COMMIT" > /tmp/setup.log 2>&1 || { tail -40 /tmp/setup.log; fail "setup exited non-zero"; }

release=/opt/opengnss/releases/$COMMIT
check "current points at the reviewed commit's release" test "$(readlink -f /opt/opengnss/current)" = "$release"
check "the release has its venv" test -x "$release/.venv/bin/python"
check "the venv lives under venvs/" bash -c "readlink -f '$release/.venv' | grep -q '^/opt/opengnss/venvs/'"
check "the venv is marked ready" test -f "$release/.venv/.ready"
useradd --system --no-create-home --shell /usr/sbin/nologin opengnss 2>/dev/null || true
check "the dashboard's user can start Streamlit from current" runuser -u opengnss -- /opt/opengnss/current/.venv/bin/streamlit version
check "no launcher names a build folder" bash -c "! grep -rlE '^#!.*/\.venv-' /opt/opengnss/venvs/*/bin"
check "update.sh installed from the reviewed commit" cmp -s /usr/local/sbin/opengnss-update "$release/server/update.sh"
check "history-pull.sh installed from the reviewed commit" cmp -s /usr/local/sbin/opengnss-history-pull "$release/server/history-pull.sh"
check "the dashboard unit runs from current" grep -q "WorkingDirectory=/opt/opengnss/current" /etc/systemd/system/opengnss-dashboard.service
check "sudoers installed" test -f /etc/sudoers.d/opengnss-deploy
check "history current published" test -L /var/lib/opengnss-history/current
check "setup started the update timer again" grep -q "start opengnss-update.timer" /var/log/systemctl.log
check "the deploy user cannot run a root shell" bash -c "! runuser -u opengnss-deploy -- sudo -n /bin/bash -c id >/dev/null 2>&1"

# The environment systemd would give it: the Environment= lines of the installed unit
mapfile -t unit_env < <(sed -n 's/^Environment=//p' /etc/systemd/system/opengnss-update.service)
update() { runuser -u opengnss-deploy -- env "${unit_env[@]}" /usr/local/sbin/opengnss-update > /tmp/update.log 2>&1; }
show() { echo "--- update log"; tail -25 /tmp/update.log; }

echo "== a new commit is built, smoke-rendered and switched to"
: > /var/log/systemctl.log
good=$(push_commit "touch the dashboard" "echo '# dry run' >> dashboard.py")
update || { show; fail "update on a good commit exited non-zero"; }
check "current moved to the new commit" test "$(readlink -f /opt/opengnss/current)" = "/opt/opengnss/releases/$good"
check "the dashboard was restarted" grep -q "restart opengnss-dashboard" /var/log/systemctl.log
check "the new release is recorded as running" grep -qx "/opt/opengnss/releases/$good" /var/lib/opengnss-update/dashboard-release
check "the previous release is kept" test -d "$release"
update || { show; fail "a second update with nothing new exited non-zero"; }
check "nothing new: current unchanged" test "$(readlink -f /opt/opengnss/current)" = "/opt/opengnss/releases/$good"

echo "== a commit that leaves the dashboard unhealthy rolls back"
rm /srv/h/_stcore/health
bad=$(push_commit "unhealthy" "echo '# unhealthy' >> dashboard.py")
if update; then show; fail "an unhealthy deploy reported success"; fi
check "rolled back to the last good release" test "$(readlink -f /opt/opengnss/current)" = "/opt/opengnss/releases/$good"
check "the unhealthy commit is skipped" grep -qx "$bad" /var/lib/opengnss-update/skip-commit
check "the running release is still recorded" grep -qx "/opt/opengnss/releases/$good" /var/lib/opengnss-update/dashboard-release
echo ok > /srv/h/_stcore/health

echo "== a commit whose pages fail to render never goes live"
broken=$(push_commit "a page that fails" "printf '\nraise RuntimeError(\"dry run: broken page\")\n' >> views/home.py")
if update; then show; fail "a commit with a broken page reported success"; fi
check "current stayed on the last good release" test "$(readlink -f /opt/opengnss/current)" = "/opt/opengnss/releases/$good"
check "the failure is counted" test "$(cat "/var/lib/opengnss-update/smoke-failures/$broken.count" 2>/dev/null || echo 0)" -ge 1
check "the running release survived cleanup" test -d "/opt/opengnss/releases/$good"

echo "DRY RUN PASSED"
