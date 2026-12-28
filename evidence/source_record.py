"""Each source's record, and the rule by which it moves the source's grade.

The record holds one row for each launch or status event a source reported in five years: rebuilt every week from the
archived articles, the list of launches (GCAT and our registry) and what a person confirmed as wrong. The numbers are in
news_settings.py.
"""
import csv
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from functools import cache
from math import comb
from typing import NamedTuple

from evidence import decisions
from evidence.article_claims import read_claims, shared_platform
from evidence.gcat import read_rows
from evidence.library import PROGRAMME_SYSTEM, vague_date
from evidence.library_settings import NOT_THESE
from evidence.news_settings import (CORROBORATING_GRADES, CORROBORATION_DAYS, FAILED_NAVIGATION_NAMES, GRADE_BARS,
                                    GRADE_BOUND_ERROR, GRADE_FALL_MIN_WRONG, GRADE_MOVES_FROM, GRADE_MOVES_PER_WEEK,
                                    LAUNCH_DAYS_AFTER, LAUNCH_DAYS_BEFORE, LAUNCH_LATE_DAYS, LAUNCH_LIST_AUTHOR,
                                    LAUNCH_LIST_LEAD_DAYS, LAUNCH_LIST_MAX_AGE_DAYS, PROPOSAL_MAX_CHARACTERS,
                                    PROPOSAL_NEW_EVENTS_SHOWN, RECORD_CORRECTED_BY, RECORD_GRADED_BY, RECORD_MOVED_BY,
                                    RECORD_WINDOW_DAYS, REJECTED_WAIT_CLAIMS, SAME_OUTLET, STORY_NEAR_SAME)
from evidence.news_stories import satellite_ids, words
from evidence.registry_settings import REGISTRY_SATELLITES_FILE
from evidence.registry_tables import launch_date, read_table
from evidence.settings import CANDIDATE_GRADED, RELIABILITY_GRADES, SOURCE_RECORD_FILE

RECORD_COLUMNS = ["source_id", "event", "constellation", "satellite", "event_date", "result", "address", "published_at",
                  "words", "checked_on", "evidence", "evidence_link"]
RIGHT, WRONG = "right", "wrong"
FALLS_TO = {"A": "B", "B": "C", "C": "D", "D": "E"}   # never to F: F is too little evidence, not a poor record
_ASKED = re.compile(r"^<!-- put to a person: (.*) -->$", re.M)
_MOVE_TITLE = re.compile(r"^Source grade: (\S+) from ([A-F]) to ([A-F]) \(automatic\)$")


class Launch(NamedTuple):
    constellation: str
    day: date
    name: str
    failed: bool
    source: str


class Counts(NamedTuple):
    launches: int   # different launches reported correctly
    others: int     # different status events another A or B source confirmed
    wrong: int      # different events a person confirmed wrong


class Standing(NamedTuple):
    grade: str
    by_person: bool   # set or proposed by a person: never moved by the rule alone
    graded_on: str


class Change(NamedTuple):
    source_id: str
    old: str
    new: str
    reason: str
    rows: list


def outlet(source_id):
    """The one id of an outlet that has several addresses."""
    return SAME_OUTLET.get(source_id, source_id)


def read_record(path=SOURCE_RECORD_FILE):
    """The source-record table as rows keyed by column name."""
    try:
        with open(path, newline="", encoding="utf-8") as handle:
            return [{name: (value or "") for name, value in row.items() if name} for row in csv.DictReader(handle)]
    except FileNotFoundError:
        return []


# ---- The list of launches

def newest_launch(text):
    """The day of the newest launch in one of GCAT's files, None when it holds none."""
    return max((when[0] for row in read_rows(text, ["LDate"]) if (when := vague_date(row["LDate"])) and when[1]), default=None)


def launch_list(satellites, objects_text, payloads_text, failed_text):
    """[Launch] in constellation and date order: GCAT's launches and failed launches, then our registry's that GCAT lacks.
    Two dates a day apart are one launch (time zones)."""
    ours = {row["catalogue_no"]: row["constellation"] for row in satellites if row.get("catalogue_no")}
    programmes = {row["JCAT"]: PROGRAMME_SYSTEM.get(row["Program"]) for row in read_rows(payloads_text, ["JCAT", "Program"])
                  if row["JCAT"] not in NOT_THESE}
    found = [(ours.get(row["Satcat"]) or programmes.get(row["JCAT"]), row["LDate"], row["Name"], False)
             for row in read_rows(objects_text, ["JCAT", "Satcat", "LDate", "Name"])]
    found += [(next((system for system, pattern in FAILED_NAVIGATION_NAMES.items() if re.search(pattern, row["Name"], re.I)), None),
               row["LDate"], row["Name"], True) for row in read_rows(failed_text, ["LDate", "Name"])]
    launches = {}
    for system, text, name, failed in found:
        if system and (when := vague_date(text)) and when[1]:
            launches.setdefault((system, when[0]), Launch(system, when[0], name, failed, "GCAT"))
    for row in satellites:
        if (day := launch_date(row.get("note"))) and not any((row["constellation"], day + timedelta(days=apart)) in launches
                                                             for apart in (-1, 0, 1)):
            launches[(row["constellation"], day)] = Launch(row["constellation"], day, row["note"].partition("; ")[2], False,
                                                           "our registry")
    return [launches[key] for key in sorted(launches)]


# ---- The record

def rebuild(items, launches, list_day, grade_of, old, dismissed, today):
    """(rows, doubtful): the record of the last five years from every archived article, and the launch reports to ask a
    person about.

    items are news items (evidence/news.py claim_items); list_day is the day the list of launches was made, None when it
    could not be read; old is the record as it stands, for what a person confirmed as wrong and the day each row was first
    checked; dismissed holds the ids of questions a person answered "not wrong"."""
    claims = [(outlet(item.get("source_id", "")), item, claim, _day(claim.date))
              for item in sorted(items, key=lambda item: item.get("published_at", "")) for claim in read_claims(item)
              if claim.happened and _day(claim.date) and not shared_platform(outlet(item.get("source_id", "")))]
    since, checked = today - timedelta(days=RECORD_WINDOW_DAYS), {_key(row): row["checked_on"] for row in old}
    rows, unmatched = _launch_rows([one for one in claims if one[2].event == "launch"], launches, today)
    rows += _status_rows([one for one in claims if one[2].event == "status" and one[3] >= since], grade_of, today)
    rows = [{**row, "checked_on": checked.get(_key(row), row["checked_on"])} for row in rows]
    # What a person confirmed as wrong stays, until the list has a launch near that day after all.
    rows += [row for row in old if row["result"] == WRONG and not _near(launches, row["constellation"], _day(row["event_date"]))]
    rows = [row for row in rows if row["event_date"] >= since.isoformat()]   # an older event counts for nothing

    known = [(row["source_id"], row["constellation"], _day(row["event_date"])) for row in rows if row["result"] == WRONG]
    doubtful = []
    for source_id, item, claim, day in unmatched:
        near = any(source == source_id and system == claim.constellation and abs((day - other).days) <= LAUNCH_LATE_DAYS
                   for source, system, other in known)
        if near or any(went_up <= day + timedelta(days=LAUNCH_DAYS_BEFORE) for went_up in _named_launches(claim)):
            continue
        if day < since or not list_day or list_day < day + timedelta(days=LAUNCH_LIST_LEAD_DAYS):
            continue
        known.append((source_id, claim.constellation, day))   # its other articles about it are the same question
        row = _row(source_id, item, claim, day, claim.satellite, WRONG, today,
                   f"No {claim.constellation} launch near {day} in the list of launches of {list_day}.")
        if not answered_before(row, dismissed):
            doubtful.append(row)
    return sorted(rows, key=_key), doubtful


def _near_same(one, other):
    """Whether two headlines, as sets of words, are nearly the same: one was then copied from the other."""
    return len(one & other) >= STORY_NEAR_SAME * len(one | other)


def _near(launches, constellation, day):
    """The launches of that constellation a report of that day can be about, in date order."""
    return [one for one in launches if one.constellation == constellation
            and -LAUNCH_DAYS_BEFORE <= (day - one.day).days <= LAUNCH_LATE_DAYS]


def _launch_rows(claims, launches, today):
    """(one row for each launch each source reported, the reports with no launch near them)."""
    rows, unmatched, told = {}, [], defaultdict(list)
    for source_id, item, claim, day in claims:
        near = _near(launches, claim.constellation, day)
        if not near and source_id not in LAUNCH_LIST_AUTHOR:
            unmatched.append((source_id, item, claim, day))
        named = _named_launches(claim)
        near = [one for one in near if (day - one.day).days <= LAUNCH_DAYS_AFTER
                and (not named or any(abs((went_up - one.day).days) <= 1 for went_up in named))]
        if not near:
            continue
        # The newest launch already made; one of the next day (time zones) only when there is none.
        launch = ([one for one in near if one.day <= day] or near)[-1]
        said = words(item.get("title", ""))
        copied = any(other != source_id and _near_same(said, theirs) for other, theirs in told[launch])
        told[launch].append((source_id, said))
        if not copied and source_id not in LAUNCH_LIST_AUTHOR:   # his reports are not checked against his own list
            rows.setdefault((source_id, launch), _row(
                source_id, item, claim, launch.day, launch.name, RIGHT, today,
                f"{launch.source}: {launch.constellation} launch on {launch.day}{', which failed' if launch.failed else ''}."))
    return list(rows.values()), unmatched


def _named_launches(claim):
    """The days the satellites that a claim says were launched went up, by our registry."""
    return [_launch_days()[name] for name in words(claim.words) if name in _launch_days()]


@cache
def _launch_days():
    """{a satellite's ID, as words() gives it: the day our registry says it was launched}"""
    return {name: day for row in read_table(REGISTRY_SATELLITES_FILE) if (day := launch_date(row.get("note")))
            for name in words(row["note"]) & satellite_ids()}


def _status_rows(claims, grade_of, today):
    """One row for each satellite whose status a source reported and another A or B source then reported too."""
    rows = {}
    for source_id, item, claim, day in claims:
        for other, confirming, theirs, later in claims if claim.satellite else ():
            if (other != source_id and theirs[:2] == claim[:2] and 0 <= (later - day).days <= CORROBORATION_DAYS
                    and grade_of(other) in CORROBORATING_GRADES
                    and not _near_same(words(confirming["title"]), words(item["title"]))):
                rows.setdefault((source_id, claim[:2]), {
                    **_row(source_id, item, claim, day, claim.satellite, RIGHT, today, f"{other} reported it too, on {later}."),
                    "evidence_link": confirming.get("address", "")})
                break
    return list(rows.values())


def _row(source_id, item, claim, day, satellite, result, today, evidence):
    return {"source_id": source_id, "event": claim.event, "constellation": claim.constellation, "satellite": satellite,
            "event_date": day.isoformat(), "result": result, "address": item.get("address", ""),
            "published_at": item.get("published_at", ""), "words": claim.words, "checked_on": today.isoformat(),
            "evidence": evidence, "evidence_link": ""}


def _key(row):
    return row["source_id"], row["event_date"], row["event"], row["constellation"], row["satellite"], row["result"]


def _day(text):
    try:
        return date.fromisoformat((text or "")[:10])
    except ValueError:
        return None


# ---- How sure the record is

def lower_bound(right, total):
    """The one-sided 99% lower bound (Clopper-Pearson) on the share of a source's reports that are right, from `right` of
    `total`: the share at which this many right would happen by chance one time in a hundred."""
    if not right:
        return 0.0
    low, high = 0.0, 1.0
    for _ in range(60):
        middle = (low + high) / 2
        chance = sum(comb(total, k) * middle**k * (1 - middle)**(total - k) for k in range(right, total + 1))
        low, high = (middle, high) if chance < GRADE_BOUND_ERROR else (low, middle)
    return low


@cache
def needed(bar, wrong=0):
    """The fewest events a record needs, `wrong` of them wrong, for its lower bound to reach `bar`."""
    total = wrong + 1
    while lower_bound(total - wrong, total) < bar:
        total += 1
    return total


def counts(rows, today):
    """One source's record in the last five years: only what the record says today, whoever wrote it."""
    since = (today - timedelta(days=RECORD_WINDOW_DAYS)).isoformat()
    found = Counter("wrong" if row.get("result") == WRONG else row.get("event") for row in rows if row.get("event_date", "") >= since)
    return Counts(found["launch"], found["status"], found["wrong"])


def record_words(count, grade=""):
    """What a source's record says, in words a reader can check against the table."""
    parts = [f"{'1 launch' if count.launches == 1 else f'{count.launches} different launches'} in five years reported correctly"]
    if count.others:
        parts.append(f"{count.others} status report{'' if count.others == 1 else 's'} that another source reported too")
    parts.append(f"{count.wrong or 'none'} confirmed wrong")
    few = needed(GRADE_BARS["D"], count.wrong) if grade == "F" else 0
    return ", ".join(parts) + (f"; judging it needs {few}" if count.launches + count.wrong < few else "")


# ---- The rule

def standings(grade_rows, candidate_rows=()):
    """{source id: Standing}: the grades given, then the grades proposed for sources not graded yet. A proposed grade waits
    for the team, so the rule does not move it by itself either. An outlet graded only under another of its addresses has
    that grade; of two, the one a person gave."""
    found = {row["source_id"]: Standing(row["proposed_grade"], True, "") for row in candidate_rows if row.get("proposed_grade")}
    given = {row["source_id"]: Standing(row["reliability"], row["graded_by"] not in (
        RECORD_GRADED_BY, RECORD_CORRECTED_BY, RECORD_MOVED_BY), row["graded_on"]) for row in grade_rows}
    for source_id, standing in sorted(given.items(), key=lambda one: not one[1].by_person):
        given.setdefault(outlet(source_id), standing)
    return found | given


def reporting_only(today):
    """Whether the weekly job still only says what it would change."""
    return today < GRADE_MOVES_FROM


def too_old(list_day, today):
    """Whether the list of launches is too old, or could not be read, for any grade to move."""
    return not list_day or today - list_day > timedelta(days=LAUNCH_LIST_MAX_AGE_DAYS)


def changes(record, grades, list_day, past, today, asked=()):
    """(automatic, for a person): [Change] each. past lists the automatic changes' pull requests so far: title, closedAt and
    state, as GitHub gives them. asked holds the ids of the changes put to a person already: those stay a person's."""
    if too_old(list_day, today):
        return [], []
    by_source = defaultdict(list)
    for row in record:
        by_source[row["source_id"]].append(row)
    waiting, last, this_week = _past(past, today)
    automatic, person = [], []
    for source_id, rows in sorted(by_source.items()):
        standing = grades.get(source_id, Standing("F", False, ""))
        # Toward a fall a wrong claim counts from the run after the one that wrote it, so no run can count it for two falls.
        settled = [row for row in rows if row["result"] == RIGHT or row["checked_on"] < today.isoformat()]
        if fall := _fall(standing, settled, today):
            rows = settled
        new = fall or _rise(standing, rows, today)
        if source_id in waiting or not new:
            continue
        gave, finished = last.get(source_id, (standing.grade, ""))
        undone = gave != standing.grade and standing.graded_on < finished   # not a grade decided since
        change = Change(source_id, standing.grade, new, _reason(counts(rows, today), standing.grade, new, today), rows)
        by_a_person = new == "C" and not fall or standing.by_person or undone or grade_id(change) in asked
        (person if by_a_person else automatic).append(change)
    if len(automatic) + this_week > GRADE_MOVES_PER_WEEK:
        automatic, person = [], sorted(person + automatic)
    return automatic, person


def _fall(standing, rows, today):
    """The grade below, or None. Too little evidence lowers nothing."""
    count, grade = counts(rows, today), standing.grade
    right = count.launches + count.others
    one_more = any(row["result"] == WRONG and row["checked_on"] >= standing.graded_on for row in rows)   # since the last change
    if (grade in FALLS_TO and count.wrong >= GRADE_FALL_MIN_WRONG and one_more
            and lower_bound(right, right + count.wrong) < GRADE_BARS[grade]):
        return FALLS_TO[grade]
    return None


def _rise(standing, rows, today):
    """The grade above that the record reaches, or None. C is only proposed: a person decides it."""
    count = counts(rows, today)
    right = count.launches + count.others
    if standing.grade in "EF" and lower_bound(count.launches, count.launches + count.wrong) >= GRADE_BARS["D"]:
        return "D"
    if standing.grade == "D" and count.others and lower_bound(right, right + count.wrong) >= GRADE_BARS["C"]:
        return "C"
    return None


def _past(past, today):
    """(sources with a change still open, {source: (the grade its newest finished change gave, None if a person closed it,
    the day it finished)}, changes merged this week). Last Sunday's are seven days old and do not count."""
    waiting, last, this_week = set(), {}, 0
    for one in sorted(past, key=lambda one: one.get("closedAt") or ""):
        if not (said := _MOVE_TITLE.match(one.get("title", ""))):
            continue
        if not (closed := _day(one.get("closedAt"))):
            waiting.add(said[1])
            continue
        merged = one.get("state") == "MERGED"
        last[said[1]] = (said[3] if merged else None, closed.isoformat())
        this_week += merged and closed > today - timedelta(days=7)
    return waiting, last, this_week


def _reason(count, old, new, today):
    """Why, and the day it was counted: the record goes on growing, and both are shown together."""
    right = count.launches if new == "D" and old in "EF" else count.launches + count.others
    bound = lower_bound(right, right + count.wrong)
    if new == FALLS_TO.get(old):
        return (f"{record_words(count)}: too many to say that its reports are right at least {GRADE_BARS[old]:.0%} of the time "
                f"(one-sided 99% lower bound {bound:.2f}), counted on {today.day} {today:%B %Y}")
    share = "half the time" if new == "D" else f"{GRADE_BARS[new]:.0%} of the time"
    return (f"{record_words(count)}: enough to say that its {'launch ' if new == 'D' else ''}reports are right at least {share} "
            f"(one-sided 99% lower bound {bound:.2f}), counted on {today.day} {today:%B %Y}")


def regraded(grade_rows, moves, names, graded_by, today):
    """source_grades rows with each Change written in; a source graded for the first time goes at the end."""
    given = {row["source_id"]: row.get("name") for row in grade_rows}
    new = {one.source_id: {"source_id": one.source_id, "name": given.get(one.source_id) or names.get(one.source_id, one.source_id),
                           "reliability": one.new, "graded_by": graded_by, "graded_on": today.isoformat(), "reason": one.reason}
           for one in moves}
    return [new.get(row["source_id"], row) for row in grade_rows] + [row for name, row in new.items() if name not in given]


def graded_standings(candidate_rows, grade_rows):
    """source_candidates rows, every source that source_grades grades now standing as graded."""
    graded = {row.get("source_id", "") for row in grade_rows}
    return [{**row, "standing": CANDIDATE_GRADED} if row.get("source_id", "") in graded else row for row in candidate_rows]


def still_open(person, rejected_rows):
    """The changes for a person, less those rejected until REJECTED_WAIT_CLAIMS more events are in the source's record."""
    needs = {row["finding_id"]: int(row["claims_at_rejection"] or 0) + REJECTED_WAIT_CLAIMS for row in rejected_rows}
    return [one for one in person if len(one.rows) >= needs.get(grade_id(one), 0)]


# ---- What is written on a pull request

def _slug(text):
    return re.sub(r"[^A-Za-z0-9_-]+", "-", text).strip("-")


def wrong_id(row):
    return f"source-wrong-{_slug(row['source_id'])}-{_slug(row['constellation'])}-{row['event_date']}"


def _same_question(row, dismissed_id):
    """Whether a person already answered about this launch. An older article found later moves the question's first day."""
    day = _day(dismissed_id[-10:])
    return (dismissed_id[:-10] == wrong_id(row)[:-10] and day is not None
            and abs((_day(row["event_date"]) - day).days) <= LAUNCH_LATE_DAYS)


def answered_before(row, ids):
    """Whether one of these answers is about this report of a launch."""
    return any(_same_question(row, one) for one in ids)


def is_fall(change):
    return change.new == FALLS_TO.get(change.old)


def grade_id(change):
    return f"source-grade-{_slug(change.source_id)}-{change.new}"


def closed_changes(past):
    """{finding id: (its source, the day)} of the automatic changes a person closed without merging: closing is a no."""
    found = [(_MOVE_TITLE.match(one.get("title", "")), one) for one in past if one.get("state") == "CLOSED"]
    return {f"source-grade-{_slug(said[1])}-{said[3]}": (said[1], one["closedAt"][:10])
            for said, one in sorted((pair for pair in found if pair[0]), key=lambda pair: pair[1]["closedAt"])}


def move_title(source_id, old, new):
    return f"Source grade: {source_id} from {old} to {new} (automatic)"


def _grade_finding(change):
    return {"id": grade_id(change), "category": "Source grade", "statement": f"{change.source_id} from {change.old} to {change.new}: {change.reason}.",
            "detail": f"{change.new} means: {RELIABILITY_GRADES[change.new]}.",
            "sources": [{"source": change.source_id, "line": f"{row['event_date']} {row['constellation']} {row['satellite']}: {row['result']}",
                         "grade": change.old, "link": row["address"]} for row in change.rows], "measured": []}


def _wrong_finding(row):
    return {"id": wrong_id(row), "category": "Source grade",
            "statement": f"Did {row['source_id']} report a {row['constellation']} launch that did not happen? It said: “{row['words']}”.",
            "detail": f"{row['evidence']} Approve if the report is wrong. Reject if it is right, late, or not about a finished "
                      "launch. Three confirmed wrong can lower the source's grade.",
            "sources": [{"source": row["source_id"], "line": f"published {row['published_at'][:10]}", "grade": "-", "link": row["address"]}],
            "measured": []}


def _event_lines(rows, result=""):
    return [f"- {row['event_date']} {row['constellation']}{' ' * bool(row['satellite'])}{row['satellite']}: {result or row['result']}. “{row['words']}” ({row['address']}). "
            f"{row['evidence']}" for row in rows]


def move_body(change):
    """The pull request of one automatic change: every event counted, and how to undo it. Where the articles' addresses and
    words would make it longer than GitHub takes, they are left to the record."""
    events, finding = _event_lines(change.rows), _grade_finding(change)
    if len("".join(events)) + len(decisions.findings_block([finding])) > PROPOSAL_MAX_CHARACTERS - 2_000:
        events = [f"- {one['line']}" for one in finding["sources"]] + ["", "Each article's address is in evidence/source_record.csv."]
        finding["sources"] = []
    return "\n".join([
        f"{change.source_id} goes from grade {change.old} to {change.new}: {change.reason}.", "",
        "The weekly job made this change by the rule in evidence/source_record.py and merges it once all required checks pass.",
        "To undo it, press Revert on this page and merge that. This source's grade then waits for a person. If GitHub cannot "
        "revert it because a line beside it changed later, set the grade on the console's Sources page: a grade a person set "
        "does not move by itself.", "",
        "Every event counted:", *events, "", decisions.findings_block([finding])]) + "\n"


def put_to_a_person(body):
    """The ids of every change a proposal's text says was put to a person, that week or before."""
    said = _ASKED.search(body or "")
    return {found["id"] for found in decisions.findings(body)} | set(said[1].split() if said else ())


def report(added, doubtful, automatic, person, list_day, today, later=0, asked=(), answered=(), held=(), waiting=False):
    """The weekly report: also the body of the record's own pull request, with one finding for each thing a person decides.
    later is how many more questions wait for the next weeks; asked the ids of the changes put to a person so far, kept in the
    text for the next run; answered what a person approved that is not merged yet: it is in the proposal and not asked again; held
    the rises that wait for an answer about one of the source's reports; waiting whether something approved is not merged yet."""
    quiet = reporting_only(today)
    moves = lambda group: [f"- {one.source_id} from {one.old} to {one.new}: {one.reason}." for one in group] or ["- none"]
    findings = [] if quiet else [_grade_finding(one) for one in person] + [_wrong_finding(row) for row in doubtful]
    return "\n".join([
        "# Source grades from the record of launches and status reports", "",
        (f"Report only until {GRADE_MOVES_FROM}: no grade is changed and no question is asked." if quiet else
         "Each automatic change has its own pull request. What waits for a person is under Approvals."), "",
        f"List of launches: {f'as of {list_day}' if list_day else 'could not be read'}."
        + " No grade can move this week." * too_old(list_day, today)
        + " A change already approved waits here for a newer list: leave this open." * (waiting and too_old(list_day, today)),
        *(["What was approved is in this pull request. Nothing new is asked this week, so that it can be merged: approve it.", ""]
          if answered else []),
        f"New in the record: {len(added)}.", *_event_lines(added[:PROPOSAL_NEW_EVENTS_SHOWN]),
        *([f"- {len(added) - PROPOSAL_NEW_EVENTS_SHOWN} more, in evidence/source_record.csv"]
          if len(added) > PROPOSAL_NEW_EVENTS_SHOWN else []), "",
        "## Changes the rule would make by itself" if quiet else "## Automatic changes not made yet", *moves(automatic), "",
        "## Changes for a person", *moves(person), *(f"- approved: {one}" for one in answered),
        *(f"- {one.source_id} from {one.old} to {one.new}: waits for the answer about its report below." for one in held), "",
        "## Reports of a launch the list does not have", *(_event_lines(doubtful, "not in the list") or ["- none"]),
        *(["", f"Questions left for the next weeks: {later}."] if later else []), "",
        *([f"<!-- put to a person: {' '.join(sorted(asked))} -->"] if asked and not quiet else []),
        decisions.findings_block(findings)]) + "\n"
