"""The chance that a satellite stops within the next 12 months, from its own constellation's record of satellites that stopped.

A constellation's rate is its stops over the time its satellites have worked, each day of it weighed by the share of its
design life the satellite had then used (to the power RISE). A satellite's chance is that rate at the share it has used
now, carried through the next 12 months, so it keeps rising past the design life and never reaches 1.

Stopped means the same for every constellation: it was in service, left it and has not come back (registry/stops.csv,
a source for each). Counted: every satellite of a design whose design life is held, but the ones flown as a test and the
ones that were never part of the main constellation. Time is counted from launch, as nobody gives every satellite's first day of service.
"""
from datetime import date, timedelta
from functools import lru_cache
import math

from evidence.registry_settings import (REGISTRY_DESIGN_LIFE_FILE, REGISTRY_SATELLITES_FILE, REGISTRY_STOPS_FILE,
                                        REGISTRY_TEST_BLOCKS)
from evidence.registry_tables import constellation_names, launch_date, read_table

# How the rate rises with the share of design life used: 0 not at all, 1 in step with it. Tested on past years (tested()
# below, 26 Dec 2026): of the powers from 0 to 2, those from 1 to 1.25 foretold best who left service, 0 worst.
RISE = 1
# Added to every constellation's stops: the usual estimate of a rate from a few events (Jeffreys). None recorded is then
# a low chance, never none: QZSS has flown too few years to show that its satellites do not stop.
UNSEEN = 0.5
TESTED_FROM = 2008   # the first 12 months tested() asks about begin in this year
TESTED_YEARS = 20   # a constellation is tested once its satellites have this many years behind them, all together


def _counted():
    """(constellation, design life in years, launch date, the day it stopped or None) of every satellite counted."""
    lives = {row["block"]: float(row["years"]) for row in read_table(REGISTRY_DESIGN_LIFE_FILE) if row["years"]}
    ends = {row["svn"]: row["stopped_on"] for row in read_table(REGISTRY_STOPS_FILE)}
    letters = constellation_names()
    for row in read_table(REGISTRY_SATELLITES_FILE):
        life, launched, ended = lives.get(row["block"]), launch_date(row["note"]), ends.get(row["svn"])
        if life and launched and ended != "" and not row["block"].startswith(REGISTRY_TEST_BLOCKS):
            yield letters[row["svn"][0]], life, launched, date.fromisoformat(ended) if ended else None


@lru_cache(maxsize=64)
def records(today):
    """{constellation: {"stops", "satellites", "years" (worked, all its satellites together), "worn" (the same, each
    day weighed by the share of design life used), "rate" (stops a year at the end of the design life: 1 - exp(-rate) is
    a satellite's chance in the 12 months around that day)}} up to `today`."""
    found = {}
    for constellation, life, launched, ended in _counted():
        if launched >= today:
            continue
        stopped = ended is not None and ended <= today
        years = ((ended if stopped else today) - launched).days / 365.25
        own = found.setdefault(constellation, {"stops": 0, "satellites": 0, "years": 0.0, "worn": 0.0})
        own["stops"] += stopped
        own["satellites"] += 1
        own["years"] += years
        own["worn"] += _worn(0, years / life, life)
    for own in found.values():
        own["rate"] = (own["stops"] + UNSEEN) / own["worn"]
    return found


def _worn(start, end, life):
    """The years from one share of the design life used to another, each weighed by the share used to the power RISE."""
    return life * (end ** (RISE + 1) - start ** (RISE + 1)) / (RISE + 1)


def chance(constellation, used, life, today):
    """0 to 1: that a satellite which has used `used` (1.27 for 127%) of its `life` years stops within the next 12
    months. None for a constellation with no record. constellation: its registry name (BeiDou, not BeiDou-3)."""
    own = records(today).get(constellation)
    return 1 - math.exp(-own["rate"] * _worn(used, used + 1 / life, life)) if own else None


@lru_cache(maxsize=4)
def tested(today):
    """How the rule would have done: {"since" (the first year), "expected", "left"}. For each 12 months from TESTED_FROM
    up to `today`, the satellites it expects to leave service, by what the record dates before they began, and those
    that did. The dates and design lives are today's. A departure is dated by its first day out, weeks before some were
    confirmed, and a removal later undone is not held: with GPS and Galileo read as their notices stood then, it
    expects 0.1 more (27 Dec 2026)."""
    satellites, found = list(_counted()), {"since": today.year, "expected": 0.0, "left": 0}
    for back in range(1, today.year - TESTED_FROM + 1):
        start, end = today - timedelta(days=365.25 * back), today - timedelta(days=365.25 * (back - 1))
        found["since"] = start.year
        known = records(start)
        for constellation, life, launched, ended in satellites:
            if launched < start and not (ended and ended <= start) and known[constellation]["years"] >= TESTED_YEARS:
                found["expected"] += chance(constellation, (start - launched).days / 365.25 / life, life, start)
                found["left"] += ended is not None and ended <= end
    return found
