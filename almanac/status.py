"""Source assertions only. Missing evidence is left for the decider's unknown rule."""

from datetime import datetime, timezone
import hashlib
import json

from analysis import commissioning
from analysis.broadcast_orbit import HEARD_WITHIN
from almanac import nanu, settings
from ui import orbit_age


def utc(value, *, day=False):
    """ISO/Space-Track epoch or a full GCAT calendar date, expressed in UTC seconds."""
    text = str(value).strip()
    try:
        at = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        at = datetime.strptime(text, "%Y %b %d")
    at = at.replace(tzinfo=timezone.utc) if at.tzinfo is None else at.astimezone(timezone.utc)
    if day:
        at = at.replace(hour=0, minute=0, second=0, microsecond=0)
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def day_before(when):
    """The same moment 24 hours earlier: how long a satellite must go unheard to be silent."""
    return (datetime.strptime(when, "%Y-%m-%dT%H:%M:%SZ") - HEARD_WITHIN).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ended_day(ended, registry_at):
    """The day operations ended; when the catalogue gives it only roughly ("2019?", "2025 Feb?") the day we learned
    it (the registry commit), never an invented day. The rough text stays in the evidence."""
    try:
        return utc(ended, day=True)
    except ValueError:
        return registry_at


def reason_status(reason):
    """The status a person's exclusion states, by the phrase that comes first in its text; None when it states none
    (no guess: the satellite then falls to the other rules, or to unknown)."""
    words = str(reason or "").lower()
    phrases = {"not in service": "retired", "out of service": "retired", "no longer in service": "retired",
               "decommissioned": "retired", "not usable": "not usable", "testing": "testing", "spare": "spare",
               "retired": "retired", "unknown": "unknown"}
    found = [(words.find(phrase), -len(phrase), value) for phrase, value in phrases.items() if phrase in words]
    return min(found)[2] if found else None


def assertions(inputs):
    """Build from dashboard/left_out/satellites/catalogue rows, registry_commit_time,
    orbit_gap_bytes, observed_at (the newest input read), commissioning {dashboard_name: {stage, observed_at}}, and last_broadcast
    ({svn: the broadcast assertions of the last batch sent}, when that batch was built or None).
    No source dates or bytes are replaced with the wall clock or reserialized JSON.
    """
    dashboard = inputs["dashboard_rows"]
    tracked = {row["svn"] for row in dashboard}
    registry_at = utc(inputs["registry_commit_time"])
    raw = inputs["orbit_gap_bytes"]
    gap = inputs.get("gap") or json.loads(raw)   # "gap": the same file with BKG's live messages (ui/data.py with_broadcast)
    broadcasts = orbit_age._status_by_satellite(gap)
    digest = hashlib.sha256(raw).hexdigest()
    satellites = {row["svn"]: row for row in inputs["satellites_rows"]}
    catalogue = {row["svn"]: row for row in inputs["catalogue_rows"]}
    out = []

    def add(svn, source, basis, status, lifecycle, observed_at, evidence, valid_from=None, sha=None):
        for kind, value in ((settings.STATUS_KIND, status), (settings.LIFECYCLE_KIND, lifecycle)):
            if value is not None:
                out.append({"ref": f"{svn}/{kind}/{source}", "entity": svn, "kind": kind, "value": value,
                            "valid_from": valid_from or observed_at, "valid_to": None,
                            "observed_at": observed_at, "basis": basis, "method": None, "source": source,
                            "evidence": evidence, "evidence_sha256": sha})

    for row in inputs["left_out_rows"]:
        svn = row["svn"]
        if svn in tracked:
            value = reason_status(row.get("reason"))
            phase = {"spare": "spare", "retired": "retired", "testing": "commissioning"}.get(value)
            add(svn, settings.LEFT_OUT_SOURCE, "person", value, phase, registry_at,
                f"registry/left_out.csv: svn={svn}; reason={row.get('reason', '')}")

    for row in dashboard:
        svn, name = row["svn"], row["dashboard_name"]
        flag = broadcasts.get(name) or {}
        words, tone = orbit_age.health_words(flag)
        said, live = tone in ("ok", "bad"), flag.get("health_from") == "real-time"
        # Dated by the satellite's own message, never by the file it came in.
        at = utc(flag.get("broadcast_heard") or gap["day"]) if said else ""
        said = said and at <= inputs["observed_at"]   # a message from the future has a wrong date: it says nothing
        last, last_at = inputs.get("last_broadcast", ({}, None))
        held = last.get(svn, [])
        if said and not held and last_at and at < day_before(last_at):
            said = False   # that run had listened for a day and not heard the satellite: an older word is no news
        unclear = flag.get("health") is None and flag.get("broadcast_heard")   # heard, but not told its health
        if held and (held[0]["observed_at"] > at if said else
                     not live or unclear or held[0]["observed_at"] > day_before(inputs["observed_at"])):
            # Today's files could not be read, or give nothing for it, and what stands in is older than what we last
            # sent: that stays our newest reading, with its own time and evidence, until the live files have not heard
            # the satellite for a day, or it is too old to decide (settings.MAX_AGE_HOURS).
            out += held
        elif said:
            found = (f"{flag['broadcast_file']}: signal_id={flag['signal_id']}; "
                     f"clock_reference_time={flag['broadcast_newest']}Z; health_word={flag['health_word']}"
                     if live else f"orbit_gap.json: day={gap['day']}")
            add(svn, settings.BROADCAST_LIVE_SOURCE if live else settings.BROADCAST_SOURCE, "reported",
                "in service" if tone == "ok" else "not usable", "operational", at,
                f"{found}; satellite={name}; svn={svn}; health={words}", sha=flag["broadcast_sha256"] if live else digest)

        measured = inputs["commissioning"].get(name)
        phases = {commissioning.ON_ITS_WAY: "drifting to slot", commissioning.NEWLY_PARKED: "commissioning"}
        if measured and measured["stage"] in phases:
            at = utc(measured["observed_at"])
            add(svn, settings.COMMISSIONING_SOURCE, "measured", "testing", phases[measured["stage"]], at,
                f"analysis/commissioning.py: satellite={name}; svn={svn}; stage={measured['stage']}; epoch={at}")

        sat, cat = satellites.get(svn), catalogue.get(svn, {})
        ended = str(cat.get("operations_ended") or "").strip()
        if sat is not None and not str(sat.get("signal_id_now") or "").strip() and ended not in ("", "*"):
            add(svn, settings.CATALOGUE_SOURCE, "reported", "retired", "retired", registry_at,
                f"registry/satellites.csv: svn={svn}; registry/catalogue.csv: operations_ended={ended}",
                valid_from=_ended_day(ended, registry_at))

    for fact in inputs.get("declared", []):   # what the operator's own list says is no longer working (almanac/facts.py)
        row = json.loads(fact["evidence"])
        if fact["entity"] in tracked and row["in_use"] == "no":
            add(fact["entity"], fact["source"], "reported", "not usable", None, fact["observed_at"], fact["evidence"],
                valid_from=fact["valid_from"])

    gsc = inputs.get("gsc")
    if gsc:
        by_name = {row["name"]: row for row in gsc["rows"]}
        read_at = gsc["read_at"]
        digest = gsc["sha256"]
        for row in dashboard:
            svn, name = row["svn"], row["dashboard_name"]
            entry = by_name.get(name)
            if not entry:
                continue
            # The active notice's start dates the status, never past the time read: a planned notice starts later
            # (and the write API refuses a time ahead of now), so that row is dated from the read.
            stated_start = entry.get("start")
            start = stated_start if stated_start and stated_start <= read_at else read_at
            nagu = entry["nagu"] or "none"
            stated = entry.get("start") or ("none" if not entry["nagu"] else "not stated for this satellite")
            page = entry["nagu_page"] or "none"
            add(svn, settings.GSC_SOURCE, "reported", entry["value"], None, read_at,
                (f"gsc-europa.eu constellation-information ({settings.GSC_STATUS_URL}): satellite={name}; "
                 f"sv_id={entry['sv_id']}; status={entry['status']}; nagu={nagu}; nagu_page={page}; "
                 f"nagu_type={entry['nagu_type']}; nagu_subject={entry['nagu_subject']}; nagu_start={stated}; "
                 f"read_at={read_at}"),
                valid_from=start, sha=digest)
    gps = inputs.get("nanu")
    if gps:
        # Only what a NANU in force says about now; no NANU is no assertion (the broadcast flag then decides).
        for row in gps["rows"]:
            if row["svn"] in tracked:
                add(row["svn"], settings.NANU_SOURCE, "reported", row["value"], None, gps["read_at"],
                    nanu.evidence(row, gps["advisory"], gps["read_at"]), valid_from=row["valid_from"],
                    sha=row["sha256"])
    return sorted(out, key=lambda row: row["ref"])
