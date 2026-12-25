"""The time range the constellation pages follow: quick presets, or a date of the reader's own to now.

The reader's range is kept as st.session_state["window_days"]: that many days up to today (UTC). Nothing but the
reader's own pick changes it. A constellation holding fewer days shows what it holds: control() puts the days shown
in st.session_state["window_shown"], which the constellation pages read, and says so in one plain line (21 Dec: after
GPS's 65 days, NavIC showed 65 though it holds a year). Pages without the range (Home, the map) read the reader's
window_days. A range ending in the past is not offered: the scores, the slot picture, the sky and the
satellites set aside are all judged as of now, so a range closing before today would mix two moments.

Bounds, worked out from the data held each time the bar is drawn:
  earliest  the oldest orbit record held for the constellations in view. NavIC, QZSS and BeiDou-3 carry a
            history year (from ORBIT_HISTORY_DIR through data/orbit_history.py); BeiDou-3 MEO, GPS, GLONASS and Galileo hold only what CelesTrak has
            given since the server first ran (data/celestrak.py), so theirs is days or weeks.
  latest    now: there are no records from the future, so the range always ends today.
  shortest  MIN_DAYS, below.
  longest   everything held, from the earliest record.
A preset longer than what is held is struck through on the wheel, and the panel says how much is held.
"""
from datetime import datetime, timedelta, timezone
from html import escape

import streamlit as st

from ui import data
from ui.components.reel import reel

# Quick choices, in days up to today, with their words.
PRESETS = {30: "30 days", 90: "90 days", 182: "6 months", 365: "1 year"}
DEFAULT_DAYS = 90
# Two weeks at least: the orbit history has one to four element sets a satellite a day, so 14 days give each
# satellite some 17 to 55. A burn is placed from a 3-set median and must hold for 2 sets either side
# (DEFAULT_PARAMS persist_window), and the drift trend compares the first and last 7 sets
# (analysis/drift_analysis.py); fewer days than this leave too few sets for either to say anything.
MIN_DAYS = 14
# The overall scores read this many days up to now whatever the range (analysis/history_run.py's pattern
# analysis); the range sets what the pages show around them.
SCORES_READ_DAYS = 365
SCORES_WORDS = (f"The health scores always read the last {SCORES_READ_DAYS} days, whatever the range: "
                "the range sets the records, burns and trends the pages show.")


def words(days):
    """'90 days', '1 year', '47 days': a range in words."""
    return PRESETS.get(days, f"{days} day{'' if days == 1 else 's'}")


def firsts(names, window_days, params):
    """{name: date of its oldest orbit record held, or None when it has none yet}."""
    found = {}
    for name in names:
        try:
            found[name] = data.dates(name, window_days, params)[1]
        except ValueError:   # no orbit data for it yet
            found[name] = None
    return found


def oldest(names, window_days, params):
    """The first day every one of `names` has records for: the latest of their oldest records (under Compare a
    range must fit the constellation with the least history). None when none has any."""
    held = [first for first in firsts(names, window_days, params).values() if first]
    return max(held) if held else None


def held_days(first, today):
    """Whole days from the oldest record held to today; 0 when nothing is held."""
    return (today - first).days if first else 0


def too_long(days, held, names):
    """Why a preset is struck through (more days than are held), or None when it can be chosen."""
    if days <= held:
        return None
    held_words = f"Only {words(held)} of orbit records are" if held else "No orbit records are yet"
    return f"{held_words} held for {', '.join(names)}."


def from_bounds(first, today):
    """(earliest, latest) start date a custom range may take, or None when less than MIN_DAYS is held."""
    latest = today - timedelta(days=MIN_DAYS)
    return (first, latest) if first and first <= latest else None


def _day(value):
    return f"{value.day} {value:%b %Y}"


def shown(chosen, held):
    """The days a constellation shows of the reader's `chosen` range: all of it, or what it holds when that is less
    (and at least MIN_DAYS)."""
    return held if MIN_DAYS <= held < chosen else chosen


def fit_line(names, chosen, held):
    """The plain line when the days shown are fewer than the reader chose, else "". `names`: the constellations
    holding only `held` days (under Compare, the one with the least history)."""
    if shown(chosen, held) == chosen:
        return ""
    return f"{', '.join(names)} history covers {words(held)}, so this shows {held} of the {words(chosen)} you chose."


def _from_date(today):
    """A date the reader picked is their own range. The box also sends back the date control() put in it when its
    earliest date moves (23 Dec: on Galileo it sent 7 Oct, and 77 days became the reader's range): that is no pick."""
    if st.session_state["_window_from"] != st.session_state.get("_window_from_shown"):
        st.session_state["window_days"] = (today - st.session_state["_window_from"]).days


def _picked():
    """A pick on the wheel is the reader's own range."""
    st.session_state["window_days"] = st.session_state["window_shown"]


def control(names, params, button=True):
    """The range button and its panel, for the constellations `names` in view. Sets window_shown for the pages.
    button=False: a page that offers no range reads the default one, whatever was chosen on another page."""
    today = datetime.now(timezone.utc).date()
    chosen = st.session_state.setdefault("window_days", DEFAULT_DAYS)
    first_of = firsts(names, chosen, params)
    first = max((f for f in first_of.values() if f), default=None)   # the span they all share
    held = held_days(first, today)
    if not button:
        st.session_state["window_shown"] = shown(DEFAULT_DAYS, held)
        return
    window_days = st.session_state["window_shown"] = shown(chosen, held)   # for display only: never written back
    fit = fit_line([name for name, f in first_of.items() if f == first], chosen, held)   # who holds the least
    with st.container(key="range"):
        label = f"Last {words(window_days)}" if held >= MIN_DAYS else ("Only " + words(held) if held else "No records yet")
        with st.popover(label, icon=":material/date_range:", help=fit or None):
            # The panel focuses its title on opening (data-autofocus), not the date box, whose calendar would open
            st.html('<p class="range-title" tabindex="-1" data-autofocus>Time range, ending now</p>')
            if held >= MIN_DAYS:   # a preset longer than what is held is struck through; the note below says how much is held
                unheld = [days for days in PRESETS if too_long(days, held, names)]
                reel("Last", sorted({*PRESETS, window_days}), key="window_shown", format_func=words, disabled=unheld,
                     on_change=_picked)
            bounds = from_bounds(first, today)
            if bounds:
                earliest, latest = bounds
                st.session_state["_window_from"] = st.session_state["_window_from_shown"] = min(
                    max(today - timedelta(days=window_days), earliest), latest)
                with st.container(key="range_custom"):
                    st.date_input("Custom: from", min_value=earliest, max_value=latest, key="_window_from",
                                  format="YYYY-MM-DD", on_change=_from_date, args=(today,))
                    st.html('<span class="range-to">to now</span>')
            held_words = (f"Orbit records held from {_day(first)}, {words(held)}." if first
                          else "No orbit records are held yet.")
            st.html((f'<p class="range-note">{escape(fit)}</p>' if fit else "") +
                    f'<p class="range-note">{escape(held_words)} Shortest range {MIN_DAYS} days, '
                    f'so a burn has enough element sets around it to be found.</p>'
                    f'<p class="range-note">{escape(SCORES_WORDS)}</p>')
