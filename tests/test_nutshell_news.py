"""The News card's numbers: every story in one row, counted once, inside the 90 days, placed by the words it says."""
from datetime import datetime, timedelta, timezone

from ui import nutshell_news as nn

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
