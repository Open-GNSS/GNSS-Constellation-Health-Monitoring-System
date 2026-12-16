"""Operating-status rules and decision logic for Almanac v1."""

from uuid import uuid4

from analysis import commissioning
from ui import orbit_age

from almanac import settings


def _new_id(id_factory=None):
    return str(id_factory()) if id_factory else uuid4().hex


def _fact(
    svn,
    value,
    source,
    reference,
    seen_at,
    written_by,
    rule,
    valid_from="",
    row_id=None,
    id_factory=None,
):
    return {
        "id": row_id or _new_id(id_factory),
        "svn": svn,
        "kind": settings.STATUS_KIND,
        "value": value,
        "valid_from": valid_from,
        "source": source,
        "reference": reference,
        "seen_at": seen_at,
        "written_by": written_by,
        "rule": rule,
    }


def reason_status(reason):
    """Status implied by left_out reason text; retired when no status word is stated."""
    words = str(reason or "").lower()
    for phrase in ("not in service", "out of service", "no longer in service", "decommissioned"):
        if phrase in words:
            return "retired"
    for value in ("not usable", "testing", "spare", "retired", "unknown"):
        if value in words:
            return value
    return "retired"


def _left_out_facts(dashboard_rows, left_out_rows, seen_at, written_by, id_factory=None):
    tracked = {row["svn"] for row in dashboard_rows}
    out = []
    for row in left_out_rows:
        svn = row.get("svn", "")
        if svn not in tracked:
            continue
        out.append(
            _fact(
                svn,
                reason_status(row.get("reason", "")),
                settings.LEFT_OUT_SOURCE,
                f"registry/left_out.csv: svn={svn}",
                seen_at,
                written_by,
                "rule_1_left_out",
                id_factory=id_factory,
            )
        )
    return out


def _broadcast_facts(dashboard_rows, orbit_gap_payload, seen_at, written_by, id_factory=None):
    if not isinstance(orbit_gap_payload, dict):
        return []
    by_satellite = orbit_age._status_by_satellite(orbit_gap_payload)
    source_name = f"{settings.BROADCAST_SOURCE_PREFIX}, {orbit_gap_payload.get('broadcast_from') or 'BKG daily file'}"
    day = str(orbit_gap_payload.get("day") or "")
    out = []
    for row in dashboard_rows:
        name = row["dashboard_name"]
        status = by_satellite.get(name)
        words, tone = orbit_age.health_words(status)
        if tone == "ok":
            value = "in service"
        elif tone == "bad":
            value = "not usable"
        else:
            continue
        out.append(
            _fact(
                row["svn"],
                value,
                source_name,
                f"orbit_gap.json: day={day}; satellite={name}; health={words}",
                seen_at,
                written_by,
                "rule_2_broadcast_health",
                valid_from=day,
                id_factory=id_factory,
            )
        )
    return out


def _commissioning_facts(dashboard_rows, stage_by_satellite, seen_at, written_by, id_factory=None):
    out = []
    for row in dashboard_rows:
        name = row["dashboard_name"]
        stage = stage_by_satellite.get(name)
        if stage not in (commissioning.ON_ITS_WAY, commissioning.NEWLY_PARKED):
            continue
        out.append(
            _fact(
                row["svn"],
                "testing",
                settings.COMMISSIONING_SOURCE,
                f"analysis/commissioning.py: {name}: {stage}",
                seen_at,
                written_by,
                "rule_3_commissioning",
                id_factory=id_factory,
            )
        )
    return out


def _retired_from_signal_and_catalogue_facts(
    dashboard_rows, satellites_rows, catalogue_rows, seen_at, written_by, id_factory=None
):
    satellites = {row.get("svn", ""): row for row in satellites_rows}
    catalogue = {row.get("svn", ""): row for row in catalogue_rows}
    out = []
    for row in dashboard_rows:
        svn = row["svn"]
        sat = satellites.get(svn, {})
        cat = catalogue.get(svn, {})
        signal_id_now = str(sat.get("signal_id_now", "") or "").strip()
        operations_ended = str(cat.get("operations_ended", "") or "").strip()
        if signal_id_now or not operations_ended or operations_ended == "*":
            continue
        out.append(
            _fact(
                svn,
                "retired",
                settings.CATALOGUE_SOURCE,
                f"registry/satellites.csv: svn={svn}; registry/catalogue.csv: operations_ended={operations_ended}",
                seen_at,
                written_by,
                "rule_4_no_signal_and_ops_ended",
                valid_from=operations_ended,
                id_factory=id_factory,
            )
        )
    return out


def _unknown_fact(svn, seen_at, written_by, id_factory=None):
    return _fact(
        svn,
        "unknown",
        settings.UNKNOWN_SOURCE,
        f"no deciding source fact for {svn}",
        seen_at,
        written_by,
        "rule_5_unknown",
        id_factory=id_factory,
    )


def _winner(facts):
    return min(facts, key=lambda row: (settings.RULE_ORDER.get(row["rule"], 999), row["seen_at"], row["id"]))


def evaluate_statuses(
    dashboard_rows,
    left_out_rows,
    orbit_gap_payload,
    stage_by_satellite,
    satellites_rows,
    catalogue_rows,
    seen_at,
    written_by,
    id_factory=None,
):
    """Facts and decisions for one run over tracked satellites."""
    facts = []
    facts.extend(_left_out_facts(dashboard_rows, left_out_rows, seen_at, written_by, id_factory))
    facts.extend(_broadcast_facts(dashboard_rows, orbit_gap_payload, seen_at, written_by, id_factory))
    facts.extend(_commissioning_facts(dashboard_rows, stage_by_satellite, seen_at, written_by, id_factory))
    facts.extend(
        _retired_from_signal_and_catalogue_facts(
            dashboard_rows, satellites_rows, catalogue_rows, seen_at, written_by, id_factory
        )
    )

    by_svn = {}
    for row in facts:
        by_svn.setdefault(row["svn"], []).append(row)

    for row in dashboard_rows:
        if row["svn"] not in by_svn:
            unknown = _unknown_fact(row["svn"], seen_at, written_by, id_factory)
            facts.append(unknown)
            by_svn.setdefault(row["svn"], []).append(unknown)

    decisions = []
    for row in dashboard_rows:
        own = by_svn[row["svn"]]
        winning = _winner(own)
        beat = sorted(
            other["id"] for other in own if other["id"] != winning["id"] and other["value"] != winning["value"]
        )
        decisions.append(
            {
                "svn": row["svn"],
                "kind": settings.STATUS_KIND,
                "fact_id": winning["id"],
                "rule": winning["rule"],
                "beat": ",".join(beat),
                "decided_at": seen_at,
            }
        )
    return sorted(facts, key=lambda row: (row["svn"], settings.RULE_ORDER.get(row["rule"], 999), row["id"])), decisions
