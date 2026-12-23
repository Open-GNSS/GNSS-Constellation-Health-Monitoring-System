"""News items are read from saved feeds correctly, social posts count only with a link, and sites keep their gaps.

Every feed here is a saved sample in tests/samples/news; no test touches the network.
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
import time_machine

from evidence import archive, news
from evidence.archive import FetchFailed, pacer, record
from evidence.news import (category_of, claim_items, collected_items, items_from, labelling_sample, latest_news,
                           notice_fields, operator_notices, parse_feed, summary_from, when)
from evidence.settings import BACKOFF_FIRST, BACKOFF_LONGEST, DEFAULT_MIN_GAP, MIN_GAP_BETWEEN_DOWNLOADS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
SAMPLES = Path(__file__).resolve().parent / "samples" / "news"
DIRECT = {"source_id": "press.example", "kind": "press feed", "address": "https://press.example/feed/",
          "check_type": "feed; application/rss+xml"}
SEARCH = {"source_id": "news.google.com", "kind": "discovery feed",
          "address": "https://news.google.com/rss/search?q=GLONASS", "check_type": "feed; application/xml"}
SOCIAL = {"source_id": "reddit.com", "kind": "social feed", "address": "https://www.reddit.com/r/ISRO/.rss",
          "check_type": "feed; application/atom+xml"}
PAGE = {"source_id": "operator.example", "kind": "official page", "address": "https://operator.example/news",
        "check_type": "text/html"}
FETCHED = "2026-10-19T13:00:00Z"

NAGU_2026048 = (
    "NOTICE ADVISORY TO GALILEO USERS (NAGU) 2026048 barrisa 17 November 2026 Tue, 11/17/2026 - 14:42 "
    "DATE GENERATED (UTC): 2026-11-17 15:00 NAGU TYPE: UNP_UNUFN NAGU NUMBER: 2026048 "
    "NAGU SUBJECT: UNAVAILABLE FROM 2026-11-17 UNTIL FURTHER NOTICE NAGU REFERENCED TO: N/A "
    "START DATE EVENT (UTC): 2026-11-17 14:01 END DATE EVENT (UTC): N/A SATELLITE AFFECTED: GSAT0209 "
    "SPACE VEHICLE ID: 09 SIGNAL(S) AFFECTED: ALL EVENT DESCRIPTION: GALILEO SATELLITE GSAT0209 (ALL SIGNALS) "
    "IS UNAVAILABLE SINCE 2026-11-17 BEGINNING 14:01 UTC UNTIL FURTHER NOTICE. Download NAGU (.txt)"
)
NAGU_2026053_ALL = (
    "NAGU TYPE: OSNMA PLN_OUTAGE NAGU NUMBER: 2026053 "
    "NAGU SUBJECT: PLANNED OSNMA OUTAGE FROM 2026-12-10 UNTIL 2026-12-10 NAGU REFERENCED TO: N/A "
    "START DATE EVENT (UTC): 2026-12-10 09:30 END DATE EVENT (UTC): 2026-12-10 11:30 SATELLITE AFFECTED: ALL "
    "SPACE VEHICLE ID: ALL SIGNAL(S) AFFECTED: E1-B EVENT DESCRIPTION: USERS ARE ADVISED THAT OSNMA SERVICE WILL BE UNAVAILABLE."
)


def sample(name):
    return (SAMPLES / name).read_bytes()


# ------------------------------------------------------------------ Operator notices (NAGU)


def test_notice_fields_on_a_single_satellite_nagu():
    fields = notice_fields(NAGU_2026048)

    assert fields == {"number": "NAGU 2026048", "type": "UNP_UNUFN",
                      "subject": "UNAVAILABLE FROM 2026-11-17 UNTIL FURTHER NOTICE", "satellites": ["GSAT0209"],
                      "signals": "ALL", "start": "2026-11-17 14:01", "end": "", "referenced": "N/A"}


def test_notice_fields_on_an_all_satellite_nagu_is_none():
    assert notice_fields(NAGU_2026053_ALL) is None


def test_notice_fields_read_html_escaped_feed_text():
    wrapped = f"&lt;p&gt;{NAGU_2026048}&lt;/p&gt;"
    fields = notice_fields(wrapped)

    assert fields is not None and fields["satellites"] == ["GSAT0209"]


def test_operator_notices_keeps_the_highest_number_per_satellite():
    items = [
        {"source_id": "gsc-europa.eu", "summary": NAGU_2026048.replace("GSAT0209", "GSAT0234").replace("2026048", "2026042"),
         "address": "https://www.gsc-europa.eu/nagu/2026042", "published_at": "2026-11-10T10:00:00Z"},
        {"source_id": "gsc-europa.eu", "summary": NAGU_2026048.replace("GSAT0209", "GSAT0234").replace("2026048", "2026044"),
         "address": "https://www.gsc-europa.eu/nagu/2026044", "published_at": "2026-11-12T10:00:00Z"},
        {"source_id": "press.example", "summary": NAGU_2026048, "address": "https://press.example/nagu",
         "published_at": "2026-11-17T15:00:00Z"},
    ]

    notices = operator_notices(items)

    assert set(notices) == {"GSAT0234"}
    assert notices["GSAT0234"]["number"] == "NAGU 2026044"
    assert notices["GSAT0234"]["address"] == "https://www.gsc-europa.eu/nagu/2026044"


def test_latest_news_carries_operator_notices_over_all_items(monkeypatch):
    monkeypatch.setattr(news, "read_source_grades", lambda: [])
    monkeypatch.setattr(news, "candidate_rows", lambda: [])
    items = [{"source_id": "gsc-europa.eu", "address": "https://www.gsc-europa.eu/nagu/2026048", "title": "NAGU 2026048",
              "summary": NAGU_2026048, "outlet": "GSC", "published_at": "2026-11-17T15:00:00Z",
              "fetched_at": "2026-11-17T16:00:00Z", "via": "https://www.gsc-europa.eu/feed", "social": False}]

    latest = latest_news(items)

    assert latest["notices"]["GSAT0209"]["number"] == "NAGU 2026048"


# ------------------------------------------------------------------ Reading a feed

def test_a_direct_feed_gives_one_record_per_titled_item_owned_by_its_own_source():
    records = items_from(DIRECT, sample("direct.rss"), FETCHED)

    assert records[0] == {"source_id": "press.example", "address": "https://press.example/2026/10/gps-iii-sv09/",
                          "title": "GPS III SV09 joins the constellation",
                          "summary": "<p>The ninth GPS III satellite was set healthy.</p>", "outlet": "press.example",
                          "published_at": "2026-10-19T10:00:00Z", "fetched_at": FETCHED, "via": DIRECT["address"],
                          "social": False, "kind": "press feed"}
    assert records[1]["title"] == "Galileo notice to users issued"   # spaces and line breaks tidied
    assert records[1]["published_at"] == "2026-10-18T08:00:00Z"      # from <dc:date> when there is no <pubDate>
    assert [record["published_at"] for record in records][2] == ""   # an unreadable date is left empty, not guessed
    assert len(records) == 3                                         # the item with no title is not a record


def test_a_news_search_item_belongs_to_the_outlet_it_names_never_to_the_search():
    records = items_from(SEARCH, sample("google_news.rss"), FETCHED)

    assert [record["source_id"] for record in records] == ["russianspaceweb.com", "exampledaily.example"]
    assert records[0]["title"] == "Soyuz rocket delivers fresh GLONASS navsat"   # the outlet's name is taken off
    assert records[1]["title"] == "GLONASS - the system, explained"              # only the outlet's own suffix
    assert all(record["via"] == SEARCH["address"] for record in records)


def test_a_social_post_counts_only_with_a_link_off_the_platform_and_belongs_to_that_page():
    records = items_from(SOCIAL, sample("reddit.atom"), FETCHED)

    # The second post links only to Reddit itself and its own image host, so it is not collected.
    assert records[0]["source_id"] == "isro.gov.in"
    assert records[0]["address"] == "https://www.isro.gov.in/NVS03.html?a=1&b=2"
    assert records[0]["title"] == "NVS-03 launch date announced"
    assert records[0]["outlet"] == ""
    assert records[0]["summary"] == ""
    assert records[0]["social"] is True
    assert records[0]["fetched_at"] == FETCHED and records[0]["via"] == SOCIAL["address"]


@pytest.mark.parametrize("body", [b"<!DOCTYPE html><html><body><p>News</p></body></html>",
                                  b"<html><body>News</body></html>", b"<rss><channel><item>", b""])
def test_a_page_or_a_broken_feed_is_not_taken_for_a_feed(body):
    with pytest.raises(ValueError):
        parse_feed(body)


@pytest.mark.parametrize("text, expected", [
    ("Mon, 19 Oct 2026 15:30:00 +0530", "2026-10-19T10:00:00Z"),
    ("Mon, 19 Oct 2026 10:00:00 GMT", "2026-10-19T10:00:00Z"),
    ("2026-10-16T13:16:58+00:00", "2026-10-16T13:16:58Z"),
    ("2026-10-18T08:00:00Z", "2026-10-18T08:00:00Z"),
    ("2026-10-18T08:00:00", "2026-10-18T08:00:00Z"),   # no zone given: taken as UTC
    ("sometime last week", ""),
    ("", ""),
])
def test_dates_are_written_in_utc(text, expected):
    assert when(text) == expected


# ------------------------------------------------------------------ Items from the archive

def test_each_item_is_listed_once_as_first_fetched_and_a_feed_turned_page_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(news, "candidate_rows", lambda: [DIRECT, SEARCH, PAGE])
    record(tmp_path, DIRECT["address"], "2026-10-19T00:50:00Z", 200, sample("direct.rss"))
    record(tmp_path, PAGE["address"], "2026-10-19T00:50:05Z", 200, b"<html><body>a page</body></html>")
    record(tmp_path, DIRECT["address"], "2026-10-19T03:50:00Z", 200, sample("direct.rss") + b"\n")  # changed copy
    record(tmp_path, SEARCH["address"], "2026-10-19T03:50:10Z", 200, b"<html>refused</html>")

    items, unreadable = collected_items(tmp_path)

    assert len(items) == 3 and {item["fetched_at"] for item in items} == {"2026-10-19T00:50:00Z"}
    assert unreadable == [(SEARCH["address"], "2026-10-19T03:50:10Z", "not a feed: its top element is <html>")]


# ------------------------------------------------------------------ The labelling sheet

def item(title, published_at):
    return {"source_id": "x.example", "address": f"https://x.example/{title}", "title": title,
            "published_at": published_at, "fetched_at": FETCHED, "via": ""}


def test_the_sheet_takes_the_newest_items_in_turn_from_every_system():
    items = [item("GPS old", "2026-10-01T00:00:00Z"), item("GPS new", "2026-10-10T00:00:00Z"),
             item("GPS newer", "2026-10-11T00:00:00Z"), item("Michibiki launch", "2026-08-11T00:00:00Z"),
             item("GLONASS-K2 news", "2025-09-13T00:00:00Z"), item("ISRO budget", "2026-10-12T00:00:00Z"),
             item("gps newer", "2026-10-11T00:00:00Z")]

    sample = labelling_sample(items, size=4)

    assert [(row["system"], row["title"]) for row in sample] == [
        ("GPS", "GPS newer"), ("GLONASS", "GLONASS-K2 news"), ("QZSS", "Michibiki launch"), ("GPS", "GPS new")]
    # "ISRO budget" names no system; "gps newer" repeats a title already taken.


def test_the_sheet_on_record_has_the_agreed_columns_and_every_system():
    import csv

    from evidence.news_settings import (
        LABELLING_SHEET_COLUMNS,
        LABELLING_SHEET_FILE,
        LABELLING_SHEET_SIZE,
        SYSTEM_WORDS
    )
    with open(LABELLING_SHEET_FILE, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert list(rows[0]) == LABELLING_SHEET_COLUMNS and len(rows) == LABELLING_SHEET_SIZE
    assert {row["system"] for row in rows} == set(SYSTEM_WORDS)
    assert all(row["address"].startswith("https://") and row["title"] for row in rows)


# ------------------------------------------------------------------ Minimum gap between requests to one site

class Clock:
    """A clock that moves only when the code sleeps, or a fetch takes time."""

    def __init__(self):
        self.now, self.slept, self.asked = 1000.0, [], []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds

    def fetch(self, address, takes=1.0):
        self.asked.append(address)
        self.now += takes
        return 200, b"", ""


def gap(site):
    return MIN_GAP_BETWEEN_DOWNLOADS[site].total_seconds()


def test_a_second_request_to_the_same_site_waits_out_its_gap_from_the_end_of_the_last():
    clock = Clock()
    paced = pacer(clock.fetch, clock, clock.sleep)

    paced("https://news.google.com/rss/search?q=NavIC")   # takes 1 s
    clock.now += 3
    paced("https://news.google.com/rss/search?q=QZSS")    # 3 s after the last one ended
    paced("https://insidegnss.com/feed/")                  # another site: no wait
    paced("https://news.google.com/rss/search?q=BeiDou")   # 1 s after the last Google one ended

    assert clock.slept == [gap("news.google.com") - 3, gap("news.google.com") - 1]
    assert len(clock.asked) == 4


def test_hosts_under_a_listed_site_share_its_gap_and_others_get_the_default():
    clock = Clock()
    paced = pacer(lambda address: clock.fetch(address, takes=0), clock, clock.sleep)

    paced("https://www.reddit.com/r/ISRO/.rss")
    paced("https://old.reddit.com/r/gnss/.rss")
    paced("https://spacenews.com/feed/")
    paced("https://spacenews.com/other/")

    assert clock.slept == [gap("reddit.com"), DEFAULT_MIN_GAP.total_seconds()]
    assert archive.site("https://notreddit.com/") == "notreddit.com"   # a look-alike name is not the listed site


def test_no_wait_when_the_gap_has_already_passed_and_a_failed_fetch_still_counts():
    clock = Clock()

    def refused(address):
        clock.now += 1
        raise FetchFailed("403")

    paced = pacer(refused, clock, clock.sleep)
    with pytest.raises(FetchFailed):
        paced("https://spacenews.com/feed/")
    with pytest.raises(FetchFailed):
        paced("https://spacenews.com/feed/")              # a refusal is still a request: the gap holds
    clock.now += DEFAULT_MIN_GAP.total_seconds() + 1
    with pytest.raises(FetchFailed):
        paced("https://spacenews.com/feed/")

    assert clock.slept == [DEFAULT_MIN_GAP.total_seconds(), 0.0]


# ------------------------------------------------------------------ Sites never fetched

@pytest.mark.parametrize("address", ["https://vimpel.ru/catalogue", "http://www.spacemapper.cn/", "https://SPACEMAPPER.example/"])
def test_a_tracker_site_is_refused_before_any_request(address, monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: pytest.fail("a request was made"))
    with pytest.raises(FetchFailed, match="never fetched"):
        archive.fetch(address)


def test_a_redirect_to_a_tracker_site_is_not_followed():
    class Redirect:
        is_redirect = True
        url = "https://feeds.example/rss"
        headers = {"Location": "https://vimpel.ru/elements"}

    with pytest.raises(FetchFailed, match="never fetched"):
        archive._no_redirect_to_never_fetched(Redirect())


# ------------------------------------------------------------------ Which link is a social post's source

def test_a_posts_own_link_is_its_source_even_when_another_link_comes_first():
    text = ('<a href="https://www.reddit.com/user/someone">/u/someone</a> <a href="https://example.org/first">x</a> '
            '<span><a href="https://www.isro.gov.in/NVS03.html">[link]</a></span>')
    assert news.outside_link(text) == "https://www.isro.gov.in/NVS03.html"


def test_clocks_images_videos_and_other_social_posts_are_not_a_source():
    text = ('<a href="https://www.reddit.com/r/ISRO/comments/x/">[link]</a> '
            '<a href="https://free.timeanddate.com/countdown/i743">Launch Countdown</a> '
            '<a href="https://i.imgur.com/gUM4Dv8.png">Flight profile</a> <a href="https://www.youtube.com/watch?v=1">Stream</a> '
            '<a href="https://x.com/roscosmos/status/1">post</a> <a href="https://www.isro.gov.in/Mission.html">Mission page</a>')
    assert news.outside_link(text) == "https://www.isro.gov.in/Mission.html"
    assert news.outside_link('<a href="https://x.com/a/status/1">[link]</a>') == ""


# ------------------------------------------------------------------ Backing off a site that refuses us

NOW = datetime(2026, 10, 19, 6, 0, tzinfo=timezone.utc)


def test_each_refusal_in_a_row_doubles_the_wait_up_to_the_longest_and_one_answer_clears_it():
    limits, address = {}, "https://www.reddit.com/r/ISRO/.rss"

    archive.note_answer(limits, address, 429, NOW)
    assert archive.waiting_until(limits, "https://old.reddit.com/r/gnss/.rss", NOW) == NOW + BACKOFF_FIRST  # whole site
    assert archive.waiting_until(limits, address, NOW + BACKOFF_FIRST) is None                             # wait over

    archive.note_answer(limits, address, "no answer", NOW + BACKOFF_FIRST)
    assert archive.waiting_until(limits, address, NOW) == NOW + 3 * BACKOFF_FIRST                          # 1 h, then 2 h
    for _ in range(40):                                  # a site refused for most of a year: no overflow
        archive.note_answer(limits, address, 403, NOW)
    assert archive.waiting_until(limits, address, NOW) == NOW + BACKOFF_LONGEST

    archive.note_answer(limits, address, 200, NOW)
    assert limits == {}


def test_a_404_is_an_answer_not_a_refusal():
    limits = {}
    archive.note_answer(limits, "https://gone.example/page", 404, NOW)
    assert limits == {}


def test_a_refusing_site_fails_one_run_then_waits_without_failing_and_is_asked_again_later(monkeypatch, tmp_path):
    import archive_sources

    asked = []

    def refusing(address, timeout, headers, **_):
        asked.append(address)
        return SimpleNamespace(status_code=429, content=b"", headers={})

    monkeypatch.setattr(archive.requests, "get", refusing)
    monkeypatch.setattr(archive.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(archive_sources, "archived_addresses", lambda group: ["https://www.reddit.com/r/ISRO/.rss",
                                                                              "https://www.reddit.com/r/gnss/.rss"])

    def run(at):
        monkeypatch.setattr(sys, "argv", ["archive_sources.py", "--archive", str(tmp_path), "--group", "social"])
        with time_machine.travel(at, tick=False):
            archive_sources.main()

    with pytest.raises(SystemExit):
        run(NOW)                                          # refused: the run fails, and r/gnss is not asked at all
    run(NOW + timedelta(minutes=30))                      # still in its back-off: nothing asked, the run does not fail
    with pytest.raises(SystemExit):
        run(NOW + BACKOFF_FIRST)                          # asked again once the wait is over

    assert asked == ["https://www.reddit.com/r/ISRO/.rss"] * 2
    assert [line["result"] for line in archive.read_runs(tmp_path, "archive")] == [
        "failed: 1 of 2 sources; 1 waiting out a refusal; asked: none", "ok; 2 waiting out a refusal; asked: none",
        "failed: 1 of 2 sources; 1 waiting out a refusal; asked: none"]   # which rate-limited sites it asked (Reddit is not one)   # how many it really asked, for the gate and orbit-ages
    assert archive.read_limits(tmp_path)["reddit.com"]["refusals"] == "2"


# ------------------------------------------------------------------ Measuring each feed

def test_the_report_gives_each_feeds_changes_per_run_and_share_of_items_naming_a_system(tmp_path, monkeypatch):
    monkeypatch.setattr(news, "working_candidates", lambda: [DIRECT, SOCIAL])
    monkeypatch.setattr(news, "candidate_rows", lambda: [DIRECT, SOCIAL])
    monkeypatch.setattr(news, "ARCHIVED_SOURCES", {"news": [DIRECT["address"]], "social": [SOCIAL["address"]]})
    for started in ("2026-10-19T00:50:00Z", "2026-10-19T03:50:00Z"):
        archive.log_run(tmp_path, "archive", "archive news", started, started, "ok", "")
    archive.log_run(tmp_path, "archive", "archive all", "2026-10-19T05:00:00Z", "", "ok", "")
    record(tmp_path, DIRECT["address"], "2026-10-19T00:50:00Z", 200, sample("direct.rss"))
    record(tmp_path, SOCIAL["address"], "2026-10-19T05:00:00Z", 200, sample("reddit.atom"))

    rows = {row["via"]: row for row in news.feed_report(tmp_path)}

    assert rows[DIRECT["address"]] == {"via": DIRECT["address"], "group": "news", "runs": 3, "copies": 1,
                                       "copies_per_run": "0.33", "items": 3, "items_naming_a_system": 2,
                                       "share_naming_a_system": "0.67"}
    assert rows[SOCIAL["address"]]["runs"] == 1 and rows[SOCIAL["address"]]["share_naming_a_system"] == "1.00"   # "NVS-03" names NavIC


# ------------------------------------------------------------------ Latest-news JSON for the dashboard

def test_summary_from_cleans_html_and_drops_a_summary_that_only_repeats_the_title():
    text = "<p>GPS launch &amp; status</p>"
    assert summary_from(text, "GPS launch & status", "Example Daily") == ""

    long = "<div>" + ("word " * 90) + "</div>"
    words = summary_from(long, "", "")
    assert "<" not in words and len(words) <= 300 and words.endswith("…")


@pytest.mark.parametrize("title, summary, expected", [
    ("Japan launches a new QZSS satellite", "", "launch"),
    ("GPS outage reported by users", "", "satellite status and outages"),
    ("Galileo open service accuracy update", "", "signal and service"),
    ("NavIC contract awarded by the ministry", "", "programme and policy"),
    ("Unrelated headline", "A plain note with no rule words", "other"),
])
def test_category_of_uses_the_settings_rules_in_order(title, summary, expected):
    assert category_of(title, summary) == expected


def test_category_of_takes_the_first_matching_category():
    # "launch" is checked before "satellite status and outages".
    assert category_of("Launch failure update", "") == "launch"


def test_category_of_checks_the_headline_across_all_categories_before_the_summary():
    assert category_of("NavIC policy plan", "Launch date announced") == "programme and policy"


def test_claim_items_keep_old_items_and_every_named_constellation_without_dashboard_caps(monkeypatch):
    monkeypatch.setattr(news, "NEWS_ITEMS_PER_SYSTEM", 0)
    item = {"source_id": "alpha.example", "address": "https://alpha.example/old-story",
            "title": "BeiDou and GPS launch update", "summary": "", "outlet": "Alpha",
            "published_at": "2024-01-01T00:00:00Z", "fetched_at": "2026-10-20T12:00:00Z",
            "via": "https://alpha.example/feed", "social": False}

    claims = claim_items([item])

    assert claims == [{"source_id": "alpha.example", "address": "https://alpha.example/old-story",
                       "published_at": "2024-01-01T00:00:00Z", "title": "BeiDou and GPS launch update",
                       "category": "launch", "constellations": ["GPS", "BeiDou-3"]}]


def test_latest_news_keeps_items_for_constellations_that_still_have_room(monkeypatch):
    monkeypatch.setattr(news, "NEWS_ITEMS_PER_SYSTEM", 1)
    monkeypatch.setattr(news, "read_source_grades", lambda: [{"source_id": "alpha.example", "name": "Alpha",
                                                              "reliability": "C", "graded_by": "Team",
                                                              "graded_on": "2026-10-20", "reason": "Specialist source"}])
    monkeypatch.setattr(news, "candidate_rows", lambda: [
        {"source_id": "beta.example", "name": "Beta Feed", "kind": "press feed", "address": "https://beta.example/feed",
         "check_status": "403", "proposed_grade": "D", "grade_reason": "General news", "note": "watching"},
        {"source_id": "beta.example", "name": "Later duplicate row", "kind": "ignored", "address": "https://beta.example/other",
         "check_status": "200", "proposed_grade": "A", "grade_reason": "ignored", "note": "ignored"},
    ])
    items = [
        {"source_id": "alpha.example", "address": "https://alpha.example/gps-first", "title": "GPS launch notice",
         "summary": "first GPS item", "outlet": "Alpha", "published_at": "2026-10-20T10:00:00Z",
         "fetched_at": "2026-10-20T10:00:00Z", "via": "https://alpha.example/feed", "social": False},
        {"source_id": "alpha.example", "address": "https://alpha.example/michibiki",
         "title": "Japan's GPS satellite Michibiki put into orbit", "summary": "A full mission report",
         "outlet": "Alpha", "published_at": "2026-10-20T09:00:00Z", "fetched_at": "2026-10-20T09:10:00Z",
         "via": "https://alpha.example/feed", "social": False},
        {"source_id": "beta.example", "address": "https://beta.example/2", "title": "BeiDou service update",
         "summary": "Signal quality update", "outlet": "", "published_at": "", "fetched_at": "2026-10-20T12:00:00Z",
         "via": "https://beta.example/feed", "social": False},
    ]

    latest = latest_news(items)
    kept = latest["items"]

    assert latest["generated_at"] == "2026-10-20T12:00:00Z"
    assert [row["title"] for row in kept] == [
        "BeiDou service update",
        "GPS launch notice",
        "Japan's GPS satellite Michibiki put into orbit",
    ]
    assert kept[0]["constellations"] == ["BeiDou-3"] and kept[0]["grade_standing"] == "provisional"
    assert kept[1]["constellations"] == ["GPS"]
    assert kept[2]["constellations"] == ["QZSS"] and kept[2]["category"] == "launch"
    assert kept[2]["grade"] == "C" and kept[2]["grade_standing"] == "confirmed"
    assert all(row["address"].startswith("http") for row in kept)
    assert latest["sources"]["alpha.example"]["graded_by"] == "Team"
    assert latest["sources"]["beta.example"]["note"] == "watching"
    assert latest["sources"]["beta.example"]["kind"] == "press feed"


def test_source_grade_lookup_order_is_confirmed_then_candidate_then_record_then_not_graded(monkeypatch):
    monkeypatch.setattr(news, "NEWS_ITEMS_PER_SYSTEM", 10)
    monkeypatch.setattr(news, "read_source_grades", lambda: [
        {"source_id": "alpha.example", "name": "Alpha", "reliability": "B", "graded_by": "Team",
         "graded_on": "2026-10-20", "reason": "confirmed"},
    ])
    monkeypatch.setattr(news, "candidate_rows", lambda: [
        {"source_id": "beta.example", "name": "Beta Feed", "kind": "press feed", "address": "https://beta.example/feed",
         "check_status": "200", "proposed_grade": "C", "grade_reason": "candidate", "note": ""},
    ])
    record_rows = [{"source_id": "gamma.example", "address": "https://gamma.example/one", "published_at": "2026-10-20",
                    "claim": "status", "constellation": "GPS", "satellite": "", "checked_on": "2026-10-20",
                    "result": "held", "weight": "", "weight_reason": "", "evidence": "", "evidence_link": ""},
                   {"source_id": "gamma.example", "address": "https://gamma.example/two", "published_at": "2026-10-19",
                    "claim": "status", "constellation": "GPS", "satellite": "", "checked_on": "2026-10-20",
                    "result": "held", "weight": "", "weight_reason": "", "evidence": "", "evidence_link": ""},
                   {"source_id": "gamma.example", "address": "https://gamma.example/three", "published_at": "2026-10-18",
                    "claim": "status", "constellation": "GPS", "satellite": "", "checked_on": "2026-10-20",
                    "result": "held", "weight": "", "weight_reason": "", "evidence": "", "evidence_link": ""}]
    monkeypatch.setattr(news.source_record, "read_record", lambda: record_rows)

    items = [
        {"source_id": "alpha.example", "address": "https://alpha.example/story", "title": "GPS alpha notice",
         "summary": "", "outlet": "Alpha", "published_at": "2026-10-20T10:00:00Z",
         "fetched_at": "2026-10-20T12:00:00Z", "via": "https://alpha.example/feed", "social": False},
        {"source_id": "beta.example", "address": "https://beta.example/story", "title": "BeiDou beta notice",
         "summary": "", "outlet": "", "published_at": "2026-10-20T10:00:00Z",
         "fetched_at": "2026-10-20T12:00:00Z", "via": "https://beta.example/feed", "social": False},
        {"source_id": "gamma.example", "address": "https://gamma.example/story", "title": "GLONASS gamma notice",
         "summary": "", "outlet": "", "published_at": "2026-10-20T10:00:00Z",
         "fetched_at": "2026-10-20T12:00:00Z", "via": "https://gamma.example/feed", "social": False},
        {"source_id": "none.example", "address": "https://none.example/story", "title": "QZSS none notice",
         "summary": "", "outlet": "", "published_at": "2026-10-20T10:00:00Z",
         "fetched_at": "2026-10-20T12:00:00Z", "via": "https://none.example/feed", "social": False},
    ]

    latest = latest_news(items)
    by_source = {row["source_id"]: row for row in latest["items"]}

    assert by_source["alpha.example"]["grade"] == "B"
    assert by_source["alpha.example"]["grade_standing"] == "confirmed"
    assert by_source["beta.example"]["grade"] == "C"
    assert by_source["beta.example"]["grade_standing"] == "provisional"
    assert by_source["gamma.example"]["grade"] == "D"
    assert by_source["gamma.example"]["grade_standing"] == "provisional"
    assert by_source["gamma.example"]["grade_from"] == "record"
    assert by_source["none.example"]["grade"] == ""
    assert by_source["none.example"]["grade_standing"] == "not graded"
    assert latest["sources"]["alpha.example"]["graded_by"] == "Team"
    assert latest["sources"]["beta.example"]["reason"] == "candidate"


def test_latest_news_uses_record_grade_when_no_other_grade_and_adds_record_line(monkeypatch):
    monkeypatch.setattr(news, "read_source_grades", lambda: [])
    monkeypatch.setattr(news, "candidate_rows", lambda: [])
    monkeypatch.setattr(news.source_record, "read_record", lambda: [
        {"source_id": "record.example", "address": "https://record.example/one", "published_at": "2026-10-20",
         "claim": "status", "constellation": "GPS", "satellite": "", "checked_on": "2026-10-20", "result": "held",
         "weight": "", "weight_reason": "", "evidence": "", "evidence_link": ""},
        {"source_id": "record.example", "address": "https://record.example/two", "published_at": "2026-10-19",
         "claim": "status", "constellation": "GPS", "satellite": "", "checked_on": "2026-10-20", "result": "held",
         "weight": "", "weight_reason": "", "evidence": "", "evidence_link": ""},
        {"source_id": "record.example", "address": "https://record.example/three", "published_at": "2026-10-18",
         "claim": "status", "constellation": "GPS", "satellite": "", "checked_on": "2026-10-20", "result": "held",
         "weight": "", "weight_reason": "", "evidence": "", "evidence_link": ""},
    ])
    items = [{
        "source_id": "record.example",
        "address": "https://record.example/story",
        "title": "GPS service note",
        "summary": "A service update",
        "outlet": "Record source",
        "published_at": "2026-10-20T10:00:00Z",
        "fetched_at": "2026-10-20T10:10:00Z",
        "via": "https://record.example/feed",
        "social": False,
    }]

    latest = news.latest_news(items)

    assert latest["items"][0]["grade"] == "D"   # three held claims: D, never E on the way up
    assert latest["items"][0]["grade_standing"] == "provisional"
    assert latest["items"][0]["grade_from"] == "record"
    assert latest["sources"]["record.example"]["record_line"] == "D · 3 of 3 checked claims held · from the record, waiting for approval"


def test_latest_news_deduplicates_titles_and_prefers_non_social(monkeypatch):
    monkeypatch.setattr(news, "NEWS_ITEMS_PER_SYSTEM", 4)
    monkeypatch.setattr(news, "read_source_grades", lambda: [])
    monkeypatch.setattr(news, "candidate_rows", lambda: [])

    items = [
        {"source_id": "social.example", "address": "https://social.example/1", "title": "GPS outage   update",
         "summary": "", "outlet": "", "published_at": "2026-10-20T12:00:00Z", "fetched_at": "2026-10-20T12:00:00Z",
         "via": "https://reddit.com/post/1", "social": True},
        {"source_id": "press.example", "address": "https://press.example/1", "title": "gps outage update",
         "summary": "Details from the operator", "outlet": "Press", "published_at": "2026-10-20T11:59:00Z",
         "fetched_at": "2026-10-20T11:59:00Z", "via": "https://press.example/feed", "social": False},
        {"source_id": "other.example", "address": "https://other.example/1", "title": "QZSS service notice",
         "summary": "fresh", "outlet": "Other", "published_at": "2026-10-20T11:00:00Z",
         "fetched_at": "2026-10-20T11:00:00Z", "via": "https://other.example/feed", "social": False},
    ]

    latest = latest_news(items)
    kept = latest["items"]

    assert [row["title"] for row in kept] == ["gps outage update", "QZSS service notice"]
    assert kept[0]["source_id"] == "press.example"


def test_latest_news_leaves_out_items_older_than_the_max_age_and_keeps_missing_published_dates(monkeypatch):
    monkeypatch.setattr(news, "NEWS_ITEMS_PER_SYSTEM", 5)
    monkeypatch.setattr(news, "NEWS_MAX_AGE_DAYS", 365)
    monkeypatch.setattr(news, "read_source_grades", lambda: [])
    monkeypatch.setattr(news, "candidate_rows", lambda: [])

    items = [
        {"source_id": "old.example", "address": "https://old.example/1", "title": "GPS archived notice",
         "summary": "", "outlet": "", "published_at": "2025-09-01T00:00:00Z",
         "fetched_at": "2026-10-20T12:00:00Z", "via": "https://old.example/feed", "social": False},
        {"source_id": "fresh.example", "address": "https://fresh.example/1", "title": "GPS recent notice",
         "summary": "", "outlet": "", "published_at": "2026-10-10T00:00:00Z",
         "fetched_at": "2026-10-20T12:00:00Z", "via": "https://fresh.example/feed", "social": False},
        {"source_id": "nodate.example", "address": "https://nodate.example/1", "title": "GPS date not listed",
         "summary": "", "outlet": "", "published_at": "",
         "fetched_at": "2026-10-20T11:00:00Z", "via": "https://nodate.example/feed", "social": False},
    ]

    latest = latest_news(items)
    kept_titles = [row["title"] for row in latest["items"]]
    assert "GPS archived notice" not in kept_titles
    assert set(kept_titles) == {"GPS recent notice", "GPS date not listed"}


def test_latest_news_uses_summary_matching_for_substack_but_not_for_google_news_kind(monkeypatch):
    monkeypatch.setattr(news, "NEWS_ITEMS_PER_SYSTEM", 5)
    monkeypatch.setattr(news, "read_source_grades", lambda: [])
    monkeypatch.setattr(news, "candidate_rows", lambda: [])

    items = [
        {"source_id": "substack.example", "address": "https://substack.example/1", "title": "Weekly roundup",
         "summary": "BeiDou service and launch updates this week", "outlet": "Substack",
         "published_at": "2026-10-20T10:00:00Z", "fetched_at": "2026-10-20T10:05:00Z",
         "via": "https://substack.example/feed", "social": False, "kind": "Substack feed"},
        {"source_id": "googlenews.example", "address": "https://googlenews.example/1", "title": "Daily briefing",
         "summary": "GLONASS signal update covered here", "outlet": "Google News",
         "published_at": "2026-10-20T09:00:00Z", "fetched_at": "2026-10-20T09:05:00Z",
         "via": "https://news.google.com/rss/search?q=glonass", "social": False, "kind": "discovery feed"},
    ]

    latest = latest_news(items)
    assert [row["title"] for row in latest["items"]] == ["Weekly roundup"]
    assert latest["items"][0]["constellations"] == ["BeiDou-3"]


def test_an_old_copy_never_takes_a_recent_social_items_place(monkeypatch):
    monkeypatch.setattr(news, "NEWS_ITEMS_PER_SYSTEM", 5)
    monkeypatch.setattr(news, "read_source_grades", lambda: [])
    monkeypatch.setattr(news, "candidate_rows", lambda: [])

    items = [
        {"source_id": "social.example", "address": "https://social.example/1", "title": "GPS outage update",
         "summary": "", "outlet": "", "published_at": "2026-10-20T12:00:00Z",
         "fetched_at": "2026-10-20T12:00:00Z", "via": "https://reddit.com/r/gnss/.rss", "social": True},
        {"source_id": "press.example", "address": "https://press.example/1", "title": "GPS outage update",
         "summary": "", "outlet": "", "published_at": "2025-09-01T00:00:00Z",
         "fetched_at": "2025-09-01T00:00:00Z", "via": "https://press.example/feed", "social": False},
    ]

    assert [row["address"] for row in latest_news(items)["items"]] == ["https://social.example/1"]


def test_newsletter_text_is_matched_on_its_words_not_its_markup(monkeypatch):
    monkeypatch.setattr(news, "NEWS_ITEMS_PER_SYSTEM", 5)
    monkeypatch.setattr(news, "read_source_grades", lambda: [])
    monkeypatch.setattr(news, "candidate_rows", lambda: [])

    item = {"source_id": "substack.example", "address": "https://substack.example/2", "title": "Weekly roundup",
            "summary": '&lt;img alt="GPS"&gt; Rocket news only', "outlet": "Substack",
            "published_at": "2026-10-20T10:00:00Z", "fetched_at": "2026-10-20T10:05:00Z",
            "via": "https://substack.example/feed", "social": False, "kind": "Substack feed"}

    assert latest_news([item])["items"] == []


def test_one_article_under_several_titles_is_kept_once_but_another_outlets_shorter_headline_is_not():
    from evidence.news import _title_key, same_title

    same = [("Watch: How India fixes its 'GPS' tonight", 'Watch: How India fixes its "GPS" tonight'),
            ("ISRO’s ‘Smart Boy’ Rocket To Launch Key GPS Satellite", "ISRO's 'Smart Boy' Rocket To Launch Key GPS Satellite"),
            ("ISRO's GSLV rocket successfully places NVS-03 satellite into 'designated' orbit, NavIC constellation...",
             "ISROs GSLV rocket successfully places NVS-03 satellite into designated orbit, NavIC constellation restored"),
            ("Canada Opens Formal Talks on Galileo Access as Arctic GPS Accuracy Degrades to 1 Kilometer – Tech Times",
             "Canada Opens Formal Talks on Galileo Access as Arctic GPS Accuracy Degrades to 1 Kilometer"),
            ("𝐍𝐚𝐯𝐈𝐂 𝐈𝐒 𝐁𝐀𝐂𝐊 after eight months", "NavIC is back after eight months")]
    apart = [("ISRO Successfully Launches NVS-03 Satellite",
              "ISRO Successfully Launches NVS-03 Satellite; India’s NavIC Navigation System Restored After Months"),
             ("GPS outage", "GPS outage over the Baltic"),   # too short to be one article by its start alone
             ("Lockheed Martin ships GPS III SV10 to Cape Canaveral for launch",
              "Lockheed Martin ships GPS III SV11 to Cape Canaveral for launch"),
             ("इसरो ने नेविगेशन उपग्रह का काम पूरा किया", "इसरो ने नेविगेशन उपग्रह का कामा पूरा किया"),   # vowel signs differ
             ("", "Japan launches QZS-7")]

    assert all(same_title(_title_key(a), _title_key(b)) for a, b in same)
    assert not any(same_title(_title_key(a), _title_key(b)) for a, b in apart)


def test_a_source_with_no_checked_claims_is_not_graded_never_f(monkeypatch):
    """Xinhua, CGTN, China Daily and SCMP showed F with 0 of 3 claims checked (19 Nov 2026): only "could not check"
    rows in the record. No checked claim is no grade."""
    monkeypatch.setattr(news, "read_source_grades", lambda: [])
    monkeypatch.setattr(news, "candidate_rows", lambda: [])
    monkeypatch.setattr(news.source_record, "read_record", lambda: [
        {"source_id": "english.news.cn", "address": "https://english.news.cn/one", "published_at": "2026-10-20",
         "claim": "launch", "constellation": "BeiDou-3", "satellite": "", "checked_on": "2026-11-19",
         "result": "could not check", "weight": "", "weight_reason": "", "evidence": "", "evidence_link": ""}])
    items = [{"source_id": "english.news.cn", "address": "https://english.news.cn/story", "title": "BeiDou launch",
              "summary": "", "outlet": "Xinhua", "published_at": "2026-10-20T10:00:00Z",
              "fetched_at": "2026-10-20T10:10:00Z", "via": "https://news.google.com/rss", "social": False}]

    latest = news.latest_news(items)

    assert latest["items"][0]["grade"] == "" and latest["items"][0]["grade_standing"] == "not graded"
    assert "record_line" not in latest["sources"]["english.news.cn"]


def test_notice_fields_read_fields_in_any_order_and_any_case():
    reordered = ("nagu number: 2026048 nagu type: UNP_UNUFN start date event (utc): 2026-11-17 14:01 "
                 "end date event (utc): N/A satellite affected: GSAT0209 nagu subject: UNAVAILABLE FROM 2026-11-17 "
                 "UNTIL FURTHER NOTICE nagu referenced to: N/A signal(s) affected: ALL")
    fields = notice_fields(reordered)
    assert fields["number"] == "NAGU 2026048" and fields["satellites"] == ["GSAT0209"]
    assert fields["start"] == "2026-11-17 14:01" and fields["end"] == ""
    assert fields["subject"] == "UNAVAILABLE FROM 2026-11-17 UNTIL FURTHER NOTICE"


def test_a_notice_naming_several_satellites_reaches_each_of_them():
    both = NAGU_2026048.replace("SATELLITE AFFECTED: GSAT0209", "SATELLITE AFFECTED: GSAT0209, GSAT0210")
    notices = operator_notices([{"source_id": "gsc-europa.eu", "summary": both,
                                 "address": "https://www.gsc-europa.eu/nagu/2026048", "published_at": ""}])
    assert set(notices) == {"GSAT0209", "GSAT0210"} and notices["GSAT0210"]["number"] == "NAGU 2026048"
