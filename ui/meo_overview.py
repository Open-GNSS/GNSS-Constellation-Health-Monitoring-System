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
from analysis.score_rules import STATUS_FROM
from config.config import TRACKED_NOT_IN_REGISTRY
from evidence.registry_tables import left_out_notice, new_on_dashboard
from config.meo_nominal import MEANINGS, NOMINAL, PLANE_MEANINGS
from ui import official_status, orbit_age, orbit_section, palette, reveal, shell, signals_view, surfaces, tooltip
from ui.data import SATELLITES
from ui.figures.plane_strip import plane_strip
from ui.overview_settings import PART_TERMS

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


def tiles(result, tags=None, lines=None):
    """{name: (tile html, counts as healthy, health row)}, in the order of result["rows"]. lines: {satellite: its rows
    under the tags (ui/surfaces.py tile)}."""
    tags, lines = tags or {}, lines or {}
    health = {h["Satellite"]: h for h in result["health"].to_dict("records")}
    out = {}
    for row in result["rows"]:
        state, words, _ = state_of(row)
        weakest = min(((LABELS[m], s) for m, s in row["parts"].items()), key=lambda part: part[1], default=None)
        html = surfaces.tile(row["name"], row["signal_id"], row["score"], row["status"].split(" ", 1)[-1], words,
                             orbit_section.CHIP_STATUS[state], weakest if weakest and weakest[1] < 100 else None,
                             age_html=tags.get(row["name"], ""), unscored="no score", lines_html=lines.get(row["name"], ""))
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
                                      MEANINGS[m].split(": ", 1)[-1]) for m in LABELS]
    lines = []
    for row in rows:
        checks = {check[0]: check for check in row["checks"]}
        lines.append((f'{row["name"]} {row["signal_id"]}',
                      [_gauge_cell(system, row, m, checks[m]) if m in checks else {"now": "–", "should": "",
                       "status": "idle", "note": ""} for m in LABELS]))
    return surfaces.table(columns, lines, head_tips=True)


def _diagnostics_table(rows):
    """Along-track rate and tilt against its plane's peers, every satellite. Shown, not scored."""
    lines = []
    for row in rows:
        tilt = row.get("tilt_vs_peers_deg")
        name = f'{escape(row["name"])} <span class="muted">{escape(row["signal_id"])}</span>'
        lines.append(f'<tr><th>{name}</th><td>{row["along_track_km_day"]:+,.1f} km/day</td>'
                     f'<td>{"&ndash;" if tilt is None else f"{tilt:.2f}°"}</td></tr>')
    head = (f'<th>{tooltip.tip("Along-track", "How fast it gains (+) or loses (-) its place along the orbit against a satellite at the nominal semi-major axis a₀: 2π a₀ (n − n₀), from its mean motion.")}</th>'
            f'<th>{tooltip.tip("Plane offset", "The angle between its orbit plane and the mean plane of the other satellites in the same plane: its node and inclination differences in one number.")}</th>')
    return ('<p class="small">Diagnostics, not part of the score, as the team\'s static MEO app '
            '(ElectricPlant19/Static_MEO_GNSS_Monitor) shows them. A circular-orbit approximation from each '
            "satellite's newest mean elements.</p>"
            f'<div class="sb-wrap"><table class="sb"><tr><th></th>{head}</tr>{"".join(lines)}</table></div>')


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


def _strip(members):
    sats = []
    for row in members:
        state, words, _ = state_of(row)
        sats.append({"label": row["signal_id"], "u": row["u"], "slot_at": row["slot_at"], "state": state,
                     "title": f"{row['name']} ({row['signal_id']}), slot {row['slot'] or 'none'}: {words}"})
    return surfaces.picture(plane_strip(sats))


def _counts(members):
    """(in step, need a look) among one plane's satellites."""
    return (sum(state_of(row)[0] == palette.SLOT_IN for row in members),
            sum(any(surfaces.band(check[4]) != "ok" for check in row["checks"]) for row in members))


def _fact(name, words, status, plane=""):
    """One figure on a plane card: its name, which opens what it means, then the figure in words and colour."""
    return f'<span>{tooltip.tip(name, PLANE_MEANINGS[name], key=plane)} {surfaces.chip(words, status)}</span>'


def _against(value, limit):
    """'0.8° · within 5°' and its status: never ok over the limit, though its score still is up to 1.4 times it."""
    if abs(value) <= limit:
        return f"{abs(value):.1f}° · within {limit:g}°", "ok"
    return f"{abs(value):.1f}° · over {limit:g}°", "bad" if surfaces.band(part_score(value, limit)) == "bad" else "warn"


def _plane_card(plane, members, drift):
    """One plane, plane-level only: its strip, how many in step and need a look, and its drift."""
    in_step, look = _counts(members)
    facts = [_fact("Need a look", reveal.count(look, "satellite") if look else "none", "warn" if look else "ok", plane)]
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
    return surfaces.raised(_strip(members) + f'<div class="facts">{"".join(facts)}</div>',
                           title=f"Plane {plane} · {len(members)}")


def page(name, result, measured, verdict, funnel_html=""):
    """The top of a medium-orbit Overview: the verdict (verdict(header html) gives the page's top: the finding, the
    score with its sum), the history line, the funnel (who is scored, in step, healthy), the planes (cards or tiles,
    by the switch), then the 3D view. Its tables
    are in evidence(). measured: ui.system_summary's summary."""
    from ui import three_measures   # it reads this module's labels

    tags = orbit_age.tags(name, result)
    lines = {}
    for extra in (signals_view.tile_tags(name), three_measures.tile_tags(measured)):
        for satellite, html in extra.items():
            lines[satellite] = lines.get(satellite, "") + html
    shown = tiles(result, tags, lines)
    healthy = sum(ok for _, ok, _ in shown.values())
    today = datetime.now(timezone.utc).date()
    surfaces.show(verdict(three_measures.header(measured, healthy, len(shown), "healthy and in step",
                                                official_html=official_status.line(name), with_sum=False)))
    surfaces.show(surfaces.notice(result["history_note"], "idle"))
    _gaps(name, result, today)
    surfaces.show(funnel_html)
    planes = by_plane(result["rows"])
    if shell.segment("meo_view", VIEWS, label="Show planes or satellites") == "Planes":
        drift = plane_drift(name, result["rows"])
        for plane, members in planes.items():
            surfaces.show(_plane_card(plane, members, drift.get(plane)))
    else:
        for plane, members in planes.items():
            line = reveal.count(len(members), "satellite") + ("" if plane in NOT_PLANES
                                                             else f" · {_counts(members)[0]} in step")
            surfaces.show(surfaces.group_head(NOT_PLANES.get(plane, f"Plane {plane}"), line)
                          + f'<div class="tiles meo sat">{"".join(shown[row["name"]][0] for row in members)}</div>')
    in_order = [row for members in planes.values() for row in members]
    rows = [{"name": row["name"], "slot_lon": None, "actual_lon": None, "note": "", "state": state,
             "deviation_deg": off} for row in in_order for state, _, off in [state_of(row)]]
    orbit_section.render_belt(rows, "3D", result["history"], result["health"], name)


def evidence(name, result):
    """A medium-orbit Overview's evidence, each in its section: orbit record age (closed), each satellite against its
    limits (open), along-track rate and plane offset (closed). The signals heard are on each tile."""
    orbit_age.show(name, result)
    planes = by_plane(result["rows"])
    in_order = [row for members in planes.values() for row in members]
    look = sum(_counts(members)[1] for members in planes.values())
    reveal.section("meo_should_be", "Every satellite against its limits",
                   f"{reveal.count(len(in_order), 'satellite')} · "
                   + (f"{look} need{'s' if look == 1 else ''} a look" if look else "all within limits"),
                   _should_be_table(name, in_order) + f'<ul class="small meanings">{_sources(name)}</ul>', open=True)
    fastest = max(in_order, key=lambda row: abs(row["along_track_km_day"]))
    reveal.section("meo_diagnostics", "Along-track rate and plane offset, every satellite",
                   f"diagnostics, not scored · fastest along-track: {fastest['name']} "
                   f"{fastest['along_track_km_day']:+,.0f} km/day", _diagnostics_table(in_order))
