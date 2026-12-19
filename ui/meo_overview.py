"""The Overview for a medium Earth orbit (MEO) system: BeiDou-3 MEO, GPS, GLONASS or Galileo, by orbital plane.

Two views, one switch (remembered for the session). Planes, the default: a card per plane with only what is
true of the plane, its strip of slots and satellites along the orbit, how many are in step and how many need a
look, and how the plane drifts (analysis/meo_geometry.plane_drift). Satellites: a tile per satellite, grouped by
plane in orbit order. Under either the 3D view, then every measure against its limit, in its section
(ui/reveal.py). The numbers come from analysis/meo_run.py; the nominal values and their sources from
config/meo_nominal.py.
"""
from html import escape
from datetime import datetime, timezone

from analysis.meo_geometry import EXTENDED, NO_PLANE, WEIGHTS, part_score, plane_drift

# a medium-orbit satellite's score parts (analysis/meo_geometry.py WEIGHTS), in the state bar's "how a score is made"
MEO_SCORE_WEIGHTS = [(term, round(100 * WEIGHTS[key])) for key, term in (
    ("spacing", "along-track spacing"), ("plane", "RAAN offset"), ("inclination", "inclination"),
    ("height", "semi-major axis"), ("eccentricity", "eccentricity"))]
from almanac import risk
from almanac import snapshot as almanac_snapshot
from analysis.score_rules import STATUS_FROM
from config.config import TRACKED_NOT_IN_REGISTRY
from evidence.registry_tables import left_out_notice, new_on_dashboard
from config.meo_nominal import MEANINGS, NOMINAL, PLANE_MEANINGS
from ui import (almanac_risk, almanac_status, calm, official_status, orbit_age, orbit_section, palette, reveal, shell,
                signals_view, surfaces, tooltip)
from ui.data import SATELLITES
from ui.figures.plane_strip import plane_strip
from ui.overview_settings import PART_TERMS, PLANE_NOT_USABLE_WORDS, RISK_LEGEND

HEALTHY_FROM = STATUS_FROM[0][1]
VIEWS = ["Planes", "Satellites"]   # the switch over the planes, kept in session_state["meo_view"]
LABELS = {"plane": "Plane", "spacing": "Spacing", "inclination": "Inclination", "height": "Height",
          "eccentricity": "Eccentricity"}
# For Compare: the parts the other systems do not have, (label, column of the health table).
PARTS = [("Plane", "_plane_score"), ("Spacing", "_spacing_score"), ("Height", "_height_score"),
         ("Eccentricity", "_ecc_score")]
# The groups that are not a plane of slots, by their title; any other group is "Plane <name>".
NOT_PLANES = {EXTENDED: "Eccentric orbit", NO_PLANE: "No plane in the IGS satellite file"}


def state_of(row):
    """(palette.SLOT_* state, chip words, degrees off or None) for one satellite: is it where it should be
    along its plane?"""
    checks = {check[0]: check for check in row["checks"]}
    if not row["plane_agrees"]:
        return palette.SLOT_OFF, f"registry says plane {row['registry_plane']}", None
    if "plane" in checks and checks["plane"][4] < 100:
        return palette.SLOT_OFF, f"off its plane, {abs(checks['plane'][3]):.1f}°", abs(checks["plane"][3])
    if "spacing" in checks:
        off = abs(checks["spacing"][3])
        return (palette.SLOT_IN, "in step", None) if checks["spacing"][4] == 100 else \
            (palette.SLOT_OFF, f"out of step, {off:.1f}°", off)
    if row["plane"] == EXTENDED:
        return palette.SLOT_UNKNOWN, "own eccentric orbit", None
    if row["plane"] == NO_PLANE:
        return palette.SLOT_UNKNOWN, "no plane in the IGS satellite file", None
    if row.get("shares_slot"):
        return palette.SLOT_UNKNOWN, f"shares slot {row['slot']}; the satellite nearer it is measured", None
    # left out of the gaps (analysis/meo_geometry.py): passing through at another height, or alone in its plane
    if "height" in checks and checks["height"][4] < 100:
        return palette.SLOT_UNKNOWN, "away from its working height", None
    if row["slot_at"] is not None:
        return palette.SLOT_UNKNOWN, "no neighbour to space against", None
    return palette.SLOT_UNKNOWN, f"slot {row['slot']} not listed" if row["slot"] else "no slot given", None


def healthy(row):
    """A satellite judged by plane counts when its score is in the top band and it is not off its plane or out of step."""
    return row["score"] is not None and row["score"] >= HEALTHY_FROM and state_of(row)[0] != palette.SLOT_OFF


def tiles(result, tags=None, calm=False, signals=None, checks=None, operating=None, as_of="",
          notices=None, notice_place=None):
    """{name: (tile html, counts as healthy, health row)}, in the order of result["rows"]."""
    tags, signals, checks = tags or {}, signals or {}, checks or {}
    operating = operating or {}
    notices = notices or {}
    health = {h["Satellite"]: h for h in result["health"].to_dict("records")}
    out = {}
    for row in result["rows"]:
        state, words, _ = state_of(row)
        weakest = min(((LABELS[m], s) for m, s in row["parts"].items()), key=lambda part: part[1], default=None)
        args = (
            row["name"], row["signal_id"], row["score"], row["status"].split(" ", 1)[-1], words,
            orbit_section.CHIP_STATUS[state], weakest if weakest and weakest[1] < 100 else None,
        )
        html = surfaces.calm_tile(*args[:3], *args[4:], age_html=tags.get(row["name"], ""), unscored="no score", style="bezel",
                                  signals=signals.get(row["name"]), checks=checks.get(row["name"]),
                                  operating=operating.get(row["name"]), as_of=as_of, notice=notices.get(row["name"]),
                                  notice_place=notice_place) if calm else \
            surfaces.tile(*args, age_html=tags.get(row["name"], ""))
        out[row["name"]] = (html, healthy(row), health[row["name"]])
    return out


def _value(measure, value):
    if measure == "height":
        return f"{value:,.0f} km"
    if measure == "eccentricity":
        return f"{value:.3f}"
    return f"{value:+.1f}°" if measure == "plane" else f"{value:.1f}°"


# Each measure's tolerance in config/meo_nominal.py NOMINAL (the spacing check allows twice its tolerance), for the gauges.
TOLERANCE = {"plane": ("plane_tolerance_deg", 1), "spacing": ("spacing_tolerance_deg", 2),
             "inclination": ("inclination_tolerance_deg", 1), "height": ("semi_major_axis_tolerance_km", 1)}


def _gauge_cell(system, row, measure, check):
    """One measure as a ui.measures cell: the value over a gauge of its allowed range, the limit in the tooltip."""
    _, should, value, _, score = check
    status = surfaces.band(score)
    if measure == "eccentricity" and row["plane"] != EXTENDED:
        band, limit = {"low": 0.0, "high": should, "floor": True}, f"≤ {_value(measure, should)}"
    else:
        key, times = (("extended_eccentricity_tolerance", 1) if measure == "eccentricity" else TOLERANCE[measure])
        tol = NOMINAL[system][key].value * times
        band, limit = {"low": should - tol, "high": should + tol}, f"{_value(measure, should)} ± {_value(measure, tol).lstrip('+')}"
    return {"now": _value(measure, value), "should": limit, "status": status, "note": f"part score {score:.0f} of 100",
            "gauge": {"value": value, **band}}


def _should_be_table(system, rows):
    """Every measure of every satellite as its value over a gauge of its allowed range, coloured by its part's band;
    each heading is the technical term, defined in the shared tooltip."""
    columns = [("Satellite", "")] + [(PART_TERMS[LABELS[m]].capitalize() if m != "plane" else PART_TERMS["Plane"],
                                      _glance(MEANINGS[m])) for m in LABELS]
    lines = []
    for row in rows:
        checks = {check[0]: check for check in row["checks"]}
        lines.append((f'{row["name"]} {row["signal_id"]}',
                      [_gauge_cell(system, row, m, checks[m]) if m in checks else {"now": "–", "should": "",
                       "status": "idle", "note": ""} for m in LABELS]))
    return surfaces.table(columns, lines, head_tips=True)


def _sources(system):
    """The documents the nominal values come from, one line each, with how sure we are of them."""
    seen = {}
    for value in NOMINAL[system].values():
        seen.setdefault(value.source.split(", http")[0] if value.label != "our choice" else "Our own tolerances",
                        value.label)
    return "".join(f'<li>{escape(source)} <span class="muted">({label})</span></li>' for source, label in seen.items())


def _gaps(name, result, today):
    if new := new_on_dashboard(name, today):
        surfaces.show(surfaces.notice(new, "accent"))
    if left := left_out_notice(name):
        surfaces.show(surfaces.notice(left, "accent"))
    shown = set(result["health"]["Satellite"])
    missing = [s for s in SATELLITES[name] if s not in shown]
    for text in (*result["warnings"], *([f"No orbit data: {', '.join(missing)}"] if missing else []),
                 *([f"Awaiting a registry update: {', '.join(TRACKED_NOT_IN_REGISTRY[name])}"]
                   if TRACKED_NOT_IN_REGISTRY[name] else [])):
        surfaces.show(surfaces.notice(text, "warn"))


def by_plane(rows):
    """{plane name: rows in orbit order}, the nominal planes by name, then the eccentric pair and those with no plane."""
    planes = {}
    for row in sorted(rows, key=lambda r: r["u"]):
        planes.setdefault(row["plane"], []).append(row)
    return dict(sorted(planes.items(), key=lambda item: (item[0] in NOT_PLANES, item[0])))


def satellite_risks(name, reading):
    """{satellite name: (risk v1 word, its first reason)}, read as the risk card reads it (almanac.risk.card), or {}
    when the snapshot was not read. A satellite its operator marks not usable in the same snapshot is Out of service,
    whatever the risk engine last said."""
    snapshot = (reading or {}).get("snapshot")
    if snapshot is None:
        return {}
    operating = almanac_snapshot.current(snapshot, "operating_status")
    out = {}
    for satellite, svn in almanac_status.svns(name, snapshot).items():
        card = risk.card(snapshot, svn)
        word, says = card["word"], almanac_risk.first_says(card)
        if operating.get(svn, {}).get("value") == "not usable" and word != "Out of service":
            word, says = "Out of service", PLANE_NOT_USABLE_WORDS
        out[satellite] = (word, says)
    return out


def risk_legend():
    """The plane strips' five risk words, each with its mark as the risk card draws it."""
    return ('<div class="facts plane-risk-legend" aria-label="Dot colour: the satellite\'s risk">'
            + "".join(f'<span>{calm.value(word, *almanac_risk.risk_tone(word))}</span>' for word in RISK_LEGEND) + "</div>")


def _strip(members, risks=None):
    """The plane's strip. risks: satellite_risks(); with none (the snapshot not read) the dots keep their geometry
    colours."""
    risks = risks or {}
    sats = []
    for row in members:
        state, words, _ = state_of(row)
        word, says = risks.get(row["name"], (None, ""))
        if risks and word is None:
            word = "No data"
        sats.append({"name": row["name"], "label": row["signal_id"], "u": row["u"], "slot_at": row["slot_at"],
                     "state": state, "orbit": f"slot {row['slot'] or 'none'}: {words}", "risk": word, "why": says,
                     "title": f"{row['name']} ({row['signal_id']}), slot {row['slot'] or 'none'}: {words}"
                              + (f"; {word}" + (f": {says}" if says else "") if word else "")})
    return surfaces.picture(plane_strip(sats))


def _outside(rows):
    """(how many of rows have any check outside its limit, the checks' terms in LABELS order): the same satellites
    the table marks "outside", since a part scores 100 exactly while within its limit (analysis/meo_geometry.part_score)."""
    over = [{check[0] for check in row["checks"] if check[4] < 100} for row in rows]
    return sum(bool(checks) for checks in over), [PART_TERMS[LABELS[m]] for m in LABELS if any(m in c for c in over)]


def _counts(members):
    """(in step, (outside a limit, which checks)) among one plane's satellites."""
    return sum(state_of(row)[0] == palette.SLOT_IN for row in members), _outside(members)


def _fact(name, words, status, plane=""):
    """One figure on a plane card: its name, which opens what it means, then the figure in words and colour."""
    return (f'<span>{tooltip.tip_html(escape(name), tooltip.glance(*_glance(PLANE_MEANINGS[name])), key=plane)} '
            f'{surfaces.chip(words, status)}</span>')


def _glance(meaning):
    """A meaning from config/meo_nominal.py as tooltip.glance's (lead, items, note)."""
    term, lines = meaning
    return term, [("", about, words) for about, words in lines], ""


def _against(value, limit):
    """'0.8° · within 5°' and its status: never ok over the limit, though its score still is up to 1.4 times it."""
    if abs(value) <= limit:
        return f"{abs(value):.1f}° · within {limit:g}°", "ok"
    return f"{abs(value):.1f}° · over {limit:g}°", "bad" if surfaces.band(part_score(value, limit)) == "bad" else "warn"


def _plane_card(plane, members, drift, risks=None):
    """One plane, plane-level only: its strip (risks: as _strip), how many in step and outside a limit (and which), and its drift."""
    in_step, (outside, which) = _counts(members)
    facts = [_fact("Outside a limit", f"{outside} · {', '.join(which)}" if outside else "none",
                   "warn" if outside else "ok", plane)]
    if plane in NOT_PLANES:   # not a plane of slots: no strip, nothing to be in step with or drift from
        facts.append('<span>Its own orbit: no slots, no plane to drift from</span>' if plane == EXTENDED else
                     '<span>No plane or slot given yet: nothing to score it against</span>')
        return surfaces.raised(f'<div class="facts">{"".join(facts)}</div>',
                               title=f"{NOT_PLANES[plane]} · {len(members)}")
    out_of_step = any(state_of(row)[0] == palette.SLOT_OFF for row in members)
    rate, offset = drift["rate"], drift["offset"]
    moving = "steady" if abs(rate) < 0.005 else f"{abs(rate):.2f}° a year" + (   # away from or back to the pattern;
        "" if abs(offset) < 0.05 else ", away" if rate * offset > 0 else ", back")   # neither from a node shown at 0.0°
    in_step_status = "ok" if in_step == len(members) else "warn" if out_of_step else "idle"   # unknown is not ok
    facts = [_fact("In step", f"{in_step} of {len(members)}", in_step_status, plane), *facts,
             _fact("Node", *_against(offset, drift["offset_limit"]), plane),
             _fact("Drift", moving, "idle", plane),
             _fact("Gaps", *(_against(drift["gap"], drift["gap_limit"]) if drift["gap"] is not None
                             else ("not measured", "idle")), plane)]
    return surfaces.raised(_strip(members, risks) + f'<div class="facts">{"".join(facts)}</div>',
                           title=f"Plane {plane} · {len(members)}")


def page(name, result, measured, verdict, funnel_html="", notices=None, notice_place=None):
    """The top of a medium-orbit Overview: the planes (cards or tiles, by the switch), the health section
    (verdict(measured, header html, funnel html): the score with its sum, who is scored, in step and healthy, the
    finding at its foot), the history line, then the 3D view. Its tables
    are in evidence(). measured: ui.system_summary's summary."""
    from ui import three_measures   # it reads this module's labels

    tags = orbit_age.calm_tags(name, result)
    shown = tiles(result, tags, calm=True, signals=signals_view.tile_pips(name), checks=three_measures.tile_checks(measured),
                  operating=measured.get("operating"), as_of=measured.get("almanac_line", ""),
                  notices=notices, notice_place=notice_place)
    today = datetime.now(timezone.utc).date()
    planes = by_plane(result["rows"])
    if shell.segment("meo_view", VIEWS, label="Show planes or satellites") == "Planes":   # each satellite first
        drift = plane_drift(name, result["rows"])
        risks = satellite_risks(name, almanac_snapshot.read_for_page())
        if risks:
            surfaces.show(risk_legend())
        for plane, members in planes.items():
            surfaces.show(_plane_card(plane, members, drift.get(plane), risks))
    else:
        for plane, members in planes.items():
            line = reveal.count(len(members), "satellite") + ("" if plane in NOT_PLANES
                                                             else f" · {_counts(members)[0]} in step")
            surfaces.show(surfaces.group_head(NOT_PLANES.get(plane, f"Plane {plane}"), line)
                          + f'<div class="calm-grid sat-grid" style="--calm-min:250px">'
                            f'{"".join(shown[row["name"]][0] for row in members)}</div>')
    surfaces.show(verdict(measured, three_measures.header(measured, measured["healthy"], measured["total"], "healthy and in step",
                                                          official_html=official_status.line(name), with_sum=False),
                          funnel_html))
    surfaces.show(almanac_risk.card_html(name, almanac_snapshot.read_for_page()))
    surfaces.show(surfaces.notice(result["history_note"], "idle"))
    _gaps(name, result, today)
    in_order = [row for members in planes.values() for row in members]
    rows = [{"name": row["name"], "slot_lon": None, "actual_lon": None, "note": "", "state": state,
             "deviation_deg": off} for row in in_order for state, _, off in [state_of(row)]]
    orbit_section.render_belt(rows, "3D", result["history"], result["health"], name)


def evidence(name, result):
    """A medium-orbit Overview's evidence, each in its section: orbit record age (closed), each satellite against its
    limits (open). The signals tracked are on each tile."""
    orbit_age.show(name, result)
    planes = by_plane(result["rows"])
    in_order = [row for members in planes.values() for row in members]
    outside, which = _outside(in_order)
    reveal.section("meo_should_be", "Every satellite against its limits",
                   f"{reveal.count(len(in_order), 'satellite')} · "
                   + (f"{outside} outside a limit: {', '.join(which)}" if outside else "all within limits"),
                   _should_be_table(name, in_order) + f'<ul class="small meanings">{_sources(name)}</ul>', open=True)

