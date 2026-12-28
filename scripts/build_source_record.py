"""Build this week's record of what each source reported, and the source grades it changes.

    python scripts/build_source_record.py --archive archive --report source-record.md --moves moves.json --past past.json
    python scripts/build_source_record.py ... --last-proposal last.json --carried-rejected rejected.csv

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
from evidence.decision_settings import APPROVE, REJECT
from evidence.library import gcat_updated
from evidence.news_settings import GRADE_QUESTIONS_PER_WEEK, PROPOSAL_MAX_CHARACTERS, RECORD_GRADED_BY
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
from evidence.sources import (GCAT_FAILED_LAUNCHES_URL, GCAT_OBJECTS_100K_URL, GCAT_OBJECTS_URL, GCAT_PAYLOADS_100K_URL,
                              GCAT_PAYLOADS_URL, candidate_rows)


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
    """(launches, the day they reach to) from the archive's newest copies of GCAT's files. A file's own date line goes on when
    its launches stop, as satcat.tsv's did at number 69999, so the list is no newer than the newest launch it holds; somewhere
    in the world there is one every few days."""
    def text(address):
        return object_path(archive, latest_version(archive, address)["sha256"]).read_text(encoding="utf-8")

    def both(first, rest):
        """One file and its other part, which an archive may not hold yet."""
        base, newer = text(first), latest_version(archive, rest)
        if not newer or not newer["sha256"]:
            return base
        more = text(rest)
        if more.split("\n")[0] != base.split("\n")[0]:
            raise ValueError(f"{rest} has other columns than {first}: its layout may have changed.")
        return f"{base}\n{more}"

    objects, payloads = both(GCAT_OBJECTS_URL, GCAT_OBJECTS_100K_URL), both(GCAT_PAYLOADS_URL, GCAT_PAYLOADS_100K_URL)
    failed = text(GCAT_FAILED_LAUNCHES_URL)
    days = [*map(gcat_updated, (objects, payloads, failed)), *map(source_record.newest_launch, (objects, payloads))]
    return (source_record.launch_list(read_table(REGISTRY_SATELLITES_FILE), objects, payloads, failed),
            min(days) if all(days) else None)


def answers(last, past, today):
    """({finding id: (its source, the day)} a person rejected, {finding id} approved and not merged yet), from the last
    proposal's comments, the newest on a finding deciding, and from the automatic changes a person closed."""
    choices = {found["id"]: (found["choice"], comment.get("createdAt", "")[:10] or today.isoformat())
               for comment in last.get("comments", []) if (found := decisions._finding_marker(comment.get("body", "")))}
    sources = {row["id"]: row["sources"][0]["source"] for row in decisions.findings(last.get("body")) if row["sources"]}
    rejected = {one: (sources[one], day) for one, (choice, day) in choices.items() if choice == REJECT and one in sources}
    approved = {one for one, (choice, _) in choices.items() if choice == APPROVE} if last.get("state") == "OPEN" else set()
    return source_record.closed_changes(past) | rejected, approved


def add_rejections(rejected_rows, found, record):
    """The table of rejected findings with these in it. A finding asked again and rejected again counts from the later day."""
    kept = {row["finding_id"]: row for row in rejected_rows}
    for one, (source_id, day) in found.items():
        if one not in kept or kept[one]["decided_on"] < day:
            kept[one] = {"source_id": source_id, "finding_id": one, "decided_on": day,
                         "claims_at_rejection": str(sum(row["source_id"] == source_id for row in record))}
    return list(kept.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--archive", required=True, help="archive folder with objects/ and versions.csv")
    parser.add_argument("--report", required=True, help="write the pull-request body markdown here")
    parser.add_argument("--moves", required=True, help="write the changes the rule makes by itself here, as JSON")
    parser.add_argument("--past", required=True, help="JSON from gh pr list: title, state and closedAt of the pull requests so far")
    parser.add_argument("--carried-rejected", help="source_record_rejected.csv from the last proposal's own branch")
    parser.add_argument("--last-proposal", help="JSON from gh pr view of the last source-record PR: body, state and comments")
    parser.add_argument("--today", help="day to use as YYYY-MM-DD (default: today UTC)")
    args = parser.parse_args()
    today = datetime.strptime(args.today, "%Y-%m-%d").date() if args.today else datetime.now(timezone.utc).date()

    items = news.claim_items(news.collected_items(args.archive)[0])
    launches, list_day = launch_list(args.archive)
    old, grade_rows = source_record.read_record(SOURCE_RECORD_FILE), read_rows(SOURCE_GRADES_FILE)
    candidates = candidate_rows()
    grades = source_record.standings(grade_rows, candidates)

    # The last proposal's branch is rebuilt from main: carry its answers over, the newest of two on one finding.
    carried = read_rows(args.carried_rejected) if args.carried_rejected else []
    rejected = list({row["finding_id"]: row for row in sorted(read_rows(SOURCE_RECORD_REJECTED_FILE) + carried,
                                                              key=lambda row: row["decided_on"])}.values())
    last, past = read_json(args.last_proposal) or {}, read_json(args.past)
    answered, approved = answers(last, past, today)
    dismissed = {row["finding_id"] for row in rejected} | set(answered)

    record, doubtful = source_record.rebuild(items, launches, list_day, lambda one: grades[one].grade if one in grades else "", old,
                                             dismissed, today)
    confirmed = [row for row in doubtful if source_record.answered_before(row, approved)]
    record, doubtful = record + confirmed, [row for row in doubtful if row not in confirmed]
    rejected = add_rejections(rejected, answered, record)
    asked = dismissed | source_record.put_to_a_person(last.get("body"))
    automatic, person = source_record.changes(record, grades, list_day, past, today, asked)
    asked |= {source_record.grade_id(one) for one in person}   # also those this proposal has no room for
    person = source_record.still_open(person, rejected)
    # A rise is asked about after the open questions about the same source: their answers change what it rests on.
    open_about = {row["source_id"] for row in doubtful}
    settled = [one for one in person if source_record.grade_id(one) in approved]
    held = [one for one in person if one not in settled and one.source_id in open_about and not source_record.is_fall(one)]
    person = [one for one in person if one not in settled and one not in held]
    before = {source_record._key(row) for row in old}
    added = [row for row in record if source_record._key(row) not in before]

    def proposal(most):
        """(the text, the changes and the reports asked about) with at most that many questions, changes first."""
        changes, reports = person[:most], doubtful[:max(0, most - len(person))]
        text = source_record.report(
            added, reports, automatic, changes, list_day, today, len(person) + len(doubtful) - len(changes) - len(reports), asked,
            [source_record.grade_id(one) for one in settled] + [source_record.wrong_id(row) for row in confirmed], held, bool(approved))
        return text, changes, reports

    # A proposal with one rejected finding cannot merge. So once something is approved, nothing new is asked until it is merged.
    quiet = source_record.reporting_only(today)
    waits = settled or confirmed or (approved and source_record.too_old(list_day, today))
    most = len(person) + len(doubtful) if quiet else 0 if waits else GRADE_QUESTIONS_PER_WEEK
    text, changes, reports = proposal(most)
    while len(text) > PROPOSAL_MAX_CHARACTERS and most:
        most -= 1
        text, changes, reports = proposal(most)
    Path(args.report).write_text(text, encoding="utf-8")
    person, doubtful = settled + changes, reports
    if quiet:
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
