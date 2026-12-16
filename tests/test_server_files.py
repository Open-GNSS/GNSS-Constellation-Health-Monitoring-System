"""Guards for server-side updater files and privilege boundaries."""
import re
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def test_server_shell_scripts_parse_with_bash_n():
    """The server scripts stay valid shell syntax."""
    for script in ("server/update.sh", "server/setup.sh"):   # bash -n checks only its first file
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


def test_sudoers_file_has_only_the_expected_non_comment_rule():
    """The deploy sudoers file grants only the two restart commands."""
    lines = (ROOT / "server/opengnss-deploy.sudoers").read_text().splitlines()
    rules = [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]

    assert rules == [
        "opengnss-deploy ALL=(root) NOPASSWD: /usr/bin/systemctl restart opengnss-dashboard, /usr/bin/systemctl restart opengnss-console"
    ]
