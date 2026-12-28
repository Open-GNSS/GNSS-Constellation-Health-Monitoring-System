"""Make the grade changes the rule makes by itself: one pull request each, merged once every required check has passed.

    python scripts/move_source_grades.py --moves moves.json

One after another, each from the newest main. One whose checks do not pass stays open under Approvals, and the run fails, so
that somebody is told. Needs GH_TOKEN and git's user.name and user.email. Run by .github/workflows/source-record.yml.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from build_source_record import read_rows, write_rows
from evidence import decisions, source_record
from evidence.decision_settings import MERGE_METHOD
from evidence.github_api import ask
from evidence.grade_change import GRADE_LABEL
from evidence.news_settings import RECORD_MOVED_BY
from evidence.settings import (SOURCE_CANDIDATE_COLUMNS, SOURCE_CANDIDATES_FILE, SOURCE_GRADE_COLUMNS, SOURCE_GRADES_FILE,
                               SOURCE_RECORD_FILE)
from evidence.sources import candidate_rows

CHECKS_WAIT_SECONDS = 12 * 60   # the Tests workflow takes about 5 minutes
CHECKS_EVERY_SECONDS = 20


def run(*command):
    """One git or gh command; its output. Raises when it fails."""
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()


def write_tables(change, today):
    """The change written in the tables as they stand: the grade, the source's record rows it rests on, and its candidate row.
    False when main no longer gives the source the grade the change starts from."""
    grades = read_rows(SOURCE_GRADES_FILE)
    candidates = candidate_rows()
    now = source_record.standings(grades, candidates).get(change.source_id, source_record.Standing("F", False, ""))
    if now.grade != change.old or now.by_person:
        return False
    names = {row["source_id"]: row["name"] for row in candidates if row.get("name")}
    grades = source_record.regraded(grades, [change], names, RECORD_MOVED_BY, today)
    others = [row for row in source_record.read_record(SOURCE_RECORD_FILE) if row["source_id"] != change.source_id]
    write_rows(SOURCE_GRADES_FILE, SOURCE_GRADE_COLUMNS, grades)
    write_rows(SOURCE_RECORD_FILE, source_record.RECORD_COLUMNS, sorted(others + change.rows, key=source_record._key))
    write_rows(SOURCE_CANDIDATES_FILE, SOURCE_CANDIDATE_COLUMNS,
               source_record.graded_standings(read_rows(SOURCE_CANDIDATES_FILE), grades))
    return True


def checks(token, sha):
    """'passed' or 'failed' once the required checks have finished on that commit; what they last were when the wait ends."""
    until = time.monotonic() + CHECKS_WAIT_SECONDS
    while (state := decisions.tests_state(token, sha)) not in ("passed", "failed") and time.monotonic() < until:
        time.sleep(CHECKS_EVERY_SECONDS)
    return state


def move(change, token, now):
    """Open the change's pull request and merge it once its checks have passed. '' or why it is not merged."""
    run("git", "fetch", "--quiet", "origin", "main")
    branch = f"source-grade/{source_record._slug(change.source_id)}-{now:%Y%m%d%H%M%S}"
    run("git", "switch", "--quiet", "--discard-changes", "-c", branch, "FETCH_HEAD")
    if not write_tables(change, now.date()):
        return "its grade on main changed since the record was built, so nothing was opened"
    title = source_record.move_title(change.source_id, change.old, change.new)
    run("git", "add", *(str(path) for path in (SOURCE_GRADES_FILE, SOURCE_RECORD_FILE, SOURCE_CANDIDATES_FILE)))
    run("git", "commit", "--quiet", "-m", title)
    run("git", "push", "--quiet", "origin", branch)
    sha = run("git", "rev-parse", "HEAD")
    address = run("gh", "pr", "create", "--base", "main", "--head", branch, "--title", title, "--label", GRADE_LABEL,
                  "--body", source_record.move_body(change))
    # A pull request opened with the job's own token starts no other job, so start the Tests job on its branch.
    run("gh", "workflow", "run", "tests.yml", "--ref", branch)
    if (state := checks(token, sha)) != "passed":
        return f"its checks have not passed ({state}): {address} stays open under Approvals"
    # The commit is named, so what is merged is what was checked.
    ask("PUT", f"/pulls/{address.rsplit('/', 1)[1]}/merge", token, json={"merge_method": MERGE_METHOD, "sha": sha})
    print(f"Merged: {title} ({address})")
    return ""


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--moves", required=True, help="the JSON scripts/build_source_record.py wrote")
    args = parser.parse_args()
    failed = 0
    for one in json.loads(Path(args.moves).read_text(encoding="utf-8")):
        change = source_record.Change(**one)
        try:
            problem = move(change, os.environ["GH_TOKEN"], datetime.now(timezone.utc))
        except Exception as error:   # the other changes do not depend on this one
            problem = f"{type(error).__name__}: {getattr(error, 'stderr', '') or error}"
        if problem:
            failed += 1
            print(f"::error::{change.source_id} from {change.old} to {change.new}: {problem}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
