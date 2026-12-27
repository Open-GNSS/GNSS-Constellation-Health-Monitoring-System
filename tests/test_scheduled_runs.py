"""Scheduled runs: a failed download is tried again, never faster than the source allows, and every run
leaves one line in the run log. No network: replies are canned; the clock is frozen."""
import subprocess
import sys
import textwrap
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re

import pytest
import requests
import time_machine

from evidence import archive, jobs
from evidence.archive import FetchFailed, fetch, latest_version, object_path, read_runs, record
from evidence.settings import DOWNLOAD_TRIES, ORBITAL_ONE_MISS_WITHIN, RUN_EARLY_WAIT, WAIT_BETWEEN_TRIES_SECONDS
from evidence.sources import CELESTRAK_GNSS_URL, IGS_SATELLITE_METADATA_URL

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import archive_sources  # noqa: E402

RUN_TIME = datetime(2026, 10, 19, 5, 18, 51, tzinfo=timezone.utc)   # when the documents job ran today (checked)
ARCHIVE_WORKFLOW = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "archive.yml").read_text()
REGISTRY_WORKFLOW = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "registry-update.yml").read_text()
UPDATE_TLE_WORKFLOW = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "orbit-history.yml").read_text()


class Reply:
    def __init__(self, status, body=b"here"):
        self.status_code, self.content, self.headers = status, body, {"Content-Type": "text/plain"}


def answers(monkeypatch, *replies):
    """requests.get gives these replies in turn, raising any that is an exception. Returns (addresses asked, waits)."""
    replies, asked, waits = list(replies), [], []

    def get(address, timeout, headers, **_):   # **_: the redirect check (issue 13)
        asked.append(address)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(archive.requests, "get", get)
    monkeypatch.setattr(archive.time, "sleep", waits.append)
    return asked, waits


def run_job(monkeypatch, folder, group):
    monkeypatch.setattr(sys, "argv", ["archive_sources.py", "--archive", str(folder), "--group", group])
    with time_machine.travel(RUN_TIME, tick=False):
        archive_sources.main()


def test_two_failures_then_a_success(monkeypatch):
    asked, waits = answers(monkeypatch, requests.ConnectionError("reset"), Reply(503), Reply(200, b"third time"))

    assert fetch(IGS_SATELLITE_METADATA_URL)[:2] == (200, b"third time")
    assert len(asked) == 3 and waits == [WAIT_BETWEEN_TRIES_SECONDS] * 2


def test_it_gives_up_after_the_set_number_of_tries(monkeypatch):
    asked, _ = answers(monkeypatch, *[requests.Timeout("slow")] * DOWNLOAD_TRIES)

    with pytest.raises(FetchFailed, match=f"tried {DOWNLOAD_TRIES} times"):
        fetch(IGS_SATELLITE_METADATA_URL)
    assert len(asked) == DOWNLOAD_TRIES


def test_a_refusal_is_the_sources_answer_and_is_not_asked_again(monkeypatch):
    asked, _ = answers(monkeypatch, Reply(403))

    assert fetch(IGS_SATELLITE_METADATA_URL)[0] == 403
    assert len(asked) == 1


def test_celestrak_is_tried_once_a_run_because_a_retry_would_come_sooner_than_its_two_hours(monkeypatch):
    asked, waits = answers(monkeypatch, Reply(503))

    assert fetch(CELESTRAK_GNSS_URL)[0] == 503
    assert len(asked) == 1 and waits == []


def test_a_failed_run_keeps_the_last_saved_copy_and_says_so_in_the_log(monkeypatch, tmp_path):
    record(tmp_path, CELESTRAK_GNSS_URL, "2026-10-18T05:20:00Z", 200, b"yesterday's records")
    answers(monkeypatch, requests.ConnectionError("blocked"))

    with pytest.raises(SystemExit):
        run_job(monkeypatch, tmp_path, "orbital")

    latest = latest_version(tmp_path, CELESTRAK_GNSS_URL)
    assert object_path(tmp_path, latest["sha256"]).read_bytes() == b"yesterday's records"
    assert read_runs(tmp_path, "archive") == [{"job": "archive orbital", "started": "2026-10-19T05:18:51Z",
                                               "ended": "2026-10-19T05:18:51Z", "result": "failed: 1 of 1 sources",
                                               "changed": "nothing"}]


def test_each_run_adds_one_line_saying_what_changed(monkeypatch, tmp_path):
    answers(monkeypatch, Reply(200, b"first"), Reply(200, b"first"))

    run_job(monkeypatch, tmp_path, "documents")
    run_job(monkeypatch, tmp_path, "documents")

    lines = read_runs(tmp_path, "archive")
    assert [(line["job"], line["result"], line["changed"]) for line in lines] == [
        ("archive documents", "ok", IGS_SATELLITE_METADATA_URL),
        ("archive documents", "ok", "nothing"),
    ]


def test_a_run_that_stops_unexpectedly_still_leaves_its_line(monkeypatch, tmp_path):
    def disk_full(*args):
        raise OSError("disk full")

    answers(monkeypatch, Reply(200))
    monkeypatch.setattr(archive_sources, "record", disk_full)

    with pytest.raises(OSError):
        run_job(monkeypatch, tmp_path, "documents")
    assert [line["result"] for line in read_runs(tmp_path, "archive")] == ["stopped early"]


def test_provisional_source_failures_are_logged_but_do_not_fail_the_job(monkeypatch, tmp_path):
    addresses = ["https://celestrak.org/one", "https://celestrak.org/two"]
    monkeypatch.setattr(archive_sources, "archived_addresses", lambda group: addresses)
    answers(monkeypatch, Reply(200, b"kept"), requests.ConnectionError("blocked"))

    run_job(monkeypatch, tmp_path, "news")

    assert latest_version(tmp_path, addresses[0])["sha256"]
    assert read_runs(tmp_path, "archive") == [{"job": "archive news", "started": "2026-10-19T05:18:51Z",
                                               "ended": "2026-10-19T05:18:51Z", "result": "failed: 1 of 2 sources",
                                               "changed": addresses[0]}]


def test_a_provisional_run_that_fetches_nothing_fails(monkeypatch, tmp_path):
    addresses = ["https://news.example/one"]
    monkeypatch.setattr(archive_sources, "archived_addresses", lambda group: addresses)
    answers(monkeypatch, Reply(403))

    with pytest.raises(SystemExit):
        run_job(monkeypatch, tmp_path, "news")
    assert read_runs(tmp_path, "archive")[0]["result"] == "failed: 1 of 1 sources"


def test_the_alert_ping_does_not_fail_for_a_missing_check_or_an_unset_key():
    health_step = ARCHIVE_WORKFLOW.split("Tell Healthchecks.io how the run went", 1)[1]

    assert 'if [ -z "$KEY" ]' in health_step and "exit 0" in health_step
    assert '|| echo "::warning::Healthchecks.io did not take this report.' in health_step


def test_the_workflow_publishes_latest_news_on_its_own_branch_with_write_access_only_there():
    assert re.search(r"outputs:\s*group:\s*\${{ steps\.due\.outputs\.group }}", ARCHIVE_WORKFLOW)
    assert "publish-news:" in ARCHIVE_WORKFLOW
    publish = ARCHIVE_WORKFLOW.split("publish-news:", 1)[1]
    assert "needs: archive" in publish
    assert ("if: github.repository == 'Open-GNSS/GNSS-Constellation-Health-Monitoring-System' && always() && "
            "(needs.archive.outputs.group == 'news' || needs.archive.outputs.group == 'x' || needs.archive.outputs.group == 'all')") in publish
    assert re.search(r"permissions:\s*contents:\s*write", publish)
    assert "git add latest_news.json" in publish and "git diff --cached --quiet" in publish
    assert 'git commit --quiet -m "Latest news for the dashboard"' in publish and "git push" in publish

    archive_job = ARCHIVE_WORKFLOW.split("archive:", 1)[1].split("publish-news:", 1)[0]
    assert re.search(r"permissions:\s*contents:\s*read", ARCHIVE_WORKFLOW)
    assert "contents: write" not in archive_job


def test_the_registry_run_log_names_the_step_when_a_failure_happens():
    assert "id: build" in REGISTRY_WORKFLOW
    assert "id: tables" in REGISTRY_WORKFLOW
    assert "id: tests" in REGISTRY_WORKFLOW
    assert "id: propose" in REGISTRY_WORKFLOW
    assert "failed at: rebuilding the tables" in REGISTRY_WORKFLOW
    assert "proposal opened or updated; its tests failed" in REGISTRY_WORKFLOW
    assert "failed at: opening the proposal" in REGISTRY_WORKFLOW
    assert "failed at: checking out or installing" in REGISTRY_WORKFLOW


@pytest.mark.parametrize("name", ["registry-update.yml", "source-record.yml"])
def test_a_weekly_proposal_is_opened_before_its_tests_which_still_fail_the_run(name):
    """On 29 and 30 Nov, 6, 13 and 20 Dec a failed test hid the proposal it was about. The merge stays blocked: main
    requires the `pytest` check, which the Tests run started on the proposal's branch gives."""
    workflow = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / name).read_text()
    assert workflow.index("id: propose") < workflow.index("gh workflow run tests.yml") < workflow.index("id: tests")
    step = workflow.split("id: tests", 1)[1].split("- name:", 1)[0]
    assert "python -m pytest -q" in step and "continue-on-error" not in step


def test_update_tle_data_reports_to_healthchecks_without_breaking_the_job():
    health_step = UPDATE_TLE_WORKFLOW.split("Tell Healthchecks.io how the run went", 1)[1]

    assert 'if [ -z "$KEY" ]' in health_step and "exit 0" in health_step
    assert '--data-raw "Update TLE Data run ${{ github.run_id }}: ${{ job.status }}"' in health_step
    assert 'https://hc-ping.com/$KEY/update-tle-data/$OUTCOME' in health_step
    assert '|| echo "::warning::Healthchecks.io did not take this report.' in health_step


def test_rinex_check_workflow_logs_archives_and_reports_to_healthchecks():
    workflow = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "rinex-check.yml").read_text()

    assert "name: RINEX check" in workflow
    assert jobs.schedules("rinex-check.yml") == {"": ["0 6,14,22 * * *"]}   # a late daily file within 8 hours
    assert "python scripts/orbit_record_gap.py " in workflow
    assert "scripts/log_run.py --archive . --log rinex-check --job \"rinex check\"" in workflow
    assert "https://hc-ping.com/$KEY/rinex-check/$OUTCOME" in workflow
    assert "git checkout --orphan orbit-checks" in workflow
    assert "Orbit record check for $DAY" in workflow


def test_rinex_check_can_check_a_past_day_again_without_publishing_it():
    workflow = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "rinex-check.yml").read_text()

    assert "DAY_INPUT: ${{ inputs.day }}" in workflow
    assert 'orbit_record_gap.py ${DAY_INPUT:+--day "$DAY_INPUT"} --json' in workflow
    assert "if: success() && !inputs.day" in workflow


def test_a_run_started_within_celestraks_two_hours_of_the_last_skips_the_download_and_does_not_reset_the_clock(monkeypatch, tmp_path):
    asked, _ = answers(monkeypatch, Reply(200, b"first"), Reply(200, b"second"))
    run_job(monkeypatch, tmp_path, "orbital")                       # at RUN_TIME: asks CelesTrak
    assert len(asked) == 1

    for minutes in (30, 100):                                       # by hand, then a later one: both inside 2 h
        with time_machine.travel(RUN_TIME + timedelta(minutes=minutes), tick=False):
            monkeypatch.setattr(sys, "argv", ["archive_sources.py", "--archive", str(tmp_path), "--group", "orbital"])
            archive_sources.main()
    assert len(asked) == 1
    skipped = read_runs(tmp_path, "archive")[1]
    assert skipped["result"].startswith("ok; 1 skipped") and skipped["changed"] == "nothing"

    with time_machine.travel(RUN_TIME + timedelta(hours=1, minutes=55), tick=False):   # a run a few minutes early: skipped too
        monkeypatch.setattr(sys, "argv", ["archive_sources.py", "--archive", str(tmp_path), "--group", "orbital"])
        archive_sources.main()
    assert len(asked) == 1   # the full 2 hours: CelesTrak's rule is strict

    with time_machine.travel(RUN_TIME + timedelta(hours=2, seconds=1), tick=False):   # the log keeps whole seconds
        monkeypatch.setattr(sys, "argv", ["archive_sources.py", "--archive", str(tmp_path), "--group", "orbital"])
        archive_sources.main()
    assert len(asked) == 2   # the skipped runs did not move the clock: counted from the run that asked


def test_an_orbit_run_that_starts_seconds_early_waits_for_the_two_hours_then_asks(monkeypatch, tmp_path):
    """Since 16 Dec a third of the orbit runs started up to 27 s inside CelesTrak's 2 hours and skipped the download."""
    asked, _ = answers(monkeypatch, *(Reply(200, body) for body in (b"first", b"second", b"third", b"fourth")))
    run_job(monkeypatch, tmp_path, "orbital")
    asked_at = []
    real_get = archive.requests.get
    monkeypatch.setattr(archive.requests, "get", lambda *a, **k: (asked_at.append(datetime.now(timezone.utc)), real_get(*a, **k))[1])

    for early in (0, 27, 59):   # each measured from the run before it
        last = datetime.fromisoformat(read_runs(tmp_path, "archive")[-1]["ended"].replace("Z", "+00:00"))
        with time_machine.travel(last + timedelta(hours=2, seconds=-early), tick=False) as clock:
            monkeypatch.setattr(archive.time, "sleep", lambda seconds: clock.shift(seconds))
            archive_sources.main()
        assert asked_at[-1] - last >= timedelta(hours=2, seconds=1)   # `last` is cut to the second: up to 1 s later in truth
        assert read_runs(tmp_path, "archive")[-1]["result"] == "ok"
    assert len(asked) == 4


def test_the_two_hours_count_from_the_end_of_the_last_run_not_its_start(monkeypatch, tmp_path):
    """A run asks up to 25 s after it starts (20 Dec, a slow answer), so counting from its start could ask again early."""
    asked, waits = answers(monkeypatch, Reply(200, b"first"), Reply(200, b"second"))
    began = RUN_TIME - timedelta(seconds=25)
    archive.log_run(tmp_path, "archive", "archive orbital", f"{began:%Y-%m-%dT%H:%M:%SZ}", f"{RUN_TIME:%Y-%m-%dT%H:%M:%SZ}", "ok", "nothing")
    _orbital_at(monkeypatch, tmp_path, began + timedelta(hours=2, seconds=1))
    assert waits == [25.0] and asked == []   # this sleep returns at once, so it skips


def _after_the_miss_of_25_dec(monkeypatch, folder, next_start):
    """CelesTrak did not answer the run of 18:16:12, which ended at 18:17:12. Then a run starts at `next_start`.
    Returns when CelesTrak was asked, in order."""
    archive.log_run(folder, "archive", "archive orbital", "2026-12-25T16:15:56Z", "2026-12-25T16:16:10Z", "ok", "nothing")
    asked_at = []
    with time_machine.travel(datetime(2026, 12, 25, 18, 16, 12, tzinfo=timezone.utc), tick=False) as clock:
        def get(*args, **kwargs):
            asked_at.append(datetime.now(timezone.utc))
            if len(asked_at) == 1:
                clock.shift(60)
                raise requests.Timeout("Read timed out. (read timeout=60)")
            return Reply(200, b"new orbits")
        monkeypatch.setattr(archive.requests, "get", get)
        monkeypatch.setattr(archive.time, "sleep", lambda seconds: clock.shift(seconds))
        monkeypatch.setattr(sys, "argv", ["archive_sources.py", "--archive", str(folder), "--group", "orbital"])
        archive_sources.main()
        assert read_runs(folder, "archive")[-1]["ended"] == "2026-12-25T18:17:12Z"
        clock.move_to(next_start)
        archive_sources.main()
    return asked_at


def test_the_run_after_a_timed_out_one_waits_for_the_two_hours_then_asks(monkeypatch, tmp_path):
    """25 Dec: the 20:15:56 run was 76 s inside the 2 hours, over the 60 s wait of then, so one miss cost two copies."""
    asked_at = _after_the_miss_of_25_dec(monkeypatch, tmp_path, datetime(2026, 12, 25, 20, 15, 56, tzinfo=timezone.utc))
    assert [f"{at:%H:%M:%S}" for at in asked_at] == ["18:16:12", "20:17:13"]   # 2 hours after 18:17:12, and never sooner
    assert read_runs(tmp_path, "archive")[-1]["result"] == "ok"


def test_a_run_started_much_earlier_after_a_timed_out_one_is_still_skipped(monkeypatch, tmp_path):
    asked_at = _after_the_miss_of_25_dec(monkeypatch, tmp_path, datetime(2026, 12, 25, 20, 10, 0, tzinfo=timezone.utc))
    assert len(asked_at) == 1
    assert "; 1 skipped" in read_runs(tmp_path, "archive")[-1]["result"]


def test_an_orbit_run_earlier_than_the_wait_or_woken_early_still_skips(monkeypatch, tmp_path):
    asked, waits = answers(monkeypatch, Reply(200, b"first"))
    run_job(monkeypatch, tmp_path, "orbital")
    _orbital_at(monkeypatch, tmp_path, RUN_TIME + timedelta(hours=2) - RUN_EARLY_WAIT)   # and the log's 1 s
    assert waits == []
    _orbital_at(monkeypatch, tmp_path, RUN_TIME + timedelta(hours=2, seconds=-30))   # its sleep returns at once
    assert len(waits) == 1 and len(asked) == 1
    assert "; 1 skipped" in read_runs(tmp_path, "archive")[-1]["result"]


def test_only_celestrak_is_gated_other_sites_are_asked_every_run(monkeypatch, tmp_path):
    asked, _ = answers(monkeypatch, Reply(200, b"a"), Reply(200, b"a"))
    run_job(monkeypatch, tmp_path, "documents")
    run_job(monkeypatch, tmp_path, "documents")
    assert len(asked) == 2


def test_the_tests_workflow_cancels_only_superseded_pull_request_runs():
    workflow = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "tests.yml").read_text()

    assert "group: tests-${{ github.ref }}" in workflow
    assert "cancel-in-progress: ${{ github.event_name == 'pull_request' }}" in workflow


def test_a_run_counts_as_a_celestrak_check_only_when_it_asked_celestrak():
    from evidence.archive import asked_site

    assert asked_site("ok", "celestrak.org") and asked_site("failed: 1 of 2 sources", "celestrak.org")
    assert asked_site("ok; 1 waiting out a refusal; asked: celestrak.org", "celestrak.org")   # waited on another, asked it
    assert not asked_site("ok; 1 waiting out a refusal; asked: none", "celestrak.org")         # an all run that asked others only
    assert not asked_site("ok; 1 skipped: asked less than the site's minimum gap ago; asked: none", "celestrak.org")
    assert not asked_site("ok; 1 waiting out a refusal", "celestrak.org")                     # an older line: cannot tell


# ---- One CelesTrak miss right after a good download is allowed: CelesTrak is asked once a run (its 2-hour rule), so
# one timeout used to fail the run and email (16, 18, 20, 22 Dec). A second miss in a row, or a miss when the last
# good download is over ORBITAL_ONE_MISS_WITHIN old, fails as before.
def _orbital_at(monkeypatch, folder, at):
    monkeypatch.setattr(sys, "argv", ["archive_sources.py", "--archive", str(folder), "--group", "orbital"])
    with time_machine.travel(at, tick=False):
        archive_sources.main()


def test_one_celestrak_miss_after_a_good_download_is_logged_and_does_not_fail_the_run(monkeypatch, tmp_path, capsys):
    answers(monkeypatch, Reply(200, b"good"), requests.Timeout("Read timed out. (read timeout=60)"))
    _orbital_at(monkeypatch, tmp_path, RUN_TIME)
    _orbital_at(monkeypatch, tmp_path, RUN_TIME + timedelta(hours=2, minutes=1))   # no SystemExit
    missed = read_runs(tmp_path, "archive")[-1]["result"]
    assert missed.startswith("failed: 1 of 1 sources; ") and f"{archive.ONE_MISS_WORDS} 05:18 UTC" in missed
    assert archive.asked_site(missed, "celestrak.org")   # it did ask: the next run still waits CelesTrak's 2 hours
    assert "::warning::" in capsys.readouterr().out


def test_a_second_celestrak_miss_in_a_row_fails_the_run(monkeypatch, tmp_path):
    answers(monkeypatch, Reply(200, b"good"), requests.Timeout("slow"), requests.Timeout("slow"))
    _orbital_at(monkeypatch, tmp_path, RUN_TIME)
    _orbital_at(monkeypatch, tmp_path, RUN_TIME + timedelta(hours=2, minutes=1))
    _orbital_at(monkeypatch, tmp_path, RUN_TIME + timedelta(hours=3))   # skipped: inside the 2 hours, asks nobody
    with pytest.raises(SystemExit):
        _orbital_at(monkeypatch, tmp_path, RUN_TIME + timedelta(hours=4, minutes=2))
    assert archive.ONE_MISS_WORDS not in read_runs(tmp_path, "archive")[-1]["result"]


def test_a_miss_when_the_last_good_download_is_too_old_fails_the_run(monkeypatch, tmp_path):
    answers(monkeypatch, Reply(200, b"good"), requests.Timeout("slow"))
    _orbital_at(monkeypatch, tmp_path, RUN_TIME)
    with pytest.raises(SystemExit):
        _orbital_at(monkeypatch, tmp_path, RUN_TIME + ORBITAL_ONE_MISS_WITHIN + timedelta(minutes=5))


def test_a_miss_with_no_good_download_before_it_fails_the_run(monkeypatch, tmp_path):
    answers(monkeypatch, requests.Timeout("slow"))
    with pytest.raises(SystemExit):
        _orbital_at(monkeypatch, tmp_path, RUN_TIME)


def test_an_allowed_miss_is_a_healthchecks_log_event_not_a_failure_or_a_success():
    ping = ARCHIVE_WORKFLOW.split("- name: Tell Healthchecks.io how the run went", 1)[1].split("\n  publish-news:", 1)[0]
    assert f'*"{archive.ONE_MISS_WORDS}"*' in ping and "OUTCOME=log" in ping


def _archive_step(name):
    """(one step of archive.yml as text, the command it runs)"""
    step = ARCHIVE_WORKFLOW.split(f"- name: {name}\n", 1)[1].split("\n      - ", 1)[0]
    command = step.split("        run: ", 1)[1]
    return step, textwrap.dedent(command.removeprefix("|\n"))


def test_a_check_that_breaks_publishes_the_orbits_rather_than_holding_them_back(tmp_path):
    """The step's own command, with a python that fails: both publish jobs then run, as on any ordinary day."""
    (tmp_path / "python").write_text("#!/bin/sh\nexit 1\n")
    (tmp_path / "python").chmod(0o755)
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "GITHUB_OUTPUT": str(tmp_path / "out")}
    _, command = _archive_step("Is a new orbit copy or a new count of Home due?")
    subprocess.run(["bash", "-e", "-c", command], env=env, check=True)
    assert (tmp_path / "out").read_text().split() == ["orbits_changed=true", "send_due=true", "home_due=true"]


def test_a_fetch_run_that_broke_turns_the_job_red():
    step, command = _archive_step("Fail if the fetch run broke or a graded source could not be fetched")
    assert "if: steps.fetch.outcome == 'failure'" in step
    assert subprocess.run(["bash", "-e", "-c", command], capture_output=True).returncode == 1
