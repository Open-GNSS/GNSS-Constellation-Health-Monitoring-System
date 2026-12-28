"""The News page on one whole published news file (tests/real_day.py): what a reader may and may not see on it."""
import csv
import json
import re
from datetime import timedelta

import pytest

from evidence.news_settings import NEWS_ITEMS_PER_SYSTEM
from evidence.settings import RELIABILITY_GRADES
from evidence.source_record import Score
from real_day import NOW, saved
from test_dashboard_shell import ROOT, segmented_controls_rerun  # noqa: F401 (fixture)
from test_real_day import opened, words
from ui import glossary_settings, news, nutshell_settings, shelf_settings
from ui.systems import SYSTEMS

FILE = json.loads(saved("latest_news.json"))
# How we work inside: names, tools and proposals still to be decided. "Aditya" is left out: Aditya-L1 is a spacecraft.
INSIDE = re.compile(r"claude|sumanth|varma|adithya|at .{0,20} request|approvals? page|for approval|administration console|"
                    r"weekly (?:job|source record)|shortlisted|b bar|grade set by a person|waiting for|(?:raise|drop) \S+ from [A-F]|"
                    r"x-discovery|arguable|no grade proposed|discovery feed|twitterapi|latest_news\.json|issue \d", re.I)
KINDS = re.compile(r"advisor|document|bod(?:y|ies)|press|news|media|posts?\b|author|intergovernmental|scientific", re.I)


def source_of(source_id):
    return re.sub(r"<[^>]+>", " ", news.source_html({"source_id": source_id}, FILE["sources"][source_id]))


@pytest.mark.parametrize("scope", [parts[0] for parts in SYSTEMS.values()])
def test_no_word_of_how_we_work_reaches_the_page(real_day, scope):
    """Every story of the year, every source opened: the published file holds these words, the page must not."""
    assert INSIDE.search(json.dumps(FILE["sources"]))
    with real_day.at():
        at = opened("News", scope=scope, _news_date_was="1 year")
    page = " | ".join(words(at))
    assert "Who reported it" in page and "Why this grade" in page
    assert not (found := INSIDE.search(page)), page[max(0, found.start() - 80):found.end() + 80]
    assert "affects service now" not in page.lower()       # a claim the word rules cannot keep
    assert not re.search(r"&amp;\w+;|\b0\d (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b", page)


def test_no_word_of_how_we_work_is_said_of_any_source_in_the_file():
    for source_id in FILE["sources"]:
        assert not INSIDE.search(source_of(source_id)), source_of(source_id)


RECORD = {"isro.gov.in": (2, 2), "global.jaxa.jp": (1, 1), "thehindu.com": (16, 16), "timesofindia.indiatimes.com": (6, 7),
          "dtnext.in": (1, 1)}   # {source: (held, checked)}: made up, since the record in the repository grows each week


@pytest.mark.parametrize("source_id, why", [
    ("isro.gov.in", "2 of 2 checked claims held; too few yet for A"),   # its reason in the file still says 0 claims
    ("gsc-europa.eu", "None of its claims has been checked yet"),
    ("thehindu.com", "16 of 16 checked claims held"),
    ("timesofindia.indiatimes.com", "6 of 7 checked claims held"),      # not the 7 of 7 of the day its grade moved
    ("dtnext.in", "1 of 1 checked claims held; judging it needs 3"),
    ("x.com/Septentrio", "Social media"),
    ("eu-space.europa.eu", "The EU Space Programme's own site (European Commission and EUSPA)"),
    ("x.com/Stellarixorine", "3 of 3 checked launch posts held in 24 months"),
    ("euspa.europa.eu", "Galileo's service provider"),
])
def test_a_source_shows_one_plain_reason_counted_from_the_record(source_id, why, monkeypatch):
    monkeypatch.setattr(news, "checked_claims", lambda: {name: Score(checked, held, 0.9, checked - held)
                                                         for name, (held, checked) in RECORD.items()})
    assert news.plain_reason(source_id, FILE["sources"][source_id]) == why


def test_no_reason_in_the_source_tables_brings_how_we_work_to_the_page():
    """Every reason written so far, whether or not its source is in the news today."""
    for table, column in (("source_grades.csv", "reason"), ("source_candidates.csv", "grade_reason")):
        for row in csv.DictReader((ROOT / "evidence" / table).open(encoding="utf-8")):
            said = news.plain_reason(row["source_id"], {"reason": row[column]})
            assert not INSIDE.search(said), said
            assert said == row[column] or not row[column].startswith("Correction"), "a correction is shown whole"


def test_a_grades_words_say_how_reliable_not_what_kind_of_outlet():
    assert list(RELIABILITY_GRADES) == list("ABCDEF")
    for meaning in RELIABILITY_GRADES.values():
        assert not KINDS.search(meaning), meaning
    assert "intergovernmental" not in source_of("thehindu.com") and RELIABILITY_GRADES["B"] in source_of("thehindu.com")


def test_overview_the_glossary_and_the_library_say_the_same_of_a_grade():
    """The Hindu was then a B: on 26 Dec Overview still called a B "an intergovernmental or scientific body"."""
    assert dict(nutshell_settings.TIPS["grade"][1]) == RELIABILITY_GRADES
    card = shelf_settings.OURS["sources"]
    reliability = dict(card["fields"])["reliability"]
    for grade, meaning in RELIABILITY_GRADES.items():
        assert f"{grade} {meaning}" in reliability
    told = json.dumps([card["what"], reliability, card["example"], glossary_settings.TERMS["source-grade"]["means"]])
    assert not re.search(r"operator|unattributed|scientific|named author|press|social media", told), told


def test_overviews_news_card_claims_no_effect_on_service(real_day):
    with real_day.at():
        page = " | ".join(words(opened("Overview", scope="NavIC")))
    assert "stories about signals or service" in page and "Newest about signals or service:" in page
    assert not (found := re.search(r"affect\w* service|signal users get now", page, re.I)), found


def test_nothing_on_overview_names_our_code_or_our_plans(real_day):
    """Whatever a visitor can open on the page: every tooltip and method is in it already. A style sheet's comments and a
    link's address are not read by anyone."""
    with real_day.at():
        for system in SYSTEMS:
            for part in opened("Overview", scope=system).get("html"):
                said = re.sub(r"<(style|script)\b.*?</\1>|<[^>]+>", " ", part.proto.body, flags=re.S)
                assert not (found := re.search(r".{0,60}(?:\w\.(?:py|yml)\b|pull request|\b[A-Z]+_[A-Z_]+\b).{0,40}", said)), found


def test_overviews_news_card_and_the_news_page_give_the_same_period(real_day):
    with real_day.at():
        for system in SYSTEMS:
            card = " | ".join(words(opened("Overview", scope=system)))
            cut = "back to" in topline(opened("News", scope=system))
            assert ("from the newest 150 news items" in card and "back to 31" in card) == cut, system
            assert bool(re.search(r"(?:story|stories) in 90 days", card)) != cut, system


def topline(at):
    return next(text for text in words(at) if re.search(r" news items? in ", text))


def ranges(at):
    return [option.content for option in next(w for w in at.get("button_group") if w.key == "news_date").options]


def test_the_count_says_what_it_covers_when_the_file_is_cut_short(real_day):
    with real_day.at():
        navic, galileo = opened("News", scope="NavIC"), opened("News", scope="Galileo")
        year = opened("News", scope="Galileo", _news_date_was="1 year")
    assert f"newest {NEWS_ITEMS_PER_SYSTEM}, back to 31" in topline(navic) and "Oct 2026" in topline(navic)
    assert "back to" not in topline(galileo)               # its 90 days are all in the file
    assert f"newest {NEWS_ITEMS_PER_SYSTEM}, back to 29" in topline(year)
    assert ranges(navic) == ["7 days", "30 days", "90 days"] and ranges(galileo)[-1] == "1 year"


def test_no_range_shows_the_same_as_another_and_the_readers_choice_is_kept(real_day):
    for system in SYSTEMS:
        held = [item for item in FILE["items"] if system in item["constellations"]]
        shown = [len(news.filter_items(held, system, set(news.NEWS_IMPACTS), set(news.GRADE_STANDINGS), window, False, None, NOW))
                 for window in news.date_ranges(held, NOW)]
        assert len(shown) == len(set(shown)) and shown[-1] == len(held), (system, shown)
    assert news.nearest_range("1 year", ["7 days", "30 days", "90 days"]) == "90 days"
    assert news.nearest_range("30 days", ["7 days", "90 days"]) == "7 days"
    assert news.nearest_range("7 days", ["30 days"]) == "30 days"


def test_a_groups_count_does_not_move_with_another_groups_filter(real_day):
    def groups(at):
        return {name: n for n, name in re.findall(r"(\d+) (Plans and policy|Background|Changes the constellation)", " ".join(words(at)))}

    with real_day.at():
        every = opened("News", scope="Galileo", _news_date_was="1 year")
        fewer = opened("News", scope="Galileo", _news_date_was="1 year",
                       news_impact=["changes the constellation", "plans and policy", "background"])
    assert groups(every) == groups(fewer) and len(groups(every)) == 3


def test_the_small_ones():
    early = {"published_at": "2026-12-05T10:00:00Z"}
    assert news.date_label(early) == "5 Dec 2026"
    assert "05 Dec" not in news.as_of_line("2026-12-05T10:00:00Z", NOW - timedelta(days=20))
    assert "twitterapi" not in news.x_closed_words() and "19 Dec 2026" in news.x_closed_words()


def test_codes_for_signs_in_a_feed_are_read_as_the_signs(tmp_path):
    file = tmp_path / "latest_news.json"
    file.write_text(json.dumps(FILE), encoding="utf-8")
    assert any("&gt;" in item["title"] for item in FILE["items"])

    data, _ = news.load_news(str(file))

    assert not any(re.search(r"&\w+;", item["title"] + item["summary"]) for item in data["items"])
    assert any("timing >> View" in item["title"] for item in data["items"])


def test_a_story_with_no_summary_says_only_when_it_was_reported():
    item = {"title": "NavIC back", "source_id": "a.com", "outlet": "A", "address": "https://a.com/1", "constellations": ["NavIC"],
            "category": "other", "published_at": "2026-12-05T10:00:00Z"}
    later = {**item, "address": "https://a.com/2", "published_at": "2026-12-07T10:00:00Z"}
    story = {"headline": "NavIC back", "summary": "", "words": set(), "impact": "background"}

    one, two = (news.story_html({**story, "items": items}, {}) for items in ([item], [item, later]))

    assert "No feed gave" not in one + two
    assert "Reported" not in one and "Reported 5 Dec 2026 to 7 Dec 2026." in two
