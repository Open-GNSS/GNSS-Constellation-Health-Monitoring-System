"""The major changes: the list's shape, which changes are listed for which constellation, and that they go to the
notices inbox, not the page."""
from datetime import datetime

from test_dashboard_shell import celestrak_answers_with_nothing_new, htmls, run, segmented_controls_rerun  # noqa: F401  (autouse fixtures)
from ui import changes, notices, shell


def test_each_change_is_complete_and_names_known_constellations():
    ids = [c.id for c in changes.CHANGES]

    assert len(ids) == len(set(ids)) == 4
    for c in changes.CHANGES:
        assert all([c.date, c.constellations, c.headline, c.meaning, c.source])
        assert set(c.constellations) <= set(shell.CONSTELLATIONS)
        assert changes._when(c.date)   # the date reads as a day or a month


def test_only_changes_for_the_constellations_in_view_show_newest_first():
    beidou = ["galileo-nequick-g", "leaving-service-from-the-record", "beidou3-signal-ids", "beidou3-slot-swap"]
    assert [c.id for c in changes.for_constellations(["BeiDou-3"])] == beidou
    assert [c.id for c in changes.for_constellations(["NavIC", "BeiDou-3"])] == beidou
    assert [c.id for c in changes.for_constellations(["NavIC"])] == beidou[:2]


def test_no_word_is_too_long_for_the_bell_s_box():
    """The NeQuick-G document's address, 86 characters with no break, pushed the text out of the box."""
    assert max(len(word) for c in changes.CHANGES for word in changes.words(c).split()) <= 70


def test_every_constellation_s_readers_are_told_why_the_scores_moved():
    """GPS went from 82 to 92 overnight with no satellite changed: the rule did."""
    for name in shell.CONSTELLATIONS:
        told = changes.words(changes.for_constellations([name])[1])
        assert "leaves service within 12 months" in told and "the rule did" in told
        assert "chance" not in told and "Library" in told


def test_every_constellation_s_readers_are_told_why_the_position_error_moved():
    """Both facts, 27 Dec 2026: the usual error is lower, the day's worst higher."""
    for name in shell.CONSTELLATIONS:
        told = changes.words(changes.for_constellations([name])[0])
        assert "NeQuick-G" in told and "the calculation did" in told and "2.0 → 1.4 m" in told and "8.4 → 8.8 m" in told


def test_dates_read_as_a_day_or_a_month():
    assert changes._when("2026-04-21") == "21 Apr 2026"
    assert changes._when("2026-04") == "Apr 2026"


def _news(at):
    """The changes listed in the notices inbox, in the order the bell shows them."""
    return [text for text, status in at.session_state[notices.PAGE].values() if status == changes.STATUS]


def test_beidou_lists_its_own_changes_in_the_inbox_and_navic_only_those_for_all():
    ionosphere, rule, *both = _news(run(lambda at: at.session_state.__setitem__("scope", "BeiDou-3")))
    assert "NeQuick-G" in ionosphere and "the rule did" in rule and len(both) == 2 and "G1 and G4 swapped" in both[1] and "C01 to C04" in both[0]
    assert "What it means:" in both[0] and "IGS satellite metadata file" in both[0]
    navic = _news(run())   # the default scope
    assert rule in navic and ionosphere in navic and not any(text in navic for text in both)


def test_no_change_is_drawn_in_the_page_itself():
    at = run(lambda at: at.session_state.__setitem__("scope", "BeiDou-3"))

    assert not any("G1 and G4 swapped" in body and 'class="nt-row' not in body for body in htmls(at))
