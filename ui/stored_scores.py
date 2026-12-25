"""The scores the Almanac holds (scripts/almanac_scores.py writes them), read back as ui.scores.summary() gives
them. Only ui/scores.py and ui/home_data.py ask, so every page has one door to a score, stored or counted.

A stored score is used only while nothing contradicts it: this code's rule and limits, no orbit rows of the reader's own, not older
than GOOD_FOR, and no input this server holds newer than the one it was made from (made_from()). Else the page counts, as
it always did. While stored ones are shown the same count still runs behind the page, for two reasons: the Overviews need
the orbits it prepares, and a stored one that differs from it is not shown again.
"""
import functools
import hashlib
import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from almanac import settings, snapshot as almanac_snapshot
from data.orbit_history import history_timestamp
from ui import almanac_status, data, satellite_score, system_summary

LOG = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent.parent
CODE = ("almanac", "analysis", "config", "data", "evidence", "ui")   # the folders a count runs code from
GOOD_FOR = timedelta(hours=7)   # since the row was stored; the orbits renew it every two hours or so while the job runs
# What a part's summary() keeps in its constellation's row: all but what its satellites' own rows hold, and the line that
# says how old the status is, which moves without anything having changed.
IN_SATELLITES = {"sats", "readings", "operating", "almanac_line"}
COUNT_AFTER_S = 5
# What a stored row and a count may differ in: how old the status is, which message was the newest, and a mean longitude, which
# drifts by hundredths of a degree in an hour and is only compared with a listed slot to half a degree (ui/findings.py).
MOVES = {"almanac_line", "status_sources", "actual_lon"}
_ASKING, _WRONG = threading.Lock(), set()   # (part, the id of a stored row its count behind a page differed from)
_COUNTED, _COUNTING = {}, threading.Lock()   # {part: what it was last counted for behind a page}


def _time(value):
    """One form for a time, however its source writes it, so two of them compare as words."""
    at = data._epoch(value)
    return at.strftime("%Y-%m-%dT%H:%M:%S") if at else None


def decisions(name, snapshot):
    """{satellite: {kind: the id of the decision it has}}: its status, risk, and what its operator says is in use."""
    decided = {}
    for row in snapshot["decisions"]:
        if row["kind"] != settings.SCORE_KIND:
            decided.setdefault(row["entity"], {})[row["kind"]] = row["id"]
    return {satellite: decided.get(svn, {}) for satellite, svn in almanac_status.svns(name, snapshot).items()}


@functools.cache
def _code():
    """The code a score is made by, its limits and weights, and the registry's files: each can move a score while the rule
    keeps its name. A change to any of them on main starts the job, for the registry after the status job."""
    digest = hashlib.sha256()
    for path in sorted([*(path for folder in CODE for path in (ROOT / folder).rglob("*.py")), *ROOT.glob("registry/*.csv")]):
        digest.update(f"{path.relative_to(ROOT).as_posix()}\0".encode() + path.read_bytes())
    return digest.hexdigest()[:16]


def made_from(name, snapshot, gap):
    """Every input of this part's score, as this process holds it: what the job stores and what a page compares."""
    history, loss = data._history_newest(), satellite_score.published_loss(name) or {}
    broadcast = {row.get("satellite"): [row.get("health"), bool(row.get("silent"))] for row in gap.get("satellites", [])}
    # the rows a count uses: a record fitted to the broadcast is among them only from the hour it stands in for old ones
    fresh, orbits = data._asked(name, None)[-1], {}
    for satellite, norad in data.SATELLITES[name].items():
        rows = fresh.get(norad, [])
        orbits[satellite] = max(filter(None, map(_time, [history.get(norad), *(row.get("EPOCH") for row in rows)])), default=None)
    return {"orbits": orbits, "code": _code(),
            # the newest: a decision that takes another's place always has a higher id
            "decision": max((held for kinds in decisions(name, snapshot).values() for held in kinds.values()), default=0),
            "broadcast": {sat: broadcast.get(sat) for sat in orbits}, "coverage": [loss.get("file"), loss.get("made")],
            "orbit_history": history_timestamp(name), "daily_check": gap.get("checked"),
            "fitted_orbits": data.fitted_orbits().get("checked")}


def read_back(name, whole, own):
    """summary() of one part again, without the line on the status's age. whole: its constellation's evidence; own:
    {satellite: its evidence}."""
    part = {key: value for key, value in whole["parts"][name].items() if key != "next_step"}
    return {**part, "sats": [{**own[sat]["sat"], "operating": own[sat]["operating"]} for sat in part["sats"]],
            "readings": {sat: own[sat]["reading"] for sat in part["readings"]},
            "operating": {sat: own[sat]["operating"] for sat in part["readings"]}}


def _newer(held, stored):
    """Whether an input held here is newer than the stored score's, or differs where it carries no time. Older is no
    contradiction: the job read a copy this server has not picked up yet. One not read here at all is: a count would say so."""
    if held.keys() != stored.keys() or held["orbits"].keys() != stored["orbits"].keys():
        return True   # another satellite is followed, or an older job wrote it
    later = [(held["orbits"][sat], stored["orbits"][sat]) for sat in held["orbits"]]
    later += [(_time(held[key]), _time(stored[key])) for key in ("orbit_history", "daily_check", "fitted_orbits")]
    later += [(_time(held["coverage"][1]), _time(stored["coverage"][1]))]
    return (any(one != other and (one is None or other is None or one > other) for one, other in later)
            or held["code"] != stored["code"] or held["decision"] != stored["decision"] or held["broadcast"] != stored["broadcast"])


def held(name):
    """(the part's summary(), its next step as ui.home_data.next_step() gives it, the stored row's id) from the Almanac
    while nothing contradicts them, else None."""
    reading = almanac_snapshot.read_for_page()
    if data._own_rows() or not (rows := almanac_snapshot.current(reading["snapshot"], settings.SCORE_KIND)):
        return None
    try:
        return _held(name, reading, {entity: row for entity, row in rows.items() if row["rule_version"] == satellite_score.RULE})
    except Exception as error:   # a row missing or of another shape is no stored score: the page counts, whatever it holds
        LOG.warning("%s: the stored score could not be read: %r", name, error)
        return None


def _held(name, reading, rows):
    snapshot, letter, gap = reading["snapshot"], system_summary.SIGNAL_PREFIX[name], data.orbit_gap()
    if letter not in rows or (name, rows[letter]["id"]) in _WRONG:
        return None
    whole = json.loads(rows[letter]["evidence"])
    if (datetime.now(timezone.utc) - data._epoch(whole["made"]["at"]) > GOOD_FOR
            or _newer(json.loads(json.dumps(made_from(name, snapshot, gap))), whole["made_from"][name])):
        return None
    # by the number each has now: one whose number was replaced has an old row under the old one
    own = {sat: json.loads(rows[svn]["evidence"]) for sat, svn in almanac_status.svns(name, snapshot).items() if svn in rows}
    part, step = read_back(name, whole, own), whole["parts"][name]["next_step"]
    if part["checked"]:   # how new the messages are is this server's own to say: it changes no score
        part["broadcast_newest"] = gap.get("broadcast_newest", {}).get(letter) or part["broadcast_newest"]
        part["broadcast_source"] = gap.get("broadcast_source", {}).get(letter) or part["broadcast_source"]
        part["broadcast_day"] = part["broadcast_newest"][:10]
    return {**part, "almanac_line": almanac_status._age_line(reading)}, (step[0], step[1] and tuple(step[1])), rows[letter]["id"]


def _comparable(pair):
    return json.loads(json.dumps(pair, default=repr), object_hook=lambda held: {key: held[key] for key in held if key not in MOVES})


def count_behind(name, key, shown, count):
    """Count this part behind the page, once for each stored row and `key` (what the count depends on), and compare it with
    the stored one that is `shown`, as held() gives it. Where they differ it is logged, and that row is not shown again: the
    clock alone can move a score, which no input says. count: gives the counted (summary, next step). One part at a time."""
    with _ASKING:   # two visitors at once start one count
        if _COUNTED.get(name) == (key, shown[2]):
            return
        _COUNTED[name] = (key, shown[2])

    def run():
        with _COUNTING:
            try:
                (counted, counted_step), (stored, stored_step) = _comparable(count()), _comparable(shown[:2])
            except Exception as error:   # the page has its score; the next key tries again
                LOG.warning("%s could not be counted behind the page: %s", name, error)
                return
        differ = [f"{field} {stored.get(field)} -> {counted.get(field)}" if field in ("score", "healthy") else field
                  for field in sorted(counted.keys() | stored.keys()) if stored.get(field) != counted.get(field)]
        differ += ["next step"] * (stored_step != counted_step)
        if differ:
            _WRONG.add((name, shown[2]))
        LOG.log(logging.WARNING if differ else logging.INFO, "%s, stored and counted: %s", name, "; ".join(differ) or "the same")
    # after a pause: a reader who goes straight on to an Overview has its orbits worked out first, not in turn with the rest
    later = threading.Timer(COUNT_AFTER_S, run)
    later.name, later.daemon = f"count-{name}", True
    try:
        later.start()
    except RuntimeError:   # no thread to spare: the page has its score, and an Overview works its own orbits out
        LOG.warning("%s: no thread to count it behind the page", name)
