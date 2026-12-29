"""The Library's shelves: only the project's own data is offered, each with how to get, use and cite it; others' data
is credited and linked; a jump opens a shelf; and the page still draws when a published file cannot be read."""
import csv
import json
import re
from datetime import date
from html import escape
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import ButtonGroup

import ui.components.lifecycle as lifecycle_component
from ui import reveal, shelf
from ui.shelf_settings import COLLEAGUES, FITTED, HEARD, ORBIT_GAP, OTHERS, OURS, SHELVES

ROOT = Path(__file__).resolve().parent.parent
NEWS_SAMPLE = {"generated_at": "2026-11-15T03:00:00Z", "rules": {}, "sources": {}, "invalid_items": 0, "items": [
    {"title": "NVS-03 reaches its slot", "address": "https://example.com/a", "source_id": "example.com",
     "category": "launch", "constellations": ["NavIC"], "published_at": "2026-11-14T10:00:00Z"},
    {"title": "Galileo L14 launched", "address": "https://example.com/b", "source_id": "example.com",
     "category": "launch", "constellations": ["Galileo"], "published_at": "2026-11-13T10:00:00Z"}]}
FILES = {ORBIT_GAP: ({"day": "2026-11-13", "satellites": []}, ""), FITTED: ({}, "it cannot be read right now"),
         HEARD: ({"day": "2026-11-13", "stations": [], "satellites": []}, ""),
         "news": (NEWS_SAMPLE, "")}


def test_every_dataset_of_ours_says_how_to_get_use_and_cite_it():
    for key, item in OURS.items():
        content, day, problem = shelf.item_state(key, FILES)
        html = shelf.card_html(key, content, day, problem)
        for words in ("Source</i>", "Updates</i>", "Fresh</i>", "Licence</i>", "Format</i>", "CC BY 4.0", "stable address",
                      "<b>Example</b>", "<b>Not for</b>", escape(item["purpose"]), item["address"]):
            assert words in html, (key, words)
        assert item["address"].startswith("https://raw.githubusercontent.com/")
        assert len(item["purpose"]) <= 110   # one line of purpose; the rest opens from the name


def test_every_field_a_card_explains_is_a_column_of_its_file():
    for key, item in OURS.items():
        kind, path = item["file"]
        if kind == "repo":
            with open(ROOT / path, encoding="utf-8") as table:
                columns = set(csv.DictReader(table).fieldnames)
            assert {name for field, _ in item["fields"] for name in re.split(r",\s*", field)} <= columns, key
            assert not item["date"] or item["date"][1] in columns, key


def test_the_lifecycles_card_names_every_satellite_in_its_file():
    with open(ROOT / "registry/lifecycle_events.csv", encoding="utf-8") as table:
        assert {row["satellite"] for row in csv.DictReader(table)} == set(re.findall(r"NVS-\d+", OURS["lifecycles"]["purpose"]))


def test_dataset_citations_have_short_and_long_forms_with_the_key_fields():
    content = b"at_utc,satellite\n2026-11-13T00:00:00Z,NVS-03\n"
    words = shelf.dataset_citations("lifecycles", content)
    assert "OpenGNSS (" in words["short"] and "Satellite lifecycles" in words["short"]
    assert OURS["lifecycles"]["address"] in words["short"]
    for needed in ("Version/date:", "2026-11-13", "Licence: CC BY 4.0", "Accessed "):
        assert needed in words["long"]


def test_only_our_own_files_are_offered_and_others_are_linked_to_their_owners():
    # NOTICE: orbit records keep Space-Track's and CelesTrak's terms, GCAT and the IGS files are their owners', and
    # headlines belong to their publishers. None of those is a dataset of ours.
    files = {path for item in OURS.values() for kind, path in [item["file"]] if kind == "repo"}
    assert not files & {"registry/catalogue.csv", "registry/satellites.csv", "registry/signal_ids.csv"}
    assert not any(path.startswith("data/") for path in files)
    html = shelf.others_html(OTHERS)
    for name, _, link, _, _ in OTHERS:
        assert escape(name) in html and (not link or link in html)
    assert "indianspaceflight.in" in shelf.colleagues_html(COLLEAGUES)


def test_a_file_that_cannot_be_read_says_so_and_freshness_says_how_old_it_is():
    content, day, problem = shelf.item_state("fitted", FILES)
    assert content is None and "cannot be read right now" in shelf.card_html("fitted", content, day, problem)
    assert shelf.freshness("fitted", day, problem)[0] == "bad"
    content, day, problem = shelf.item_state("orbit_gap", FILES)
    assert not problem and json.loads(content)["day"] == "2026-11-13" and day == date(2026, 11, 13)
    assert shelf.freshness("orbit_gap", day, "", today=date(2026, 11, 14)) == ("ok", "made 13 Nov 2026 · 1 day ago · on time")
    assert shelf.freshness("orbit_gap", day, "", today=date(2026, 11, 19))[0] == "warn"
    assert shelf.freshness("lifecycles", date(2026, 11, 1), "", today=date(2026, 11, 19))[0] == "idle"   # kept by hand
    assert shelf.cadence(OURS["sources"]["job"]) == "Sundays 02:00 UTC"
    assert shelf.cadence("hand").startswith("by hand")
    assert "counts" not in OURS   # launched, lost and kept: published widely, so not offered as ours


@pytest.fixture
def library_page(monkeypatch):
    """AppTest (Streamlit 1.54) reads a segmented control's single value as a list (as tests/test_dashboard_shell.py patches).
    Returns open_page(files, jump=None) and the constellations the lifecycle timelines were asked to show first."""
    def indices(self):
        chosen = self.value if isinstance(self.value, list) else [] if self.value is None else [self.value]
        return [self.options.index(self.format_func(v)) for v in chosen]
    monkeypatch.setattr(ButtonGroup, "indices", property(indices))
    shown = []
    monkeypatch.setattr(lifecycle_component, "lifecycle_frame", lambda *args: shown.append(args[3] if len(args) > 3 else None))

    def open_page(files, jump=None):
        monkeypatch.setattr(shelf, "published", lambda: files)
        at = AppTest.from_file(str(ROOT / "dashboard.py"), default_timeout=600).run()
        if jump:
            at.session_state["library_jump"] = jump
        at.switch_page("views/library.py").run()
        assert not at.exception, [e.value for e in at.exception]
        return at
    return open_page, shown


def page_html(at):
    return "".join(part.proto.body for part in at.get("html"))


def test_the_library_draws_every_shelf_with_our_datasets_open_and_no_tiles_or_page_blurb(library_page):
    open_page, _ = library_page
    at = open_page(FILES)
    page = page_html(at)
    signs = [page.index(f"<h2>{SHELVES[key][0]}</h2>") for key in ("datasets", "scores", "cite")]
    assert signs == sorted(signs) and signs[1] < page.index("risk-rules-chain") < signs[2]   # the rules are not a dataset
    for key in ("datasets", "cite"):   # the stories and the satellites' lives are on Home
        assert f"<h2>{SHELVES[key][0]}</h2>" in page
    for key in ("stories", "satellites"):
        assert f"<h2>{SHELVES[key][0]}</h2>" not in page
    assert not [button.key for button in at.button if button.key.startswith("tile_")]   # no tiles of counts
    assert next(box for box in at.checkbox if "Our datasets" in box.label).value   # open as the page opens
    labels = [button.proto.label for button in at.get("download_button")]
    assert "Download orbit_gap.json" in labels and "Download lifecycle_events.csv" in labels
    assert "Download fitted_orbits.json" not in labels   # could not be read: said on its card instead
    assert not any(label.endswith(".zip") for label in labels)
    assert "Everything the dashboard knows" not in page and "NVS-03 reaches its slot" not in page
    assert not any("Lifecycles" in box.label for box in at.checkbox)
    assert any("Which source says what about each satellite" in box.label for box in at.checkbox)
    assert "IGS satellite metadata file" in page and "mm-src" in page   # where each fact comes from, and how fresh


def test_a_jump_from_another_page_opens_its_shelf_and_one_to_a_shelf_now_on_home_is_ignored(library_page):
    open_page, _ = library_page
    at = open_page(FILES, {"shelf": "datasets"})
    assert at.session_state[reveal.MEMORY]["library_ours"] is True and "library_jump" not in at.session_state
    at = open_page(FILES, {"shelf": "stories", "constellation": "Galileo"})
    assert "library_jump" not in at.session_state and "Galileo L14 launched" not in page_html(at)


def test_the_library_has_its_own_contact_shelf_and_the_footer_leaves_its_copy_out_there(library_page, monkeypatch):
    monkeypatch.setenv("CONTACT_FORM_URL", "http://127.0.0.1:9/contact")
    monkeypatch.setenv("CONTACT_FORM_TOKEN", "test-token")
    open_page, _ = library_page
    at = open_page(FILES)
    keys = [box.key for box in at.text_input]
    assert "contact_library_address" in keys and "contact_footer_address" not in keys
    assert "<h2>Contact us</h2>" in page_html(at)


def test_the_dashboard_citation_frame_is_filled_and_left_live_for_the_browser():
    from ui.components.citation import citation_html

    page = citation_html()
    assert "OpenGNSS GNSS Health Monitor" in page and "CC BY 4.0" in page
    assert "{accessed}" in page and "{year}" in page   # filled in the browser at the moment of copying
    assert "__ROOT__" not in page and "__FONT__" not in page and "__DATA__" not in page


def test_dataset_copy_buttons_frame_is_filled_and_keeps_accessed_for_the_browser():
    from ui.components.copy_buttons import copy_buttons_html

    page = copy_buttons_html({"Copy short citation": "OpenGNSS (2026). Orbit record check. https://example.test",
                              "Copy long citation": "OpenGNSS (2026). Orbit record check. Accessed {accessed} UTC."})
    assert "Copy short citation" in page and "Copy long citation" in page
    assert "Orbit record check" in page
    assert "{accessed}" in page
    assert "__ROOT__" not in page and "__FONT__" not in page and "__DATA__" not in page and "__PLACEHOLDER__" not in page


def test_a_copied_long_citation_says_utc_once():
    """The copy buttons fill {accessed} with a bare time; the long form's own words add "UTC" once."""
    from ui.components.copy_buttons import PAGE_FILE

    words = shelf.dataset_citations("lifecycles", b"at_utc\n2026-11-13T00:00:00Z\n", accessed="{accessed}")
    assert words["long"].count("UTC") == 1 and "Accessed {accessed} UTC." in words["long"]
    assert '+ " UTC"' not in PAGE_FILE.read_text(encoding="utf-8")


def test_citation_text_cannot_end_the_frames_script():
    from ui.components.copy_buttons import copy_buttons_html

    page = copy_buttons_html({"Copy short citation": 'A </script><script>alert(1)</script> "B"'})
    assert "</script><script>alert" not in page and "\\u003c/script\\u003e" in page


def test_an_address_opens_the_glossary_at_its_term(library_page):
    from ui import glossary, reveal

    open_page, _ = library_page
    at = open_page(FILES)
    assert not at.session_state[reveal.MEMORY].get(glossary.gs.KEY)   # closed until asked for
    at.query_params["term"] = "delta-v"
    at.run()
    assert at.session_state[reveal.MEMORY][glossary.gs.KEY] is True and "term" not in at.query_params
    assert 'id="term-delta-v"' in page_html(at)
