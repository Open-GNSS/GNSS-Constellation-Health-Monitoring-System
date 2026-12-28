"""The one place a page gets a constellation's score: every page that shows a score, a count of healthy satellites or a
score's parts reads it from summary() here, never from ui.system_summary directly (tests/test_scores.py checks it).

summary() gives the score stored in the Almanac (scripts/almanac_scores.py works it out, ui/stored_scores.py reads it).
Only for a reader with limits or a Space-Track login of their own is it worked out here, by work_out(), as the job does;
and for everyone where WORK_OUT_SCORES=1 is set, to look at a new rule before any score by it is stored.
There is no third way: with no stored score that this version can read, a page says so and never counts beside it.

Home and a constellation's own Overview once disagreed (NavIC 75 against 82 on 5 Dec 2026): Home read a copy the
scheduled job had counted hours earlier, on older code, while Overview counted live with the reader's own limits.
Now both read the same row, made by the rule and in the shape this version knows. A count made here is kept: its key is
what it depends on (ui.home_data.keys: the UTC hour, the last orbit fetch, the broadcast check read,
the Almanac's snapshot and its day, the fitted orbits read, the day's loss figures and the reader's own orbit records).

A score is made from every one of INPUTS or not at all. An input left out is never neutral: on 25 Dec 2026 a process
that had not read the operating status scored Galileo 100 in place of 84.
"""
import os
from datetime import timedelta

import streamlit as st

from almanac import snapshot as almanac_snapshot
from data import celestrak, spacetrack
from ui import data, home_data, satellite_score, stored_scores, system_summary


def _silence_known(name):
    """Whether it is known today which of its satellites are silent. False when one rests on a daily file more than
    DAILY_OLDEST_DAYS old alone: BKG's live files neither heard it nor could say it was not heard, and it would be scored as
    it was on that file's day (ui.data.with_broadcast). 28 Dec 2026: NavIC 53 in place of 27. One with no signal ID yet
    has no part in it: no file can name it."""
    gap = data.orbit_gap()
    if (gap.get("day") or "") >= (data._today() - timedelta(days=data.DAILY_OLDEST_DAYS)).isoformat():
        return True
    return not any(row.get("signal_id") and row.get("health_from") == "daily" and not row["silent"]
                   for row in gap.get("satellites", []) if row.get("satellite") in data.SATELLITES[name])


# Everything downloaded that a score is made from: {what the page calls it: reads the copy held, however old, and gives
# nothing when this process has never read one}. An input added to a score is added here. Orbit history is not
# downloaded: without it ui.data.load says so itself.
STATUS = "the satellites' operating status"
INPUTS = {
    "the daily check of the satellites' broadcast messages": lambda name: data.orbit_gap(),
    "which satellites are silent": _silence_known,
    STATUS: lambda name: almanac_snapshot.read_for_page()["snapshot"],
    "the satellites' orbits": lambda name: any(norad in celestrak.state["rows"] for norad in data.SATELLITES[name].values()),
    # Read once the Almanac's file of them was: it says when Space-Track was last tried, also when no record came of it.
    "the newer orbits from Space-Track": lambda name: spacetrack.state["tried"],
    "the orbits fitted to broadcast messages": lambda name: data.fitted_orbits(),
    "the coverage worked out each day": satellite_score.published_loss,
}
# What one constellation can lack and another have; the others are every one's.
OWN_INPUTS = {"the coverage worked out each day", "which satellites are silent"}
MISSING_SAYS = "Not read yet: {inputs}. So there is no data to score. Reload the page in a minute or two."

NOT_STORED_SAYS = "The score of {name} is not worked out yet. Reload the page in a few minutes."


class MissingInput(ValueError):
    """This process has never read something the score is made from. every: nor can any other constellation be scored."""
    def __init__(self, inputs):
        super().__init__(MISSING_SAYS.format(inputs=" and ".join(inputs)))
        self.every = not OWN_INPUTS.issuperset(inputs)


class NotStored(MissingInput):
    """The Almanac was read, and holds no score of this one that this version of the dashboard can show."""
    def __init__(self, name):
        ValueError.__init__(self, NOT_STORED_SAYS.format(name=name))
        self.every = False


def missing(name):
    """What a score of this part needs and this process has never read, in words."""
    return [words for words, read in INPUTS.items() if not read(name)]


def frozen(params):
    """The reader's limits (only those moved off their defaults) as a hashable key; None or {} for the defaults."""
    return tuple(sorted((params or {}).items()))


@st.cache_data(show_spinner=False, max_entries=64)   # seven parts, a few limits
def _summary(name, params, hour_key, fetched_key, checked_key, snapshot_key, fitted_key, loss_key, own_key):
    return system_summary.summary(name, data.load(name, dict(params) or None), data.orbit_gap())


def summary(name, params=None):
    """ui.system_summary.summary() of one part: the score, its parts, the counts and each satellite's checks. The only
    way a page gets them. params: the reader's own limits. The time range a reader picks is not asked for: it changes
    what a page shows, never a score. Raises MissingInput, in words for the page, when there is no score to show."""
    own = params or data._own_rows() or os.getenv("WORK_OUT_SCORES") == "1"
    return work_out(name, params) if own else stored(name)


def stored(name):
    """summary() as the Almanac holds it, with when it was worked out ("scored_at")."""
    reading = almanac_snapshot.read_for_page()
    if reading["snapshot"] is None:
        raise MissingInput([STATUS])
    if (held := stored_scores.summary(name, reading)) is None:
        raise NotStored(name)
    return held


def work_out(name, params=None):
    """summary() worked out here and now: for the job that stores the scores, and for a reader with limits or orbit
    records of their own. Raises MissingInput while one of INPUTS has never been read."""
    if inputs := missing(name):
        raise MissingInput(inputs)
    gap = data.orbit_gap()
    snapshot = almanac_snapshot.read_for_page()["snapshot"]
    loss = satellite_score.published_loss(name) or {}
    return _summary(name, frozen(params), *home_data.keys(gap), (almanac_snapshot.besides_scores(snapshot), satellite_score.as_of(snapshot)),
                    data.fitted_orbits().get("checked"), loss.get("made"), repr(data._own_rows()))
