"""server/update.sh, run for real: which release each app gets after a merge, and which old ones are cleared away.

tests/server_dry_run.sh covers the rest on a whole server: pages that fail, visitors on two copies, a reboot, the undo.
It has no console, and never checks that anything old is deleted. Real here: the script, git and the folders. Stand-ins: sudo
(which writes down what it is asked), systemctl, curl, and the new release's Python, whose pages always open."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "server/update.sh"
pytestmark = pytest.mark.skipif(sys.platform == "darwin", reason="the script needs bash 4 and GNU tools; GitHub's runs have them")

STAND_INS = {
    "sudo": 'echo "$3 $4" >> "$BOX/asked"',   # sudo -n /usr/bin/systemctl restart NAME
    "systemctl": "exit 0",                    # is-enabled -q opengnss-console
    "curl": "exit 0",
    "python3": 'mkdir -p "$3/bin"; for name in python pip streamlit; do ln -s /bin/true "$3/bin/$name"; done',   # -m venv FOLDER
}


class Server:
    def __init__(self, box, copy):
        self.box, self.work = box, box / "work"
        for folder in ("bin", "opt/releases", "opt/venvs", "state", "work"):
            (box / folder).mkdir(parents=True)
        for name, body in STAND_INS.items():
            (box / "bin" / name).write_text(f"#!/usr/bin/env bash\n{body}\n")
            (box / "bin" / name).chmod(0o755)
        text = SCRIPT.read_text()
        (box / "meminfo").write_text("MemAvailable: 900000 kB\n")   # room for a second copy, whatever this machine has
        for real, ours in (("/opt/opengnss", box / "opt"), ("/var/lib/opengnss-update", box / "state"),
                           ("/proc/meminfo", box / "meminfo")):
            assert real in text
            text = text.replace(real, str(ours))
        (box / "update.sh").write_text(text)
        self.git("init", "-q", "-b", "main")
        self.first = self.merge("requirements.txt")
        subprocess.run(["git", "clone", "-q", self.work, box / "opt/repo"], check=True)
        (box / "opt/releases" / self.first).mkdir()   # as server/setup.sh leaves it: one release, visitors on one copy
        for link in ("current", f"copy-{copy}"):
            (box / "opt" / link).symlink_to(box / "opt/releases" / self.first)
        (box / "opt/live.sock").symlink_to(f"/run/opengnss-dashboard-{copy}/app.sock")

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=self.work,
                              check=True, capture_output=True, text=True).stdout.strip()

    def merge(self, *paths):
        """A new commit on main that changes `paths`."""
        for path in paths:
            (self.work / path).parent.mkdir(parents=True, exist_ok=True)
            with open(self.work / path, "a") as handle:
                handle.write("a line\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "change")
        return self.git("rev-parse", "HEAD")

    def update(self):
        """One run of the timer; its exit code."""
        env = {**os.environ, "PATH": f"{self.box / 'bin'}:{os.environ['PATH']}", "BOX": str(self.box),
               "ORBIT_HISTORY_DIR": str(self.box)}
        done = subprocess.run(["bash", self.box / "update.sh"], env=env, capture_output=True, text=True)
        print(done.stdout, done.stderr)   # shown by pytest when a test fails
        return done.returncode

    @property
    def visitors_get(self):
        """The release run by the copy that the link names."""
        copy = os.readlink(self.box / "opt/live.sock").split("/")[2].removeprefix("opengnss-dashboard-")
        return (self.box / "opt" / f"copy-{copy}").resolve().name

    @property
    def console_gets(self):
        return (self.box / "opt/current").resolve().name

    def console_restarted(self):
        """How often since the last look."""
        log = self.box / "asked"
        asked = log.read_text().splitlines()
        log.unlink()
        return asked.count("restart opengnss-console")


@pytest.fixture(params=["a", "b"])
def server(tmp_path, request):
    """Visitors on either copy: each update moves them to the other."""
    return Server(tmp_path, request.param)


@pytest.mark.parametrize("path, dashboard, console", [
    ("ui/card.py", True, True), ("views/home.py", True, True), ("registry/satellites.csv", True, True),
    ("requirements.txt", True, True), ("console/costs.py", False, True), ("admin.py", False, True),
    ("docs/notes.md", False, True), ("README.md", False, True),
    ("server/setup.sh", False, True), ("tests/test_x.py", False, False), ("cloudflare/clock/index.js", False, False),
])
def test_a_merge_reaches_the_app_it_changes_and_leaves_the_other_alone(server, path, dashboard, console):
    new = server.merge(path)
    assert server.update() == 0
    assert server.visitors_get == (new if dashboard else server.first)
    assert server.console_gets == new and server.console_restarted() == console
    assert server.update() == 0 and server.console_restarted() == 0   # nothing new: nothing touched
    assert server.visitors_get == (new if dashboard else server.first)


def test_old_releases_are_cleared_but_never_one_an_app_still_runs(server):
    """Visitors stay on the first merge and the console on the third, while five more change only the tests. The console's
    record names its last two, so the second is kept as well."""
    (server.box / "opt/venvs/of-an-old-release").mkdir()
    merged = []
    for path in ["ui/card.py", "console/costs.py", "console/costs.py"] + ["tests/test_x.py"] * 5:
        merged.append(server.merge(path))
        assert server.update() == 0
        for age, commit in enumerate(reversed([server.first, *merged])):   # made a minute apart, not in one second
            folder, made = server.box / "opt/releases" / commit, time.time() - 60 * (age + 1)
            if folder.exists():
                os.utime(folder, (made, made))
    kept = {folder.name for folder in (server.box / "opt/releases").iterdir()}
    assert server.visitors_get == merged[0] and server.console_gets == merged[-1]
    assert kept == {*merged[:3], *merged[-3:]}   # those three, and the newest three
    venvs = [folder.name for folder in (server.box / "opt/venvs").iterdir()]
    assert len(venvs) == 1 and venvs != ["of-an-old-release"]
