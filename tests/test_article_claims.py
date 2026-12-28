"""What an article says happened (evidence/article_claims.py). Headlines are real ones from the archive, or cut from them."""
import pytest

from evidence.article_claims import Claim, read_claims, taken_from


def item(title, systems=("NavIC",), category="launch", published="2026-10-31T06:00:00Z"):
    return {"title": title, "constellations": list(systems), "category": category, "published_at": published, "summary": ""}


def test_a_claim_says_constellation_satellite_event_day_whether_it_happened_and_the_exact_words():
    assert read_claims(item("ISRO successfully launches NVS-03 satellite to boost NavIC")) == [
        Claim("NavIC", "NVS-03", "launch", "2026-10-31", True, "successfully launches NVS-03")]


@pytest.mark.parametrize("title, said", [
    ("ISRO launches IRNSS-1F satellite", "launches IRNSS-1F"),
    ("ISRO launches GSLV-F15 rocket carrying NVS-02 satellite", "launches GSLV-F15 rocket carrying NVS-02"),
    ("ISRO Launches GSLV-F15 With NVS-02 Satellite", "Launches GSLV-F15 With NVS-02"),
    ("ISRO launches satellite with new clocks after NVS-02 setback", "launches satellite"),
    ("ISRO launches NavIC satellite with NVS-02 still stranded", "launches NavIC satellite"),
    ("ISRO Launches NavIC Satellite With NVS-02 Still Stranded", "Launches NavIC Satellite")])
def test_the_words_of_a_claim_hold_the_whole_name_of_what_was_launched_and_no_other_satellites(title, said):
    assert [claim.words for claim in read_claims(item(title))] == [said]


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


@pytest.mark.parametrize("title, system", [
    ("ISRO NVS-03 launch: GSLV-F18 to place third domestic atomic clock into orbit", "NavIC"),
    ("GSLV-F18 mission: A successful NVS-03 launch with desi atomic clock is vital for India", "NavIC"),
    ("NavIC (IRNSS): history, launches & programme", "NavIC"),
    ("Falcon 9 to deliver a GPS satellite to orbit", "GPS"), ("Falcon 9 to blast off with a GPS satellite", "GPS"),
    ("As Space Force wraps up GPS III launches, lawmakers push for more anti-jam capability", "GPS")])
def test_headlines_about_a_launch_that_do_not_report_one(title, system):
    """All but the two about Falcon 9 are real, from the day of a launch or the day before."""
    claims = read_claims({"title": title, "category": "launch", "constellations": [system], "published_at": "2026-10-30T09:00:00Z"})
    assert not any(one.happened for one in claims)


def test_a_launch_that_happened_is_never_said_to_be_still_to_come():
    """A real headline; the words "to strengthen" keep it from counting."""
    said = taken_from(item("ISRO Launches NVS-03 to Strengthen India's NavIC Navigation System"), "a.com")[-1]
    assert "still to come" not in said and "does not say plainly that a launch happened" in said


def test_the_author_of_the_list_of_launches_is_told_apart_in_what_was_taken():
    said = taken_from({**item("ISRO launches NVS-03 satellite"), "source_id": "x.com/planet4589"}, "Jonathan McDowell")[-1]
    assert "wrote the list of launches" in said and "does not count" in said


@pytest.mark.parametrize("title", [
    "GPS III satellite not yet launched, Space Force says", "New GPS III satellite being launched tonight from Florida",
    "If launched on time, GPS III satellite joins fleet in May", "Once launched, GPS III satellite will boost accuracy",
    "GPS III satellite launch slips; it was to have launched Tuesday", "GPS satellite never launched, GAO finds",
    "GPS III satellite hasn’t been launched", "GPS III satellite should be launched Monday, Space Force says",
    "GPS III satellite cannot be launched yet", "GPS III satellite would be successfully launched", "GPS III satellite launched? Not yet"])
def test_a_launch_said_not_to_have_happened_is_no_report_of_one(title):
    claims = read_claims({**item(title), "constellations": ["GPS"]})
    assert not any(one.happened for one in claims)


def test_what_was_taken_is_true_for_the_lists_author_and_for_a_shared_platform():
    status = {**item("QZS-3 satellite back in service", category="satellite status and outages"), "constellations": ["QZSS"]}
    assert "wrote the list" not in taken_from({**status, "source_id": "x.com/planet4589"}, "Jonathan McDowell")[-1]
    post = {**item("ISRO launches NVS-03 satellite"), "source_id": "instagram.com"}
    assert "many publishers" in taken_from(post, "Instagram")[-1]
