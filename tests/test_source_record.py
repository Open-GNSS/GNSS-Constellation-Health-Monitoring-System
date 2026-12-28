"""The rule by which a source's record moves its grade (evidence/source_record.py), one test for each line of it."""
from datetime import date, timedelta
from fractions import Fraction
from math import comb

import pytest

from evidence import decisions, source_record as record
from evidence.confidence import read_source_grades
from evidence.news_settings import (GRADE_MOVES_FROM, GRADE_MOVES_PER_WEEK, PROPOSAL_MAX_CHARACTERS, RECORD_CORRECTED_BY, RECORD_GRADED_BY,
                                    RECORD_MOVED_BY, RECORD_WINDOW_DAYS)

TODAY = date(2027, 6, 6)
LIST_DAY = date(2027, 6, 5)
NVS = record.Launch("NavIC", date(2026, 10, 30), "NVS-03", False, "GCAT")


def article(source="alpha.example", title="ISRO successfully launches NVS-03 satellite", day="2026-10-30T12:00:00Z",
            systems=("NavIC",), category="launch", at=None):
    return {"source_id": source, "address": at or f"https://{source}/{abs(hash((title, day)))}", "title": title,
            "published_at": day, "constellations": list(systems), "category": category, "summary": ""}


def built(items, launches=(NVS,), old=(), dismissed=(), grade_of=lambda _source: "", list_day=LIST_DAY):
    return record.rebuild(items, list(launches), list_day, grade_of, list(old), set(dismissed), TODAY)


def rows(right=0, wrong=0, others=0, source="alpha.example", wrong_on="2027-05-01"):
    """A record: launches reported correctly, claims a person confirmed wrong, and corroborated status reports."""
    def row(n, event, result, checked="2027-05-01"):
        day = (TODAY - timedelta(days=20 * n + 30)).isoformat()
        return {"source_id": source, "event": event, "constellation": "GPS", "satellite": f"GPS {n}", "event_date": day,
                "result": result, "address": f"https://{source}/{result}/{n}", "published_at": day, "words": "launches",
                "checked_on": checked, "evidence": "e", "evidence_link": ""}
    return ([row(n, "launch", record.RIGHT) for n in range(right)] + [row(n, "launch", record.WRONG, wrong_on) for n in range(wrong)]
            + [row(n, "status", record.RIGHT) for n in range(others)])


def moved(grade, record_rows, by_person=False, graded_on="2027-01-31", source="alpha.example", past=(), list_day=LIST_DAY,
          today=TODAY):
    """(automatic, for a person) as {source: (from, to)}."""
    automatic, person = record.changes(record_rows, {source: record.Standing(grade, by_person, graded_on)}, list_day, past, today)
    return [{one.source_id: (one.old, one.new) for one in group} for group in (automatic, person)]


# ---- Counting

def test_one_launch_counts_once_however_many_articles_report_it():
    found, _ = built([article(day=f"2026-10-30T{hour:02}:00:00Z") for hour in range(8, 14)])
    assert [(row["source_id"], row["event_date"], row["satellite"], row["result"]) for row in found] == [
        ("alpha.example", "2026-10-30", "NVS-03", record.RIGHT)]


def test_a_report_of_a_launch_still_to_come_does_not_count():
    assert built([article(title="ISRO to launch NVS-03 satellite today")]) == ([], [])


@pytest.mark.parametrize("day, counts", [("2026-10-29", True), ("2026-11-09", True), ("2026-10-28", False), ("2026-11-10", False)])
def test_a_report_counts_from_the_day_before_the_launch_to_ten_days_after(day, counts):
    """The day before, for time zones only."""
    assert bool(built([article(day=f"{day}T12:00:00Z")])[0]) is counts


def test_a_headline_nearly_the_same_as_another_outlets_earlier_one_gives_no_credit():
    first = article("alpha.example", "ISRO successfully launches NVS-03 navigation satellite", "2026-10-30T10:00:00Z")
    copy = article("beta.example", "ISRO successfully launches NVS-03 navigation satellite", "2026-10-30T11:00:00Z")
    own = article("gamma.example", "NVS-03 satellite lifted off from Sriharikota at dawn aboard GSLV-F18", "2026-10-30T12:00:00Z")
    assert [row["source_id"] for row in built([copy, own, first])[0]] == ["alpha.example", "gamma.example"]


def test_the_same_outlet_under_another_address_is_one_source():
    found, _ = built([article("x.com/GPSWorld"), article("gpsworld.com", day="2026-10-30T14:00:00Z")])
    assert [row["source_id"] for row in found] == ["gpsworld.com"]


def test_a_beidou_launch_is_matched_though_the_page_calls_the_constellation_beidou_3():
    """0 of 38 BeiDou launch claims could hold before: the page says BeiDou-3, the launch list BeiDou."""
    launch = record.Launch("BeiDou", date(2026, 9, 1), "BDS-3 M29", False, "GCAT")
    found, _ = built([article(title="China launches BeiDou satellite", day="2026-09-01T09:00:00Z", systems=["BeiDou-3"])], [launch])
    assert [row["constellation"] for row in found] == ["BeiDou"]


def test_a_status_report_counts_only_when_another_a_or_b_source_says_it_of_the_same_satellite():
    def status(source, satellite, day):
        return article(source, f"{source}: {satellite} suffers an outage", f"{day}T09:00:00Z",
                       category="satellite status and outages")
    grade_of = {"official.example": "A", "press.example": "C"}.get
    asked = status("alpha.example", "NVS-03", "2027-03-01")
    assert [row["source_id"] for row in built([asked, status("official.example", "NVS-03", "2027-03-05")], grade_of=grade_of)[0]] == ["alpha.example"]
    for other in (status("official.example", "NVS-01", "2027-03-05"), status("press.example", "NVS-03", "2027-03-05"),
                  status("official.example", "NVS-03", "2027-05-05")):
        assert built([asked, other], grade_of=grade_of)[0] == []


# ---- The launch list

OBJECTS = "#JCAT\tSatcat\tLDate\tName\n# Updated 2026 Dec 27 0900\nS1\t60001\t2026 Oct 30 0110\tNVS-03\nS2\t60002\t2026 Aug 10\tQZS-7\n"
PAYLOADS = "#JCAT\tProgram\nS1\tIRNSS 2\nS2\tQZSS\n"
FAILED = "#JCAT\tLDate\tName\nF1\t2010 Dec  5\tGlonass-M No. 39\nF2\t2020 Jan  1\tSomething else\n"


def test_the_launch_list_joins_gcats_launches_its_failed_launches_and_our_registry():
    registry = [{"constellation": "NavIC", "catalogue_no": "60001", "note": "Launched 2026-10-31; NVS-03"},   # a day apart: one launch
                {"constellation": "GPS", "catalogue_no": "60003", "note": "Launched 2026-11-20; GPS III SV09"}]
    found = record.launch_list(registry, OBJECTS, PAYLOADS, FAILED)
    assert [(one.constellation, one.day.isoformat(), one.failed) for one in found] == [
        ("GLONASS", "2010-12-05", True), ("GPS", "2026-11-20", False), ("NavIC", "2026-10-30", False), ("QZSS", "2026-08-10", False)]


# ---- How sure the record is

def _exact_tail(right, total, share):
    p = Fraction(share).limit_denominator(1000)
    return sum(comb(total, k) * p**k * (1 - p)**(total - k) for k in range(right, total + 1))


@pytest.mark.parametrize("bar, wrong, needed", [(0.50, 0, 7), (0.50, 1, 11), (0.75, 0, 17), (0.75, 1, 24)])
def test_launches_needed_are_the_fewest_whose_one_sided_99_percent_lower_bound_reaches_the_bar(bar, wrong, needed):
    """Checked against the binomial sum itself, in exact fractions."""
    assert record.needed(bar, wrong) == needed
    assert _exact_tail(needed - wrong, needed, bar) <= Fraction(1, 100) < _exact_tail(needed - 1 - wrong, needed - 1, bar)


def test_the_bound_itself():
    assert record.lower_bound(7, 7) == pytest.approx(0.01 ** (1 / 7), abs=1e-9)
    assert record.lower_bound(0, 3) == 0 and record.lower_bound(0, 0) == 0


# ---- Rises

def test_seven_launches_raise_f_to_d_by_themselves_and_six_do_not():
    assert moved("F", rows(6)) == [{}, {}]
    assert moved("F", rows(7)) == [{"alpha.example": ("F", "D")}, {}]


def test_with_one_confirmed_wrong_it_takes_eleven():
    assert moved("F", rows(9, 1)) == [{}, {}]
    assert moved("F", rows(10, 1)) == [{"alpha.example": ("F", "D")}, {}]


def test_status_reports_do_not_replace_launches_for_d():
    assert moved("F", rows(5, others=5)) == [{}, {}]


def test_c_needs_seventeen_not_launches_alone_and_a_person():
    assert moved("D", rows(30)) == [{}, {}]
    assert moved("D", rows(15, others=1)) == [{}, {}]
    assert moved("D", rows(16, others=1)) == [{}, {"alpha.example": ("D", "C")}]


@pytest.mark.parametrize("grade", ["C", "B", "A"])
def test_nothing_rises_to_b_or_a_from_the_record(grade):
    assert moved(grade, rows(300, others=50)) == [{}, {}]


def test_only_the_last_five_years_count():
    old = rows(7)
    for row in old[:1]:
        row["event_date"] = (TODAY - timedelta(days=RECORD_WINDOW_DAYS + 1)).isoformat()
    assert moved("F", old) == [{}, {}]


# ---- Wrong claims and falls

def test_a_reported_launch_the_list_does_not_have_is_asked_about_never_counted_wrong_by_itself():
    found, doubtful = built([article(title="ISRO launches NVS-04 satellite", day="2027-03-01T09:00:00Z")])
    assert found == [] and [(row["result"], row["event_date"]) for row in doubtful] == [(record.WRONG, "2027-03-01")]


@pytest.mark.parametrize("list_day, asked", [(date(2027, 3, 14), 0), (date(2027, 3, 15), 1), (None, 0)])
def test_a_missing_launch_is_asked_about_only_once_the_list_is_fourteen_days_newer(list_day, asked):
    assert len(built([article(title="ISRO launches NVS-04 satellite", day="2027-03-01T09:00:00Z")], list_day=list_day)[1]) == asked


def test_a_late_report_of_a_real_launch_is_neither_right_nor_asked_about():
    assert built([article(day="2026-11-25T09:00:00Z")]) == ([], [])


def test_a_report_that_names_a_satellite_launched_earlier_is_not_a_report_of_this_launch():
    """NVS-01 was launched in May 2023."""
    assert built([article(title="ISRO launches NVS-01 satellite")]) == ([], [])
    compares = article(title="ISRO launches third next-gen NavIC satellite after NVS-02 setback")   # ThePrint, 30 Oct 2026
    assert [row["satellite"] for row in built([compares])[0]] == ["NVS-03"]
    third = record.Launch("QZSS", date(2017, 8, 19), "Michibiki-3", False, "GCAT")
    both = {"title": "QZS-2 signal analysis, QZS-3 launched", "systems": ("QZSS",)}   # GPS World, August 2017
    assert len(record.rebuild([article(day="2017-08-21T09:00:00Z", **both)], [third], None, lambda _source: "", [], set(),
                              date(2017, 9, 30))[0]) == 1


@pytest.mark.parametrize("title", ["ISRO launched satellite NVS-01", "NVS-01: ISRO launched the satellite"])
def test_the_satellite_a_headline_names_decides_the_launch_wherever_it_stands(title):
    """It stands outside the words "launched satellite", and it went up on 29 May 2023, not with NVS-03."""
    assert built([article(title=title)]) == ([], [])


@pytest.mark.parametrize("title", ["Japan successfully launches QZS-7 satellite", "QZS-7: Japan launched the satellite",
                                   "Japan launches H3 rocket carrying the QZS-7 satellite", "Japan Launches H3 Rocket Carrying QZS-7 Satellite"])
def test_a_report_that_names_a_satellite_launched_later_is_not_a_report_of_this_launch(title):
    """QZS-6 went up on 2 February 2025, QZS-7 on 10 August 2026. The list has a launch near that day, so it is no question
    either: only a report with no launch near it can be wrong."""
    sixth = record.Launch("QZSS", date(2025, 2, 2), "QZS-6", False, "GCAT")
    assert built([article(title=title, day="2025-02-03T09:00:00Z", systems=("QZSS",))], [sixth]) == ([], [])
    assert len(built([article(title=title.replace("7", "6"), day="2025-02-03T09:00:00Z", systems=("QZSS",))], [sixth])[0]) == 1


@pytest.mark.parametrize("system, name", [("NavIC", "NVS-04"), ("NavIC", "IRNSS-R1K"), ("QZSS", "QZS-5"), ("QZSS", "Michibiki-5"),
                                          ("Galileo", "GalileoSat-40"), ("BeiDou", "Beidou-3 M30"), ("GPS", "GPS III SV11"),
                                          ("GPS", "Navstar 7"), ("GLONASS", "Glonass-M 739")])
def test_a_failed_launch_of_any_constellation_is_in_the_list(system, name):
    failed = f"#LDate\tName\n2027 Mar  1\t{name}\n2027 Mar  2\tStarlink 9\n"
    assert [(one.constellation, one.name, one.failed) for one in record.launch_list([], "#JCAT\tSatcat\tLDate\tName\n", "#JCAT\tProgram\n", failed)] == [
        (system, name, True)]


def test_a_status_headline_nearly_the_same_as_the_other_outlets_confirms_nothing():
    status = {"category": "satellite status and outages"}
    pair = [article(title="IRNSS-1F last atomic clock fails, NavIC loses satellite", day="2027-03-01T09:00:00Z", **status),
            article("beta.example", "IRNSS-1F last atomic clock fails, NavIC loses a satellite", "2027-03-02T09:00:00Z", **status)]
    assert built(pair, grade_of=lambda _source: "B")[0] == []


def test_several_articles_about_one_missing_launch_are_one_question():
    assert len(built([article(title="ISRO launches NVS-04 satellite", day=f"2027-03-0{n}T09:00:00Z") for n in (1, 2, 3)])[1]) == 1


def test_a_claim_a_person_said_is_not_wrong_is_not_asked_about_again():
    asked = [article(title="ISRO launches NVS-04 satellite", day="2027-03-01T09:00:00Z")]
    question = record.wrong_id(built(asked)[1][0])
    assert built(asked, dismissed=[question])[1] == []


def test_an_earlier_article_about_a_dismissed_question_does_not_ask_it_again():
    asked = [article(title="ISRO launches NVS-04 satellite", day="2027-03-02T09:00:00Z")]
    question = record.wrong_id(built(asked)[1][0])
    earlier = article(title="ISRO launches NVS-04 satellite", day="2027-03-01T09:00:00Z")
    assert built([earlier, *asked], dismissed=[question])[1] == []
    assert len(built([article(title="ISRO launches NVS-04 satellite", day="2027-05-01T09:00:00Z")], dismissed=[question])[1]) == 1


def test_a_status_report_older_than_five_years_does_not_hide_a_newer_one():
    def pair(year):
        return [article(title="IRNSS-1F clock fails", category="satellite status and outages", day=f"{year}-03-01T09:00:00Z"),
                article("beta.example", "NavIC loses the last clock of IRNSS-1F", f"{year}-03-02T09:00:00Z",
                        category="satellite status and outages")]
    found, _ = built(pair(2020) + pair(2026), grade_of=lambda source: "B" if source == "beta.example" else "")
    assert [row["event_date"] for row in found if row["source_id"] == "alpha.example"] == ["2026-03-01"]


def test_a_confirmed_wrong_report_goes_once_the_list_has_the_launch_even_when_its_headline_was_a_copy():
    title = "ISRO launches NVS-04 satellite"
    both = [article(title=title, day="2027-03-01T09:00:00Z"), article("beta.example", title, "2027-03-01T10:00:00Z")]
    _, asked = built(both)
    assert len(asked) == 2
    found, _ = built(both, launches=[record.Launch("NavIC", date(2027, 3, 1), "NVS-04", False, "GCAT")], old=asked)
    assert [(row["source_id"], row["result"]) for row in found] == [("alpha.example", record.RIGHT)]


@pytest.mark.parametrize("source", ["planet4589.org", "x.com/planet4589"])
def test_the_author_of_the_list_of_launches_is_not_checked_against_it(source):
    assert built([article(source)]) == ([], [])


def test_a_word_for_word_copy_of_the_lists_author_gives_no_credit():
    assert built([article("x.com/planet4589"), article(day="2026-10-30T15:00:00Z")]) == ([], [])


@pytest.mark.parametrize("platform", ["instagram.com", "finance.yahoo.com", "m.facebook.com", "in.linkedin.com"])
def test_posts_on_a_shared_platform_are_no_record_of_one_source(platform):
    """Seven publishers' posts would otherwise add up to one grade for instagram.com."""
    assert built([article(platform)]) == ([], [])


def test_a_late_report_of_a_satellite_that_did_go_up_is_not_asked_about():
    """ptinews.com, 20 December 2026: seven weeks after the launch."""
    assert built([article(title="GSLV rocket successfully places NVS-03", day="2026-12-20T09:00:00Z")]) == ([], [])


@pytest.mark.parametrize("title, day", [
    ("ISRO successfully launches NVS-03 satellite", "2026-09-20"),   # forty days before it went up
    ("ISRO launches satellite to replace IRNSS-1A", "2026-07-20")])
def test_a_report_of_a_launch_that_had_not_happened_is_asked_about_whatever_satellite_it_names(title, day):
    found, doubtful = built([article(title=title, day=f"{day}T09:00:00Z")])
    assert found == [] and [row["event_date"] for row in doubtful] == [day]


def test_a_follow_up_the_day_before_the_next_launch_is_about_the_one_already_made():
    two = [record.Launch("GLONASS", date(2026, 8, 24), "A", False, "GCAT"), record.Launch("GLONASS", date(2026, 9, 2), "B", False, "GCAT")]
    told = [article(title="Russia launches GLONASS satellite", systems=("GLONASS",), day="2026-08-25T09:00:00Z"),
            article(title="Recently launched GLONASS satellite starts tests", systems=("GLONASS",), day="2026-09-01T09:00:00Z")]
    assert [row["satellite"] for row in built(told, two)[0]] == ["A"]


def test_the_record_holds_only_the_last_five_years():
    """A pull request lists the source's record as "every event counted", so nothing older may be in it."""
    old = TODAY - timedelta(days=RECORD_WINDOW_DAYS + 1)
    launches = [record.Launch("GPS", old, "GPS III SV01", False, "GCAT")]
    confirmed = {**rows(wrong=1)[0], "event_date": old.isoformat(), "address": "https://alpha.example/old"}
    found = record.rebuild([article(title="SpaceX launched a GPS III satellite", systems=("GPS",), day=f"{old}T09:00:00Z")],
                           launches, LIST_DAY, lambda _source: "", [confirmed], set(), TODAY)
    assert found == ([], [])


def test_a_confirmed_wrong_claim_stays_in_the_record_until_the_list_has_the_launch():
    asked = [article(title="ISRO launches NVS-04 satellite", day="2027-03-01T09:00:00Z")]
    confirmed = built(asked)[1]
    kept, again = built(asked, old=confirmed)
    assert kept == confirmed and again == []
    late = record.Launch("NavIC", date(2027, 3, 1), "NVS-04", False, "GCAT")
    assert [row["result"] for row in built(asked, [NVS, late], old=confirmed)[0]] == [record.RIGHT]


def test_three_confirmed_wrong_lower_a_grade_by_one_and_two_do_not():
    assert moved("D", rows(1, 2)) == [{}, {}]
    assert moved("D", rows(1, 3)) == [{"alpha.example": ("D", "E")}, {}]


def test_three_wrong_do_not_lower_a_source_whose_record_still_clears_its_bar():
    assert moved("D", rows(40, 3)) == [{}, {}]


def test_each_further_fall_needs_one_more_confirmed_wrong():
    assert moved("C", rows(1, 4, wrong_on="2027-05-01"), graded_on="2027-05-09") == [{}, {}]
    assert moved("C", rows(1, 4, wrong_on="2027-05-09"), graded_on="2027-05-09") == [{"alpha.example": ("C", "D")}, {}]


def test_a_wrong_claim_written_today_counts_from_the_next_run():
    """Otherwise a second run the same day would count it for this fall and again for the next."""
    assert moved("D", rows(1, 3, wrong_on=TODAY.isoformat())) == [{}, {}]


def test_a_wrong_claim_written_today_still_holds_a_rise_back():
    """Seven right and one confirmed wrong this morning is not "none wrong": with one wrong a rise takes eleven."""
    today = rows(7) + rows(wrong=1, wrong_on=TODAY.isoformat())
    assert moved("F", today) == [{}, {}]


def test_too_little_evidence_never_lowers_a_grade():
    for grade in "ABCDEF":
        assert moved(grade, []) == moved(grade, rows(1)) == moved(grade, rows(0, 1)) == [{}, {}]


# ---- What stops a run of bad changes

def test_a_grade_the_team_set_never_moves_by_itself():
    assert moved("D", rows(1, 3), by_person=True) == [{}, {"alpha.example": ("D", "E")}]
    assert moved("F", rows(7), by_person=True) == [{}, {"alpha.example": ("F", "D")}]


def many(count):
    names = [f"s{n}.example" for n in range(count)]
    return [row for name in names for row in rows(7, source=name)], {name: record.Standing("F", False, "") for name in names}


def test_more_than_three_moves_in_a_week_all_wait_for_a_person():
    for count, automatic in ((GRADE_MOVES_PER_WEEK, 3), (GRADE_MOVES_PER_WEEK + 1, 0)):
        table, grades = many(count)
        by_itself, person = record.changes(table, grades, LIST_DAY, [], TODAY)
        assert (len(by_itself), len(person)) == (automatic, count - automatic)


def past(source, old, new, closed="2027-06-05T02:20:00Z", state="MERGED"):
    return {"title": record.move_title(source, old, new), "closedAt": closed, "state": state}


def test_a_change_merged_on_monday_still_counts_on_sunday():
    table, grades = many(1)
    monday = (TODAY - timedelta(days=6)).isoformat()
    earlier = [{**past(f"other{n}.example", "F", "D"), "closedAt": f"{monday}T09:00:00Z"} for n in range(3)]
    assert [len(group) for group in record.changes(table, grades, LIST_DAY, earlier, TODAY)] == [0, 1]


def test_a_change_once_put_to_a_person_is_never_made_by_itself_later():
    """Four waited because of the limit; the person rejected one, or has not answered yet. Alone, it is under the limit."""
    grades = {"alpha.example": record.Standing("F", False, "")}
    automatic, person = record.changes(rows(7), grades, LIST_DAY, [], TODAY, asked={"source-grade-alpha-example-D"})
    assert automatic == [] and [one.new for one in person] == ["D"]


def test_moves_already_made_this_week_count_toward_the_three():
    table, grades = many(1)
    earlier = [past(f"other{n}.example", "F", "D") for n in range(3)]
    assert [len(group) for group in record.changes(table, grades, LIST_DAY, earlier, TODAY)] == [0, 1]
    for one in earlier:
        one["closedAt"] = "2027-05-30T02:20:00Z"   # last Sunday's run
    assert [len(group) for group in record.changes(table, grades, LIST_DAY, earlier, TODAY)] == [1, 0]


def test_no_grade_moves_when_the_launch_list_is_over_seven_days_old():
    assert moved("F", rows(7), list_day=TODAY - timedelta(days=7)) == [{"alpha.example": ("F", "D")}, {}]
    assert moved("F", rows(7), list_day=TODAY - timedelta(days=8)) == moved("F", rows(7), list_day=None) == [{}, {}]


def test_a_change_that_was_undone_waits_for_a_person_from_then_on():
    assert moved("F", rows(7), past=[past("alpha.example", "F", "D", "2027-05-01T02:20:00Z")]) == [{}, {"alpha.example": ("F", "D")}]


def test_a_change_a_person_closed_without_merging_waits_for_a_person():
    closed = past("alpha.example", "F", "D", "2027-05-01T02:20:00Z", "CLOSED")
    assert moved("F", rows(7), past=[closed]) == [{}, {"alpha.example": ("F", "D")}]


def test_a_grade_decided_after_the_last_automatic_change_is_not_an_undone_one():
    """D by itself in March, C by a person in May: a later fall is the rule's again."""
    earlier = [past("alpha.example", "F", "D", "2027-03-07T02:20:00Z")]
    fall = rows(1, 3, wrong_on="2027-05-20")
    assert moved("C", fall, graded_on="2027-05-10", past=earlier) == [{"alpha.example": ("C", "D")}, {}]


def test_a_change_still_open_is_not_proposed_again():
    assert moved("F", rows(7), past=[past("alpha.example", "F", "D", None, "OPEN")]) == [{}, {}]


def test_the_first_four_weekly_runs_only_report():
    assert GRADE_MOVES_FROM == date(2027, 1, 31)   # after the runs of 3, 10, 17 and 24 January
    before = GRADE_MOVES_FROM - timedelta(days=1)
    assert record.reporting_only(before) and not record.reporting_only(GRADE_MOVES_FROM)


# ---- What is written

def test_a_record_is_said_in_plain_words():
    assert record.record_words(record.Counts(1, 0, 0), "F") == "1 launch in five years reported correctly, none confirmed wrong; judging it needs 7"
    assert record.record_words(record.Counts(8, 2, 1), "D") == ("8 different launches in five years reported correctly, 2 status reports "
                                                                "that another source reported too, 1 confirmed wrong")


def test_a_changed_grade_is_written_with_its_reason_and_the_others_stay_as_they_are():
    (one,), _ = record.changes(rows(7), {"alpha.example": record.Standing("F", False, "")}, LIST_DAY, [], TODAY)
    other = {"source_id": "z.example", "name": "Z", "reliability": "B", "graded_by": "Team", "graded_on": "2026-10-22", "reason": "r"}
    mine = {**other, "source_id": "alpha.example", "name": "Alpha", "reliability": "F"}
    after = {"source_id": "alpha.example", "name": "Alpha", "reliability": "D", "graded_by": RECORD_MOVED_BY,
             "graded_on": "2027-06-06", "reason": one.reason}
    assert record.regraded([mine, other], [one], {}, RECORD_MOVED_BY, TODAY) == [after, other]
    assert record.regraded([other], [one], {"alpha.example": "Alpha"}, RECORD_MOVED_BY, TODAY) == [other, after]


def test_a_changes_reason_can_be_checked_by_a_reader():
    (one,), _ = record.changes(rows(7), {"alpha.example": record.Standing("F", False, "")}, LIST_DAY, [], TODAY)
    assert one.reason == ("7 different launches in five years reported correctly, none confirmed wrong: enough to say that its launch "
                          "reports are right at least half the time (one-sided 99% lower bound 0.52), counted on 6 June 2027")


def test_the_pull_request_lists_every_launch_counted_and_how_to_undo_it():
    (one,), _ = record.changes(rows(7), {"alpha.example": record.Standing("F", False, "")}, LIST_DAY, [], TODAY)
    body = record.move_body(one)
    assert all(row["event_date"] in body and row["address"] in body for row in rows(7)) and "Revert" in body
    assert [found["id"] for found in decisions.findings(body)] == ["source-grade-alpha-example-D"]


def test_a_long_change_still_fits_in_a_pull_request_and_lists_every_event():
    """GitHub takes 65,536 characters; an address from Google News is up to 826."""
    counted = [{**row, "address": "https://news.google.com/" + "a" * 800} for row in rows(right=90, wrong=0)]
    body = record.move_body(record.Change("alpha.example", "F", "D", "reason", counted))
    assert len(body) <= PROPOSAL_MAX_CHARACTERS and "evidence/source_record.csv" in body
    assert all(f"- {row['event_date']} GPS {row['satellite']}" in body for row in counted)


def test_the_report_carries_a_question_for_each_doubtful_claim_and_none_while_only_reporting():
    doubtful = built([article(title="ISRO launches NVS-04 satellite", day="2027-03-01T09:00:00Z")])[1]
    asked = record.report([], doubtful, [], [], LIST_DAY, TODAY)
    quiet = record.report([], doubtful, [], [], LIST_DAY, GRADE_MOVES_FROM - timedelta(days=1))
    assert [found["id"] for found in decisions.findings(asked)] == [record.wrong_id(doubtful[0])]
    assert "not in the list" in quiet and ": wrong" not in quiet   # nobody has said it is wrong
    assert decisions.findings(quiet) == [] and "NVS-04" in quiet and "no grade is changed" in quiet


def test_only_grades_the_record_set_or_a_person_corrected_are_the_records_to_move():
    table = record.standings([
        {"source_id": "record.example", "reliability": "D", "graded_by": RECORD_GRADED_BY, "graded_on": "2027-01-31"},
        {"source_id": "fixed.example", "reliability": "F", "graded_by": RECORD_CORRECTED_BY, "graded_on": "2026-12-28"},
        {"source_id": "person.example", "reliability": "B", "graded_by": "Team review", "graded_on": "2026-10-22"}],
        [{"source_id": "guess.example", "proposed_grade": "C"}, {"source_id": "person.example", "proposed_grade": "D"},
         {"source_id": "none.example", "proposed_grade": ""}])
    assert {name: (one.grade, one.by_person) for name, one in table.items()} == {
        "record.example": ("D", False), "fixed.example": ("F", False), "person.example": ("B", True), "guess.example": ("C", True)}


def test_an_outlet_graded_under_its_other_address_keeps_that_grade():
    """The record counts bbc.co.uk under bbc.com: without this, a grade the team set would be passed over."""
    team = {"source_id": "bbc.co.uk", "reliability": "F", "graded_by": "Team review", "graded_on": "2026-10-22"}
    table = record.standings([team])
    assert table["bbc.com"] == table["bbc.co.uk"] and table["bbc.com"].by_person
    own = {"source_id": "bbc.com", "reliability": "C", "graded_by": RECORD_GRADED_BY, "graded_on": "2027-01-31"}
    assert record.standings([team, own])["bbc.com"].grade == "C"
    fixed = {**team, "source_id": "news.lockheedmartin.com", "graded_by": RECORD_CORRECTED_BY}
    assert record.standings([fixed, {**team, "source_id": "x.com/LMSpace"}])["lockheedmartin.com"].by_person


def test_no_grade_stands_on_a_fall_from_a_with_too_few_checked_claims():
    """The five official sites lowered on 17 Nov 2026 with 0 or 1 checked claims (corrected 28 Dec 2026)."""
    assert [row["source_id"] for row in read_source_grades() if "is below the B bar" in row["reason"]] == []


def test_a_changes_reason_says_the_day_it_was_counted():
    """The record goes on growing; the reason is shown beside it."""
    (change,), _ = record.changes(rows(7), {"alpha.example": record.Standing("F", False, "")}, LIST_DAY, [], TODAY)
    assert change.reason.endswith(f"counted on {TODAY.day} {TODAY:%B %Y}")
