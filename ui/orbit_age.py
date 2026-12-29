"""Each satellite's orbit record against its broadcast ephemeris: the tiles' orbit-age tags and the details section
for one constellation (the position difference between the two, the health and accuracy it broadcasts, and the
record's age and source)."""
from datetime import datetime
from html import escape

from analysis.broadcast_orbit import NOT_IN_FILE
from data import spacetrack
from evidence.registry_tables import constellation_names
from evidence.settings import (
    BROADCAST_HOURLY_SOURCE,
    BROADCAST_REALTIME_SOURCE,
    ORBIT_ALERT_DAYS,
    ORBIT_STALE_DAYS
)
from ui.orbit_age_settings import (
    COLUMNS,
    QZSS_HEALTH_BITS,
    TIME_CORRECTION_WORDS,
    TITLE
)
from ui import data as dashboard_data
from ui import measures, reveal, surfaces, tooltip


def _tag_words(row):
    return "no orbit record" if row["age_days"] is None else f"orbit {row['age_days']:.1f} days old"


def _when(epoch):
    return "not known" if epoch is None else f"{epoch.day} {_MONTHS[epoch.month - 1]} {epoch:%H:%M} UTC"


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
UNHEARD_WORDS = "No navigation message"   # nothing in the broadcast files; its carrier may still be tracked
_REALTIME_SOURCE = BROADCAST_REALTIME_SOURCE[0]   # ui/data.py orbit_gap names the copy this way


def broadcast_when(iso):
    """"15 Dec 12:59 UTC" for a broadcast record time, "15 Dec" for a file's day alone, in English whatever the locale,
    or None."""
    try:
        at = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return f"{at.day} {_MONTHS[at.month - 1]}" + (f" {at:%H:%M} UTC" if len(str(iso)) > 10 else "")


def broadcast_time(iso, until=None):
    """broadcast_when, named for what it is: the message's clock reference time (toc), or only the file's day. With
    `until`, the range over several constellations."""
    when = broadcast_when(iso) if until in (None, iso) else \
        f"{broadcast_when(iso)} to {broadcast_when(until)} by constellation"   # each Home card's time is in it
    timed = when and all(len(str(at)) > 10 for at in (iso, until or iso))
    return f"clock reference time {when}" if timed else when


def daily_file(gap):
    """The daily check's file, by name: IGS's, or BKG's hourly copy on a day IGS never posted."""
    return BROADCAST_HOURLY_SOURCE[0] if gap.get("broadcast_from") == BROADCAST_HOURLY_SOURCE[0] else "IGS daily file"


def broadcast_from_words(gap, letters=None):
    """Words for where broadcast health comes from and how new it is, or '' when there is nothing to say."""
    if not isinstance(gap, dict):
        return ""
    newest = gap.get("broadcast_newest") or {}
    sources = gap.get("broadcast_source") or {}
    if letters is None:
        letters = list(newest)
    names = constellation_names()
    by_source = {}
    for letter in letters:
        iso = newest.get(letter) or ""
        if not iso or broadcast_when(iso) is None:
            continue
        by_source.setdefault(sources.get(letter) or "IGS daily file", []).append(letter)
    if not by_source:
        return ""
    order = ([_REALTIME_SOURCE] if _REALTIME_SOURCE in by_source else []) + sorted(
        key for key in by_source if key != _REALTIME_SOURCE
    )
    parts = []
    for index, source in enumerate(order):
        group = by_source[source]
        first, last = min(newest[letter] for letter in group), max(newest[letter] for letter in group)
        when = broadcast_time(first, last)
        if source == _REALTIME_SOURCE:
            source_words = "BKG's live copies"
        elif source == BROADCAST_HOURLY_SOURCE[0]:
            source_words = "BKG's hourly copy"
        else:
            source_words = f"the IGS daily file (via {source})"
        if index == 0:
            parts.append(f"broadcast health from {source_words}, newest {when}")
        else:
            label = " and ".join(dict.fromkeys(names.get(letter, letter) for letter in sorted(group)))
            parts.append(f"{label} from {source_words}, newest {when}")
    return "; ".join(parts)


def _day_words(day):
    """'25 Oct' for a YYYY-MM-DD day, or None when it cannot be read."""
    if not isinstance(day, str):
        return None
    try:
        at = datetime.strptime(day, "%Y-%m-%d").date()
    except ValueError:
        return None
    return f"{at.day} {_MONTHS[at.month - 1]}"


def _gap_by_satellite(gap):
    """{satellite: (typical km, day words or None)} for every row with a measured gap."""
    if not isinstance(gap, dict):
        return {}
    day = _day_words(gap.get("day"))
    out = {}
    for row in gap.get("satellites", []):
        if not isinstance(row, dict):
            continue
        satellite, typical = row.get("satellite"), row.get("typical_km")
        # The file comes from outside the app: a number or nothing, never a crash.
        if satellite is not None and isinstance(typical, (int, float)) and not isinstance(typical, bool):
            out[str(satellite)] = (typical, day)
    return out


def _status_by_satellite(gap):
    """{satellite: the gap row with broadcast status} for every row in the published payload."""
    if not isinstance(gap, dict):
        return {}
    out = {}
    for row in gap.get("satellites", []):
        if not isinstance(row, dict):
            continue
        satellite = row.get("satellite")
        if satellite is not None:
            out[str(satellite)] = row
    return out


def _qzss_health_words(health):
    """QZSS's six health bits, one signal each; a set bit means that signal must not be used."""
    if health & 32:
        # The L1 signal being sent is unusable and the other one of the pair is not sent, so neither counts.
        usable = [QZSS_HEALTH_BITS[bit] for bit in (8, 4, 2) if not health & bit]
        if not usable:
            return f"unhealthy (code {health}): no signal usable", "bad"
        return f"unhealthy (code {health}): only {', '.join(usable)} usable", "bad"

    sends_a, sends_b = health & 16, health & 1
    if bool(sends_a) != bool(sends_b) and health & ~(16 | 1) == 0:
        return f"healthy (sends {'L1C/B' if sends_a else 'L1C/A'})", "ok"

    off = []
    for bit in (16, 8, 4, 2, 1):
        if health & bit:
            # A single L1C/A or L1C/B bit just says which of the pair is being sent, not a fault.
            if bit == 16 and sends_a and not sends_b:
                continue
            if bit == 1 and sends_b and not sends_a:
                continue
            off.append(QZSS_HEALTH_BITS[bit])
    return f"{', '.join(off)} off (code {health})", "warn"


def health_words(status):
    """(words, status) for one satellite's broadcast health; "unhealthy" only where a non-zero code means it."""
    health = (status or {}).get("health")
    if health is None and (status or {}).get("silent"):
        return UNHEARD_WORDS.lower(), "idle"
    if health is None:
        missing = (status or {}).get("note") == NOT_IN_FILE
        return (NOT_IN_FILE, "idle") if missing else ("-", "idle")
    if health == 0:
        return "healthy", "ok"
    signal_id = (status or {}).get("signal_id") or ""
    if signal_id[:1] == "J" and isinstance(health, int) and not isinstance(health, bool):
        return _qzss_health_words(health)
    return f"unhealthy (code {health})", "bad"


def unheard_words(status, day):
    """"in no daily broadcast file since 10 Dec": since when, as far as the daily files we hold say
    (scripts/orbit_record_gap.py add_last_heard); without those, the one file it was looked for in. It names the file
    because the real-time copy may have heard it since, on a day whose daily file is not out. day: the check's."""
    if last := _day_words(status.get("last_heard")):
        return f"in no daily broadcast file since {last}"
    if first := _day_words(status.get("watched_from")):
        return f"in no daily broadcast file since {first} or earlier"
    return f"not in the daily broadcast file of {_day_words(day) or 'the day'}"


def unheard_sources(gap, letter):
    """[(words, None)]: the files a satellite with no message was looked for in, each with how new it is."""
    out = [(f"{daily_file(gap)} of {_day_words(gap.get('day')) or 'the day'}", None)]
    if (gap.get("broadcast_source") or {}).get(letter) == _REALTIME_SOURCE:
        out.append((f"{_REALTIME_SOURCE}, newest message {broadcast_when(gap['broadcast_newest'][letter])}", None))
    return out


def _broadcast_cell(status):
    """The broadcast health cell for one satellite."""
    words, colour = health_words(status)
    return measures.cell(words) if words == "-" else measures.cell(words, status=colour)


def _accuracy_cell(status):
    """The signal accuracy cell for one satellite."""
    if not status:
        return measures.cell("-")
    accuracy = status.get("accuracy_m")
    if isinstance(accuracy, (int, float)) and not isinstance(accuracy, bool):
        return measures.cell(f"{accuracy:.1f} m")
    return measures.cell("-")


def _broadcast_items(status):
    """The tooltip lines for what a satellite broadcasts about itself: its health and its stated accuracy."""
    if not status:
        return []
    words, _ = health_words(status)
    items = [("", "Broadcast health", "no data" if words == "-" else words)]
    accuracy = status.get("accuracy_m")
    if isinstance(accuracy, (int, float)) and not isinstance(accuracy, bool):
        items.append(("", "Broadcast accuracy", f"{accuracy:.1f} m"))
    return items


def _satellite_label(name, status):
    """'GSAT0202 (E14)' for a satellite name and its published gap row."""
    signal_id = status.get("signal_id")
    return f"{name} ({signal_id})" if signal_id else name


def _unhealthy_notice(gap, rows):
    """The warning shown when any satellite of this constellation broadcasts unhealthy, or None."""
    if not isinstance(gap, dict):
        return None
    statuses = _status_by_satellite(gap)
    names = [_satellite_label(row["satellite"], statuses[row["satellite"]])
             for row in rows if health_words(statuses.get(row["satellite"]))[1] == "bad"]
    if not names:
        return None
    day = _day_words(gap.get("day"))
    live = any(statuses[row["satellite"]].get("health_from") == "real-time"
               for row in rows if health_words(statuses.get(row["satellite"]))[1] == "bad")
    source = "BKG's live copies of the broadcast messages" if live else f"the {daily_file(gap)}{f' of {day}' if day else ''}"
    return f"Broadcasting unhealthy: {', '.join(names)}. From {source}."


def _missing_notice(gap, rows):
    """The notice shown when no broadcast file holds a message from a satellite of this constellation (ui/data.py orbit_gap)."""
    if not isinstance(gap, dict):
        return None
    statuses = _status_by_satellite(gap)
    names = [_satellite_label(row["satellite"], statuses[row["satellite"]])
             for row in rows if (statuses.get(row["satellite"]) or {}).get("silent")]
    if not names:
        return None
    return f"{UNHEARD_WORDS}: {', '.join(names)}."


def _system_times_html(gap):
    """The system-time line under the table, or None when the old payload has no time corrections."""
    if not isinstance(gap, dict):
        return None
    corrections = gap.get("time_corrections")
    if not isinstance(corrections, dict) or not corrections:
        return None
    parts = []
    for code, words in TIME_CORRECTION_WORDS.items():
        if code in corrections and isinstance(corrections[code], (int, float)):
            parts.append(f"{words} {corrections[code]:.2f} ns")
    if not parts:
        return None
    line = "System times from the IGS daily broadcast file: " + " · ".join(parts)
    leap = gap.get("leap_seconds")
    if leap is not None:
        line += f" · {leap} leap seconds"
    return line


def _gap_cell(gap):
    return measures.cell("–") if gap is None else measures.cell(f"{gap[0]:.1f} km", note=gap[1] or "")


def _fit_cell(fit_km):
    return measures.cell(f"{fit_km:.1f} km", note="fit")


def _drift_words(drift):
    """"typically 0.2 km off a day on, 0.6 km three days on, fit_accuracy.json" from {days on: median km}."""
    days = {1: "a day", 2: "two days", 3: "three days"}
    parts = [f"{drift[age]:.1f} km{' off' if i == 0 else ''} {days.get(age, f'{age} days')} on"
             for i, age in enumerate(sorted(drift))]
    return "typically " + ", ".join(parts) + ", fit_accuracy.json"


def _tag_card(row, gap=None, status=None):
    """The tooltip card for one satellite, read at a glance: its orbit record's age, epoch and source, how far the
    record is from its broadcast ephemeris where that is published, the age limits, and what it broadcasts."""
    if row["epoch"] is None:
        return tooltip.glance("No orbit record", _broadcast_items(status))
    fitted = row.get("source") == "fitted to broadcast"
    fit_km = row.get("fit_km")
    source = row["source"]
    if fitted:
        source = "fitted to the broadcast ephemeris"
        if isinstance(fit_km, (int, float)) and not isinstance(fit_km, bool):
            source += f" (within {fit_km:.1f} km)"
    items = [("", "Epoch", _when(row["epoch"])), ("", "Record source", source)]
    drift = dashboard_data.measured_drift(row["satellite"]) if fitted else {}
    if drift:
        items.append(("", "Measured once aged", _drift_words(drift)))
    if gap is not None and not fitted:
        items.append(("", "From its broadcast ephemeris", f"{gap[0]:,.1f} km apart" + (f" on {gap[1]}" if gap[1] else "")))
    items.append(("", "Limits", f"alert at {ORBIT_ALERT_DAYS:g} days, stale at {ORBIT_STALE_DAYS:g}"))
    return tooltip.glance(f"Orbit record, {row['age_days']:.1f} days old", items + _broadcast_items(status))


def tag(row, gap=None, scope="", status=None):
    """One satellite's orbit-record age as a chip in the tile's tag row, opening its tooltip card. scope (the
    constellation) keeps each card's id unique where tiles of several constellations share a page (Compare)."""
    shown_gap = None if row.get("source") == "fitted to broadcast" else gap
    trigger = surfaces.chip(_tag_words(row), row["status"])
    return tooltip.tip_html(trigger, _tag_card(row, shown_gap, status), key=f"{scope}:{row['satellite']}")


def section_markup(rows, spacetrack_note="ok", gap=None):
    """(summary, table html, stale notice text or None) for the orbit age section."""
    total = len(rows)
    under = sum(row["status"] == "ok" for row in rows)
    old = sum(row["status"] in ("warn", "bad") for row in rows)   # ui/age_rule.py: 2 days old or more
    none = sum(row["status"] == "idle" for row in rows)           # no orbit record at all
    gap_day = _day_words(gap.get("day")) if isinstance(gap, dict) else None
    table_statuses = _status_by_satellite(gap or {})
    table_letters = []
    for row in rows:
        signal_id = (table_statuses.get(row["satellite"]) or {}).get("signal_id") or ""
        if signal_id[:1] and signal_id[0] not in table_letters:
            table_letters.append(signal_id[0])
    broadcast_line = broadcast_from_words(gap, table_letters) if isinstance(gap, dict) else ""
    summary = " · ".join([reveal.count(total, "satellite")]
                         + ([broadcast_line] if broadcast_line else [])
                         + [f"broadcast ephemeris of {gap_day}" if gap_day else "broadcast ephemeris not available",
                          f"{reveal.count(under, 'orbit record')} under {ORBIT_ALERT_DAYS:g} days old"]
                         + ([f"{reveal.count(old, 'orbit record')} {ORBIT_ALERT_DAYS:g} days old or more"] if old else [])
                         + ([f"{reveal.count(none, 'satellite')} with no orbit record"] if none else []))
    if spacetrack_note and spacetrack_note != "ok":
        summary += f" · Space-Track: {spacetrack_note}"

    gaps = _gap_by_satellite(gap or {})
    statuses = _status_by_satellite(gap or {})
    table_rows = []
    for row in rows:
        table_rows.append((row["satellite"], [
            (_fit_cell(row["fit_km"]) if row.get("source") == "fitted to broadcast"
             and isinstance(row.get("fit_km"), (int, float)) and not isinstance(row.get("fit_km"), bool)
             else _gap_cell(gaps.get(row["satellite"]))),
            _broadcast_cell(statuses.get(row["satellite"])),
            _accuracy_cell(statuses.get(row["satellite"])),
            measures.cell(_when(row["epoch"])),
            measures.cell("no record" if row["age_days"] is None else f"{row['age_days']:.1f} days", status=row["status"]),
            measures.cell(row["source"] or "-"),
        ]))
    body = surfaces.table([("Satellite", "")] + COLUMNS, table_rows, head_tips=True)
    system_times = _system_times_html(gap)
    if system_times:
        body += f'<p class="small">{system_times}</p>'

    stale = [f'{row["satellite"]} since {_when(row["epoch"])}' for row in rows if row["status"] == "bad" and row["epoch"]]
    notice = f"Stale orbit records: {', '.join(stale)}." if stale else None
    return summary, body, notice


def tags(constellation, result):
    """{satellite name: orbit-age tag html} for one constellation's tiles."""
    rows = dashboard_data.orbit_ages(constellation, result)
    gap = dashboard_data.orbit_gap() or {}
    gaps = _gap_by_satellite(gap)
    statuses = _status_by_satellite(gap)
    return {row["satellite"]: tag(row, None if row.get("source") == "fitted to broadcast" else gaps.get(row["satellite"]),
                                  constellation, statuses.get(row["satellite"]))
            for row in rows}


def calm_tags(constellation, result):
    """{satellite name: orbit-age line html} for calm tiles: plain words, same tooltip card."""
    rows = dashboard_data.orbit_ages(constellation, result)
    gap = dashboard_data.orbit_gap() or {}
    gaps = _gap_by_satellite(gap)
    statuses = _status_by_satellite(gap)
    out = {}
    for row in rows:
        shown_gap = None if row.get("source") == "fitted to broadcast" else gaps.get(row["satellite"])
        trigger = f'<span class="sat-age {escape(row.get("status") or "")}">{escape(_tag_words(row))}</span>'   # stale is said in colour too
        out[row["satellite"]] = tooltip.tip_html(
            trigger, _tag_card(row, shown_gap, statuses.get(row["satellite"])), key=f"{constellation}:{row['satellite']}")
    return out


def stale(constellation, result):
    """{satellite: "94.3 days old"} for each whose orbit record is stale (ui/age_rule.py): what is measured from it was so then."""
    return {row["satellite"]: f"{row['age_days']:.1f} days old" for row in dashboard_data.orbit_ages(constellation, result)
            if row["status"] == "bad"}


def show(constellation, result):
    """Draw stale warnings and the details section; the tiles carry the orbit-age tags."""
    rows = dashboard_data.orbit_ages(constellation, result)
    gap = dashboard_data.orbit_gap()
    own_note = dashboard_data.own_note()
    summary, body, stale_notice = section_markup(rows, own_note or spacetrack.state.get("note", "ok"), gap)
    if stale_notice:
        surfaces.show(surfaces.notice(stale_notice, "warn"))
    unhealthy = _unhealthy_notice(gap, rows)
    if unhealthy:
        surfaces.show(surfaces.notice(unhealthy, "warn"))
    missing = _missing_notice(gap, rows)
    if missing:
        surfaces.show(surfaces.notice(missing, "warn"))
    reveal.section(f"orbit_age_{constellation}", TITLE, summary, body, group=reveal.OVERVIEW)
