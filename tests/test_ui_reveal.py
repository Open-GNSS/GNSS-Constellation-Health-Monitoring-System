"""The one expandable section (ui/reveal.py): its header words, its body, and its state kept for the session."""
from streamlit.testing.v1 import AppTest

from ui import reveal


def test_the_header_is_the_title_in_bold_then_the_summary():
    assert reveal.label("Every burn", "8 satellites · 2 outside a limit") == "**Every burn** 8 satellites · 2 outside a limit"
    assert reveal.label("Notes") == "**Notes**"


def test_header_words_are_not_read_as_markdown_or_markup():
    text = reveal.label('<b>"QZS-2"</b> *x* :red[y] $z$', "1 < 2 'quoted'")

    for raw in ("<b>", "*x*", ":red[", "$z$", "1 < 2"):
        assert raw not in text
    assert '"QZS' in text and "'quoted'" in text   # quotes are plain text in a label


def test_counts_read_naturally():
    assert reveal.count(1, "satellite") == "1 satellite" and reveal.count(8, "satellite") == "8 satellites"


def _page():
    from ui import reveal

    reveal.section("demo", "Title", "summary", "<p>inside</p>")
    reveal.section("shown", "Main table", "", "<p>main</p>", open=True)


def test_sections_start_as_asked_and_stay_as_the_reader_leaves_them():
    at = AppTest.from_function(_page).run()

    assert [box.value for box in at.checkbox] == [False, True]
    assert any(h.proto.body == '<div class="rv-body"><p>inside</p></div>' for h in at.get("html"))   # always drawn

    at.checkbox(key="rvx_demo").check().run()
    assert at.session_state[reveal.MEMORY] == {"demo": True}
    at.run()
    assert at.checkbox(key="rvx_demo").value is True


def test_the_overviews_sections_are_one_group():
    """29 Dec: opening one closes the one that was open. Every section the page draws, its help included, says the group."""
    import re
    from pathlib import Path
    for name in ("views/overview.py", "ui/orbit_age.py", "ui/signals_view.py", "ui/meo_overview.py"):
        source = Path(name).read_text(encoding="utf-8")
        calls = re.findall(r"reveal\.(?:section|footer)\(", source)
        assert calls and source.count("group=") >= len(calls), name
