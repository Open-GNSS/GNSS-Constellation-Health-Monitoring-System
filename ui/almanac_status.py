"""The snapshot's satellite status, counts and words, shared by Home and Overview."""
from datetime import datetime, timezone

from almanac import facts, nanu, settings
from almanac import snapshot as almanac_snapshot
from evidence.registry_tables import dashboard_registry_rows
from ui.overview_settings import (OPERATING_AS_OF_WORDS, OPERATING_NO_TIME_WORDS, OPERATING_NOT_READ_WORDS,
                                  OPERATING_NOT_REFRESHED_WORDS, SCORES_AS_OF_WORDS)

COUNTED = ("in service", "not usable", "unknown")   # the operating statuses inside "x of y"


def inside(status):
    """Whether a satellite is inside "x of y": one of COUNTED."""
    return status in COUNTED


def is_silent(sat):
    """Whether a satellite is shown as silent: a source says it is in use, but the broadcast files hold no navigation
    message from it (ui/system_summary.py), and it is neither set aside, nor marked not usable by its operator, nor testing, spare or retired, which each say more."""
    return (sat.get("broadcast") == "silent" and sat.get("group") != "set aside"
            and sat.get("operating_status") in ("in service", "unknown"))


def counts_in_service(sat):
    """A satellite in the share the score is multiplied by: True (in service), False (not usable, silent, or, with no
    status, flagged unhealthy in its own message), or None: outside the share. Outside are one set aside, testing, spare,
    retired or flown as a test, and one we have no data on."""
    status, broadcast = sat.get("operating_status"), sat.get("broadcast")
    if sat.get("group") == "set aside" or sat.get("test"):
        return None
    if status == "in service":
        return broadcast != "silent"
    return False if status == "not usable" or (status == "unknown" and broadcast in ("silent", "bad")) else None


def names_in_service(sats):
    """The satellites a page counts in service, by counts_in_service: what the 3D view's "In service" shows."""
    return {sat["name"] for sat in sats if counts_in_service(sat)}


def placed(status, where):
    """In step (or in position), as every count of it says: placed there by the orbit check and in service. One the
    operator marks not usable, or with no status, is not, as it is not healthy (21 Dec: Galileo's plane counted E01, not
    usable, as in step)."""
    return bool(where) and status == "in service"


def _time(stamp):
    """A time of the Almanac's as a datetime, or None."""
    try:
        return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _said(when, dated=False):
    """A time in words, with its date unless it is of today."""
    return when.strftime("%d %b %H:%M UTC" if dated or when.date() != datetime.now(timezone.utc).date() else "%H:%M UTC")


def _age_line(reading):
    snapshot = reading["snapshot"]
    if snapshot is None:
        return OPERATING_NOT_READ_WORDS
    # The page shows the decider's output, built from the status engine's: the older of the two is how old it is.
    as_of = snapshot.get("as_of") if isinstance(snapshot.get("as_of"), dict) else {}
    when = min(filter(None, (_time(as_of.get(engine)) for engine in ("status", "decider"))), default=None)   # of those that have written
    reached = reading["live"] or reading.get("error") == almanac_snapshot.NOT_READ_YET   # not asked yet is not failed
    # one form for one time: a page that read the same snapshot from its cache says it the same way (Home printed
    # "as of 17 Dec 13:43 UTC · as of 13:43 UTC" for one status on 17 Dec)
    words = _said(when, dated=not reached) if when else OPERATING_NO_TIME_WORDS
    return (OPERATING_AS_OF_WORDS.format(words=words) if reached
            else OPERATING_NOT_REFRESHED_WORDS.format(words=words))


def svns(constellation, snapshot):
    """{satellite name: SVN}: the snapshot's names, then the dashboard registry's (which win)."""
    identities = {row["name"]: row["svn"] for row in (snapshot or {}).get("satellites", []) if row.get("name")}
    identities.update({name: row["svn"] for name, row in dashboard_registry_rows(constellation).items()})
    return identities


def any_unknown(measured):
    """Whether any satellite of the constellation has an unknown operating status, those that fell silent included."""
    return any(said["value"] == "unknown" for said in (measured.get("operating") or {}).values())


def apply(name, sats, reading, moving=()):
    """Set status on the measured satellites and return their counts and per-satellite operating data.

    Settling satellites get a card line too; they stay outside the measured count, as before. A satellite with no
    decision is unknown, and so is every one with no snapshot: a status not read is never a pass.
    """
    snapshot = reading["snapshot"]
    identities = svns(name, snapshot)
    operating = almanac_snapshot.current(snapshot, "operating_status")
    lifecycle = almanac_snapshot.current(snapshot, "lifecycle_phase")
    declared = facts.held(settings.DECLARED_USE_KIND, snapshot)
    statuses = {}
    for satellite in dict.fromkeys([sat["name"] for sat in sats] + list(moving)):
        svn = identities.get(satellite)
        decision = operating.get(svn, {})
        value = decision.get("value", "unknown")
        statuses[satellite] = {
            "operating_status": value,
            "operating": {
                "value": value,
                "why": decision.get("why"),
                "source": decision.get("source"),
                # the operator's notice the decision rests on (GPS NANUs, ISRO's list), from the same decision's evidence
                "notice": nanu.card_notice(decision.get("evidence")) or facts.card_notice(decision.get("evidence")),
                # what a named source says it is used for (ISRO's list): said where no status is held today
                **({"declared": declared[svn]} if svn in declared else {}),
            },
            "lifecycle_phase": lifecycle.get(svn, {}).get("value", "unknown"),
        }
    for sat in sats:
        sat.update(statuses[sat["name"]])
        sat["ok"] = sat["ok"] and sat["operating_status"] == "in service"
    return {
        "healthy": sum(sat["ok"] for sat in sats),
        # one denominator for every count of these satellites (Home's card and bar, Overview's header and funnel):
        # in service, not usable and no data; testing, spare and retired are outside it
        "total": sum(inside(sat["operating_status"]) for sat in sats),
        "silent": sum(map(is_silent, sats)),
        "not_usable": sum(sat["operating_status"] == "not usable" for sat in sats),
        "unknown": sum(sat["operating_status"] == "unknown" and not is_silent(sat) for sat in sats),
        "almanac_line": _age_line(reading),
        "operating": {satellite: status["operating"] for satellite, status in statuses.items()},
    }


def in_service_names(constellation, reading):
    """The constellation's satellite names whose operating status is in service: none when it was not read. Names map to SVNs as apply() maps them; a name with no decision is not in service."""
    snapshot = reading["snapshot"]
    identities = svns(constellation, snapshot)
    operating = almanac_snapshot.current(snapshot, "operating_status")
    return {name for name, svn in identities.items() if operating.get(svn, {}).get("value") == "in service"}


def declared_in_use(constellation, reading):
    """{satellite name: what a named source declares of it}, for those it says are in use."""
    declared = facts.held(settings.DECLARED_USE_KIND, reading["snapshot"])
    return {name: declared[svn] for name, svn in svns(constellation, reading["snapshot"]).items()
            if declared.get(svn, {}).get("in_use") == "yes"}


def known_in_use(constellation, reading):
    """Names a source accounts for: operating status in service or not usable, or declared in use by a source. Only
    one of these is called silent when no broadcast file holds a message from it. Any other is no data: that it should
    be sending would be our assumption (the founder, 25 Dec 2026)."""
    operating = almanac_snapshot.current(reading["snapshot"], "operating_status")
    held = {name for name, svn in svns(constellation, reading["snapshot"]).items()
            if operating.get(svn, {}).get("value") in ("in service", "not usable")}
    return held | set(declared_in_use(constellation, reading))


def silent_names(constellation, reading):
    """Names a source says are in use whose operating status is not known: a satellite fallen silent is one of these. The
    daily coverage job asks what each one's loss takes (ui/coverage_data.py silent_set)."""
    operating, identities = almanac_snapshot.current(reading["snapshot"], "operating_status"), svns(constellation, reading["snapshot"])
    return {name for name in declared_in_use(constellation, reading)
            if operating.get(identities[name], {}).get("value", "unknown") == "unknown"}


def combine(parts):
    """Add silent, not usable and unknown counts and retain each distinct age or read failure across a system or Home's headline."""
    lines = dict.fromkeys(part.get("almanac_line", OPERATING_NOT_READ_WORDS) for part in parts)
    return {"silent": sum(part.get("silent", 0) for part in parts),
            "not_usable": sum(part.get("not_usable", 0) for part in parts),
            "unknown": sum(part.get("unknown", 0) for part in parts),
            "almanac_line": " · ".join(lines) or OPERATING_NOT_READ_WORDS,
            "scored_at": min(filter(None, (part.get("scored_at") for part in parts)), default=None)}   # the oldest


def times(summary):
    """How old what is shown is: the operating status, and the scores when they are the stored ones (ui/scores.py)."""
    scored = _time(summary.get("scored_at"))
    return summary.get("almanac_line", OPERATING_NOT_READ_WORDS) + (f" · {SCORES_AS_OF_WORDS.format(words=_said(scored))}" if scored else "")


def count_words(summary, words):
    """The count's muted words, how many of its satellites are silent, not usable and without data (Home's
    parts, in its order), and once how old they are."""
    if summary.get("silent"):
        words += f" · {summary['silent']} silent"
    if summary.get("not_usable"):
        words += f" · {summary['not_usable']} not usable"
    if summary.get("unknown"):
        words += f" · {summary['unknown']} no data"
    return words + " · " + times(summary)
