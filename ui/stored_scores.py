"""The scores stored in the Almanac: what each holds beside the number (scripts/almanac_scores.py writes them), which is
every input it was made from and all that ui.scores.work_out() returns, and how a page reads one back (ui/scores.py)."""
import json

from almanac import settings, snapshot as almanac_snapshot
from data.orbit_history import history_timestamp
from ui import almanac_status, data, satellite_score, system_summary, systems

# What a part's work_out() keeps in its constellation's row: all but what its satellites' own rows hold, and the line that
# says how old the status is, which moves without anything having changed.
IN_SATELLITES = {"sats", "readings", "operating", "almanac_line"}
# What this version's pages read of a part, and of each satellite counted in it and scored. A row without one of these was
# stored by other code: it is not shown. Something new in a summary is added here (tests/test_stored_scores.py says so).
PART = {"name", "healthy", "total", "silent", "not_usable", "unknown", "flag_agrees", "burn_record", "settling", "planes",
        "listed_slots", "in_file", "flagged_healthy", "checked", "broadcast_day", "broadcast_newest", "broadcast_source",
        "orbit", "station", "clock", "care", "clock_typical_ns", "score_rule", "score_parts", "usable", "dependability",
        "score", "kept_score", "usable_part", "health"}
SAT = {"name", "group", "state", "ok", "parts", "orbit", "station", "test", "silent_says", "no_data_says", "broadcast", "placed",
       "clock", "clock_steady", "care", "orbit_score", "score", "dependability", "operating_status", "lifecycle_phase"}
READING = {"score", "health", "dependability", "status", "says", "missing", "why", "lost", "sources", "status_sources"}
_shown = {}   # {constellation: the rows last shown of each of its parts}, for while the newest are by another rule or shape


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


def made_from(name, snapshot, gap):
    """Every input of this part's score, as this process holds it: what the job stores and what a page compares."""
    history, loss = data._history_newest(), satellite_score.published_loss(name) or {}
    broadcast = {row.get("satellite"): [row.get("health"), bool(row.get("silent"))] for row in gap.get("satellites", [])}
    # the rows a count uses: a record fitted to the broadcast is among them only from the hour it stands in for old ones
    fresh, orbits = data._asked(name, None)[-1], {}
    for satellite, norad in data.SATELLITES[name].items():
        rows = fresh.get(norad, [])
        orbits[satellite] = max(filter(None, map(_time, [history.get(norad), *(row.get("EPOCH") for row in rows)])), default=None)
    return {"orbits": orbits,
            # the newest: a decision that takes another's place always has a higher id
            "decision": max((held for kinds in decisions(name, snapshot).values() for held in kinds.values()), default=0),
            "day": satellite_score.as_of(snapshot).isoformat(),   # the probability of leaving service is as of it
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


def _evidence(row):
    """What one row holds. Raises ValueError for one by another rule than this version's."""
    if row["rule_version"] != satellite_score.RULE:
        raise ValueError(row["rule_version"])
    return json.loads(row["evidence"])


def _opened(name, rows):
    """(the constellation's evidence, {satellite: its evidence}) of one part, or None when this version cannot show it
    whole: by another rule, without something its pages read, or for other satellites than it follows."""
    try:
        whole = _evidence(rows[None])
        part = whole["parts"][name]
        own = {sat: _evidence(rows[sat]) for sat in part["readings"]}
        fits = (PART <= part.keys() and whole["made"]["at"] and whole["made"]["as_of"] and "decision" in whole["made_from"][name]
                and set(whole["made_from"][name]["orbits"]) == set(data.SATELLITES[name])
                and all(READING <= own[sat]["reading"].keys() and "operating" in own[sat] and own[sat]["satellite"] == sat for sat in part["readings"])
                and all(SAT <= own[sat]["sat"].keys() for sat in part["sats"]))
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    return (whole, own) if fits else None


def _rows(name, snapshot):
    """{None: the constellation's row, satellite: its row} of one part, as the snapshot holds them."""
    held = almanac_snapshot.current(snapshot, settings.SCORE_KIND)
    return {None: held.get(system_summary.SIGNAL_PREFIX[name]),
            **{sat: held.get(svn) for sat, svn in almanac_status.svns(name, snapshot).items() if sat in data.SATELLITES[name]}}


def summary(name, reading):
    """ui.scores.work_out() of one part as the Almanac holds it, or None. reading: almanac.snapshot.read_for_page().

    A release that changes the rule finds rows by the old one, and the version before it finds rows by the new one: each
    shows only its own. The new version waits, unseen, until the job has stored its rows (scripts/open_pages.py). The one
    being replaced goes on showing the last it could read, with their time."""
    system = systems.system_of(name)
    rows = {part: _rows(part, reading["snapshot"]) for part in systems.SYSTEMS[system]}
    # a constellation of two parts is shown whole or not at all, and both from one run of the job
    for held in (rows, _shown.get(system, {})):
        opened = {part: _opened(part, its) for part, its in held.items()}
        if opened and all(opened.values()):
            _shown[system] = held
            break
    else:
        return None
    whole, own = opened[name]
    # The age is today's status's while it holds no newer decision about these satellites; else that of the status scored.
    newest = max((held for kinds in decisions(name, reading["snapshot"]).values() for held in kinds.values()), default=0)
    status = reading if newest == whole["made_from"][name]["decision"] else {**reading, "snapshot": {"as_of": whole["made"]["as_of"]}}
    return {**read_back(name, whole, own), "almanac_line": almanac_status._age_line(status), "scored_at": whole["made"]["at"]}
