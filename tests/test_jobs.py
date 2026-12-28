"""The console's jobs (evidence/jobs.py): schedules read from evidence/schedule.json, in words, what ran, and what needs a look."""
from datetime import datetime, timezone
import json

import pytest

from evidence import jobs
from evidence.console_settings import JOBS, SCHEDULE_FILE, WORKFLOWS_DIR

NOW = datetime(2026, 10, 20, 14, 40, tzinfo=timezone.utc)   # a Tuesday


def test_each_schedule_is_read_with_its_group(monkeypatch):
    monkeypatch.setattr(jobs, "schedule_table", lambda: [
        {"workflow": "archive.yml", "group": "documents", "cron": "30 0 * * *"},
        {"workflow": "archive.yml", "group": "news", "cron": "50 */3 * * *"},
        {"workflow": "registry-update.yml", "group": "", "cron": "0 1 * * 0"},
    ])

    assert jobs.schedules("archive.yml") == {"documents": ["30 0 * * *"], "news": ["50 */3 * * *"]}
    assert jobs.schedules("registry-update.yml") == {"": ["0 1 * * 0"]}
    assert jobs.schedules("orbit-history.yml") == {}


@pytest.mark.parametrize("cron, words", [
    ("30 0 * * *", "daily 00:30"), ("15 1,8,14,20 * * *", "daily 01:15, 08:15, 14:15, 20:15"), ("50 */3 * * *", "every 3 hours from 00:50"), ("0 1 * * 0", "Sundays 01:00"),
    ("*/30 * * * *", "every 30 minutes"), ("10-55/15 * * * *", "every 15 minutes from 00:10"), ("15 4 1 * *", "15 4 1 * * (cron)")])
def test_a_schedule_is_said_in_words(cron, words):
    assert jobs.schedule_words(cron) == words


@pytest.mark.parametrize("crons, expected", [
    (["30 0 * * *"], datetime(2026, 10, 21, 0, 30, tzinfo=timezone.utc)),
    (["50 */3 * * *"], datetime(2026, 10, 20, 15, 50, tzinfo=timezone.utc)),
    (["0 1 * * 0"], datetime(2026, 10, 25, 1, 0, tzinfo=timezone.utc)),
    (["0 1 * * 0", "50 */3 * * *"], datetime(2026, 10, 20, 15, 50, tzinfo=timezone.utc)),
    (["0 0 31 2 *"], None)])
def test_the_next_run_is_the_first_minute_a_schedule_matches(crons, expected):
    assert jobs.next_run(crons, NOW) == expected


LOG = """job,started,ended,result,changed
archive news,2026-10-20T05:22:24Z,2026-10-20T05:24:06Z,failed: 6 of 44 sources,https://a https://b
archive orbital,2026-10-20T06:00:22Z,2026-10-20T06:00:37Z,ok,https://celestrak.org
archive news,2026-10-20T12:15:54Z,2026-10-20T12:17:35Z,failed: 6 of 44 sources,https://c
"""
WORKFLOWS = [{"path": ".github/workflows/archive.yml", "state": "active"},
             {"path": ".github/workflows/orbit-history.yml", "state": "disabled_manually"},
             {"path": ".github/workflows/tests.yml", "state": "active"}]


def run(workflow, created, conclusion="success", event="schedule", status="completed", branch="main"):
    return {"path": f".github/workflows/{workflow}", "created_at": created, "run_started_at": created, "event": event,
            "status": status, "conclusion": conclusion, "head_branch": branch, "html_url": "https://github.com/x"}


RUNS = [run("tests.yml", "2026-10-20T14:35:09Z", event="push"),
        run("tests.yml", "2026-10-20T12:48:01Z", conclusion="failure", event="pull_request", branch="some-branch"),
        run("archive.yml", "2026-10-20T12:15:00Z", conclusion="failure"),
        run("archive.yml", "2026-10-19T06:00:00Z"), run("archive.yml", "2026-10-19T12:00:00Z", conclusion="failure")]


def rows():
    return {r["name"]: r for r in jobs.job_rows(WORKFLOWS, RUNS, jobs.run_log(LOG), NOW)}


def test_a_group_takes_its_last_run_from_the_run_log():
    news = rows()["Archive: news"]

    assert news["result"] == ("bad", "failed: 6 of 44 sources") and news["last"] == datetime(2026, 10, 20, 12, 15, 54, tzinfo=timezone.utc)
    assert news["state"] == "Ready" and news["next"] == datetime(2026, 10, 20, 15, 50, tzinfo=timezone.utc)
    assert rows()["Archive: orbit records"]["result"] == ("ok", "Succeeded")


def test_a_job_with_no_run_log_line_says_so():
    assert rows()["Archive: recent launches"]["result"] == ("idle", "No run recorded yet") and rows()["Archive: recent launches"]["last"] is None


def test_a_workflow_turned_off_on_github_says_so_and_has_no_next_run():
    tle = rows()["Update orbit data"]

    assert tle["state"] == "Turned off" and tle["next"] is None


def test_the_tests_job_reports_its_last_run_on_main_only():
    tests = rows()["Tests"]

    assert tests["result"] == ("ok", "Passed") and tests["schedule"] == "on every change"


def test_a_workflow_with_a_run_in_progress_is_running():
    running = jobs.job_rows(WORKFLOWS, [run("archive.yml", "2026-10-20T14:30:00Z", status="in_progress")], [], NOW)

    assert {r["state"] for r in running if r["workflow"] == "archive.yml"} == {"Running"}


def test_the_reliability_grid_counts_scheduled_runs_per_day():
    grid = jobs.reliability(RUNS, NOW, days=3)

    assert grid["days"] == ["18 Oct", "19 Oct", "20 Oct"]
    assert grid["rows"]["archive.yml"] == [None, (1, 1), (0, 1)]   # (succeeded, failed); None: no run that day
    assert "tests.yml" not in grid["rows"]   # runs on changes, not on a schedule


def test_what_needs_attention_comes_worst_first():
    items = jobs.attention(list(rows().values()), not_answering={"refused (403)": 3, "timed out": 1}, waiting=0)

    assert [(tone, title) for tone, title, _ in items] == [
        ("bad", "Archive: news: failed: 6 of 44 sources"),
        ("warn", "Update orbit data is turned off on GitHub"),
        ("warn", "4 candidate sources do not answer"),
        ("ok", "No decisions waiting")]


def test_recent_events_mix_the_run_log_and_the_tests_on_main_newest_first():
    events = jobs.events(jobs.run_log(LOG), RUNS, limit=3)

    assert [(e["when"].strftime("%H:%M"), e["tone"], e["source"]) for e in events] == [
        ("14:35", "ok", "Tests"), ("12:15", "bad", "archive news"), ("06:00", "ok", "archive orbital")]


@pytest.mark.parametrize("conclusion, said", [("success", ("ok", "Succeeded")), ("failure", ("bad", "Failed")),
                                              ("timed_out", ("bad", "Timed out")), ("cancelled", ("idle", "Cancelled"))])
def test_each_conclusion_is_said_in_words(conclusion, said):
    assert jobs.conclusion({"conclusion": conclusion}) == said


def test_a_cancelled_run_is_neither_a_success_nor_a_failure_in_the_grid():
    grid = jobs.reliability([run("archive.yml", "2026-10-20T01:00:00Z", conclusion="cancelled")], NOW, days=1)

    assert grid["rows"]["archive.yml"] == [None]


def test_without_a_readable_run_log_a_job_shows_githubs_own_record():
    news = {r["name"]: r for r in jobs.job_rows(WORKFLOWS, RUNS, [], NOW)}["Archive: news"]

    assert news["result"] == ("bad", "Failed") and news["last"] == datetime(2026, 10, 20, 12, 15, tzinfo=timezone.utc)


def test_schedule_rows_are_on_5_minute_ticks_and_workflows_exist_with_workflow_dispatch():
    rows = json.loads(SCHEDULE_FILE.read_text(encoding="utf-8"))["jobs"]
    workflows = {row["workflow"] for row in rows}

    for row in rows:
        minute = row["cron"].split()[0]
        assert all(value % 5 == 0 for value in jobs._values(minute, 0, 59)), row["cron"]

    for workflow in workflows:
        path = WORKFLOWS_DIR / workflow
        assert path.exists(), workflow
        assert "workflow_dispatch:" in path.read_text(encoding="utf-8"), workflow


def test_orbit_record_check_job_is_listed():
    row = next((row for row in JOBS if row.name == "Orbit record check"), None)

    assert row and row.workflow == "rinex-check.yml"
    assert row.group == ""
    assert row.what == "Measures each orbit record against the satellite's broadcast orbit"
    assert row.log_name == "rinex check"


def test_what_changed_counts_only_the_addresses_and_keeps_a_thinning_note():
    assert jobs.changed_words("https://a.org/x https://b.org/y") == "2 copies"
    assert jobs.changed_words("https://a.org/x thinned 3 old copies") == "1 copy, thinned 3 old copies"
    assert jobs.changed_words("thinned 3 old copies") == "thinned 3 old copies"
    assert jobs.changed_words("nothing") == "nothing"
