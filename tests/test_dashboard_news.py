"""The dashboard news helpers: loading, safe markup, and pure filtering."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re

import pytest

from evidence.source_record import Counts
from ui import news as news_ui


def _item(**changes):
    row = {
        "constellations": ["QZSS"],
        "category": "launch",
        "title": "Japan launches QZS satellite",
        "summary": "Mission update",
        "outlet": "Example outlet",
        "source_id": "example.com",
        "address": "https://example.com/story",
        "published_at": "2026-10-20T10:00:00Z",
        "fetched_at": "2026-10-20T10:15:00Z",
        "via": "https://feed.example/rss",
        "grade": "C",
        "grade_standing": "confirmed",
    }
    row.update(changes)
    return row


def test_load_news_from_a_missing_path_returns_a_problem_sentence():
    data, problem = news_ui.load_news("/this/path/does/not/exist.json")

    assert data == {} and "could not be read" in problem


def test_load_news_from_bad_json_returns_a_problem_sentence(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not-json", encoding="utf-8")

    data, problem = news_ui.load_news(str(bad))

    assert data == {} and "not valid JSON" in problem


def test_load_news_skips_items_not_in_the_expected_shape_and_normalises_sources(tmp_path):
    file = tmp_path / "latest_news.json"
    file.write_text(json.dumps({
        "generated_at": "2026-10-20T10:00:00Z",
        "items": [
            _item(),
            {"title": "Missing source id", "address": "https://x.example/1", "category": "launch",
             "constellations": ["QZSS"]},
            "not-a-dict",
        ],
        "sources": {"example.com": {"name": "Example"}, "bad": "words"},
        "rules": {"launch": ["launch"], "other": []},
    }), encoding="utf-8")

    data, problem = news_ui.load_news(str(file))

    assert problem == ""
    assert len(data["items"]) == 1
    assert data["sources"]["example.com"] == {"name": "Example"}
    assert data["sources"]["bad"] == {}
    assert data["invalid_items"] == 2


def test_item_html_escapes_text_and_only_draws_http_links():
    html = news_ui.item_html(
        _item(title='<script>alert("x")</script>', address="javascript:alert(1)"),
        {"name": "Source", "kind": "feed", "grade": "C", "grade_standing": "confirmed", "reason": "", "graded_by": "", "note": ""},
        is_new=True,
    )

    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "javascript:alert(1)" not in html and "Read the article" not in html


@pytest.mark.parametrize("grade, said", [("F", "judging it needs 7"), ("", "judging it needs 7"), ("C", "none confirmed wrong<")])
def test_a_source_says_what_its_record_holds_beside_the_reason_for_its_grade(monkeypatch, grade, said):
    monkeypatch.setattr(news_ui, "records", lambda: {"example.com": Counts(launches=3, others=1, wrong=0)})
    html = news_ui.source_html({"source_id": "example.com"}, {"name": "Source", "grade": grade, "grade_standing": "confirmed",
                                                              "reason": "GNSS trade press"})

    assert "<b>Its record today:</b> 3 different launches in five years reported correctly, 1 status report that another source reported too" in html
    assert said in html and (not grade or "GNSS trade press" in html)


def test_a_source_nothing_could_be_checked_of_shows_no_record(monkeypatch):
    monkeypatch.setattr(news_ui, "records", lambda: {"example.com": Counts(0, 0, 0)})
    assert "Its record" not in news_ui.source_html({"source_id": "example.com"}, {"grade": "C", "grade_standing": "confirmed"})
    assert "Its record" not in news_ui.source_html({"source_id": "other.com"}, {"grade": "C", "grade_standing": "confirmed"})


def test_the_legend_says_the_rule_and_which_numbers_are_our_own():
    legend = news_ui.grade_legend_html()
    assert "7 different launches reported correctly with none wrong (11 with one wrong)" in legend
    assert "17 events reported correctly with none wrong (24 with one wrong)" in legend
    assert "31 Jan 2027" in legend and "our own choices" in legend and "Too little evidence never lowers a grade" in legend


def test_item_html_uses_distinct_tooltip_ids_per_item_key():
    one = news_ui.item_html(_item(address="https://example.com/one"),
                            {"name": "Source", "kind": "feed", "grade": "C", "grade_standing": "confirmed",
                             "reason": "", "graded_by": "", "note": ""})
    two = news_ui.item_html(_item(address="https://example.com/two"),
                            {"name": "Source", "kind": "feed", "grade": "C", "grade_standing": "confirmed",
                             "reason": "", "graded_by": "", "note": ""})
    card_one = re.search(r'id="(tt-[^"]+)"', one).group(1)
    card_two = re.search(r'id="(tt-[^"]+)"', two).group(1)

    assert card_one != card_two


def test_impact_body_html_uses_get_for_source_id():
    row = _item()
    row.pop("source_id")
    row["_new"] = False
    html = news_ui.impact_body_html([row], {"example.com": {"name": "Example"}})

    assert "news-list" in html


def test_filter_items_applies_impact_grade_date_and_new_only():
    now = datetime(2026, 10, 20, 12, 0, tzinfo=timezone.utc)
    seen = datetime(2026, 10, 20, 9, 0, tzinfo=timezone.utc)
    rows = [
        _item(title="Launch one", category="launch", grade_standing="confirmed",
              published_at="2026-10-20T08:00:00Z", fetched_at="2026-10-20T08:05:00Z"),
        _item(title="Signal two", category="signal and service", grade_standing="provisional",
              published_at="2026-10-01T08:00:00Z", fetched_at="2026-10-01T08:05:00Z"),
        _item(title="Policy three", category="programme and policy", grade_standing="not graded",
              published_at="", fetched_at="2025-11-01T08:05:00Z"),
        _item(title="Old launch", category="launch", grade_standing="confirmed",
              published_at="2025-12-01T08:00:00Z", fetched_at="2025-12-01T08:05:00Z"),
    ]

    kept = news_ui.filter_items(rows, "QZSS", {"changes the constellation", "affects service now", "plans and policy"},
                                {"confirmed", "provisional", "not graded"}, "1 year", False, seen, now)
    assert len(kept) == 4

    kept = news_ui.filter_items(rows, "QZSS", {"changes the constellation"}, {"confirmed", "provisional", "not graded"},
                                "1 year", False, seen, now)
    assert [row["title"] for row in kept] == ["Launch one", "Old launch"]

    kept = news_ui.filter_items(rows, "QZSS", {"changes the constellation", "affects service now"}, {"confirmed"},
                                "1 year", False, seen, now)
    assert [row["title"] for row in kept] == ["Launch one", "Old launch"]

    kept = news_ui.filter_items(rows, "QZSS", {"changes the constellation", "affects service now", "plans and policy"},
                                {"confirmed", "provisional", "not graded"}, "30 days", False, seen, now)
    assert [row["title"] for row in kept] == ["Launch one", "Signal two"]

    kept = news_ui.filter_items(rows, "QZSS", {"changes the constellation", "affects service now", "plans and policy"},
                                {"confirmed", "provisional", "not graded"}, "1 year", True, seen, now)
    assert [row["title"] for row in kept] == []


def test_seen_note_takes_only_seen_time_and_as_of_line_returns_markup_only():
    now = datetime(2026, 10, 20, 12, 0, tzinfo=timezone.utc)

    note = news_ui.seen_note(now)
    as_of = news_ui.as_of_line("2026-10-20T10:00:00Z", now)

    assert "last visit" in note
    assert isinstance(as_of, str) and "News as of" in as_of


def test_sorting_rules_html_includes_a_closed_grade_legend_for_a_to_f():
    html = news_ui.sorting_rules_html()

    assert '<details class="news-grade-legend"><summary>How grades work</summary>' in html
    for grade in ("A", "B", "C", "D", "E", "F"):
        assert f"<th>{grade}</th>" in html


def test_one_story_lists_each_source_with_what_it_said_and_what_was_taken():
    rows = [_item(source_id="a.com", outlet="A News", title="Japan launches QZS-7 satellite", _new=False),
            _item(source_id="b.com", outlet="B Times", title="QZS-7 lifts off on H3", grade="B",
                  address="https://b.com/x", summary="", _new=True)]
    html = news_ui.impact_body_html(rows, {"a.com": {"name": "A"}, "b.com": {"name": "B"}})

    assert html.count('class="news-item') == 3               # the story and its two sources
    assert "2 sources · B Times, A News" in html and "1 new" in html
    assert "<mark>QZS-7</mark>" in html                        # the word the reports share
    assert "What the dashboard took from it" in html and "Taken as a report that a launch happened (“launches QZS-7”)" in html


def test_an_outlet_s_site_and_its_own_account_count_as_one_source():
    rows = [_item(source_id="esa.int", outlet="ESA: latest news", title="Galileo L18 lifts off", _new=False),
            _item(source_id="esa.int", outlet="ESA (@esa.int on Bluesky)", title="Galileo L18 lifts off on Ariane 6",
                  address="https://b.com/x", _new=False)]
    html = news_ui.impact_body_html(rows, {"esa.int": {"name": "ESA"}})

    assert html.count('class="news-item') == 3               # both reports stay listed
    assert "1 source · ESA" in html and "2 sources" not in html
    between = _item(source_id="b.com", outlet="B Times", title="Galileo L18 lifts off tonight", address="https://b.com/y", _new=False)
    story = {"headline": "Galileo L18 lifts off", "summary": "", "items": [rows[0], between, rows[1]], "words": set()}
    assert "2 sources · ESA: latest news, B Times · latest" in news_ui.story_html(story, {})   # in the story's own order


def test_an_old_article_found_late_is_not_new_but_a_fresh_one_is():
    """Google News re-listed the 31 Oct NVS-03 launch stories on 9 Nov: fetched after the visit, published long before."""
    now = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
    seen = datetime(2026, 11, 9, 9, 0, tzinfo=timezone.utc)
    late = _item(published_at="2026-10-31T07:00:00Z", fetched_at="2026-11-09T22:44:00Z")
    fresh = _item(published_at="2026-11-09T21:00:00Z", fetched_at="2026-11-09T22:44:00Z")
    lagged = _item(published_at="2026-11-09T05:00:00Z", fetched_at="2026-11-09T10:00:00Z")   # 4 h before the visit
    undated = _item(published_at="", fetched_at="2026-11-09T22:44:00Z")

    assert not news_ui.is_new(late, seen, now)
    assert news_ui.is_new(fresh, seen, now) and news_ui.is_new(lagged, seen, now) and news_ui.is_new(undated, seen, now)
    assert not news_ui.is_new(late, None, now) and news_ui.is_new(fresh, None, now)   # no visit stored: last 24 hours


def test_with_no_news_file_the_cards_claim_nothing_about_notices(monkeypatch):
    from ui import news
    monkeypatch.setattr(news, "load_news", lambda: ({}, "the news file could not be read"))
    assert news.operator_notices("Galileo") == ({}, None)   # no Reason row: we did not read the notices
    monkeypatch.setattr(news, "load_news", lambda: ({"items": [], "sources": {}, "rules": {}}, ""))
    assert news.operator_notices("Galileo") == ({}, None)   # an older file, written before notices were read
    held = {"GSAT0209": {"number": "NAGU 2026048"}}
    monkeypatch.setattr(news, "load_news", lambda: ({"items": [], "notices": held}, ""))
    notices, place = news.operator_notices("BeiDou-3 MEO")
    assert notices == held and "CSNO-TARC" in place["words"]


def test_the_news_page_says_since_when_x_has_not_been_read():
    line = news_ui.x_closed_words()
    assert "X posts not read since 19 Dec 2026 06:56 UTC" in line and "twitterapi" not in line
    view = (Path(__file__).resolve().parent.parent / "views" / "news.py").read_text(encoding="utf-8")
    assert 'surfaces.notice(news.x_closed_words(), "idle")' in view


def test_the_news_page_of_beidous_medium_orbit_part_reads_the_constellations_news():
    """News is filed by constellation: filtered by the part's own name, BeiDou-3 MEO's page was empty (24 Dec)."""
    from ui import systems
    page = (Path(news_ui.__file__).parents[1] / "views" / "news.py").read_text(encoding="utf-8")
    item = _item(constellations=["BeiDou-3"], published_at="2026-10-20T10:00:00Z")

    assert systems.system_of("BeiDou-3 MEO") in item["constellations"]
    assert "system = shell.systems.system_of(scope)" in page and 'filter_items(data["items"], system,' in page


def test_a_source_with_too_little_evidence_says_so_and_is_not_shown_green():
    """Grade F read "Grade F · confirmed" in green, as if distrust had been confirmed."""
    row = _item(grade="F", grade_standing="confirmed")
    html = news_ui.item_html(row, {"name": "Source", "grade": "F", "grade_standing": "confirmed", "reason": "r"})
    closed = html[:html.index("</summary>")]
    assert "Not enough evidence to grade yet" in closed and "Grade F" not in closed and "confirmed" not in closed
    assert '<span class="chip idle">Not enough evidence to grade yet</span>' in html
    assert "Grade F, cannot be judged yet · confirmed" in html      # the opened source keeps the letter
    assert "Grade C · confirmed" in news_ui.item_html(_item(grade="C", grade_standing="confirmed"), {"name": "S"})
