"""What an article says happened (evidence/article_claims.py). Headlines are real ones from the archive, or cut from them."""
import pytest

from evidence.article_claims import Claim, read_claims, taken_from


def item(title, systems=("NavIC",), category="launch", published="2026-10-31T06:00:00Z"):
    return {"title": title, "constellations": list(systems), "category": category, "published_at": published, "summary": ""}


def test_a_claim_says_constellation_satellite_event_day_whether_it_happened_and_the_exact_words():
    assert read_claims(item("ISRO successfully launches NVS-03 satellite to boost NavIC")) == [
        Claim("NavIC", "NVS-03", "launch", "2026-10-31", True, "successfully launches NVS-03")]


@pytest.mark.parametrize("title", ["ISRO to launch NVS-03 navigation satellite on October 30 from Sriharikota",
                                   "Countdown begins for GSLV-F18 carrying NVS-03", "Why the NVS-03 satellite matters",
                                   "All you need to know about ISRO's IRNSS-1I satellite scheduled to be launched on Thursday"])
def test_a_launch_still_to_come_is_a_plan_not_an_event(title):
    assert [claim.happened for claim in read_claims(item(title))] == [False]


def test_the_page_name_beidou_3_is_read_as_the_launch_lists_beidou():
    assert read_claims(item("China launches two BeiDou satellites", ["BeiDou-3"]))[0].constellation == "BeiDou"


def test_indias_own_gps_is_not_a_claim_about_gps():
    said = read_claims(item("ISRO launches satellite for India's own GPS, NavIC", ["GPS", "NavIC"]))
    assert [claim.constellation for claim in said] == ["NavIC"]


def test_a_satellite_that_only_uses_a_constellation_is_not_one_of_it():
    assert read_claims(item("China launches BeiDou-based satellite for ocean tracking", ["BeiDou-3"])) == []


def test_an_article_of_another_kind_or_without_a_spacecraft_makes_no_claim():
    assert read_claims(item("NavIC launched in 2013: a history", category="programme and policy")) == []
    assert read_claims(item("NavIC app launched for fishermen")) == []


def test_an_article_without_a_date_gives_none():
    assert read_claims(item("ISRO launches NVS-03 satellite", published=""))[0].date == ""


def test_the_page_says_what_was_taken_and_how_it_counts():
    done = taken_from(item("ISRO launches NVS-03 satellite"), "a.com")
    plan = taken_from(item("ISRO to launch NVS-03 satellite"), "a.com")
    other = taken_from(item("A plan", category="programme and policy"), "a.com")

    assert done[0] == 'Under “Changes the constellation”: it says "launches".'
    assert done[1] == "Listed under NavIC: the headline names it."
    assert "“launches NVS-03”" in done[2]
    assert "counts once toward a.com's grade" in done[2]
    assert "does not count" in plan[2] and "No claim is taken" in other[2]


@pytest.mark.parametrize("title", ["NavIC satellite will be successfully launched tomorrow",
                                   "NVS-03 satellite to be successfully placed in orbit on Friday"])
def test_words_of_success_about_the_future_are_still_a_plan(title):
    assert [claim.happened for claim in read_claims(item(title))] == [False]


def test_to_be_about_something_else_does_not_make_a_launch_a_plan():
    title = "NavIC system to be operational again after NVS-03’s successful launch"   # Indian Express, 31 Oct 2026
    assert [claim.happened for claim in read_claims(item(title))] == [True]


@pytest.mark.parametrize("title, day", [
    ("ISRO launched a NavIC satellite on January 3, 2026", ""), ("ISRO launched a NavIC satellite on 3rd January", ""),
    ("Then: Ariane 5 launched four NavIC satellites at once in 2016", ""),
    ("NavIC satellite launched Oct. 30", "2026-10-31"), ("ISRO launched NVS-03 satellite in 2026", "2026-10-31"),
    ("NVS-03 satellite launched, orbit 3 may be reached soon", "2026-10-31")])
def test_a_headline_that_states_another_day_or_year_gives_no_date_of_its_own(title, day):
    """An article published today about an old launch is not a report of today's."""
    assert [claim.date for claim in read_claims(item(title))] == [day]


def test_a_preview_of_a_launch_is_not_a_report_of_one():
    item = {"title": "Preview: SpaceX launches GPS III satellite", "category": "launch", "constellations": ["GPS"],
            "published_at": "2027-03-01T09:00:00Z"}
    assert [one.happened for one in read_claims(item)] == [False]


def test_what_was_taken_promises_no_credit_that_may_not_come():
    launch = {"title": "SpaceX launched a GPS III satellite", "category": "launch", "constellations": ["GPS"],
              "published_at": "2027-03-01T09:00:00Z"}
    said = taken_from(launch, "Press")[-1]
    assert "If the list has it" in said and "copy" in said
    status = {**launch, "title": "NavIC loses a satellite", "category": "satellite status and outages", "constellations": ["NavIC"]}
    assert "names no one satellite, so it does not count" in taken_from(status, "Press")[-1]
