"""Build this week's record of what each source reported, and the source grades it changes.

    python scripts/build_source_record.py --archive archive --report source-record.md --moves moves.json --past past.json
    python scripts/build_source_record.py ... --rejected-comments comments.json --open-body body.md --carried-rejected rejected.csv

The tables are written as the record's own pull request proposes them: the record, the changes a person decides, and the
answers "not wrong". The changes the rule makes by itself go to --moves, for scripts/move_source_grades.py.
"""
import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evidence import decisions, news, source_record
from evidence.archive import latest_version, object_path
from evidence.decision_settings import REJECT
from evidence.library import gcat_updated
from evidence.news_settings import RECORD_GRADED_BY
from evidence.registry_settings import REGISTRY_SATELLITES_FILE
from evidence.registry_tables import read_table
from evidence.settings import (
    SOURCE_CANDIDATE_COLUMNS,
    SOURCE_CANDIDATES_FILE,
    SOURCE_GRADE_COLUMNS,
    SOURCE_GRADES_FILE,
    SOURCE_RECORD_FILE,
    SOURCE_RECORD_REJECTED_COLUMNS,
    SOURCE_RECORD_REJECTED_FILE
)
from evidence.sources import GCAT_FAILED_LAUNCHES_URL, GCAT_OBJECTS_URL, GCAT_PAYLOADS_URL, candidate_rows


def read_rows(path):
    """CSV rows from a file, or [] when it does not exist yet."""
    try:
        with open(path, newline="", encoding="utf-8") as handle:
            return [{name: (value or "") for name, value in row.items() if name} for row in csv.DictReader(handle)]
    except FileNotFoundError:
        return []


def write_rows(path, columns, rows):
    """Write rows with a header to one CSV file."""
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, columns, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") for name in columns})


def read_json(path):
    """The list in a JSON file from gh, or [] when no file was given or it is empty."""
    text = Path(path).read_text(encoding="utf-8").strip() if path else ""
    return json.loads(text) if text else []


def launch_list(archive):
    """(launches, the day the oldest of GCAT's three files was made) from the archive's newest copies."""
    texts = [object_path(archive, latest_version(archive, address)["sha256"]).read_text(encoding="utf-8")
             for address in (GCAT_OBJECTS_URL, GCAT_PAYLOADS_URL, GCAT_FAILED_LAUNCHES_URL)]
    days = [gcat_updated(text) for text in texts]
    return source_record.launch_list(read_table(REGISTRY_SATELLITES_FILE), *texts), min(days) if all(days) else None


def add_rejections(rejected_rows, comments, open_body, record, today):
    """The rejected findings, with those a comment on the last pull request adds: the newest comment on a finding decides."""
    choices = {found["id"]: found["choice"] for comment in comments
               if (found := decisions._finding_marker(comment.get("body", "")))}
    sources = {row["id"]: row["sources"][0]["source"] for row in decisions.findings(open_body) if row["sources"]}
    known = {row["finding_id"] for row in rejected_rows}
    return rejected_rows + [
        {"source_id": sources[one], "finding_id": one, "decided_on": today.isoformat(),
         "claims_at_rejection": str(sum(row["source_id"] == sources[one] for row in record))}
        for one, choice in choices.items() if choice == REJECT and one in sources and one not in known]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--archive", required=True, help="archive folder with objects/ and versions.csv")
    parser.add_argument("--report", required=True, help="write the pull-request body markdown here")
    parser.add_argument("--moves", required=True, help="write the changes the rule makes by itself here, as JSON")
    parser.add_argument("--past", required=True, help="JSON from gh pr list: title, state and closedAt of the pull requests so far")
    parser.add_argument("--rejected-comments", help="JSON from gh api issues/<n>/comments for the last source-record PR")
    parser.add_argument("--carried-rejected", help="source_record_rejected.csv from the last proposal's own branch")
    parser.add_argument("--open-body", help="the last source-record PR's body, which names the source of each finding")
    parser.add_argument("--today", help="day to use as YYYY-MM-DD (default: today UTC)")
    args = parser.parse_args()
    today = datetime.strptime(args.today, "%Y-%m-%d").date() if args.today else datetime.now(timezone.utc).date()

    items = news.claim_items(news.collected_items(args.archive)[0])
    launches, list_day = launch_list(args.archive)
    old, grade_rows = source_record.read_record(SOURCE_RECORD_FILE), read_rows(SOURCE_GRADES_FILE)
    candidates = candidate_rows()
    grades = source_record.standings(grade_rows, candidates)

    rejected = read_rows(SOURCE_RECORD_REJECTED_FILE)
    known = {row["finding_id"] for row in rejected}   # the last proposal's branch is rebuilt from main: carry its answers over
    rejected += [row for row in read_rows(args.carried_rejected) if row["finding_id"] not in known] if args.carried_rejected else []
    open_body = Path(args.open_body).read_text(encoding="utf-8") if args.open_body else ""
    rejected = add_rejections(rejected, read_json(args.rejected_comments), open_body, old, today)

    record, doubtful = source_record.rebuild(items, launches, list_day, lambda one: grades[one].grade if one in grades else "", old,
                                             {row["finding_id"] for row in rejected}, today)
    automatic, person = source_record.changes(record, grades, list_day, read_json(args.past), today)
    person = source_record.still_open(person, rejected)
    before = {source_record._key(row) for row in old}
    added = [row for row in record if source_record._key(row) not in before]
    Path(args.report).write_text(source_record.report(added, doubtful, automatic, person, list_day, today), encoding="utf-8")

    if source_record.reporting_only(today):
        automatic, person, doubtful = [], [], []
    names = {row["source_id"]: row["name"] for row in candidates if row.get("name")}
    new_grades = source_record.regraded(grade_rows, person, names, RECORD_GRADED_BY, today)
    write_rows(SOURCE_RECORD_FILE, source_record.RECORD_COLUMNS, sorted(record + doubtful, key=source_record._key))
    write_rows(SOURCE_GRADES_FILE, SOURCE_GRADE_COLUMNS, new_grades)
    # The rows as the file holds them: candidate_rows() fills in {year}, which must stay a pattern on disk.
    write_rows(SOURCE_CANDIDATES_FILE, SOURCE_CANDIDATE_COLUMNS,
               source_record.graded_standings(read_rows(SOURCE_CANDIDATES_FILE), new_grades))
    write_rows(SOURCE_RECORD_REJECTED_FILE, SOURCE_RECORD_REJECTED_COLUMNS, rejected)
    Path(args.moves).write_text(json.dumps([one._asdict() for one in automatic], indent=1), encoding="utf-8")
    print(f"{len(record)} events in the record, {len(added)} new; {len(automatic)} automatic changes; "
          f"{len(person)} changes and {len(doubtful)} reports for a person.")


if __name__ == "__main__":
    main()
