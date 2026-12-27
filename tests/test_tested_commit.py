"""server/tested_commit.py: the server takes only a commit whose four checks have passed."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

from server import tested_commit

ROOT = Path(__file__).resolve().parent.parent


def _run(commit, status="completed", conclusion="success", event="push"):
    return {"id": f"{commit}-{status}-{conclusion}", "head_sha": commit, "status": status, "conclusion": conclusion, "event": event}


def _newest(commits, runs, served=("live",), jobs=tested_commit.REQUIRED):
    asked, said = [], []

    def ask(path):
        asked.append(path)
        return {"workflow_runs": runs} if path == tested_commit.RUNS else {"jobs": [
            {"name": name, "conclusion": "success", "run_attempt": 1} if isinstance(name, str) else name for name in jobs]}

    return tested_commit.newest_tested(commits, set(served), ask, said.append), asked, said


def test_the_newest_commit_with_passed_tests_is_taken_and_the_ones_that_wait_are_named():
    runs = [_run("red", conclusion="failure"), _run("cut", conclusion="cancelled"), _run("new", "in_progress", None), _run("good"), _run("older")]
    found, asked, said = _newest(["readme", "new", "red", "cut", "good", "older", "live"], runs)
    assert found == "good" and len(asked) == 2   # GitHub allows 60 requests an hour without a token
    assert said == ["readme waits: it has no tests", "new waits: its tests have not ended",
                    "red waits: its tests ended with failure", "cut waits: its tests ended with cancelled"]


def test_nothing_newer_than_what_runs_gives_what_runs_without_asking():
    assert _newest(["live", "older"], [])[:2] == ("live", [])
    assert _newest(["red", "live", "good"], [_run("red", conclusion="failure"), _run("good")])[0] == "live"   # never an older one


def test_github_is_asked_once_also_when_it_knows_no_runs():
    found, asked, said = _newest([f"readme{n}" for n in range(19)] + ["live"], [])
    assert (found, len(asked), len(said)) == ("live", 1, 19)


def test_the_newest_run_of_a_commit_counts():
    assert _newest(["a", "live"], [_run("a", "queued", None), _run("a")])[0] == "live"
    assert _newest(["a", "live"], [_run("a"), _run("a", conclusion="failure")])[0] == "a"


def test_a_pull_requests_run_or_a_missing_check_does_not_count():
    assert _newest(["a", "live"], [_run("a", event="pull_request")])[0] == "live"
    found, _, said = _newest(["a", "live"], [_run("a")], jobs=tested_commit.REQUIRED - {"pytest"})
    assert found == "live" and said == ["a waits: it was not tested by pytest"]


def test_after_only_the_failed_checks_ran_again_the_last_of_each_counts():
    def pytest_job(conclusion, attempt):
        return {"name": "pytest", "conclusion": conclusion, "run_attempt": attempt}

    others = sorted(tested_commit.REQUIRED - {"pytest"})
    assert "filter=all" in tested_commit.JOBS   # GitHub's own choice is the last attempt alone, without what passed before
    assert _newest(["a", "live"], [_run("a")], jobs=[pytest_job("success", 2), pytest_job("failure", 1), *others])[0] == "a"
    assert _newest(["a", "live"], [_run("a")], jobs=[pytest_job("failure", 2), pytest_job("success", 1), *others])[0] == "live"


def test_as_many_test_runs_are_asked_for_as_commits_are_searched():
    """With fewer, a tested commit below many whose tests failed looks as if it had no tests."""
    searched = re.search(r"--first-parent -n (\d+) origin/main", (ROOT / "server/update.sh").read_text())[1]
    assert f"per_page={searched}" in tested_commit.RUNS


def test_with_none_tested_or_no_answer_it_fails_and_names_no_commit():
    assert _newest(["a", "b"], [])[0] is None
    script = (ROOT / "server/tested_commit.py").read_text().replace(tested_commit.API, "http://127.0.0.1:9")   # nothing answers there
    told = subprocess.run([sys.executable, "-c", script, "live"], input="a\nlive\n", capture_output=True, text=True)
    assert told.returncode == 1 and told.stdout == "" and "GitHub did not say" in told.stderr


def test_the_checks_and_the_files_without_tests_are_those_of_the_workflow():
    workflow = (ROOT / ".github/workflows/tests.yml").read_text()
    jobs = re.findall(r"^  (\S+):$", workflow[workflow.index("\njobs:"):], re.M)
    workers = re.search(r"worker: \[(.*)\]", workflow)[1].split(", ")
    assert jobs == ["pytest", "workers"] and tested_commit.REQUIRED == {"pytest", *(f"workers ({name})" for name in workers)}
    ignored = re.findall(r"^      - '(.*)'$", workflow[workflow.index("paths-ignore:"):], re.M)
    pattern = re.search(r"^NO_TESTS='(.*)'", (ROOT / "server/update.sh").read_text(), re.M)[1]
    listed = pattern.removeprefix("^(").removesuffix(")").replace("\\", "").split("|")
    assert {path.rstrip("$") for path in listed} == {path.removesuffix("**") for path in ignored}


@pytest.mark.parametrize("words", ["|| keep_waiting \"GitHub does not give out main\"", "|| keep_waiting \"no newer commit"])
def test_the_updater_changes_nothing_when_github_does_not_answer(words):
    text = (ROOT / "server/update.sh").read_text()
    assert words in text and text.index(words) < text.index('release_dir=$(ensure_release_dir "$new_commit")')
    assert "/usr/local/sbin/opengnss-tested-commit" in text and "/usr/local/sbin/opengnss-tested-commit" in (ROOT / "server/setup.sh").read_text()
