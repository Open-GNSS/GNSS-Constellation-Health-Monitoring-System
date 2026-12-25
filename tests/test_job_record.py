"""Single-source checks for job metadata used by console, alerts, and pipeline."""
import re

import pytest

from evidence import jobs
from evidence.alert_settings import CHECKS, CLOCK_CHECK
from evidence.console_settings import (ARCHIVE_WORKFLOW, CONTACT_SCAN_WORKFLOW, JOBS, RUN_LOGS, TESTS_WORKFLOW,
                                       WORKFLOWS_DIR)
from evidence.settings import CANDIDATE_FEED_TYPE
from evidence.sources import candidate_rows

_PING_PATH = re.compile(r"hc-ping\.com/\$KEY/([^\"'\s]+)")
_RUNS_CSV = re.compile(r"runs/[a-z0-9-]+\.csv")
_TAIL_RUN_LOG = re.compile(r"tail\s+-n\s+1\s+archive/(runs/[a-z0-9-]+\.csv)")
_LOG_RUN = re.compile(r"--log\s+([a-z0-9-]+)")
_ARCHIVE_GROUP_VAR = re.compile(r"archive-(?:\$\{[Gg][Rr][Oo][Uu][Pp]\}|\$[Gg][Rr][Oo][Uu][Pp])$")


def _workflow_files():
    return {path.name: path.read_text(encoding="utf-8") for path in WORKFLOWS_DIR.glob("*.yml")}


def _archive_groups():
    return {row["group"] for row in jobs.schedule_table() if row["workflow"] == ARCHIVE_WORKFLOW and row["group"]}


def test_jobs_cover_scheduled_workflows_and_archive_groups_both_ways():
    archive_groups = _archive_groups()
    workflow_files = {path.name for path in WORKFLOWS_DIR.glob("*.yml")}
    jobs_by_pair = {(job.workflow, job.group) for job in JOBS}
    job_workflows = {job.workflow for job in JOBS}
    scheduled_rows = {(row["workflow"], row["group"]) for row in jobs.schedule_table()}
    scheduled_workflows = {workflow for workflow, _ in scheduled_rows}
    jobs_except_unscheduled = {(job.workflow, job.group) for job in JOBS
                               if job.workflow not in (TESTS_WORKFLOW, CONTACT_SCAN_WORKFLOW)}

    assert len(jobs_by_pair) == len(JOBS)
    assert all(job.workflow in workflow_files for job in JOBS)
    assert scheduled_workflows <= job_workflows
    assert all(any(job.workflow == workflow for job in JOBS) for workflow in scheduled_workflows)
    assert scheduled_rows <= jobs_except_unscheduled
    assert jobs_except_unscheduled <= scheduled_rows
    assert {job.group for job in JOBS if job.workflow == ARCHIVE_WORKFLOW and job.group} == archive_groups
    assert all(job.workflow == ARCHIVE_WORKFLOW and job.group in archive_groups for job in JOBS if job.group)


def _expand_slug(path, archive_groups):
    first = path.split("?", 1)[0].split("/", 1)[0]
    if _ARCHIVE_GROUP_VAR.fullmatch(first):
        return {f"archive-{group}" for group in archive_groups}
    return {first}


def test_healthcheck_slugs_match_workflow_pings_both_ways():
    workflow_files = _workflow_files()
    archive_groups = _archive_groups()
    pinged = set()
    # Only scheduled workflows are watched: a hand-run workflow (drills.yml) pings its own check when someone runs it.
    scheduled_workflows = {row["workflow"] for row in jobs.schedule_table()}
    for text in (text for name, text in workflow_files.items() if name in scheduled_workflows):
        for path in _PING_PATH.findall(text):
            pinged |= _expand_slug(path, archive_groups)
    check_slugs = {slug for slug, _ in CHECKS}
    check_slugs_without_clock = check_slugs - {CLOCK_CHECK[0]}

    assert pinged <= check_slugs_without_clock
    assert check_slugs_without_clock <= pinged

    # The clock Worker pings its own check, which is not a workflow's.
    clock = (WORKFLOWS_DIR.parent.parent / "cloudflare" / "clock" / "worker.js").read_text(encoding="utf-8")
    assert f'export const CHECK = "{CLOCK_CHECK[0]}";' in clock


def test_run_logs_match_workflow_run_log_files():
    workflow_files = _workflow_files()
    text = "\n".join(workflow_files.values())
    all_runs_csv = set(_RUNS_CSV.findall(text))
    run_logs = {f"runs/{name}.csv" for name in _LOG_RUN.findall(text)} | set(_TAIL_RUN_LOG.findall(text))

    # Every listed run log is a runs/*.csv file mentioned by workflows.
    assert run_logs <= all_runs_csv
    assert run_logs <= set(RUN_LOGS)
    assert set(RUN_LOGS) <= run_logs


@pytest.mark.parametrize("group", ["x", "social"])
def test_a_group_with_nothing_left_to_read_is_not_scheduled_or_listed(group):
    # twitterapi.io shut down for good on 19 Dec 2026; Reddit's feeds answer 404 since 18 Nov. Archived posts stay.
    assert not any(row["workflow"] == ARCHIVE_WORKFLOW and row["group"] == group for row in jobs.schedule_table())
    assert not any(job.group == group for job in JOBS)


def test_archived_reddit_posts_can_still_be_read():
    # collected_items reads the archived copies of every feed on this list, closed ones too.
    feeds = [row["address"] for row in candidate_rows() if row["check_type"].startswith(CANDIDATE_FEED_TYPE)]
    assert sum("reddit.com" in address for address in feeds) == 6
