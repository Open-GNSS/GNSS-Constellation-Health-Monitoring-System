"""The one place a constellation's score is made: every page that shows a score, a count of healthy satellites or a
score's parts reads it from summary() here, never from ui.system_summary directly (tests/test_scores.py checks it).

Home and a constellation's own Overview once disagreed (NavIC 75 against 82 on 5 Dec 2026): Home read a copy the
scheduled job had counted hours earlier, on older code, while Overview counted live with the reader's own limits.
Here the same part, time range, limits and data always give the same numbers, because they are counted once and kept:
the key is what the count depends on (ui.home_data.keys: the UTC hour, the last orbit fetch, the broadcast check read,
the Almanac's snapshot and the day's loss figures).
"""
import streamlit as st

from almanac import snapshot as almanac_snapshot
from ui import data, home_data, satellite_score, system_summary

NO_CHECK_SAYS = ("The daily check of the satellites' broadcast messages could not be read, so there is no data to score. "
                 "Reload the page in a minute or two.")


class NoDailyCheck(ValueError):
    """This process has never read the daily broadcast check (ui.data.orbit_gap)."""


def frozen(params):
    """The reader's limits (only those moved off their defaults) as a hashable key; None or {} for the defaults."""
    return tuple(sorted((params or {}).items()))


@st.cache_data(show_spinner=False, max_entries=64)   # seven parts, a few time ranges and limits
def _summary(name, window_days, params, hour_key, fetched_key, checked_key, snapshot_key, loss_key):
    return system_summary.summary(name, data.load(name, window_days, dict(params) or None), data.orbit_gap())


def summary(name, window_days, params=None):
    """ui.system_summary.summary() of one part, for this time range and these limits: the score, its parts, the counts
    and each satellite's checks. The only way a page gets them. Raises NoDailyCheck, in words for the page, while
    there is no daily broadcast check: counted without it, five of the six scores move."""
    gap = data.orbit_gap()
    if not gap:
        raise NoDailyCheck(NO_CHECK_SAYS)
    snapshot = almanac_snapshot.read_for_page()["snapshot"] or {}
    loss = satellite_score.published_loss(name) or {}
    return _summary(name, window_days, frozen(params), *home_data.keys(gap), snapshot.get("version"),
                    loss.get("made"))
