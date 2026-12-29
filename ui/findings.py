""" "Worth a look": comparisons the dashboard finds itself, from ui.system_summary's rows. Each finding comes from a
named rule (ui/home_settings.py RULES), never a hand pick, and carries the numbers that raised it.

A finding: {rule, system, line, numbers, pair, size, about, explained}. `pair` is the two things compared, as
((label, value), (label, value)), for the picture. `about` names the satellites or plane, for the explained list.
`explained` is why it is expected (home_settings.EXPLAINED), or "" when it is not.
"""
from statistics import median

from evidence.settings import BROADCAST_REALTIME_SOURCE
from ui import orbit_age, reveal
from ui.home_settings import EXPLAINED, ODD_NEEDS, ODD_SPREAD_FLOOR, ODD_SPREADS, RULES, SLOT_LISTED_APART_DEG
from ui.limits import CLOCK_STEADY_NS


def _day(iso):
    """'13 Nov' for '2026-11-13'."""
    return f"{int(iso[8:10])} {'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[int(iso[5:7]) - 1]}" if iso else "that day"


def _names(names, most=4):
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def _broadcast_source(summary):
    """The source and time words for one summary's broadcast health rows."""
    source = summary.get("broadcast_source")
    newest = summary.get("broadcast_newest")
    when = orbit_age.broadcast_time(newest) if newest else None
    if source and when:
        return f"{source} ({when})"
    if source:
        return source
    if when:
        return when
    return f"the daily broadcast file for {_day(summary.get('broadcast_day'))}"


def _split(rule, system, names):
    """(names not explained, {name: why} for those that are)."""
    why = {name: EXPLAINED[rule, system, name] for name in names if (rule, system, name) in EXPLAINED}
    return [name for name in names if name not in why], why


def _finding(rule, system, line, numbers, pair, size, about, explained=""):
    return {"rule": rule, "system": system, "line": line, "numbers": numbers, "pair": pair, "size": size,
            "about": about, "explained": explained}


def _each(rule, system, names, make):
    """One finding for the names not explained (when any), and one per explained name, each from make(names)."""
    fresh, why = _split(rule, system, names)
    return ([make(fresh)] if fresh else []) + [{**make([name]), "explained": reason} for name, reason in why.items()]


def silent(summary):
    """Tracked and in orbit, but missing from the day's broadcast file: the International GNSS Service's merged file
    of the navigation messages its ground stations received that day."""
    counted = [sat for sat in summary["sats"] if sat["broadcast"] is not None and sat["group"] != "set aside"]
    missing = [sat["name"] for sat in counted if sat["broadcast"] == "silent"]
    files = f"the daily broadcast file of {_day(summary.get('broadcast_day'))}"   # both were read (ui/data.py orbit_gap)
    files += " or BKG's live copies" if summary.get("broadcast_source") == BROADCAST_REALTIME_SOURCE[0] else ""
    return _each("silent", summary["name"], missing, lambda names: _finding(
        "silent", summary["name"],
        f"{reveal.count(len(names), 'tracked satellite')} with no navigation message",
        f"{_names(names)} · {len(counted) - len(missing)} of {len(counted)} tracked are in {files}, "
        "which hold the navigation messages the stations received",
        (("tracked here", len(counted)), ("in the broadcast file", len(counted) - len(missing))),
        len(names) / len(counted), names))


def disagree(summary):
    """The broadcast says healthy but the orbit check does not find the satellite healthy and in place (which
    covers a low score, a satellite off its slot and a position not known), or the other way round."""
    name, sats = summary["name"], [sat for sat in summary["sats"] if sat["broadcast"] in ("ok", "bad")]
    flagged_ok = [sat for sat in sats if sat["broadcast"] == "ok"]
    out_of_place = [sat["name"] for sat in flagged_ok if not sat["placed"]]
    flagged_bad = [sat for sat in sats if sat["broadcast"] == "bad"]
    in_place = [sat["name"] for sat in flagged_bad if sat["placed"]]
    found = _each("disagree", name, out_of_place, lambda names: _finding(
        "disagree", name,
        f"{len(names)} broadcast as healthy, but not healthy and in place by our orbit check",
        f"{_names(names)} · {len(flagged_ok)} flagged healthy, {len(flagged_ok) - len(out_of_place)} of them healthy and in place",
        (("flagged healthy", len(flagged_ok)), ("also healthy and in place", len(flagged_ok) - len(out_of_place))),
        len(names) / len(sats), names))
    return found + _each("disagree", name, in_place, lambda names: _finding(
        "disagree", name,
        f"{len(names)} flagged unhealthy by {'its' if len(names) == 1 else 'their'} own broadcast, though healthy "
        "and in place by our orbit check",
        f"{_names(names)} · {len(flagged_bad)} flagged unhealthy in {_broadcast_source(summary)}",
        (("in place by our orbit check", sum(sat["placed"] for sat in sats)), ("also flagged healthy", sum(sat["placed"] for sat in flagged_ok))),
        len(names) / len(sats), names))


def _apart(a, b):
    """Degrees between two longitudes, the short way round."""
    return abs((a - b + 180) % 360 - 180)


def _lon(degrees):
    """'111.75° E' or '175° W'."""
    return f"{abs(degrees):g}° {'E' if degrees >= 0 else 'W'}"


def slot(summary):
    """The IGS satellite metadata file lists a satellite's slot away from our slot table (past its whole-degree
    rounding of 0.5°), from summary["listed_slots"], which takes in satellites still settling. Each finding says where the
    satellite's orbit record keeps it, and which of the two that is nearer."""
    found = []
    for sat in summary.get("listed_slots") or []:
        listed, ours, actual = sat.get("listed_lon"), sat.get("slot_lon"), sat.get("actual_lon")
        if listed is None or ours is None or _apart(listed, ours) <= SLOT_LISTED_APART_DEG:
            continue
        apart = _apart(listed, ours)
        kept = "" if actual is None else (
            f" · its orbit record keeps it at {_lon(round(actual, 2))}, "
            + ("nearer our slot table" if _apart(actual, ours) < _apart(actual, listed) else
               "nearer the IGS listing" if _apart(actual, listed) < _apart(actual, ours) else "midway between the two"))
        found += _each("slot", summary["name"], [sat["name"]], lambda names: _finding(
            "slot", summary["name"],
            f"{names[0]}: the IGS satellite metadata file lists its slot at {_lon(listed)}; our slot table says {_lon(ours)}",
            f"{apart:.2f}° apart{kept}",
            (("listed apart, °", round(apart, 2)), ("rounding allowed, °", SLOT_LISTED_APART_DEG)),
            apart / SLOT_LISTED_APART_DEG, names))
    return found


def clock(summary):
    """A clock whose broadcast offset stepped further in the day than a steady clock's does."""
    def step(name):
        return next(sat["clock"]["largest_step_ns"] for sat in summary["sats"] if sat["name"] == name)

    heard = [sat for sat in summary["sats"] if sat.get("clock_steady") is not None]
    stepped = sorted((sat["name"] for sat in heard if not sat["clock_steady"]), key=step, reverse=True)
    return _each("clock", summary["name"], stepped, lambda names: _finding(
        "clock", summary["name"],
        f"{reveal.count(len(names), 'clock')} stepped more than {CLOCK_STEADY_NS:g} ns in the day",
        f"{_names(names)} · largest step {step(names[0]):,.0f} ns, which is {step(names[0]) * 0.3:,.0f} m of range · "
        f"{len(heard) - len(stepped)} of {len(heard)} clocks read were steady on {_day(summary['broadcast_day'])}",
        (("largest step, ns", round(step(names[0]))), ("steady up to, ns", CLOCK_STEADY_NS)),
        step(names[0]) / CLOCK_STEADY_NS, names))


def plane(summary):
    """A plane whose node or spacing is past its limit while a sister plane is within both."""
    def past(row):   # how many times its limit the worse of the two measures is
        return max(abs(row["offset"]) / row["offset_limit"], (row["gap"] or 0) / row["gap_limit"])

    planes = summary["planes"]
    if not any(past(row) <= 1 for row in planes.values()):
        return []   # every plane is past a limit: that is the system, not one plane out of step
    found = []
    for letter, row in planes.items():
        if past(row) <= 1:
            continue
        gap_worse = (row["gap"] or 0) / row["gap_limit"] >= abs(row["offset"]) / row["offset_limit"]
        value, limit = ((row["gap"], row["gap_limit"]) if gap_worse else (abs(row["offset"]), row["offset_limit"]))
        what = "spacing" if gap_worse else "node"
        found += _each("plane", summary["name"], [f"plane {letter}"], lambda names: _finding(
            "plane", summary["name"], f"P{names[0][1:]}'s {what} is past its limit; its sister planes are within theirs",
            f"{what} off by {value:.1f}° against a limit of {limit:g}°",
            ((f"{names[0]}, °", round(value, 1)), ("limit, °", limit)), past(row), names))
    return found


def odd(summary):
    """A satellite whose orbit score is far under its system's median, by the system's own spread. The orbit's alone:
    its age and what others cover for lower its score too, which is not an orbit standing out."""
    scored = [{**sat, "score": sat.get("orbit_score", sat["score"])} for sat in summary["sats"]]
    scored = [sat for sat in scored if sat["score"] is not None]
    if len(scored) < ODD_NEEDS:
        return []
    middle = median(sat["score"] for sat in scored)
    spread = max(median(abs(sat["score"] - middle) for sat in scored), ODD_SPREAD_FLOOR)   # median absolute deviation
    floor = middle - ODD_SPREADS * spread
    low = sorted((sat for sat in scored if sat["score"] < floor), key=lambda sat: sat["score"])
    return _each("odd", summary["name"], [sat["name"] for sat in low], lambda names: _finding(
        "odd", summary["name"],
        f"{_names(names)} score{'s' if len(names) == 1 else ''} well under the rest of the constellation",
        f"lowest {min(sat['score'] for sat in low if sat['name'] in names):.0f} · the constellation's median is "
        f"{middle:.0f} · the line is {floor:.0f} ({ODD_SPREADS:g} spreads of {spread:.1f} under it)",
        (("constellation median", round(middle)), ("lowest", round(min(sat["score"] for sat in low if sat["name"] in names)))),
        (middle - min(sat["score"] for sat in low if sat["name"] in names)) / (ODD_SPREADS * spread), names))


FINDERS = {"silent": silent, "disagree": disagree, "slot": slot, "clock": clock, "plane": plane, "odd": odd}
assert list(FINDERS) == list(RULES)


def find(summaries):
    """(findings to list, findings explained). Listed: each rule's largest finding in RULES' order, then the rest by
    rule, largest first. Explained: by rule, largest first."""
    found = [finding for rule in RULES for summary in summaries for finding in FINDERS[rule](summary)]
    found.sort(key=lambda finding: (list(RULES).index(finding["rule"]), -finding["size"]))
    listed = [finding for finding in found if not finding["explained"]]
    first = {finding["rule"]: finding for finding in reversed(listed)}   # each rule's largest
    lead = [first[rule] for rule in RULES if rule in first]
    return (lead + [finding for finding in listed if finding not in lead],
            [finding for finding in found if finding["explained"]])
