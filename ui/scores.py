"""The one place a constellation's score is made: every page that shows a score, a count of healthy satellites or a
score's parts reads it from summary() here, never from ui.system_summary directly (tests/test_scores.py checks it).

Home and a constellation's own Overview once disagreed (NavIC 75 against 82 on 5 Dec 2026): Home read a copy the
scheduled job had counted hours earlier, on older code, while Overview counted live with the reader's own limits.
Here the same part, limits and data always give the same numbers, because they are counted once and kept:
the key is what the count depends on (ui.home_data.keys: the UTC hour, the last orbit fetch, the broadcast check read,
the Almanac's snapshot, the fitted orbits read and the day's loss figures).

A score is made from every one of INPUTS or not at all. An input left out is never neutral: on 25 Dec 2026 a process
that had not read the operating status scored Galileo 100 in place of 84.
"""
import streamlit as st

from almanac import snapshot as almanac_snapshot
from data import celestrak
from ui import data, home_data, satellite_score, stored_scores, system_summary

# Everything downloaded that a score is made from: {what the page calls it: reads the copy held, however old, and gives
# nothing when this process has never read one}. An input added to a score is added here. Orbit history is not
# downloaded: without it ui.data.load says so itself.
INPUTS = {
    "the daily check of the satellites' broadcast messages": lambda name: data.orbit_gap(),
    "the satellites' operating status": lambda name: almanac_snapshot.read_for_page()["snapshot"],
    "the satellites' orbits": lambda name: any(norad in celestrak.state["rows"] for norad in data.SATELLITES[name].values()),
    "the orbits fitted to broadcast messages": lambda name: data.fitted_orbits(),
    "the coverage worked out each day": satellite_score.published_loss,
}
OWN_INPUTS = {"the coverage worked out each day"}   # one file for each constellation; the others are every one's
MISSING_SAYS = "Not read yet: {inputs}. So there is no data to score. Reload the page in a minute or two."


class MissingInput(ValueError):
    """This process has never read something the score is made from. every: nor can any other constellation be scored."""
    def __init__(self, inputs):
        super().__init__(MISSING_SAYS.format(inputs=" and ".join(inputs)))
        self.every = not OWN_INPUTS.issuperset(inputs)


def missing(name):
    """What a score of this part needs and this process has never read, in words."""
    return [words for words, read in INPUTS.items() if not read(name)]


def frozen(params):
    """The reader's limits (only those moved off their defaults) as a hashable key; None or {} for the defaults."""
    return tuple(sorted((params or {}).items()))


@st.cache_data(show_spinner=False, max_entries=64)   # seven parts, a few limits
def _summary(name, params, hour_key, fetched_key, checked_key, snapshot_key, fitted_key, loss_key):
    return system_summary.summary(name, data.load(name, dict(params) or None), data.orbit_gap())


def summary(name, params=None):
    """ui.system_summary.summary() of one part, for these limits: the score, its parts, the counts and each
    satellite's checks. The time range a reader picks is not asked for: it changes what a page shows, never a score.
    The only way a page or a job gets them. Raises MissingInput, in words for the page, while one of INPUTS has never
    been read."""
    if inputs := missing(name):
        raise MissingInput(inputs)
    if not params and (shown := stored_scores.held(name)):
        stored_scores.count_behind(name, _key(name), shown, lambda: (counted(name), home_data.counted_step(name)))
        return shown[0]
    return _summary(name, frozen(params), *_key(name))


def _key(name):
    """What a count depends on besides the limits."""
    gap = data.orbit_gap()
    snapshot = almanac_snapshot.read_for_page()["snapshot"]
    loss = satellite_score.published_loss(name) or {}
    return (*home_data.keys(gap), almanac_snapshot.besides_scores(snapshot), data.fitted_orbits().get("checked"),
            loss.get("made"))


def counted(name, params=None):
    """summary() worked out here, never the stored one: for the job that stores it, and for a reader's own limits."""
    if inputs := missing(name):
        raise MissingInput(inputs)
    return _summary(name, frozen(params), *_key(name))
