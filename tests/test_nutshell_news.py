"""The News card's numbers: every story in one row, counted once, inside the 90 days, placed by the words it says."""
import re
from datetime import datetime, timedelta, timezone
from html import unescape

import pytest

from evidence import news_stories
from evidence.news_settings import NEWS_ITEMS_PER_SYSTEM
from evidence.settings import RELIABILITY_GRADES
from ui import nutshell_news as nn
from ui import nutshell_settings, shell

NOW = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)


def _item(title, days_ago, outlet, grade="C", constellations=("NavIC",)):
    return {"title": title, "summary": "", "address": "https://example.org/" + outlet, "source_id": outlet + ".org",
            "outlet": outlet, "category": "other", "constellations": list(constellations), "grade": grade,
            "grade_standing": "confirmed", "published_at": f"{NOW - timedelta(days=days_ago):%Y-%m-%dT%H:%M:%SZ}"}


ITEMS = [
    _item("NavIC satellite signals restored after outage", 2, "ESA Watch", grade="B"),
    _item("NavIC satellite signals restored after outage, operator says", 3, "Space Daily"),
    _item("Contract signed for the next NavIC procurement", 20, "Trade Weekly"),
    _item("Explainer: NavIC chips in phones", 40, "Phone Mag"),
    _item("Old NavIC outage story", 120, "Archive Times"),          # outside the 90 days
    _item("GPS signals jammed over the sea", 1, "Sea News", constellations=("GPS",)),   # another constellation
]


def test_each_story_once_inside_the_window():
    found = nn.told(ITEMS, "NavIC", NOW)
    assert len(found) == 3   # the two outage reports are one story; the old one and GPS's are left out
    dates = [story["date"] for story in found]
    assert dates == sorted(dates, reverse=True) and all(NOW - timedelta(days=90) <= d <= NOW for d in dates)
    service = found[0]
    assert service["row"] == nn.SERVICE and service["outlets"] == 2 and service["grade"] == "B" and not service["jamming"]
    assert service["date"] == NOW - timedelta(days=3)   # a story is dated by its first report
    assert [w.casefold() for w in service["words"]] == ["signals"]
    assert {story["row"] for story in found[1:]} == {"plans and policy", "background"}
    assert next(story for story in found if story["row"] == "background")["words"] == []


def test_title_counts_service_stories():
    found = nn.told(ITEMS, "NavIC", NOW)
    assert nn.title(found, "NavIC") == "One story in 90 days is about NavIC's signals or service, none about jamming or spoofing"
    assert nn.title([], "QZSS") == "No stories in 90 days are about QZSS's signals or service"


@pytest.mark.parametrize("headline, said", [
    ("GPS jamming hits northern Europe", True), ("Fake GPS signals hit UK airlines 2,355 times", True), ("Ships spoofed off Hormuz", True),
    ("Russia suspected of chilling GPS hack on 2,355 UK flights", True), ("2 355 incydentów fałszowania sygnału GPS", True),
    ("Moon launch tore a hole in the atmosphere so huge it disrupted GPS signals", False), ("Receivers at Jammertest 2026", False),
    ("NavIC satellite signals restored after outage", False)])
def test_a_story_is_about_jamming_when_its_headline_says_so(headline, said):
    assert nn.told([_item(headline, 1, "Paper")], "NavIC", NOW)[0]["jamming"] is said


def test_the_title_says_jamming_only_when_more_than_half_of_the_stories_are():
    stories = lambda jam, rest: [{"row": nn.SERVICE, "jamming": True}] * jam + [{"row": nn.SERVICE, "jamming": False}] * rest   # noqa: E731
    assert nn.title(stories(3, 2), "GPS") == "Most news about GPS's signals is about jamming and spoofing"
    assert nn.title(stories(2, 2), "GPS") == "Four stories in 90 days are about GPS's signals or service"
    assert nn.title(stories(1, 0), "GPS") == "One story in 90 days is about GPS's signals or service"   # one is not "most"


def test_the_lines_leave_out_the_same_news_told_twice_and_notices_come_last():
    def story(headline, outlets=1):
        return {"headline": headline, "outlets": outlets}
    listed = nn.lines([story("NOTICE ADVISORY TO GALILEO USERS (NAGU) 2026056", 9), story("Fake GPS signals hit UK airlines 2,355 times", 2),
                       story("Russia suspected of spoofing more than 2,300 flights", 16), story("Ships show up on land near Hormuz")])
    assert [s["headline"][:6] for s in listed] == ["Russia", "Ships ", "NOTICE"]


def test_no_card_without_stories(monkeypatch):
    monkeypatch.setattr(nn.news, "load_news", lambda: ({"items": ITEMS[-1:]}, ""))
    assert nn.card("NavIC", None, None, 4) is None


def capped(days_back, n=NEWS_ITEMS_PER_SYSTEM):
    """A file holding n NavIC items, the oldest `days_back` days old: at n = the cap, what is older was left out."""
    return [_item("NavIC satellite signals restored after outage", days_back * i / (n - 1), f"Paper {i}") for i in range(n)]


def drawn(items, monkeypatch, system="NavIC", zone=timezone.utc):
    """The card's words; None with no card."""
    class At(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz)
    monkeypatch.setattr(nn, "datetime", At)
    monkeypatch.setattr(shell, "viewer_zone", lambda: zone)
    monkeypatch.setattr(nn.news, "load_news", lambda: ({"items": items}, ""))
    html = nn.card(system, None, None, 4)
    if html is None:
        return None
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def test_the_card_says_the_period_the_file_covers_when_it_stops_short_of_90_days(monkeypatch):
    """On 26 Dec NavIC's newest 150 items reached back to 31 Oct, and the card said "in 90 days"."""
    said = drawn(capped(55), monkeypatch)
    assert "One story, back to 10 Oct 2026, is about NavIC's signals or service" in said
    assert f"From the newest {NEWS_ITEMS_PER_SYSTEM} news items" in said
    assert "90 days" not in said


@pytest.mark.parametrize("items", [ITEMS[:4], capped(120), capped(90), capped(55, NEWS_ITEMS_PER_SYSTEM - 1)],
                         ids=["a few items", "capped beyond 90 days", "capped at 90 days", "one short of the cap"])
def test_a_file_that_covers_90_days_reads_90_days(items, monkeypatch):
    said = drawn(items, monkeypatch)
    assert "in 90 days" in said
    assert "ack to" not in said and "newest 150" not in said


def test_the_card_dates_the_file_as_the_news_page_does(monkeypatch):
    """10 Oct 20:30 UTC is 11 Oct in India: both pages say the reader's day."""
    india = timezone(timedelta(hours=5, minutes=30))
    items = capped(54 + 15.5 / 24)
    page = nn.news.cut_words(items, "90 days", NOW, india)
    assert page.endswith("back to 11 Oct 2026") and "back to 11 Oct 2026" in drawn(items, monkeypatch, zone=india)


@pytest.mark.parametrize("items", [[], ITEMS[5:]], ids=["no items", "none of this constellation"])
def test_a_file_without_its_news_makes_no_card(items, monkeypatch):
    assert drawn(items, monkeypatch) is None


def test_a_file_whose_150_items_came_at_once_still_draws(monkeypatch):
    assert "back to 4 Dec 2026" in drawn(capped(0), monkeypatch)


def test_a_cut_title_with_none_and_with_many():
    assert nn.title([], "NavIC", "31 Oct 2026") == "No stories, back to 31 Oct 2026, are about NavIC's signals or service"
    many = [{"row": nn.SERVICE, "jamming": False}] * 13
    assert nn.title(many, "NavIC", "31 Oct 2026") == "13 stories, back to 31 Oct 2026, are about NavIC's signals or service, none about jamming or spoofing"


def test_the_method_says_what_the_rules_do(monkeypatch):
    """Its order of rows, its headline before its summary and its rule for a satellite's name, each against impact()."""
    said, label = drawn(ITEMS[:4], monkeypatch), dict(nutshell_settings.NEWS_ROWS)
    placed = lambda title, summary="": label[news_stories.impact({"title": title, "summary": summary})[0]]
    first, second, third = placed("Launch, signals and contract"), placed("Signals and contract"), placed("Contract")
    assert f"“{first}” comes first, then “{second}”, then “{third}”" in said
    assert placed("Contract", "Launch and signals") == third and "only when the headline has none of them, in its summary" in said
    assert f"goes to “{placed('NVS-03 explained')}” when its headline names a satellite, and otherwise to “{placed('Explained')}”" in said


def test_the_grade_tooltip_explains_every_grade_a_story_can_have():
    """NavIC's newest story read "best source grade F" beside a tooltip that stopped at C."""
    assert dict(nutshell_settings.TIPS["grade"][1]) == RELIABILITY_GRADES


@pytest.mark.parametrize("grade, said", [("F", "no source with enough evidence to grade yet"), ("", "no source graded yet"),
                                         ("E", "best source grade E"), ("C", "best source grade C")])
def test_a_story_whose_best_source_is_f_says_there_is_too_little_evidence(grade, said):
    assert nn._facts({"date": NOW, "outlets": 2, "grade": grade}).endswith(f"2 outlets · {said}")
