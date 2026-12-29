"""The Overview for a medium Earth orbit (MEO) system: BeiDou-3 MEO, GPS, GLONASS or Galileo, by orbital plane.

Three views, one switch (remembered for the session). Planes, the default: a card per plane with only what is
true of the plane, its strip of slots and satellites along the orbit and what is outside a limit; a click opens how many
are in step and how the plane drifts (analysis/meo_geometry.plane_drift). Satellites: a tile per satellite, grouped by
plane in orbit order. 3D: the orbits around Earth. Under any of them the health and the risk, then every measure
against its limit, in its section (ui/reveal.py). The numbers come from analysis/meo_run.py; the nominal values and their sources from
config/meo_nominal.py.
"""
from collections import Counter
from html import escape
from datetime import datetime, timezone

from analysis.signed import signed
from analysis.meo_geometry import EXTENDED, NO_PLANE, WEIGHTS, part_score, plane_drift

# a medium-orbit satellite's score parts (analysis/meo_geometry.py WEIGHTS), in the state bar's "how a score is made"
MEO_SCORE_WEIGHTS = [(term, round(100 * WEIGHTS[key])) for key, term in (
    ("spacing", "along-track spacing"), ("plane", "RAAN offset"), ("inclination", "inclination"),
    ("height", "semi-major axis"), ("eccentricity", "eccentricity"))]
from almanac import snapshot as almanac_snapshot
from analysis.score_rules import STATUS_FROM
from config.config import TRACKED_NOT_IN_REGISTRY
from evidence.registry_tables import left_out_notice, new_on_dashboard
from config.meo_nominal import MEANINGS, NOMINAL, PLANE_MEANINGS
from ui import (almanac_risk, almanac_status, calm as calm_marks, contact, glossary, official_status, orbit_age, orbit_section, palette,
                reveal, satellite_score, shell, signals_view, surfaces, tooltip)
from ui.data import SATELLITES
from ui.figures.plane_strip import plane_strip
from ui.overview_settings import PART_TERMS, PLANE_LEGEND, PLANE_SLOT

HEALTHY_FROM = STATUS_FROM[0][1]
VIEWS = ["Planes", "Satellites", "3D"]   # the switch at the top, kept in session_state["meo_view"]
LABELS = {"plane": "Plane", "spacing": "Spacing", "inclination": "Inclination", "height": "Height",
          "eccentricity": "Eccentricity"}
# For Compare: the parts the other systems do not have, (label, column of the health table).
PARTS = [("Plane", "_plane_score"), ("Spacing", "_spacing_score"), ("Height", "_height_score"),
         ("Eccentricity", "_ecc_score")]
AWAY, ALONE = "away from its working height", "no neighbour to space against"   # not judged, though it has a slot
NO_SLOT = "no slot to check against"   # we know where it is, but it has no slot of its own in the slot table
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
        return palette.SLOT_UNKNOWN, AWAY, None
    if row["slot_at"] is not None:
        return palette.SLOT_UNKNOWN, ALONE, None
    return palette.SLOT_UNKNOWN, f"slot {row['slot']} not listed" if row["slot"] else "no slot given", None


def off_place(parts):
    """[(why, whether it applies)] for a satellite away from its place in its plane (palette.SLOT_OFF), from its
    score's parts; the first that applies is the reason, on Home and on its constellation's page alike."""
    return [("off its plane", parts.get("plane") is not None and parts["plane"] < 100),
            ("out of step", parts.get("spacing") is not None and parts["spacing"] < 100),
            ("not in its listed plane", True)]   # the IGS satellite file names another plane


def unjudged(row):
    """(short words, the same with the reason) for a satellite whose place in its plane is not judged; None for one
    that is."""
    state, words, _ = state_of(row)
    if state != palette.SLOT_UNKNOWN:
        return None
    return (words, words) if words in (AWAY, ALONE) else (NO_SLOT, f"{NO_SLOT}: {words}")


def healthy(row):
    """A satellite judged by plane counts when its score is in the top band and it is in step in its plane. One whose
    place could not be judged is not said to be in step, as one judged by longitude slot is not said to be in its slot
    (ui/system_summary.py in_slot_and_healthy). The score as printed: 79.96 is 80.0."""
    return row["score"] is not None and round(row["score"], 1) >= HEALTHY_FROM and state_of(row)[0] == palette.SLOT_IN


def tiles(result, tags=None, calm=False, signals=None, checks=None, operating=None, as_of="",
          notices=None, notice_place=None, scored=None):
    """{name: (tile html, counts as healthy, health row)}, in the order of result["rows"]. scored: the summary's
    "readings" (ui/satellite_score.py)."""
    scored = scored or {}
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
                                  operating=operating.get(row["name"]), as_of=as_of,
                                  notice=(operating.get(row["name"]) or {}).get("notice") or notices.get(row["name"]),
                                  notice_place=notice_place, scored=scored.get(row["name"])) if calm else \
            surfaces.tile(*args, age_html=tags.get(row["name"], ""), scored=scored.get(row["name"]))
        out[row["name"]] = (html, healthy(row), health[row["name"]])
    return out


def _value(measure, value):
    if measure == "height":
        return f"{value:,.0f} km"
    if measure == "eccentricity":
        return f"{value:.3f}"
    return f"{signed(value, 1)}°" if measure == "plane" else f"{value:.1f}°"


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


def _strip(members, scored=None):
    """The plane's strip, each dot in its tile's colour. scored: as tiles; without it, the orbit score's own colour."""
    sats = []
    for row in members:
        state, words, _ = state_of(row)
        read = (scored or {}).get(row["name"]) or {"score": row["score"], "status": ""}
        score = None if read["score"] is None else round(read["score"], 1)   # as printed, so the colour agrees with it
        out = surfaces.status_out(read["status"])   # said first, and hollow whatever its score
        tone = "bad" if out else surfaces.band(score) if score is not None else "idle"
        said = "no score" if score is None else f"{score:.1f}"
        sats.append({"name": row["name"], "label": row["signal_id"], "u": row["u"], "slot_at": row["slot_at"],
                     "tone": tone, "filled": not out and score is not None, "dashed": score is None and not out,
                     "status": out, "score": said, "orbit": f"slot {row['slot'] or 'none'}: {words}",
                     "title": f"{row['name']} ({row['signal_id']}){', ' * bool(out)}{out}, slot {row['slot'] or 'none'}: {words}; score {said}"})
    return surfaces.picture(plane_strip(sats))


def _legend():
    """The strips' key: the tiles' score bands, each with its mark (ui/overview_settings.py PLANE_LEGEND), and a slot's ring."""
    return ('<div class="facts plane-legend" aria-label="Each satellite\'s score">'
            + "".join(f"<span>{calm_marks.value(*entry)}</span>" for entry in PLANE_LEGEND) + f'<span>{calm_marks.value(PLANE_SLOT, "slot", filled=False)}</span></div>')


def _outside(rows):
    """(how many of rows have any check outside its limit, the checks' terms in LABELS order): the same satellites
    the table marks "outside", since a part scores 100 exactly while within its limit (analysis/meo_geometry.part_score)."""
    over = [{check[0] for check in row["checks"] if check[4] < 100} for row in rows]
    return sum(bool(checks) for checks in over), [PART_TERMS[LABELS[m]] for m in LABELS if any(m in c for c in over)]


def _statuses(members, operating, scored):
    """{satellite: its operating status}, "unknown" for one that is silent, whatever its operator's list still says: so it
    is counted among its plane's satellites and never in step, as in the health section. scored: the summary's readings."""
    return {row["name"]: "unknown" if ((scored or {}).get(row["name"]) or {}).get("status") == "silent"
            else ((operating or {}).get(row["name"]) or {}).get("value") for row in members}


def _counts(members, operating=None, scored=None):
    """(in step, of how many, (outside a limit, which checks)) among one plane's satellites. In step and its
    denominator follow ui/almanac_status.py, as the health header's count does: in step only when in service, out of
    those in service, not usable or with no status. `operating`: the summary's {satellite: {"value": status}}."""
    status = _statuses(members, operating, scored)
    in_step = sum(almanac_status.placed(status[row["name"]], state_of(row)[0] == palette.SLOT_IN) for row in members)
    return in_step, sum(almanac_status.inside(status[row["name"]]) for row in members), _outside(members)


def _fact(name, words, status, plane=""):
    """One figure on a plane card: its name, which opens what it means, then the figure in words and colour."""
    return (f'<span>{tooltip.tip_html(escape(name), tooltip.glance(*_glance(PLANE_MEANINGS[name])), key=plane)} '
            f'{surfaces.chip(words, status)}</span>')


GLOSSARY_TERMS = {"Plane": "raan", "Node": "raan", "Inclination": "inclination", "Height": "semi-major-axis",
                  "Eccentricity": "eccentricity", "Average health": "health"}   # a meaning's name: its term in the glossary


def _glance(meaning):
    """A meaning from config/meo_nominal.py as tooltip.glance takes it, ending in a link to its glossary term if it has one."""
    term, lines = meaning
    entry = GLOSSARY_TERMS.get(term)
    return term, [("", about, words) for about, words in lines], "", None, "", glossary.foot(entry) if entry else ""


def _against(value, limit):
    """'0.8° · within 5°' and its status: never ok over the limit, though its score still is up to 1.4 times it."""
    if abs(value) <= limit:
        return f"{abs(value):.1f}° · within {limit:g}°", "ok"
    return f"{abs(value):.1f}° · over {limit:g}°", "bad" if surfaces.band(part_score(value, limit)) == "bad" else "warn"


def _average_age(members, ages):
    """'14.0 years · design life 10.8', the means over one plane's satellites, and its status by how much of that design
    life is used: the risk rules' limits (almanac/risk.py), 80% and all of it. ages: almanac_risk.ages."""
    known = [ages[row["name"]] for row in members if row["name"] in ages]
    if not known:
        return "no data", "idle"
    words = f"{sum(age for age, _ in known) / len(known):.1f} years"
    if len(known) < len(members):
        words += f", {len(known)} of {len(members)} satellites"
    held = [(age, life) for age, life in known if life]
    if not held:
        return words, "idle"
    life = sum(life for _, life in held)
    used = sum(age for age, _ in held) / life   # like for like: only the satellites whose design life is known
    return f"{words} · design life {life / len(held):.1f}", "bad" if used >= 1 else "warn" if used >= 0.8 else "ok"


def _average_health(members, scored):
    """'99.9 · 1 not usable', the mean health of one plane's usable satellites with how many are left out and why, and
    its status by the score bands. scored: as tiles."""
    kept, left = [], Counter()
    for row in members:
        read = (scored or {}).get(row["name"]) or {"health": None, "status": ""}
        if out := surfaces.status_out(read["status"]):
            left[out] += 1
        elif read["status"] == "no data" or read["health"] is None:
            left["no data"] += 1
        else:
            kept.append(read["health"])
    # what its operator or its silence says first, no data last
    said = [f"{count} {why}" for why, count in sorted(left.items(), key=lambda item: (item[0] == "no data", item[0]))]
    if not kept:
        return "no data" if set(left) <= {"no data"} else " · ".join(said), "idle"
    mean = round(sum(kept) / len(kept), 1)   # as printed, so the colour agrees with it
    return " · ".join([f"{mean:.1f}", *said]), surfaces.band(mean)


def _plane_card(plane, members, drift, scored=None, operating=None, ages=None):
    """One plane, plane-level only: its strip (scored: as _strip) and how many are outside a limit (and which). A click
    opens the rest in place, as on Home: how many in step (of the satellites counted: _counts), its drift, its average age (ages:
    almanac_risk.ages) and its average health."""
    in_step, counted, (outside, which) = _counts(members, operating, scored)
    facts = [_fact("Outside a limit", f"{outside} · {', '.join(which)}" if outside else "none",
                   "warn" if outside else "ok", plane)]
    if plane in NOT_PLANES:   # not a plane of slots: no strip, nothing to be in step with or drift from
        facts.append('<span>Its own orbit: no slots, no plane to drift from</span>' if plane == EXTENDED else
                     '<span>No plane or slot given yet: nothing to score it against</span>')
        return surfaces.raised(f'<div class="facts">{"".join(facts)}</div>',
                               title=f"{NOT_PLANES[plane]} · {len(members)}")
    status = _statuses(members, operating, scored)
    # short of the count for a known reason: out of step, or in step but its operator's status keeps it out (not grey)
    out_of_step = any(state_of(row)[0] == palette.SLOT_OFF or (
        state_of(row)[0] == palette.SLOT_IN and almanac_status.inside(status[row["name"]])
        and not almanac_status.placed(status[row["name"]], True)) for row in members)
    rate, offset = drift["rate"], drift["offset"]
    moving = "steady" if abs(rate) < 0.005 else f"{abs(rate):.2f}° a year" + (   # away from or back to the pattern;
        "" if abs(offset) < 0.05 else ", away" if rate * offset > 0 else ", back")   # neither from a node shown at 0.0°
    in_step_status = "ok" if in_step == counted else "warn" if out_of_step else "idle"   # unknown is not ok
    facts = [_fact("In step", f"{in_step} of {counted}", in_step_status, plane), *facts,
             _fact("Node", *_against(offset, drift["offset_limit"]), plane),
             _fact("Drift", moving, "idle", plane),
             _fact("Gaps", *(_against(drift["gap"], drift["gap_limit"]) if drift["gap"] is not None
                             else ("not measured", "idle")), plane),
             _fact("Average age", *_average_age(members, ages or {}), plane),
             _fact("Average health", *_average_health(members, scored), plane)]
    title = f"Plane {plane}"
    says = f"<b>{outside} outside a limit</b>: {', '.join(which)}" if outside else "all within limits"
    return (f'<details class="opens calm-card plane-card"><summary><div class="plane-top"><div class="part-title">{title} · {len(members)}</div>'
            f'<span class="plane-says">{says}</span></div>{_strip(members, scored)}</summary>'
            f'<div class="card-more"><div class="facts">{"".join(facts)}</div></div></details>')


def page(name, result, measured, verdict, funnel_html="", notices=None, notice_place=None):
    """The top of a medium-orbit Overview: the planes (cards, tiles or in 3D, by the switch), the health section
    (verdict(measured, header html, funnel html): the score with its sum, who is scored, in step and healthy, the
    finding), the risk and the history line. Its tables
    are in evidence(). measured: ui.system_summary's summary."""
    from ui import three_measures   # it reads this module's labels

    tags = orbit_age.calm_tags(name, result)
    scored = measured["readings"]
    shown = tiles(result, tags, calm=True, signals=signals_view.tile_pips(name), checks=three_measures.tile_checks(measured, orbit_age.stale(name, result)),
                  operating=measured.get("operating"), as_of=measured.get("almanac_line", ""),
                  notices=notices, notice_place=notice_place, scored=scored)
    today = datetime.now(timezone.utc).date()
    planes = by_plane(result["rows"])
    reading = almanac_snapshot.read_for_page()
    view = shell.segment("meo_view", VIEWS, label="Show planes or satellites")
    if view == "Planes":   # each satellite first
        surfaces.show(_legend())
        drift = plane_drift(name, result["rows"])
        ages = almanac_risk.ages(name, reading.get("snapshot") if reading else None, today)
        surfaces.show('<div class="plane-grid">' + "".join(
            _plane_card(plane, members, drift.get(plane), scored, measured.get("operating"), ages)
            for plane, members in planes.items()) + "</div>")
    elif view == "3D":
        in_order = [row for members in planes.values() for row in members]
        rows = [{"name": row["name"], "slot_lon": None, "actual_lon": None, "note": "", "state": state, "words": words,
                 "deviation_deg": off, "unjudged": unjudged(row)} for row in in_order for state, words, off in [state_of(row)]]
        orbit_section.render_belt(rows, "3D", result["history"],
                                  satellite_score.in_table(result["health"], measured["readings"]), name,
                                  almanac_status.names_in_service(measured["sats"]))
    else:
        for plane, members in planes.items():
            line = reveal.count(len(members), "satellite") + ("" if plane in NOT_PLANES
                                                             else " · {} of {} in step".format(*_counts(members, measured.get("operating"), scored)[:2]))
            surfaces.show(surfaces.group_head(NOT_PLANES.get(plane, f"Plane {plane}"), line)
                          + f'<div class="calm-grid sat-grid" style="--calm-min:250px">'
                            f'{"".join(shown[row["name"]][0] for row in members)}</div>')
    surfaces.show(verdict(measured, three_measures.header(measured, measured["healthy"], measured["total"], "healthy and in step",
                                                          official_html=official_status.line(name), with_sum=False),
                          funnel_html))
    if almanac_status.any_unknown(measured):   # the line goes by itself once every status is known
        contact.data_wanted("health", name)
    surfaces.show(almanac_risk.card_html(name, reading, measured["readings"]))
    surfaces.show(surfaces.notice(result["history_note"], "idle"))
    _gaps(name, result, today)


def evidence(name, result):
    """A medium-orbit Overview's evidence, each in its section: orbit record age (closed), each satellite against its
    limits (closed: its line gives the result). The signals tracked are on each tile."""
    orbit_age.show(name, result)
    planes = by_plane(result["rows"])
    in_order = [row for members in planes.values() for row in members]
    outside, which = _outside(in_order)
    reveal.section("meo_should_be", "Every satellite against its limits",
                   f"{reveal.count(len(in_order), 'satellite')} · "
                   + (f"{outside} outside a limit: {', '.join(which)}" if outside else "all within limits"),
                   _should_be_table(name, in_order) + f'<ul class="small meanings">{_sources(name)}</ul>', group=reveal.OVERVIEW)

