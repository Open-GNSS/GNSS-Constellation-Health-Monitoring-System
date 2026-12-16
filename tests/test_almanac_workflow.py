"""Workflow safety checks for Almanac branch writes."""

from pathlib import Path


def test_workflow_git_adds_all_four_logs():
    path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "almanac.yml"
    text = path.read_text(encoding="utf-8")
    assert "git add almanac/fact.csv almanac/decision.csv almanac/retraction.csv almanac/run.csv" in text
    assert "if [ -f almanac/retraction.csv ];" not in text


def test_workflow_persists_logs_before_exiting_with_script_failure():
    path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "almanac.yml"
    text = path.read_text(encoding="utf-8")
    assert "set +e" in text
    assert 'python "$GITHUB_WORKSPACE/scripts/almanac_status.py"' in text
    assert "script_exit=$?" in text
    assert "set -e" in text
    assert 'exit "$script_exit"' in text
