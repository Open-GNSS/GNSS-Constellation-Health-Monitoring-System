"""The News card's numbers: every story in one row, counted once, inside the 90 days, placed by the words it says."""
import re
from base64 import b64decode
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


def test_each_story_once_in_one_row_inside_the_window():
    found = nn.dots(ITEMS, "NavIC", NOW)
    assert len(found) == 3   # the two outage reports are one story; the old one and GPS's are left out
    assert sum(sum(1 for dot in found if dot["row"] == row) for row in nn.ROWS) == len(found)
    dates = [dot["date"] for dot in found]
    assert dates == sorted(dates, reverse=True) and all(NOW - timedelta(days=90) <= d <= NOW for d in dates)
    service = found[0]
    assert service["row"] == "affects service now" and service["outlets"] == 2 and service["grade"] == "B"
    assert service["date"] == NOW - timedelta(days=3)   # a story is dated by its first report
    assert [w.casefold() for w in service["words"]] == ["signals"]
    assert {dot["row"] for dot in found[1:]} == {"plans and policy", "background"}
    assert next(dot for dot in found if dot["row"] == "background")["words"] == []
    assert all(nn.X0 <= nn._x(d, NOW) <= nn.X1 for d in dates)


def test_title_counts_service_stories():
    found = nn.dots(ITEMS, "NavIC", NOW)
    assert nn.title(found, "NavIC") == "One story in 90 days is about NavIC's signals or service"
    assert nn.title([], "QZSS") == "No stories in 90 days are about QZSS's signals or service"


def test_no_card_without_stories(monkeypatch):
    monkeypatch.setattr(nn.news, "load_news", lambda: ({"items": ITEMS[-1:]}, ""))
    assert nn.card("NavIC", None, None, 4) is None


def capped(days_back, n=NEWS_ITEMS_PER_SYSTEM):
    """A file holding n NavIC items, the oldest `days_back` days old: at n = the cap, what is older was left out."""
    return [_item("NavIC satellite signals restored after outage", days_back * i / (n - 1), f"Paper {i}") for i in range(n)]


def svg(html):
    """The picture inside the card, which is an image."""
    return b64decode(re.search(r'base64,([^"]+)', html).group(1)).decode()


def drawn(items, monkeypatch, system="NavIC", zone=timezone.utc):
    """The card's words and its picture's; None with no card."""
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
    read_aloud = re.search(r'alt="(Stories[^"]*)"', html).group(1)
    return " ".join(unescape(" ".join([read_aloud, *(re.sub(r"<[^>]+>", " ", part) for part in (svg(html), html))])).split())


def test_the_card_says_the_period_the_file_covers_when_it_stops_short_of_90_days(monkeypatch):
    """On 26 Dec NavIC's newest 150 items reached back to 31 Oct, and the card said "in 90 days"."""
    said = drawn(capped(55), monkeypatch)
    assert "One story, back to 10 Oct 2026, is about NavIC's signals or service" in said
    assert f"from the newest {NEWS_ITEMS_PER_SYSTEM} news items" in said
    assert "Stories about NavIC back to 10 Oct 2026" in said and "Back to 10 Oct" in said
    assert "90 days" not in said


@pytest.mark.parametrize("items", [ITEMS[:4], capped(120), capped(90), capped(55, NEWS_ITEMS_PER_SYSTEM - 1)],
                         ids=["a few items", "capped beyond 90 days", "capped at 90 days", "one short of the cap"])
def test_a_file_that_covers_90_days_reads_90_days(items, monkeypatch):
    said = drawn(items, monkeypatch)
    assert "in 90 days" in said and "Stories about NavIC over the last 90 days" in said
    assert "ack to" not in said and "newest 150" not in said


def test_the_time_axis_starts_where_the_file_does(monkeypatch):
    since = NOW - timedelta(days=55)
    assert nn._x(since, NOW, since) == nn.X0 and nn._x(NOW, NOW, since) == nn.X1
    html = svg(nn.picture(nn.dots(capped(55), "NavIC", NOW), "NavIC", NOW, since, "10 Oct 2026"))
    marks = [float(x) for x in re.findall(r'cx="([\d.]+)"', html)]
    assert min(marks) == nn.X0                      # the oldest story stands at the axis's start, with no empty time before it
    assert ">Oct<" not in html and ">Nov<" in html  # October began before the file does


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
    many = [{"row": nn.ROWS[0]}] * 13
    assert nn.title(many, "NavIC", "31 Oct 2026") == "13 stories, back to 31 Oct 2026, are about NavIC's signals or service"


def test_the_method_says_what_the_rules_do(monkeypatch):
    """Its order of rows, its headline before its summary and its rule for a satellite's name, each against impact()."""
    said, label = drawn(ITEMS[:4], monkeypatch), {row: name for row, name, *_ in nutshell_settings.NEWS_ROWS}
    placed = lambda title, summary="": label[news_stories.impact({"title": title, "summary": summary})[0]]
    first, second, third = placed("Launch, signals and contract"), placed("Signals and contract"), placed("Contract")
    assert f"“{first}” comes first, then “{second}”, then “{third}”" in said
    assert placed("Contract", "Launch and signals") == third and "only when the headline has none of them, in its summary" in said
    assert f"goes to “{placed('NVS-03 explained')}” when its headline names a satellite, and otherwise to “{placed('Explained')}”" in said


def test_the_grade_tooltip_explains_every_grade_a_story_can_have():
    """NavIC's newest story read "best source grade F" beside a tooltip that stopped at C."""
    assert dict(nutshell_settings.TIPS["grade"][1]) == RELIABILITY_GRADES


def test_a_story_at_the_start_of_the_axis_is_drawn_whole():
    assert nn.X0 - nn._radius(99) >= 0   # the largest dot; the picture's left edge is 0


def test_a_story_its_source_dates_ahead_stands_at_today():
    assert nn._x(NOW + timedelta(days=2), NOW, NOW - timedelta(days=55)) == nn.X1


@pytest.mark.parametrize("grade, said", [("F", "no source with enough evidence to grade yet"), ("", "no source graded yet"),
                                         ("E", "best source grade E"), ("C", "best source grade C")])
def test_a_story_whose_best_source_is_f_says_there_is_too_little_evidence(grade, said):
    assert nn._facts({"date": NOW, "outlets": 2, "grade": grade}).endswith(f"2 outlets · {said}")
