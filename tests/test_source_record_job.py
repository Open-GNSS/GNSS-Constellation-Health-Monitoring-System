"""The weekly source-record job: its two scripts and its workflow."""
import csv
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from evidence import decisions, jobs, source_record
from evidence.archive import record
from evidence.decision_settings import APPROVE, REJECT
from evidence.news_settings import GRADE_MOVES_FROM, RECORD_CORRECTED_BY, RECORD_MOVED_BY
from evidence.settings import SOURCE_CANDIDATE_COLUMNS, SOURCE_GRADE_COLUMNS, SOURCE_RECORD_REJECTED_COLUMNS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build_source_record  # noqa: E402
import move_source_grades  # noqa: E402

FEED = "https://press.example/feed/"
DAYS = [date(2026, month, 3) for month in range(1, 8)]   # seven launches of GPS satellites, one a month
NOW = GRADE_MOVES_FROM.isoformat()


def rows_of(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


@pytest.fixture
def job(tmp_path, monkeypatch):
    """An archive with a feed that reported seven launches and one the list lacks, GCAT's three files, and the tables."""
    archive = tmp_path / "archive"
    archive.mkdir()
    told = [*DAYS, date(2026, 12, 1)]
    entries = "".join(f"<item><title>SpaceX launched GPS III satellite number {n}</title><link>https://press.example/{n}</link>"
                      f"<pubDate>{day:%a, %d %b %Y} 12:00:00 +0000</pubDate></item>" for n, day in enumerate(told))
    record(archive, FEED, "2027-01-30T00:10:00Z", 200, f"<rss><channel>{entries}</channel></rss>".encode())
    objects = "#JCAT\tSatcat\tLDate\tName\n# Updated 2027 Jan 30 0900\n" + "".join(
        f"S{n}\t{70000 + n}\t{day:%Y %b %d}\tGPS III SV{n}\n" for n, day in enumerate(DAYS))
    payloads = "#JCAT\tLDate\tProgram\n# Updated 2027 Jan 30 0900\n" + "".join(
        f"S{n}\t{day:%Y %b %d}\tGPS III\n" for n, day in enumerate(DAYS))
    # Satellites numbered from 100000 are in files of their own; this one keeps the list new.
    more_objects = "#JCAT\tSatcat\tLDate\tName\nS100001\t100001\t2027 Jan 30\tStarlink 1\n"
    more_payloads = "#JCAT\tLDate\tProgram\nS100001\t2027 Jan 30\tStarlink\n"
    for address, text in ((build_source_record.GCAT_OBJECTS_URL, objects), (build_source_record.GCAT_PAYLOADS_URL, payloads),
                          (build_source_record.GCAT_OBJECTS_100K_URL, more_objects),
                          (build_source_record.GCAT_PAYLOADS_100K_URL, more_payloads),
                          (build_source_record.GCAT_FAILED_LAUNCHES_URL, "#JCAT\tLDate\tName\n# Updated 2027 Jan 30 0900\n")):
        record(archive, address, "2027-01-30T00:40:00Z", 200, text.encode())
    candidate = {**dict.fromkeys(SOURCE_CANDIDATE_COLUMNS, ""), "source_id": "press.example", "kind": "press feed",
                 "check_type": "feed; application/rss+xml", "standing": "provisional"}
    monkeypatch.setattr(build_source_record.news, "candidate_rows", lambda: [{**candidate, "address": FEED}])
    monkeypatch.setattr(build_source_record, "read_table", lambda _path: [])

    files = {name: tmp_path / f"{name}.csv" for name in ("RECORD", "GRADES", "RECORD_REJECTED", "CANDIDATES")}
    build_source_record.write_rows(files["RECORD"], source_record.RECORD_COLUMNS, [])
    build_source_record.write_rows(files["GRADES"], SOURCE_GRADE_COLUMNS, [
        {"source_id": "press.example", "name": "Press", "reliability": "F", "graded_by": RECORD_CORRECTED_BY,
         "graded_on": "2026-12-28", "reason": "old"}])
    build_source_record.write_rows(files["RECORD_REJECTED"], SOURCE_RECORD_REJECTED_COLUMNS, [])
    build_source_record.write_rows(files["CANDIDATES"], SOURCE_CANDIDATE_COLUMNS, [
        {**candidate, "address": "https://press.example/{year}/feed/"},
        {**candidate, "source_id": "other.example", "address": "https://other.example/feed/"}])
    for script in (build_source_record, move_source_grades):
        for name, path in files.items():
            if hasattr(script, f"SOURCE_{name}_FILE"):
                monkeypatch.setattr(script, f"SOURCE_{name}_FILE", path)
        monkeypatch.setattr(script, "candidate_rows", lambda: [])

    def build(today=NOW, past="[]", **extra):
        (tmp_path / "past.json").write_text(past)
        argv = ["build", "--archive", str(archive), "--report", str(tmp_path / "report.md"), "--moves", str(tmp_path / "moves.json"),
                "--past", str(tmp_path / "past.json"), "--today", today]
        for name, text in extra.items():
            (tmp_path / name).write_text(text)
            argv += [f"--{name.replace('_', '-')}", str(tmp_path / name)]
        monkeypatch.setattr(sys, "argv", argv)
        build_source_record.main()
        return json.loads((tmp_path / "moves.json").read_text()), (tmp_path / "report.md").read_text()

    build.files, build.folder = files, tmp_path
    return build


def last(body, *comments, state="OPEN"):
    """The last proposal as gh pr view gives it."""
    return json.dumps({"body": body, "state": state, "comments": list(comments)})


def answer(choice, one, day=NOW):
    return {"body": f"<!-- admin-finding-decision: {choice}; finding: {one}; sha: abc -->\nDecision.", "createdAt": f"{day}T10:00:00Z"}


def test_the_job_writes_the_record_and_leaves_the_automatic_change_to_its_own_pull_request(job):
    moves, report = job()
    written = rows_of(job.files["RECORD"])
    assert [(row["event_date"], row["result"]) for row in written] == [(day.isoformat(), "right") for day in DAYS] + [("2026-12-01", "wrong")]
    assert [(one["source_id"], one["old"], one["new"], len(one["rows"])) for one in moves] == [("press.example", "F", "D", 7)]
    assert [row["reliability"] for row in rows_of(job.files["GRADES"])] == ["F"]   # its own pull request changes it
    assert [found["id"] for found in decisions.findings(report)] == ["source-wrong-press-example-GPS-2026-12-01"]


def test_while_only_reporting_nothing_is_changed_or_asked_and_the_report_says_what_would_be(job):
    moves, report = job(today=(GRADE_MOVES_FROM - timedelta(days=1)).isoformat())
    assert moves == [] and decisions.findings(report) == []
    assert "press.example from F to D" in report and "2026-12-01" in report
    assert "wrong" not in {row["result"] for row in rows_of(job.files["RECORD"])}
    assert [row["reliability"] for row in rows_of(job.files["GRADES"])] == ["F"]


def test_a_report_a_person_called_not_wrong_is_not_asked_about_the_next_week(job):
    _, body = job()
    asked = decisions.findings(body)[0]["id"]
    build_source_record.write_rows(job.files["RECORD"], source_record.RECORD_COLUMNS, [])   # the proposal was not merged
    comment = {"body": f"<!-- admin-finding-decision: {REJECT}; finding: {asked}; sha: abc123 -->\nDecision."}
    _, again = job(today="2027-02-03", last_proposal=last(body, comment))
    assert decisions.findings(again) == []
    assert [(row["finding_id"], row["decided_on"]) for row in rows_of(job.files["RECORD_REJECTED"])] == [(asked, "2027-02-03")]


def test_answers_are_read_from_every_version_and_a_later_no_starts_the_wait_again():
    def comment(choice, sha, day="2027-02-07"):
        return {"body": f"<!-- admin-finding-decision: {choice}; finding: source-grade-a-C; sha: {sha} -->\nDecision.",
                "createdAt": f"{day}T10:00:00Z"}
    body = decisions.findings_block([{"id": "source-grade-a-C", "category": "Source grade", "statement": "s", "detail": "",
                                      "sources": [{"source": "a.example", "line": "l", "grade": "-"}], "measured": []}])
    ask = lambda table, *comments: build_source_record.add_rejections(
        table, build_source_record.answers({"body": body, "state": "OPEN", "comments": list(comments)}, [], date(2027, 2, 14))[0],
        [{"source_id": "a.example"}] * 17)
    first = [{"source_id": "a.example", "finding_id": "source-grade-a-C", "decided_on": "2027-02-07", "claims_at_rejection": "17"}]
    assert ask([], comment(APPROVE, "old"), comment(REJECT, "new")) == first
    assert ask([], comment(REJECT, "old"), comment(APPROVE, "new")) == []
    kept = [{**first[0], "claims_at_rejection": "15"}]
    assert ask(kept, comment(REJECT, "new")) == kept                      # the same answer, read again the next week
    earlier = [{**first[0], "decided_on": "2027-01-31", "claims_at_rejection": "13"}]
    assert ask(earlier, comment(REJECT, "new")) == first                  # asked again and rejected again


def test_a_rejected_rise_is_counted_from_the_record_the_person_saw_and_never_made_by_itself(job):
    """The proposal's rows are not on main when it is closed, so counting main's would ask again at once."""
    moves, _ = job()
    body = decisions.findings_block([source_record._grade_finding(source_record.Change(**moves[0]))])
    comment = {"body": f"<!-- admin-finding-decision: {REJECT}; finding: source-grade-press-example-D; sha: abc -->\nDecision.",
               "createdAt": f"{NOW}T10:00:00Z"}
    build_source_record.write_rows(job.files["RECORD"], source_record.RECORD_COLUMNS, [])
    again, report = job(today="2027-02-03", last_proposal=last(body, comment))
    assert again == [] and "source-grade-press-example-D" not in [found["id"] for found in decisions.findings(report)]
    assert [row["claims_at_rejection"] for row in rows_of(job.files["RECORD_REJECTED"])] == ["7"]


def test_the_newest_of_two_carried_answers_is_kept(job):
    old = {"source_id": "a.example", "finding_id": "source-grade-a-C", "decided_on": "2027-01-31", "claims_at_rejection": "13"}
    new = {**old, "decided_on": "2027-02-07", "claims_at_rejection": "17"}
    build_source_record.write_rows(job.files["RECORD_REJECTED"], SOURCE_RECORD_REJECTED_COLUMNS, [old])
    build_source_record.write_rows(job.folder / "branch.csv", SOURCE_RECORD_REJECTED_COLUMNS, [new])
    job(carried_rejected=(job.folder / "branch.csv").read_text())
    assert rows_of(job.files["RECORD_REJECTED"]) == [new]


def test_after_mixed_answers_a_week_asks_nothing_so_that_what_was_approved_can_be_merged(job, monkeypatch):
    """A proposal with one rejected finding cannot merge, and each week's proposal replaces the last."""
    row = {**dict.fromkeys(source_record.RECORD_COLUMNS, "x"), "constellation": "GPS", "event_date": "2026-12-01", "result": "wrong"}
    three = [{**row, "source_id": f"{name}.example"} for name in "abc"]

    def rebuild(_items, _launches, _day, _grade, _old, dismissed, _today):
        return [], [one for one in three if source_record.wrong_id(one) not in dismissed]
    monkeypatch.setattr(source_record, "rebuild", rebuild)
    _, body = job()
    a, b, c = (found["id"] for found in decisions.findings(body))
    given = (answer(APPROVE, a), answer(REJECT, b))
    _, settled = job(today="2027-02-07", last_proposal=last(body, *given))
    assert decisions.findings(settled) == [] and "Nothing new is asked this week" in settled
    assert [row["source_id"] for row in rows_of(job.files["RECORD"])] == ["a.example"]          # c was not answered: not confirmed
    rejected = job.files["RECORD_REJECTED"].read_text()
    _, still = job(today="2027-02-14", last_proposal=last(settled, *given), carried_rejected=rejected)   # not merged yet
    assert decisions.findings(still) == [] and [row["source_id"] for row in rows_of(job.files["RECORD"])] == ["a.example"]
    three.remove(three[0])                                                                       # merged: a is in the record now
    _, after = job(today="2027-02-21", last_proposal=last(still, *given, state="MERGED"), carried_rejected=rejected)
    assert [found["id"] for found in decisions.findings(after)] == [c]


def test_an_approval_on_a_proposal_that_was_closed_or_merged_is_not_used_again():
    body = decisions.findings_block([])
    for state, kept in (("OPEN", {"source-grade-a-C"}), ("CLOSED", set()), ("MERGED", set())):
        said = {"body": body, "state": state, "comments": [answer(APPROVE, "source-grade-a-C")]}
        assert build_source_record.answers(said, [], date(2027, 2, 14))[1] == kept


def test_a_change_put_to_a_person_is_remembered_through_weeks_that_do_not_list_it(job):
    """A week with an old list of launches lists no change at all."""
    main, change = {path: path.read_text() for path in job.files.values()}, "source-grade-press-example-D"
    body = source_record.report([], [], [], [], None, date(2027, 1, 31), asked={change})
    for today in ("2027-02-20", "2027-02-03"):       # the list is of 30 January: too old for the first, not for the second
        for path, text in main.items():       # that week's proposal was not merged
            path.write_text(text)
        moves, body = job(today=today, last_proposal=last(body))
        assert moves == [] and change in source_record.put_to_a_person(body)
    assert "press.example from F to D" in body


def test_all_of_more_than_three_changes_stay_a_persons_even_those_the_proposal_had_no_room_for(job, monkeypatch):
    waiting = [source_record.Change(f"s{n:02}.example", "F", "D", "reason", []) for n in range(12)]
    monkeypatch.setattr(source_record, "rebuild", lambda *_: ([], []))
    monkeypatch.setattr(source_record, "changes", lambda *_: ([], list(waiting)))
    _, report = job()
    assert len(decisions.findings(report)) == 10
    assert source_record.put_to_a_person(report) == {source_record.grade_id(one) for one in waiting}


def test_a_rise_a_person_decides_waits_for_the_open_question_about_the_same_source(job):
    """Approving both at once would merge "none confirmed wrong" together with one confirmed wrong."""
    row = rows_of(job.files["GRADES"])[0]
    build_source_record.write_rows(job.files["GRADES"], SOURCE_GRADE_COLUMNS, [{**row, "graded_by": "Team"}])
    moves, report = job()
    assert moves == [] and [found["id"] for found in decisions.findings(report)] == ["source-wrong-press-example-GPS-2026-12-01"]
    assert "press.example from F to D: waits for the answer" in report
    assert [one["reliability"] for one in rows_of(job.files["GRADES"])] == ["F"]


@pytest.mark.parametrize("today, in_tables", [("2027-02-03", "C"), ("2027-02-20", "D")])
def test_an_approved_change_is_never_displaced_by_a_new_question(job, monkeypatch, today, in_tables):
    """The second day the list of launches is too old, so no change can be worked out: nothing is asked then either."""
    build_source_record.write_rows(job.files["GRADES"], SOURCE_GRADE_COLUMNS, [
        {**rows_of(job.files["GRADES"])[0], "reliability": "D"}])
    row = {**dict.fromkeys(source_record.RECORD_COLUMNS, "x"), "source_id": "press.example", "constellation": "GPS",
           "event_date": "2026-12-01", "result": "wrong"}
    change = source_record.Change("press.example", "D", "C", "reason", [])
    monkeypatch.setattr(source_record, "rebuild", lambda *_: ([], [row]))
    monkeypatch.setattr(source_record, "changes", lambda _r, _g, list_day, _p, day, _a: (
        [], [] if source_record.too_old(list_day, day) else [change]))
    _, report = job(today=today, last_proposal=last("", answer(APPROVE, source_record.grade_id(change))))
    assert decisions.findings(report) == [] and [one["reliability"] for one in rows_of(job.files["GRADES"])] == [in_tables]


def test_an_automatic_change_a_person_closed_is_rejected_once_for_all(job):
    closed = [{"title": source_record.move_title("press.example", "F", "D"), "state": "CLOSED", "closedAt": "2027-02-01T09:00:00Z"}]
    moves, report = job(today="2027-02-03", past=json.dumps(closed))
    assert moves == [] and "source-grade-press-example-D" not in [found["id"] for found in decisions.findings(report)]
    assert [(row["finding_id"], row["decided_on"]) for row in rows_of(job.files["RECORD_REJECTED"])] == [
        ("source-grade-press-example-D", "2027-02-01")]


def test_a_proposal_always_fits_in_a_pull_request(job, monkeypatch):
    """Eight changes of seven events each, and 53 outlets new in the record, with Google News addresses."""
    row = {**dict.fromkeys(source_record.RECORD_COLUMNS, "x" * 60), "constellation": "GPS", "event_date": "2026-12-01", "result": "right",
           "event": "launch", "address": f"https://news.google.com/{'a' * 400}"}
    new = [{**row, "source_id": f"n{n:02}.example"} for n in range(120)]
    waiting = [source_record.Change(f"s{n}.example", "D", "C", "reason", [{**row, "source_id": f"s{n}.example"}] * 17) for n in range(8)]
    monkeypatch.setattr(source_record, "rebuild", lambda *_: (list(new), []))
    monkeypatch.setattr(source_record, "changes", lambda *_: ([], list(waiting)))
    _, report = job()
    asked = [found["id"] for found in decisions.findings(report)]
    assert 0 < len(asked) < 8 and len(report) <= 60_000 and f"next weeks: {8 - len(asked)}." in report
    given = [row["source_id"] for row in rows_of(job.files["GRADES"]) if row["reliability"] == "C"]
    assert len(given) == len(asked)      # only a change that is asked about is in the proposal's tables


def test_a_week_asks_no_more_questions_than_a_pull_request_can_hold(job, monkeypatch):
    """GitHub takes 65,536 characters; 53 outlets reported the launch of NVS-03."""
    row = {**dict.fromkeys(source_record.RECORD_COLUMNS, "x" * 60), "event_date": "2026-12-01", "result": "wrong"}
    many = [{**row, "source_id": f"s{n:02}.example", "address": f"https://news.google.com/{'a' * 300}{n}"} for n in range(53)]
    monkeypatch.setattr(source_record, "rebuild", lambda *_: ([], list(many)))
    _, report = job()
    asked = len(decisions.findings(report))
    assert 0 < asked < 53 and len(report) < 60_000 and f"next weeks: {53 - asked}." in report
    assert len(rows_of(job.files["RECORD"])) == asked   # approving the proposal confirms only what was asked


# ---- An automatic change

@pytest.fixture
def github(monkeypatch):
    """Git, gh and GitHub's API, noted instead of called; `state` is what the checks say, one reading at a time."""
    said, state = [], ["not run", "running", "passed"]
    answers = {"rev-parse": "sha9", "pr": "https://github.com/o/r/pull/9"}
    monkeypatch.setattr(move_source_grades, "run", lambda *command: said.append(command) or answers.get(command[1], ""))
    monkeypatch.setattr(move_source_grades, "ask", lambda method, path, token, **request: said.append((method, path, request["json"])))
    monkeypatch.setattr(move_source_grades.decisions, "tests_state", lambda token, sha: state.pop(0) if len(state) > 1 else state[0])
    monkeypatch.setattr(move_source_grades.time, "sleep", lambda _seconds: None)
    monkeypatch.setenv("GH_TOKEN", "t")
    said_state = lambda *readings: state.__setitem__(slice(None), readings)
    return said, said_state


def moved(job, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["move", "--moves", str(job.folder / "moves.json")])
    return move_source_grades.main()


def test_an_automatic_change_is_one_pull_request_merged_at_the_commit_whose_checks_passed(job, github, monkeypatch):
    job()
    said, _ = github
    assert moved(job, monkeypatch) == 0
    (row,) = rows_of(job.files["GRADES"])
    assert (row["reliability"], row["graded_by"], row["name"]) == ("D", RECORD_MOVED_BY, "Press")
    assert [one["standing"] for one in rows_of(job.files["CANDIDATES"])] == ["graded", "provisional"]
    opened = next(one for one in said if one[:3] == ("gh", "pr", "create"))
    assert "Source grade: press.example from F to D (automatic)" in opened and "decision: source grade" in opened
    assert said[-1] == ("PUT", "/pulls/9/merge", {"merge_method": "squash", "sha": "sha9"})
    assert any(one[:4] == ("gh", "workflow", "run", "tests.yml") for one in said)


def test_an_automatic_change_leaves_the_record_to_its_own_pull_request_so_that_it_can_be_reverted(job, github, monkeypatch):
    """The next weekly record adds lines beside its lines, and git then cannot take them out."""
    job()
    before = job.files["RECORD"].read_text()
    assert moved(job, monkeypatch) == 0 and job.files["RECORD"].read_text() == before


@pytest.mark.parametrize("state", ["failed", "running"])
def test_a_change_whose_checks_do_not_pass_is_not_merged_and_fails_the_run(job, github, monkeypatch, capsys, state):
    job()
    said, set_state = github
    set_state(state)
    monkeypatch.setattr(move_source_grades, "CHECKS_WAIT_SECONDS", 0)
    assert moved(job, monkeypatch) == 1
    assert not any(one[0] == "PUT" for one in said) and "stays open under Approvals" in capsys.readouterr().out


def test_a_grade_somebody_changed_meanwhile_is_left_alone(job, github, monkeypatch):
    job()
    said, _ = github
    row = {**rows_of(job.files["GRADES"])[0], "reliability": "C", "graded_by": "Team"}
    build_source_record.write_rows(job.files["GRADES"], SOURCE_GRADE_COLUMNS, [row])
    assert moved(job, monkeypatch) == 1
    assert rows_of(job.files["GRADES"]) == [row] and not any(one[:2] == ("gh", "pr") for one in said)


# ---- The workflow

def test_source_record_workflow_schedule_branch_label_and_added_files():
    workflow = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "source-record.yml").read_text()

    assert "name: Source record" in workflow
    assert jobs.schedules("source-record.yml") == {"": ["0 2 * * 0"]}
    assert "git switch -C source-record" in workflow
    assert workflow.count("select(.isCrossRepository | not)") == 2      # this repository's own branch
    assert "HTTP 404" in workflow and "ls-remote" in workflow      # any other error stops the run: no answer is lost
    assert "/permission" in workflow      # only an answer by somebody who may write to the repository counts
    assert re.search(r"^concurrency:\n  group: source-record\n", workflow, re.M)   # two runs would each open the same change
    assert '--label "decision: source grade"' in workflow
    tables = ("evidence/source_record.csv evidence/source_grades.csv evidence/source_record_rejected.csv "
              "evidence/source_candidates.csv")
    assert f"git add {tables}\n" in workflow
    assert f"git diff --quiet -- {tables};" in workflow


def test_the_jobs_time_covers_a_weeks_automatic_changes():
    from evidence.news_settings import GRADE_MOVES_PER_WEEK
    workflow = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "source-record.yml").read_text()
    minutes = int(re.search(r"timeout-minutes: (\d+)", workflow)[1])
    assert minutes * 60 >= GRADE_MOVES_PER_WEEK * move_source_grades.CHECKS_WAIT_SECONDS + 15 * 60


def test_the_list_is_only_as_new_as_the_newest_launch_it_holds(job):
    """GCAT's satcat.tsv stopped at number 69999 (11 July 2026) and its date line went on: such a list moves nothing and asks nothing."""
    for address in (build_source_record.GCAT_OBJECTS_100K_URL, build_source_record.GCAT_PAYLOADS_100K_URL):
        record(job.folder / "archive", address, "2027-01-30T00:50:00Z", 404, b"")
    moves, report = job()
    assert moves == [] and decisions.findings(report) == [] and "as of 2026-07-03" in report


def test_a_launch_in_the_file_of_newer_satellites_is_in_the_list(job):
    for address, text in ((build_source_record.GCAT_OBJECTS_100K_URL, "#JCAT\tSatcat\tLDate\tName\nS100228\t100228\t2026 Dec  1\tNVS-04\nS100300\t100300\t2027 Jan 30\tX\n"),
                          (build_source_record.GCAT_PAYLOADS_100K_URL, "#JCAT\tLDate\tProgram\nS100228\t2026 Dec  1\tIRNSS 2\nS100300\t2027 Jan 30\tY\n")):
        record(job.folder / "archive", address, "2027-01-30T00:50:00Z", 200, text.encode())
    launches, day = build_source_record.launch_list(job.folder / "archive")
    assert ("NavIC", date(2026, 12, 1), "NVS-04") in {(one.constellation, one.day, one.name) for one in launches}
    assert day == date(2027, 1, 30)


@pytest.mark.parametrize("approved", [True, False])
def test_the_report_speaks_of_a_waiting_approval_only_when_there_is_one(job, approved):
    _, report = job(today="2027-02-20", last_proposal=last("", *([answer(APPROVE, "source-grade-press-example-C")] if approved else [])))
    assert "No grade can move this week" in report and ("already approved" in report) == approved
