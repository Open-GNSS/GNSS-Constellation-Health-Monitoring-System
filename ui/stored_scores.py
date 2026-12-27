"""What a stored score holds beside the number (scripts/almanac_scores.py writes them): every input it was made from, as
the process that asks holds it, and all that ui.scores.summary() returns. No page reads a stored score yet."""
from almanac import settings
from data.orbit_history import history_timestamp
from ui import almanac_status, data, satellite_score

# What a part's summary() keeps in its constellation's row: all but what its satellites' own rows hold, and the line that
# says how old the status is, which moves without anything having changed.
IN_SATELLITES = {"sats", "readings", "operating", "almanac_line"}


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
