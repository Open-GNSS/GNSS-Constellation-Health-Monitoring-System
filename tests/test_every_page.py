"""Every page for every constellation, on one saved real day (tests/real_day.py): with every file read, and with none.
The check before a release (scripts/smoke_pages.py) opens each page once, for NavIC, and sees only an uncaught error."""
import pytest

from real_day import SOURCES
from test_dashboard_shell import segmented_controls_rerun  # noqa: F401 (fixture)
from test_real_day import opened, words
from ui import data, shell

EVERYWHERE = [title for title, _ in shell.PAGES if title in shell.OWN_FILTERS or title == shell.HOME]
OF_ONE = [title for title, _ in shell.PAGES if title not in EVERYWHERE]


def check(at):
    """Drawn whole: `opened` has seen no exception, and neither an error box nor the page's own note of a failed picture."""
    assert not at.error, [box.value for box in at.error]
    assert not [text for text in words(at) if "could not be drawn" in text or "Could not be read just now" in text]


@pytest.mark.parametrize("refused", [(), tuple(SOURCES)], ids=["every file", "no file"])
@pytest.mark.parametrize("part", [None, *data.SATELLITES], ids=lambda part: part or "all constellations")
def test_every_page_is_drawn(real_day, part, refused):
    real_day.refused = set(refused)
    with real_day.at():
        for page in OF_ONE if part else EVERYWHERE:
            at = opened(page, **({"scope": part} if part else {}))
            check(at)
            if part:
                assert at.session_state["scope"] == part
            if not refused:
                assert not [text for text in words(at) if "file could not be read" in text], "a file that was read reads as unread"
            if page == "News" and not refused:
                assert any(text.split(" ", 1)[0].isdigit() and int(text.split(" ", 1)[0]) and " news items " in text
                           for text in words(at)), "News lists nothing"
    assert not real_day.unknown, "a page asks for a file that is not saved: see tests/real_day.py"
