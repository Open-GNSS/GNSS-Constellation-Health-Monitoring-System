"""Bluesky accounts of outlets already on the source list: read as feeds, filed under the outlet's own identity and grade.

They took the place of some X accounts once twitterapi.io shut down (19 Dec 2026). The sample is a cut of real feeds.
"""
from evidence import news
from evidence.archive import record
from evidence.confidence import read_source_grades
from evidence.news import collected_items, items_from, latest_news
from evidence.news_settings import POST_TITLE_CHARACTERS
from evidence.settings import CANDIDATE_BLUESKY_KIND
from evidence.sources import ARCHIVED_SOURCES, candidate_rows

ESA_NAVIGATION = "https://www.esa.int/rssfeed/Our_Activities/Navigation"
ACCOUNT = {"source_id": "esa.int", "name": "ESA Space Transport (@transport.esa.int on Bluesky)",
           "kind": CANDIDATE_BLUESKY_KIND, "address": "https://bsky.app/profile/transport.esa.int/rss",
           "check_type": "feed; application/xml"}
FETCHED = "2026-12-23T03:50:00Z"
LONG = ("Two more satellites are ready for their ride to orbit from Europe's Spaceport in French Guiana, where teams have "
        "finished fuelling them and will next place them on the launcher. They are Galileo satellites.")


def feed(*texts):
    items = "".join(f"<item><link>https://bsky.app/profile/transport.esa.int/post/{n}</link><description>{text}</description>"
                    f"<pubDate>22 Dec 2026 20:3{n} +0000</pubDate></item>" for n, text in enumerate(texts))
    return f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>x</title>{items}</channel></rss>'.encode()


def test_a_post_has_no_title_so_its_first_words_stand_in_and_bluesky_s_own_note_is_not_shown():
    posts = items_from(ACCOUNT, feed(LONG, "Galileo L18 lifts off&#xA;&#xA;[contains quote post or other embedded content]",
                                     "[contains quote post or other embedded content]"), FETCHED)

    assert len(posts) == 2                                       # a post that is only Bluesky's note says nothing
    assert posts[0]["title"].endswith("…") and len(posts[0]["title"]) <= POST_TITLE_CHARACTERS + 1
    assert posts[0]["summary"] == LONG and posts[0]["published_at"] == "2026-12-22T20:30:00Z"
    assert (posts[1]["title"], posts[1]["summary"]) == ("Galileo L18 lifts off", "Galileo L18 lifts off")
    assert {post["source_id"] for post in posts} == {"esa.int"} and {post["outlet"] for post in posts} == {ACCOUNT["name"]}


def test_only_posts_naming_a_navigation_system_reach_the_news_file_with_the_outlets_own_grade(tmp_path, monkeypatch):
    monkeypatch.setattr(news, "candidate_rows", lambda: [ACCOUNT])
    record(tmp_path, ACCOUNT["address"], FETCHED, 200, feed(LONG, "Ariane 6 will fly MetOp-SG-B1 in January 2027."))

    shown = latest_news(collected_items(tmp_path)[0])["items"]

    assert [item["constellations"] for item in shown] == [["Galileo"]]      # named only past the cut title
    assert (shown[0]["source_id"], shown[0]["grade"], shown[0]["grade_standing"]) == ("esa.int", "B", "confirmed")


def test_an_article_keeps_its_place_over_a_later_post_with_the_same_headline(tmp_path, monkeypatch):
    site = {**ACCOUNT, "name": "ESA", "kind": "official feed", "address": "https://www.esa.int/feed"}
    monkeypatch.setattr(news, "candidate_rows", lambda: [site, ACCOUNT])
    record(tmp_path, site["address"], FETCHED, 200, b"<rss><channel><item><title>New brain for Galileo</title>"
           b"<link>https://www.esa.int/brain</link><pubDate>Mon, 21 Dec 2026 10:00:00 +0000</pubDate></item></channel></rss>")
    record(tmp_path, ACCOUNT["address"], FETCHED, 200, feed("New brain for Galileo"))

    assert [i["address"] for i in latest_news(collected_items(tmp_path)[0])["items"]] == ["https://www.esa.int/brain"]


def test_an_article_naming_no_system_does_not_push_out_a_post_that_does(tmp_path, monkeypatch):
    site = {**ACCOUNT, "name": "ESA", "kind": "official feed", "address": "https://www.esa.int/feed"}
    monkeypatch.setattr(news, "candidate_rows", lambda: [site, ACCOUNT])
    headline = "Two more satellites are ready for their ride to orbit from Europe's Spaceport in French Guiana, where teams"
    record(tmp_path, site["address"], FETCHED, 200, f"<rss><channel><item><title>{headline}</title><link>https://www.esa.int/x"
           "</link><pubDate>Mon, 21 Dec 2026 10:00:00 +0000</pubDate></item></channel></rss>".encode())
    record(tmp_path, ACCOUNT["address"], FETCHED, 200, feed(LONG))

    assert [i["constellations"] for i in latest_news(collected_items(tmp_path)[0])["items"]] == [["Galileo"]]


def test_a_site_is_described_by_a_feed_that_still_answers():
    """The News page shows the note of a site's first row, so a closed feed never comes first while another one answers."""
    first, answering = {}, set()
    for row in candidate_rows():
        first.setdefault(row["source_id"], row)
        if row["check_status"] == "200":
            answering.add(row["source_id"])

    assert [s for s in sorted(answering) if first[s]["check_status"] == "404"] == []


def test_every_bluesky_account_is_filed_under_an_outlet_already_graded_and_read_with_the_news():
    accounts = {row["address"]: row for row in candidate_rows() if row["kind"] == CANDIDATE_BLUESKY_KIND}
    grades = {row["source_id"]: row["reliability"] for row in read_source_grades()}

    assert {address.split("/")[4]: row["source_id"] for address, row in accounts.items()} == {
        "planet4589.bsky.social": "planet4589.org", "esa.int": "esa.int", "transport.esa.int": "esa.int",
        "euspa.bsky.social": "euspa.europa.eu", "anatolyzak.bsky.social": "russianspaceweb.com"}
    assert all(row["proposed_grade"] == grades[row["source_id"]] for row in accounts.values())
    assert set(accounts) <= set(ARCHIVED_SOURCES["news"]) and not set(accounts) & set(ARCHIVED_SOURCES["social"])


def test_a_feed_that_closed_is_no_longer_fetched_but_its_archived_items_stay(tmp_path):
    assert ESA_NAVIGATION not in ARCHIVED_SOURCES["news"]        # 404 since 5 Nov 2026
    assert "https://www.esa.int/rss/latest-news-homepage.rss" in ARCHIVED_SOURCES["news"]
    body = (b"<rss><channel><item><title>Inside the Galileo Project</title><link>https://www.esa.int/a</link>"
            b"<pubDate>Wed, 21 Oct 2026 10:00:00 +0000</pubDate></item></channel></rss>")
    record(tmp_path, ESA_NAVIGATION, "2026-10-29T10:27:21Z", 200, body)
    record(tmp_path, ESA_NAVIGATION, "2026-11-05T01:50:17Z", 404)

    assert [item["title"] for item in collected_items(tmp_path)[0]] == ["Inside the Galileo Project"]
