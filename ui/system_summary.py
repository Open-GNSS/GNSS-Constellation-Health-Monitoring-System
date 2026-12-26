"""One system in a few numbers, for the Home page: how many of its satellites are healthy and in place, and how many
broadcast themselves as healthy. The counts are the ones the system's own Overview shows as its headline, made by
the same rules (in_slot_and_healthy here, meo_overview.healthy for the systems judged by plane).
"""
from analysis import commissioning
from analysis.mean_longitude import mean_longitude_of
from analysis.meo_geometry import plane_drift
from datetime import datetime, timezone
from math import prod
from statistics import median

from almanac import snapshot as almanac_snapshot
from evidence.registry_tables import dashboard_registry_rows, judged_by_plane, listed_longitude, test_satellites
from ui import almanac_status, burn_record, limits, meo_overview, orbit_age, orbit_section, palette, satellite_score, systems
from ui.figures.slot_rows import as_number
from ui.overview_settings import NOT_CHECKED_SAYS

NO_DATA_NOT_READ_SAYS = "No data: operating status not read. "   # whether a source names it is then not known
NO_DATA_SAYS = "No data: no source says it is in use. "
# what the score does with one flown as a test, by the checks it is judged in: "the orbit check", "... and the station check"
TEST_SAYS = ". A test satellite: left out of the share in service, but still counted in {checks}"
TEST_SAYS_UNJUDGED = ". A test satellite: left out of the share in service"
HEALTHY_FROM = meo_overview.HEALTHY_FROM   # one top band for both kinds of system
SIGNAL_PREFIX = {"GPS": "G", "Galileo": "E", "GLONASS": "R", "QZSS": "J", "NavIC": "I",
                 "BeiDou-3": "C", "BeiDou-3 MEO": "C"}


def _test_says(sat):
    """What the score does with a satellite flown as a test, "" for any other (_measures counts it, counts_in_service does not)."""
    checks = " and ".join(f"the {check} check" for check in ("orbit", "station") if sat[check] is not None)
    return "" if not sat["test"] else TEST_SAYS.format(checks=checks) if checks else TEST_SAYS_UNJUDGED


def in_slot_and_healthy(score, state):
    """A satellite judged by longitude slot counts when its orbit score, as printed, is in the top band and it is in its slot."""
    return score is not None and round(score, 1) >= HEALTHY_FROM and state == palette.SLOT_IN


def _passes(scores):
    """Whether every part that has a score is in the top band; None when none has a score, so nothing is judged."""
    known = [score for score in scores if score is not None]
    return all(score >= HEALTHY_FROM for score in known) if known else None


def _measured(parts, kind, state):
    """(orbit kept, station held) for one satellite from its parts' scores: each True, False, or None when the
    parts that show it have no score. kind is "slot" or "plane"; state is where it is
    against its place (ui/palette.py SLOT_*); a slot satellite is held when it is in its slot."""
    orbit = _passes(parts.get(part) for part in limits.MEASURES["orbit"][kind])
    if kind == "slot":
        return orbit, {palette.SLOT_IN: True, palette.SLOT_OFF: False}.get(state)
    held = _passes(parts.get(part) for part in limits.MEASURES["station"][kind])
    return orbit, None if held is None else held and state != palette.SLOT_OFF


def _slot_satellites(result):
    """One row per satellite of a system judged by longitude slot: those scored, then those set aside."""
    positions_rows = orbit_section.positions_and_rows(result["health"], result["set_aside"],
                                                      orbit_section.designated_longitude, result["history"])
    slots = {row["name"]: row for row in positions_rows[1]}
    sats = []
    for health in result["health"].to_dict("records"):
        name, score = str(health["Satellite"]), as_number(health.get("Overall Score"))
        state = slots[name]["state"] if name in slots else palette.SLOT_UNKNOWN
        parts = {label: as_number(health.get(column)) for label, column in orbit_section.PARTS}
        orbit, station = _measured(parts, "slot", state)
        sats.append({"name": name, "group": str(health.get("Type", "")), "score": score, "state": state,
                     "ok": in_slot_and_healthy(score, state), "parts": parts, "orbit": orbit, "station": station})
    return sats + [{"name": name, "group": "set aside", "score": None, "state": palette.SLOT_LEFT, "ok": False,
                    "parts": {}, "orbit": None, "station": None} for name in result["set_aside"]]


def listed_slots(name, result):
    """[{name, slot_lon, actual_lon, listed_lon}] for each satellite of a slot system, scored or still settling: our
    slot table's longitude, its mean longitude from its newest orbit record, and the slot the IGS satellite metadata
    file lists, each in degrees east or None. A listing is compared before a new satellite is scored (NVS-03, Nov 2026)."""
    listed = {sat: listed_longitude(row.get("slot")) for sat, row in dashboard_registry_rows(name).items()}
    names = [str(row["Satellite"]) for row in result["health"].to_dict("records")] + list(result.get("moving") or {})
    measured = {str(row["Satellite"]): as_number(row.get("Current Mean Lon (°)")) for row in result["health"].to_dict("records")}
    history = result.get("history")
    now = result.get("now") or datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)   # as the table's
    out = []
    for sat in dict.fromkeys(names):
        actual = measured.get(sat)
        if actual is None and history is not None and "satellite" in history.columns:   # still settling: not in the table
            own = history[history["satellite"] == sat]
            if not own.empty:
                newest = own.loc[own["EPOCH"].idxmax()]
                actual = mean_longitude_of(newest["TLE_LINE1"], newest["TLE_LINE2"], now)
        out.append({"name": sat, "slot_lon": orbit_section.designated_longitude(sat), "actual_lon": actual,
                    "listed_lon": listed.get(sat)})
    return out


def _plane_satellites(result):
    """One row per satellite of a system judged by orbital plane, plane by plane."""
    sats = []
    for members in meo_overview.by_plane(result["rows"]).values():
        for row in members:
            state = meo_overview.state_of(row)[0]
            orbit, station = _measured(row["parts"], "plane", state)
            sats.append({"name": row["name"], "group": str(row["plane"]), "score": row["score"], "state": state,
                         "ok": meo_overview.healthy(row), "unjudged": meo_overview.unjudged(row),
                         "parts": dict(row["parts"]), "orbit": orbit, "station": station})
    return sats


def score_of(counts, system):
    """(the constellation's score out of 100, [(measure, its pass rate in %, its weight)]): the weighted average of
    the pass rates of orbit kept, station held, clock steady and the burn record that could be read, weighed by the constellation's
    mission (ui.limits MISSION, MEASURE_WEIGHTS), heaviest first. A measure not read is left out and the others'
    weights are scaled up to add to 1. (None, []) when none could be read."""
    owner = next((name for name, parts in systems.SYSTEMS.items() if system in parts), system)   # a part's system
    weights = limits.MEASURE_WEIGHTS[limits.MISSION.get(owner, "global")]
    read = [(key, 100 * passed / judged) for key, weight in sorted(weights.items(), key=lambda item: -item[1])
            for passed, judged in [counts.get(key, (0, 0))] if judged]
    total = sum(weights[key] for key, _ in read)
    parts = [(key, rate, weights[key] / total) for key, rate in read]
    return score_from(parts)[1], parts


def score_from(parts, usable=None, dependability=None):
    """(score, kept, usable_part, health) from score parts, optional usable counts and _measures' dependability.

    The score is health × dependability, multiplied first and rounded once; health is the weighted score from the
    measured checks × the share in service, not rounded. With no dependability known the score is health alone.
    kept is the weighted score from the measured checks alone. usable is (in service, in service + not usable + silent),
    by almanac_status.counts_in_service on each satellite. With no usable counts there is no score: a share that is not
    known is no data, never all of them.
    """
    if not parts:
        return None, None, None, None
    measured = sum(rate * weight for _, rate, weight in parts)
    if not usable or usable[1] <= 0:
        return None, round(measured), None, None
    ok, judged = usable
    share = ok / judged
    health, depends = measured * share, (dependability or (None,))[0]
    return round(health if depends is None else health * depends / 100), round(measured), (ok, judged, share), health


def _measures(sats, system):
    """{"orbit", "station", "clock", "care": (how many pass, how many were judged), "clock_typical_ns", "score",
    "kept_score", "score_parts", "usable", "usable_part", "health", "dependability", "score_rule"} over `sats`: the four measures
    counted ("care" is the burn record), the middle of the satellites' typical clock steps (None when no clock was
    heard), and the score (score_from()): health, the measured checks scaled by the share in service, a silent satellite
    counting as not, × dependability: (every satellite in use's own multiplied together, in %, or None when none is
    known; how many are known; how many are in use). One not in use counts only through the share, never twice."""
    def count(key):
        judged = [sat[key] for sat in sats if sat.get(key) is not None]
        return sum(judged), len(judged)

    typical = [sat["clock"]["typical_step_ns"] for sat in sats
               if sat.get("clock") and sat["clock"].get("typical_step_ns") is not None]
    counts = {"orbit": count("orbit"), "station": count("station"), "clock": count("clock_steady"),
              "care": count("care"), "clock_typical_ns": median(typical) if typical else None,
              "score_rule": satellite_score.RULE}
    _, counts["score_parts"] = score_of(counts, system)
    judged = [in_service for sat in sats if (in_service := almanac_status.counts_in_service(sat)) is not None]
    # A day whose file held none of this constellation gives no satellite a status: that is no data, not 0 in service,
    # and there is then no score (score_from()).
    known = any(sat.get("operating_status") in ("in service", "not usable") for sat in sats)
    counts["usable"] = (sum(judged), len(judged)) if judged and known else None
    in_use = [sat.get("dependability") for sat in sats if almanac_status.counts_in_service(sat)]
    held = [each for each in in_use if each is not None]
    counts["dependability"] = (100 * prod(each / 100 for each in held) if held else None, len(held), len(in_use))
    counts["score"], counts["kept_score"], counts["usable_part"], counts["health"] = score_from(
        counts["score_parts"], counts["usable"], counts["dependability"])
    return counts


def _stage(result, name):
    """A new satellite's stage in words (analysis/commissioning.py), or "new" when its records cannot say."""
    try:
        return commissioning.stage(result["history"], name)
    except (KeyError, TypeError, ValueError):
        return "new"


def _when_scored(result, name, first):
    """Its stage and the day it will be scored from (analysis/commissioning.py), or its stage alone when its records
    cannot say."""
    try:
        return commissioning.when_scored(result["history"], name, first)
    except (KeyError, TypeError, ValueError):
        return _stage(result, name)


def _burn_record(name, result, sats):
    """The constellation's burn record (ui/burn_record.py record_of), with each satellite's pass of the burn record
    set in `sats` as "care" (True, False, or None: not judged, set aside, or no burns found). None when no burns were
    found: the systems judged by plane mostly have too little history to find any (analysis/meo_run.py)."""
    table = burn_record.classified(name, result)
    care = burn_record.care_of(table) if table is not None else {}
    for sat in sats:
        sat["care"] = None if sat["group"] == "set aside" else care.get(sat["name"])
    return burn_record.record_of(table)


def summary(name, result, gap=None):
    """{name, sats, healthy, total, settling, planes, in_file, flagged_healthy, broadcast_day} for one system.

    Also the four measures counted (_measures) and burn_record (the burns by kind over 365 days, or None). sats:
    {name, group, score, state, ok, parts, orbit, station, broadcast, clock, clock_steady, care} per satellite counted,
    where orbit, station, clock_steady and care are True, False or None (not judged: ui/limits.py MEASURES), clock is the day's clock figures, and broadcast is "ok" (flagged
    healthy), "bad" (flagged unhealthy), "silent" (a source says it is in use, but no broadcast file holds a navigation
    message from it: ui.data.orbit_gap) or None (no data, as is one with no message that no source says is in use). A
    silent satellite says since when in "silent_says" and counts as not in service, whatever its score; one with no data for
    want of a source says so in "no_data_says" and has no score; "test" is one flown as a test.
    settling: {satellite: which stage it is at} for the new satellites not scored yet, which are not counted. planes: plane_drift's rows for a
    system judged by plane, else {}. `gap` is ui.data.orbit_gap()'s payload.
    One operating-status snapshot supplies operating_status, operating and lifecycle_phase per satellite. Only
    in-service satellites can be healthy; the denominator is every satellite in service, not usable or with no
    data (ui/almanac_status.py COUNTED), and how many have no data is said beside it. almanac_line gives the status engine's age.
    """
    by_plane = judged_by_plane(name)
    sats = _plane_satellites(result) if by_plane else _slot_satellites(result)
    gap, letter = gap or {}, SIGNAL_PREFIX.get(name, "")
    # No broadcast data for the whole constellation is "we don't have it", never "every satellite silent". A payload
    # without per-constellation times (ui.data.orbit_gap adds them) falls back to the day it was checked.
    newest = gap["broadcast_newest"].get(letter) if "broadcast_newest" in gap else gap.get("day")
    statuses, tests = orbit_age._status_by_satellite(gap), test_satellites(name)
    reading = almanac_snapshot.read_for_page()
    known, listed, unheard = almanac_status.known_in_use(name, reading), almanac_status.declared_in_use(name, reading), {}
    for sat in sats:
        status = statuses.get(sat["name"])
        sat["test"], sat["silent_says"], sat["no_data_says"] = sat["name"] in tests, "", ""
        if not newest or status is None:
            sat["broadcast"] = None
            if newest and sat["group"] != "set aside":   # followed since the last daily check: not judged on its orbit alone
                sat["no_data_says"] = NOT_CHECKED_SAYS
                unheard[sat["name"]] = ("no data", NOT_CHECKED_SAYS, [])
        elif status.get("health") is None:   # a payload that did not come through orbit_gap holds the day's file alone
            sat["broadcast"] = "silent" if status.get("silent", True) else None
        else:
            sat["broadcast"] = "ok" if orbit_age.health_words(status)[1] == "ok" else "bad"
        if sat["broadcast"] == "silent":
            since, sources = orbit_age.unheard_words(status, gap.get("day")), orbit_age.unheard_sources(gap, letter)
            if sat["name"] in known:
                sat["silent_says"] = f"Silent, {since}" + _test_says(sat)
                if row := listed.get(sat["name"]):
                    sources.append((row["source_name"], row["source_link"]))
            else:
                sat["broadcast"] = None
                why = NO_DATA_NOT_READ_SAYS if reading["snapshot"] is None else NO_DATA_SAYS
                sat["no_data_says"] = why + since[0].upper() + since[1:] + _test_says(sat)
            if sat["group"] != "set aside":
                unheard[sat["name"]] = (("silent", sat["silent_says"]) if sat["silent_says"] else
                                        ("no data", sat["no_data_says"])) + (sources,)
        # Healthy needs the operator's word too: a satellite it flags unhealthy, or a silent one (nothing a receiver
        # can use), is not counted healthy however well kept. "placed" keeps the orbit check's
        # own answer, which the findings set against the flag.
        sat["placed"] = sat["ok"]
        sat["ok"] = sat["ok"] and sat["broadcast"] not in ("bad", "silent")
        sat["clock"] = clock = (status or {}).get("clock") or None   # analysis/broadcast_clock.py's figures for the day
        step = (clock or {}).get("largest_step_ns")
        sat["clock_steady"] = None if step is None else step <= limits.CLOCK_STEADY_NS
    checked = [sat for sat in sats if sat["broadcast"] is not None]
    flagged = [sat for sat in checked if sat["broadcast"] in ("ok", "bad")]
    record = _burn_record(name, result, sats)   # sets sat["care"]: must run before _measures() counts it
    # A satellite's score is the one its tile shows: health × dependability (ui/satellite_score.py). The orbit's own stays
    # beside it: its health today, which alone decides whether it counts healthy. That it may leave service within 12
    # months is in its dependability, never in the count (the founder, 26 Dec 2026). One with no data never counts.
    moving = dict.fromkeys(result.get("moving") or {})
    readings = satellite_score.readings(name, {**moving, **{sat["name"]: sat["score"] for sat in sats}}, reading,
                                        satellite_score.published_loss(name), unheard)
    for sat in sats:
        read = readings[sat["name"]]
        sat["orbit_score"], sat["score"], sat["dependability"] = sat["score"], read["score"], read["dependability"]
        sat["ok"] = sat["ok"] and sat["score"] is not None
    status = almanac_status.apply(name, sats, reading, result.get("moving") or {})
    return {"name": name, "sats": sats, "readings": readings, **status,
            # the operator's own word against our check: its flag says healthy exactly where we count it healthy
            "flag_agrees": (sum((sat["broadcast"] == "ok") == sat["placed"] for sat in flagged), len(flagged)),
            "burn_record": record,
            "settling": {new: _when_scored(result, new, first) for new, first in (result.get("moving") or {}).items()},
            "planes": plane_drift(name, result["rows"]) if by_plane else {},
            "listed_slots": [] if by_plane else listed_slots(name, result),
            "in_file": sum(sat["broadcast"] != "silent" for sat in checked) if checked else None,
            "flagged_healthy": sum(sat["broadcast"] == "ok" for sat in checked) if checked else None,
            "checked": len(checked), "broadcast_day": newest[:10] if checked else None,
            "broadcast_newest": newest if checked else None,
            "broadcast_source": gap.get("broadcast_source", {}).get(letter) if checked else None,
            **_measures(sats, name)}


def whole(system, parts):
    """A system's parts as one: each part's satellites in turn, and the counts added up. `parts` are summary()'s
    rows for the parts that could be read, in the system's order. "parts" holds (the part's name beside the
    system's, healthy, total) for a system with several parts, so a reader can go one step deeper, and "part_scores"
    (the part's name, its own score) beside them. The system's score counts every satellite of every part once,
    so it is the same number on Home and on each part's page. The dependabilities of all of them multiply, so it can be
    lower than each part's."""
    checked = sum(part["checked"] for part in parts)
    return {"name": system, "sats": [sat for part in parts for sat in part["sats"]],
            "flag_agrees": tuple(map(sum, zip(*(part["flag_agrees"] for part in parts)))) if parts else (0, 0),
            "burn_record": burn_record.combine(part["burn_record"] for part in parts),
            "healthy": sum(part["healthy"] for part in parts), "total": sum(part["total"] for part in parts),
            **almanac_status.combine(parts),
            "settling": {name: stage for part in parts for name, stage in part["settling"].items()}, "checked": checked,
            "broadcast_newest": max((part.get("broadcast_newest") or "" for part in parts), default="") or None,
            "broadcast_source": next((part["broadcast_source"] for part in parts if part.get("broadcast_source")), None),
            "flagged_healthy": sum(part["flagged_healthy"] or 0 for part in parts) if checked else None,
            "parts": [(systems.part_name(part["name"]), part["healthy"], part["total"]) for part in parts]
            if len(systems.SYSTEMS[system]) > 1 else [],
            "part_scores": [(systems.part_name(part["name"]), part.get("score")) for part in parts]
            if len(systems.SYSTEMS[system]) > 1 else [],
            **_measures([sat for part in parts for sat in part["sats"]], system)}
