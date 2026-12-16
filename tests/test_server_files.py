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


def test_update_service_runs_as_deploy_user_with_state_directory():
    """The update service runs as opengnss-deploy and gets a systemd state directory."""
    text = (ROOT / "server/opengnss-update.service").read_text()

    assert "User=opengnss-deploy" in text
    assert "StateDirectory=opengnss-update" in text


def test_history_service_runs_as_deploy_user_with_state_directory_and_credential():
    """The history pull service runs as opengnss-deploy with its own state directory and key credential."""
    text = (ROOT / "server/opengnss-history.service").read_text()

    assert "User=opengnss-deploy" in text
    assert "StateDirectory=opengnss-history" in text
    assert "LoadCredential=archive-key:/etc/opengnss/archive-read-key" in text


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
