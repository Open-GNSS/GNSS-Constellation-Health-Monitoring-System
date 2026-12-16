"""Guards for server-side updater files and privilege boundaries."""
import re
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def test_server_shell_scripts_parse_with_bash_n():
    """The server scripts stay valid shell syntax."""
    for script in ("server/update.sh", "server/setup.sh", "server/history-pull.sh"):   # bash -n checks only its first file
        subprocess.run(["bash", "-n", str(ROOT / script)], check=True)


def test_update_script_stays_out_of_root_write_paths_and_restarts_only_allowed_services():
    """The updater never writes system files and only restarts approved services with sudo -n."""
    text = (ROOT / "server/update.sh").read_text()

    for forbidden in ("/etc/", "daemon-reload", "install -m", "cloudflared"):
        assert forbidden not in text

    restart_lines = [line.strip() for line in text.splitlines() if "systemctl restart" in line]
    assert restart_lines
    for line in restart_lines:
        assert "sudo -n /usr/bin/systemctl restart " in line
        assert "opengnss-dashboard" in line or "opengnss-console" in line

    names = re.findall(r"systemctl restart ([a-z0-9-]+)", text)
    assert names
    assert set(names) <= {"opengnss-dashboard", "opengnss-console"}


def test_update_script_smoke_renders_pages_before_switch():
    """A new release is smoke-rendered before the current symlink can move."""
    update = (ROOT / "server/update.sh").read_text()
    smoke = (ROOT / "scripts/smoke_pages.py").read_text()

    assert "ORBIT_HISTORY_DIR=${ORBIT_HISTORY_DIR:?ORBIT_HISTORY_DIR must be set by opengnss-update.service}" in update
    assert 'cd "$release_dir"' in update
    assert 'ORBIT_HISTORY_DIR="$ORBIT_HISTORY_DIR" "$release_dir/.venv/bin/python" "$release_dir/scripts/smoke_pages.py"' in update
    assert "if ! smoke_release_pages" in update
    assert update.index("smoke_release_pages") < update.index('atomic_current_switch "$release_dir"')

    assert "from streamlit.testing.v1 import AppTest" in smoke
    assert "from ui import shell" in smoke
    assert "for title, page_path in pages" in smoke
    assert "if exceptions:" in smoke
    assert "return 1 if failures else 0" in smoke


def test_update_script_uses_immutable_release_and_venv_layout():
    """Updates happen in /opt/opengnss/releases with hashed immutable venvs and an atomic current flip."""
    text = (ROOT / "server/update.sh").read_text()

    for required in (
        'REPO_DIR="$APP_ROOT/repo"',
        'RELEASES_DIR="$APP_ROOT/releases"',
        'VENV_ROOT="$APP_ROOT/venvs"',
        'CURRENT_LINK="$APP_ROOT/current"',
        'req_hash=$(sha256sum "$release_dir/requirements.txt"',
        'ln -sfn "$venv_dir" "$release_dir/.venv"',
        'ln -sfn "$target" "$temp_link"',
        'mv -Tf "$temp_link" "$CURRENT_LINK"',
    ):
        assert required in text

    assert "git reset -q --hard" not in text
    assert ".venv/bin/pip install -q -r requirements.txt" not in text


def test_update_script_rolls_back_and_marks_skipped_commit_on_health_failure():
    """A failed post-switch health check rolls back and records skip-commit."""
    text = (ROOT / "server/update.sh").read_text()

    assert 'HEALTH_URL=http://127.0.0.1:8501/_stcore/health' in text
    assert 'if ! sudo -n /usr/bin/systemctl restart opengnss-dashboard || ! healthy; then' in text
    assert 'atomic_current_switch "$previous_release"' in text
    assert 'echo "$new_commit" > "$SKIP_FILE"' in text
    assert 'fail_update "dashboard unhealthy on $new_commit' in text


def test_update_script_keeps_newest_releases_without_deleting_live_or_previous():
    """Release pruning keeps newest releases and never deletes live/previous/restarted targets."""
    text = (ROOT / "server/update.sh").read_text()

    assert "KEEP_RELEASES=3" in text
    assert "cleanup_releases()" in text
    assert 'keep["$live_dir"]=1' in text
    assert 'keep["$previous_dir"]=1' in text
    assert 'for state_file in "$DASHBOARD_RELEASE_FILE" "$CONSOLE_RELEASE_FILE"; do' in text
    assert 'done <"$state_file"' in text   # every recorded line is kept, not just the last
    assert 'tail -n 1 "$state_file"' in text   # each record keeps the release before it
    assert 'keep["$recorded_release"]=1' in text
    assert 'cleanup_releases "$release_dir" "$previous_release"' in text


def test_update_script_counts_smoke_failures_and_skips_only_after_three_attempts():
    """Transient smoke failures do not skip a commit until the third failed run."""
    text = (ROOT / "server/update.sh").read_text()

    assert "SMOKE_FAIL_DIR=/var/lib/opengnss-update/smoke-failures" in text
    assert "SMOKE_FAIL_LIMIT=3" in text
    assert "record_smoke_failure()" in text
    assert 'if [ "$smoke_failures" -ge "$SMOKE_FAIL_LIMIT" ]; then' in text
    assert 'echo "$new_commit" > "$SKIP_FILE"' in text
    assert "and retrying" in text


def test_update_script_records_restarted_releases_for_cleanup_safety():
    """Restarted app releases are recorded so cleanup cannot remove in-use trees."""
    text = (ROOT / "server/update.sh").read_text()

    assert "DASHBOARD_RELEASE_FILE=/var/lib/opengnss-update/dashboard-release" in text
    assert "CONSOLE_RELEASE_FILE=/var/lib/opengnss-update/console-release" in text
    assert "record_service_release()" in text
    assert 'record_service_release "$DASHBOARD_RELEASE_FILE" "$release_dir"' in text
    assert 'record_service_release "$CONSOLE_RELEASE_FILE" "$release_dir"' in text
    assert 'record_service_release "$DASHBOARD_RELEASE_FILE" "$previous_release"' in text


def test_update_script_records_release_state_atomically_before_restarts():
    """Release state files are atomically updated before dashboard/console restarts."""
    text = (ROOT / "server/update.sh").read_text()

    assert 'tmp_file="$state_dir/.${state_file##*/}.tmp.$$"' in text
    assert 'mv -f "$tmp_file" "$state_file"' in text

    dashboard_block = text.split('if [ "$restart_dashboard" -eq 1 ]; then', 1)[1].split(
        'if [ "$restart_console" -eq 1 ]; then',
        1,
    )[0]
    assert dashboard_block.index('record_service_release "$DASHBOARD_RELEASE_FILE" "$release_dir"') < dashboard_block.index(
        'sudo -n /usr/bin/systemctl restart opengnss-dashboard'
    )
    assert dashboard_block.index('record_service_release "$DASHBOARD_RELEASE_FILE" "$previous_release"') < dashboard_block.index(
        'sudo -n /usr/bin/systemctl restart opengnss-dashboard || true'
    )

    console_block = text.split('if [ "$restart_console" -eq 1 ]; then', 1)[1]
    assert console_block.index('record_service_release "$CONSOLE_RELEASE_FILE" "$release_dir"') < console_block.index(
        'sudo -n /usr/bin/systemctl restart opengnss-console'
    )


def test_update_script_prunes_venvs_not_referenced_by_kept_releases():
    """Venv cleanup follows the kept release set so current/previous/recorded environments survive."""
    text = (ROOT / "server/update.sh").read_text()

    assert "local -A keep_venvs=()" in text
    assert 'release_venv=$(readlink -f "$path/.venv" 2>/dev/null || true)' in text
    assert 'keep_venvs["$release_venv"]=1' in text
    assert 'done < <(find "$VENV_ROOT" -mindepth 1 -maxdepth 1 -type d -print)' in text
    assert '[ -n "${keep_venvs[$path]:-}" ] && continue' in text
    assert 'rm -rf "$path"' in text


def test_update_script_runs_cleanup_before_smoke_failure_exit():
    """Smoke render failures still run cleanup before exiting."""
    text = (ROOT / "server/update.sh").read_text()
    smoke_block = text.split('if ! smoke_release_pages "$release_dir"; then', 1)[1].split(
        'clear_smoke_failure "$new_commit"',
        1,
    )[0]

    assert smoke_block.count('cleanup_releases "$old_release" "$previous_release"') == 2
    assert (
        'cleanup_releases "$old_release" "$previous_release"\n'
        '        fail_update "smoke render failed for $new_commit (attempt $smoke_failures/$SMOKE_FAIL_LIMIT); skipping this commit'
    ) in smoke_block
    assert (
        'cleanup_releases "$old_release" "$previous_release"\n'
        '    fail_update "smoke render failed for $new_commit (attempt $smoke_failures/$SMOKE_FAIL_LIMIT); staying on ${old_commit:-none} and retrying"'
    ) in smoke_block


def test_update_service_runs_as_deploy_user_with_state_directory():
    """The update service runs as opengnss-deploy and gets a systemd state directory."""
    text = (ROOT / "server/opengnss-update.service").read_text()

    assert "User=opengnss-deploy" in text
    assert "StateDirectory=opengnss-update" in text
    assert "LoadCredential=healthchecks-key:/etc/opengnss/healthchecks-key" in text
    assert "Environment=ORBIT_HISTORY_DIR=/var/lib/opengnss-history/current/orbits/space-track-history" in text
    assert "MemoryMax=550M" in text
    assert "Nice=10" in text


def test_history_service_runs_as_deploy_user_with_state_directory_and_credential():
    """The history pull service runs as opengnss-deploy with its own state directory and key credential."""
    text = (ROOT / "server/opengnss-history.service").read_text()

    assert "User=opengnss-deploy" in text
    assert "StateDirectory=opengnss-history" in text
    assert "LoadCredential=archive-key:/etc/opengnss/archive-read-key" in text
    assert "LoadCredential=healthchecks-key:/etc/opengnss/healthchecks-key" in text
    assert "MemoryMax=200M" in text
    assert "Nice=10" in text


def test_dashboard_and_console_units_run_from_current_release_and_history_symlink():
    """The apps run from /opt/opengnss/current and read history through /var/lib/opengnss-history/current."""
    dashboard = (ROOT / "server/opengnss-dashboard.service").read_text()
    console = (ROOT / "server/opengnss-console.service").read_text()

    assert "WorkingDirectory=/opt/opengnss/current" in dashboard
    assert "ExecStart=/opt/opengnss/current/.venv/bin/streamlit run dashboard.py" in dashboard
    assert "ORBIT_HISTORY_DIR=/var/lib/opengnss-history/current/orbits/space-track-history" in dashboard

    assert "WorkingDirectory=/opt/opengnss/current" in console
    assert "ExecStart=/opt/opengnss/current/.venv/bin/streamlit run admin.py" in console


def test_history_pull_script_validates_staged_snapshot_before_atomic_publish():
    """History updates validate staged JSON before moving the current symlink."""
    text = (ROOT / "server/history-pull.sh").read_text()

    for required in (
        'STAGING_DIR="$STATE_DIR/staging"',
        'CURRENT_LINK="$STATE_DIR/current"',
        'cp -a "$ARCHIVE_DIR/$SPARSE_PATH" "$stage_dir/orbits/space-track-history"',
        'candidate_files = sorted(candidate_dir.glob("*_gp_history.json"))',
        "satellite count shrank",
        "newest record moved backwards",
        'ln -sfn "$stage_dir" "$tmp_link"',
        'mv -Tf "$tmp_link" "$CURRENT_LINK"',
    ):
        assert required in text

    assert text.index("candidate_files = sorted(candidate_dir.glob") < text.index('mv -Tf "$tmp_link" "$CURRENT_LINK"')


def test_update_and_history_healthcheck_pings_use_credentials_not_unit_literals():
    """Healthchecks key flows via LoadCredential; unit files do not embed ping URLs."""
    update_service = (ROOT / "server/opengnss-update.service").read_text()
    history_service = (ROOT / "server/opengnss-history.service").read_text()
    update_script = (ROOT / "server/update.sh").read_text()
    history_script = (ROOT / "server/history-pull.sh").read_text()

    assert "LoadCredential=healthchecks-key:/etc/opengnss/healthchecks-key" in update_service
    assert "LoadCredential=healthchecks-key:/etc/opengnss/healthchecks-key" in history_service
    assert "hc-ping.com" not in update_service
    assert "hc-ping.com" not in history_service
    assert "https://hc-ping.com" in update_script
    assert "https://hc-ping.com" in history_script


def test_setup_script_migrates_to_repo_release_venv_current_layout():
    """setup.sh provisions repo/releases/venvs/current from an explicit reviewed commit."""
    text = (ROOT / "server/setup.sh").read_text()

    for required in (
        "SETUP_COMMIT=${2:?usage: setup.sh <tunnel-id> <commit>}",
        'REPO_DIR="$APP_ROOT/repo"',
        'RELEASES_DIR="$APP_ROOT/releases"',
        'VENV_ROOT="$APP_ROOT/venvs"',
        'CURRENT_LINK="$APP_ROOT/current"',
        "stop_update_unit() {   # unit name",
        'stop_update_unit opengnss-update.timer',
        'stop_update_unit opengnss-update.service',
        'if grep -qi "not loaded" <<<"$output"; then',
        'git -C "$REPO_DIR" remote set-url origin "$REPO"',
        'git -C "$REPO_DIR" cat-file -e "$SETUP_COMMIT^{commit}"',
        'git -C "$SETUP_SOURCE_ROOT/git" fetch -q --depth 1 "$REPO" "$SETUP_COMMIT"',
        'git -C "$SETUP_SOURCE_ROOT/git" archive FETCH_HEAD server | tar -x -C "$SETUP_SOURCE_ROOT"',
        "systemctl start opengnss-update.timer 2>/dev/null || true",
        'target_commit="$SETUP_COMMIT"',
        "req_hash=$(sha256sum",
        'runuser -u "$DEPLOY_USER" -- ln -sfn "$release_dir" "$current_tmp"',
        'runuser -u "$DEPLOY_USER" -- mv -Tf "$current_tmp" "$CURRENT_LINK"',
        "systemctl enable opengnss-update.timer",
        "systemctl start opengnss-update.timer",
    ):
        assert required in text

    assert 'git -C "$REPO_DIR" reset -q --hard origin/main' not in text
    assert 'git -C "$REPO_DIR" archive' not in text   # root never runs git in the deploy user's checkout
    assert '.venv/bin/pip" install -q -r "$APP/requirements.txt"' not in text
    assert "systemctl enable --now opengnss-dashboard opengnss-update.timer opengnss-history.timer" not in text
    assert 'if [ -d "$APP_ROOT/.venv" ] && [ ! -L "$APP_ROOT/.venv" ]; then' in text
    assert 'Legacy venv preserved at $APP_ROOT/.venv while services switch to /opt/opengnss/current.' in text
    assert 'rm -rf "$APP_ROOT/.venv"' not in text


def test_setup_script_records_release_for_restarted_services():
    """setup.sh records the release used when it starts/restarts dashboard or console."""
    text = (ROOT / "server/setup.sh").read_text()

    assert "DASHBOARD_RELEASE_FILE=" in text
    assert "CONSOLE_RELEASE_FILE=" in text
    assert "record_service_release()" in text
    assert 'record_service_release "$DASHBOARD_RELEASE_FILE" "$release_dir"' in text
    assert 'record_service_release "$CONSOLE_RELEASE_FILE" "$release_dir"' in text


def test_sudoers_file_has_only_the_expected_non_comment_rule():
    """The deploy sudoers file grants only the two restart commands."""
    lines = (ROOT / "server/opengnss-deploy.sudoers").read_text().splitlines()
    rules = [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]

    assert rules == [
        "opengnss-deploy ALL=(root) NOPASSWD: /usr/bin/systemctl restart opengnss-dashboard, /usr/bin/systemctl restart opengnss-console"
    ]


def test_orbit_history_workflow_pushes_only_from_the_archive_checkout():
    """orbit-history.yml stays read-only on this repository and pushes only inside the archive checkout."""
    text = (ROOT / ".github" / "workflows" / "orbit-history.yml").read_text()
    assert re.search(r"permissions:\s*\n\s*contents:\s*read\b", text)

    for block in text.split("\n      - name: "):
        if "git push" in block:
            assert "working-directory: archive" in block


def test_repository_data_folder_has_no_tracked_public_orbit_history_or_tle_json():
    """No public data/*_gp_history.json or data/*_tles.json files remain tracked."""
    listed = subprocess.run(
        ["git", "ls-files", "data"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    forbidden = [path for path in listed if path.endswith("_gp_history.json") or path.endswith("_tles.json")]
    assert forbidden == []


def test_history_pull_script_first_run_follows_fetch_validate_publish_path():
    """First run clone still continues into fetch, validate, and atomic publish."""
    text = (ROOT / "server/history-pull.sh").read_text()

    assert 'if [ ! -d "$ARCHIVE_DIR/.git" ]; then' in text
    assert 'git clone --quiet --depth 1 --filter=blob:none --sparse "$REMOTE" "$ARCHIVE_DIR"' in text
    assert 'git -C "$ARCHIVE_DIR" remote set-url origin "$REMOTE"' in text
    assert 'git -C "$ARCHIVE_DIR" fetch --quiet --depth 1 --filter=blob:none origin' in text
    assert "exit 0" not in text
    assert 'cp -a "$ARCHIVE_DIR/$SPARSE_PATH" "$stage_dir/orbits/space-track-history"' in text
    assert 'mv -Tf "$tmp_link" "$CURRENT_LINK"' in text


def test_history_pull_script_cleans_failed_stage_and_keeps_previous_snapshot():
    """Failure paths remove stage dirs; successful swaps keep previous snapshot and prune older ones."""
    text = (ROOT / "server/history-pull.sh").read_text()

    assert 'stage_dir=""' in text
    assert "published=0" in text
    assert "cleanup_history()" in text
    assert 'if [ -n "$stage_dir" ] && [ "$published" -eq 0 ] && [ -d "$stage_dir" ]; then' in text
    assert "trap cleanup_history EXIT" in text
    assert "prune_old_snapshots()" in text
    assert "seen_previous=0" in text
    assert '[ "$seen_previous" -eq 0 ] && continue' in text
    assert "published=1" in text
    assert 'prune_old_snapshots "$stage_dir" "$live_target"' in text


def test_infrastructure_doc_matches_setup_and_console_restart_rules():
    """Infrastructure docs stay aligned with setup usage and console restart predicate."""
    text = (ROOT / "docs/infrastructure.md").read_text()

    assert "sudo bash /tmp/setup.sh <id> <setup-commit>" in text
    assert "sudo bash -s <tunnel-id> <sha>" in text
    assert "The console restarts on every deploy except commits that only touch `tests/` and/or `cloudflare/`." in text


def test_venvs_are_built_where_they_live_and_marked_ready():
    """A venv's launchers name its own path, so one built elsewhere and moved cannot start Streamlit (16 Dec: the
    dashboard failed with 203/EXEC after setup moved a venv). Both scripts build in place and mark it ready only once
    Streamlit starts from it."""
    for name in ("update.sh", "setup.sh"):
        text = (ROOT / "server" / name).read_text()
        assert ".ready" in text and "streamlit\" version" in text, name
        assert ".venv-$req_hash" not in text, name   # no build folder that is then moved
