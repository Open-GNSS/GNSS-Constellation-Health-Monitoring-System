"""Overview's Station-keeping card: from today, how long each satellite has before it reaches its deadband edge.

Its numbers are ui/next_step.py's look ahead (ui/next_step_data.py look_ahead), drawn and never worked out again here:
for a slot-keeping constellation each satellite's days to its longitude deadband edge (with the date range the pages
show) and its Δv a year; for a medium-orbit one each plane's RAAN offset against its limit (analysis/meo_geometry.py
plane_drift). Overview already shows the outlook's lines and figures (next_step_data.outlook_html); this is the picture.
"""
from html import escape
from statistics import median

import pandas as pd

from analysis import burn_class_settings as S
from analysis.forecast_settings import (
    DASHBOARD_BOX_GEO_DEG, DASHBOARD_BOX_TILTED_DEG, DV_PER_KM, STABLE_LON, TRIAX_K,
)
from analysis.fuel_use import VC_GEO_KM_S
from config.meo_nominal import NOMINAL
from evidence.registry_tables import judged_by_plane
from ui import next_step, next_step_data, nutshell, palette, tooltip
from ui import next_step_settings as N
from ui import nutshell_settings as ns

CHIP = "Station-keeping"


# ---- the numbers drawn (pure) ------------------------------------------------------------------------------------

def spread(days):
    """The ± on a date `days` ahead, as the pages give it (ui/next_step.py _range)."""
    return max(N.DATE_SPREAD_MIN_DAYS, round(N.DATE_SPREAD_SHARE * days))


def rows(forecasts, now):
    """One row per satellite worked out, in drawing order: outside its deadband first, then the soonest edge; those
    that stay inside, then slots to confirm, last. Each: name, pos (share of its deadband, east positive), edge (days
    from now, None: not reached on this drift), spread, date, outside, confirm."""
    now = pd.Timestamp(now).tz_localize(None)
    out = []
    for f in forecasts:
        if f["status"] not in ("ok", "weak"):
            continue
        edge = next_step._edge_days(f, now)
        outside = not f["confirm"] and abs(f["pos"]) > f["box"]
        last_row = (f.get("rows") or {}).get("last_chance")
        last = (None if f["status"] != "ok" or f["confirm"] or outside or not last_row
                or last_row.get("date") is None or last_row.get("delta_lambda_dot_deg_per_day") is None
                else pd.Timestamp(last_row["date"]).tz_localize(None))
        out.append({"name": f["name"], "pos": f["pos"] / f["box"], "box": f["box"], "edge": 0 if outside else edge,
                    "spread": 0 if outside or edge is None else spread(edge),
                    "date": None if edge is None else now + pd.Timedelta(days=0 if outside else edge),
                    "outside": outside, "confirm": bool(f["confirm"]), "last": last,
                    "last_days": None if last is None else next_step._row_days(f, "last_chance", now)})
    return sorted(out, key=lambda r: (r["confirm"], not r["outside"], r["edge"] is None, r["edge"] or 0))


def soonest(drawn):
    """The row whose edge comes first, of those judged against our deadband and still inside it, or None."""
    return next((r for r in drawn if not r["confirm"] and not r["outside"] and r["edge"] is not None), None)


def slot_title(constellation, drawn):
    out = [r["name"] for r in drawn if r["outside"]]
    if out:
        names = " and ".join([", ".join(out[:-1]), out[-1]]) if len(out) > 1 else out[0]
        return ns.SK_OUT[min(len(out), 2)].format(names=names)
    first = soonest(drawn)
    if first is None:
        return ns.SK_NONE.format(constellation=constellation)
    # due on the card's own test as well (ui/next_step.py tile_line): the latest date falls inside the window
    if first["edge"] <= N.NEAR_DAYS or (first.get("last_days") is not None and first["last_days"] <= N.NEAR_DAYS):
        date = f"{first['date'].day} {first['date']:%B}"
        if first.get("last") is not None:
            last = f"{first['last'].day} {first['last']:%B}"
            return ns.SK_DUE.format(name=first["name"], date=date, last=last)
        return ns.SK_EDGE.format(name=first["name"], date=date)
    return ns.SK_LATER.format(constellation=constellation, window=N.NEAR_DAYS, name=first["name"], days=first["edge"])


def years_to_limit(d):
    """Years until a plane (plane_drift's dict) reaches its limit at today's rate: 0 past it, None when it is not
    moving towards it. The rule ui/next_step.py meo_line and ui/outlook.py planes use."""
    limit, offset, rate = d["offset_limit"], d["offset"], d["rate"]
    if abs(offset) > limit:
        return 0.0
    if abs(rate) >= N.STEADY_DEG_PER_YEAR and (offset * rate > 0 or abs(offset) < 0.05):
        return (limit - abs(offset)) / abs(rate)
    return None


def closest_plane(drift):
    """(plane, its dict) with the largest share of its limit used, or None."""
    return max(sorted((drift or {}).items()), key=lambda kv: abs(kv[1]["offset"]) / kv[1]["offset_limit"], default=None)


def plane_title(constellation, drift):
    plane, d = closest_plane(drift)
    words = ns.SK_PLANE_PAST if abs(d["offset"]) > d["offset_limit"] else ns.SK_PLANE
    return words.format(constellation=constellation, plane=plane, offset=abs(d["offset"]), limit=d["offset_limit"])


# ---- drawing -----------------------------------------------------------------------------------------------------

W = 460                      # viewBox width; the rows set the height
NAME_X, PILL_X, PILL_W, BAR_X, BAR_END = 0, 92, 50, 154, 392
ROW, TOP, FOOT = 30, 34, 24


def _tone(r):
    if r["confirm"]:
        return palette.IDLE
    if r["outside"]:
        return palette.BAD
    return palette.WARN if r["edge"] is not None and r["edge"] <= N.NEAR_DAYS else palette.OK


def _short(name):
    return name.split(" (")[0]   # "QZS-2 (Michibiki-2)" -> "QZS-2": the full name is in the heading and on its page


def _day(when):
    return f"{when.day} {when:%b}"


def slot_picture(drawn, now):
    """Today on the left, a bar per satellite to the day it reaches its deadband edge, its ± range darker; a pill
    beside each name shows where it sits in its deadband now. Month gridlines."""
    now = pd.Timestamp(now).tz_localize(None)
    ends = [r["edge"] + r["spread"] for r in drawn if r["edge"] is not None]
    span = min(ns.SK_PICTURE_MAX_DAYS, max(2 * N.NEAR_DAYS, -(-max(ends, default=0) // 30) * 30))
    x = lambda days: BAR_X + (BAR_END - BAR_X) * min(max(days, 0), span) / span   # noqa: E731
    bottom = TOP + ROW * len(drawn)
    body = []
    month = (now + pd.offsets.MonthBegin(1)).normalize()
    while (month - now).days <= span:
        mx = x((month - now).total_seconds() / 86400)
        body += [nutshell.el("line", {"x1": mx, "x2": mx, "y1": TOP - 12, "y2": bottom, "stroke": palette.TRACK,
                                      "stroke-dasharray": "2 4"}),
                 nutshell.el("text", {"x": mx + 3, "y": bottom + 16, "font-size": 11, "fill": palette.MUTED},
                             f"{month:%b %Y}" if month.month == 1 else f"{month:%b}")]
        month += pd.offsets.MonthBegin(1)
    body += [nutshell.el("line", {"x1": BAR_X, "x2": BAR_X, "y1": TOP - 18, "y2": bottom + 4, "stroke": palette.ACCENT,
                                  "stroke-width": 2.5}),
             nutshell.el("text", {"x": BAR_X - 2, "y": 12, "font-size": 12, "font-weight": 600, "fill": palette.ACCENT},
                         f"Today · {_day(now)}"),
             nutshell.el("text", {"x": PILL_X + PILL_W / 2, "y": bottom + 16, "font-size": 10.5, "fill": palette.MUTED,
                                  "text-anchor": "middle"}, "deadband now")]
    for i, r in enumerate(drawn):
        y, tone = TOP + ROW * i + ROW / 2 - 6, _tone(r)
        dot = PILL_X + PILL_W / 2 + max(-1.15, min(1.15, r["pos"])) * (PILL_W / 2 - 4)
        body += [nutshell.el("text", {"x": NAME_X, "y": y + 4, "font-size": 12, "fill": palette.INK}, _short(r["name"])),
                 nutshell.el("rect", {"x": PILL_X, "y": y - 6, "width": PILL_W, "height": 12, "rx": 6,
                                      "fill": palette.PLATFORM, "stroke": palette.TRACK}),
                 nutshell.el("line", {"x1": PILL_X + PILL_W / 2, "x2": PILL_X + PILL_W / 2, "y1": y - 4, "y2": y + 4,
                                      "stroke": palette.TRACK}),
                 nutshell.el("circle", {"cx": dot, "cy": y, "r": 4, "fill": tone})]
        if r["outside"]:
            label = "outside now"
        elif r["edge"] is None:
            body.append(nutshell.el("rect", {"x": BAR_X, "y": y - 7, "width": BAR_END - BAR_X, "height": 14, "rx": 7,
                                             "fill": tone, "fill-opacity": 0.12}))
            label = "stays inside"
        else:
            lo, hi = x(r["edge"] - r["spread"]), x(r["edge"] + r["spread"])
            body += [nutshell.el("rect", {"x": BAR_X, "y": y - 7, "width": max(x(r["edge"]) - BAR_X, 2), "height": 14,
                                          "rx": 7, "fill": tone, "fill-opacity": 0.35}),
                     nutshell.el("rect", {"x": lo, "y": y - 7, "width": max(hi - lo, 4), "height": 14, "rx": 7,
                                          "fill": tone, "fill-opacity": 0.55})]
            if r["edge"] <= span:
                body.append(nutshell.el("line", {"x1": x(r["edge"]), "x2": x(r["edge"]), "y1": y - 10, "y2": y + 10,
                                                 "stroke": tone, "stroke-width": 2}))
            label = _day(r["date"]) if r["edge"] <= span else f"{_day(r['date'])} ›"
        end = BAR_X if r["outside"] else BAR_END if r["edge"] is None else x(r["edge"] + r["spread"])
        body.append(nutshell.el("text", {"x": end + 5, "y": y + 4, "font-size": 11.5, "fill": tone}, label))
    height = bottom + FOOT
    return nutshell.svg(f"0 0 {W} {height}", body,
                        "From today, how long each satellite has before it reaches its longitude deadband edge")


def plane_picture(drift, now):
    """A bar per plane from the pattern (0) to its RAAN offset today, against ±its limit; the years to the limit beside."""
    planes = sorted((drift or {}).items())
    gx, half = 210, 120           # the gauge's centre and the width of one limit
    bottom = TOP + ROW * len(planes)
    limit = max(d["offset_limit"] for _, d in planes)
    x = lambda deg: gx + half * max(-1.1, min(1.1, deg / limit))   # noqa: E731
    body = [nutshell.el("text", {"x": 0, "y": 12, "font-size": 12, "font-weight": 600, "fill": palette.ACCENT},
                        f"Today · {_day(pd.Timestamp(now))}"),
            nutshell.el("line", {"x1": gx, "x2": gx, "y1": TOP - 12, "y2": bottom, "stroke": palette.MUTED}),
            nutshell.el("text", {"x": gx, "y": TOP - 16, "font-size": 10.5, "fill": palette.MUTED, "text-anchor": "middle"},
                        "the pattern")]
    for sign in (-1, 1):
        body += [nutshell.el("line", {"x1": x(sign * limit), "x2": x(sign * limit), "y1": TOP - 12, "y2": bottom,
                                      "stroke": palette.BAD, "stroke-dasharray": "3 3"}),
                 nutshell.el("text", {"x": x(sign * limit), "y": bottom + 16, "font-size": 11, "fill": palette.MUTED,
                                      "text-anchor": "middle"}, f"{sign * limit:+g}° limit".replace("-", "−"))]
    for i, (plane, d) in enumerate(planes):
        y, years = TOP + ROW * i + ROW / 2 - 6, years_to_limit(d)
        tone = palette.BAD if years == 0.0 else palette.WARN if years is not None and years < 1 else palette.OK
        lo, hi = sorted((gx, x(d["offset"])))
        value = ("past limit" if years == 0.0 else next_step.plane_word(d) if years is None or years >= N.MEO_YEARS_CAP
                 else f"≈ {years * 12:.0f} mo to limit" if years < 1 else f"≈ {years:.0f} yr to limit")
        body += [nutshell.el("text", {"x": 0, "y": y + 4, "font-size": 12, "fill": palette.INK}, f"Plane {plane}"),
                 nutshell.el("rect", {"x": gx - half, "y": y - 7, "width": 2 * half, "height": 14, "rx": 7,
                                      "fill": palette.PLATFORM, "stroke": palette.TRACK}),
                 nutshell.el("rect", {"x": lo, "y": y - 6, "width": max(hi - lo, 2), "height": 12, "rx": 6,
                                      "fill": tone, "fill-opacity": 0.6}),
                 nutshell.el("text", {"x": gx + half + 10, "y": y + 4, "font-size": 11.5, "fill": tone}, value)]
    return nutshell.svg(f"0 0 {W} {bottom + FOOT}", body,
                        "Each orbital plane's RAAN offset from the pattern today, against its limit")


def _headline(value, unit, tone=""):
    return (f'<div class="nut-hl"><span class="nut-num {tone}">{escape(value)}</span>'
            f'<span class="nut-unit">{unit}</span></div>')


def _as_of(day, extra=""):
    return f'<div class="nut-small">as of {escape(day)}, {escape(next_step.CAVEAT)}.{escape(extra)}</div>'


# ---- the method --------------------------------------------------------------------------------------------------

def _kv(pairs):
    return '<dl class="nut-kv">' + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in pairs) + "</dl>"


def _m(text):
    return f'<span class="nut-mono">{text}</span>'


def _slot_method():
    return nutshell.method([
        _kv([("Fit", f"{_m('λ(t) = λ₀ + λ̇₀·t + ½·λ̈·t²')}, from its station (its median longitude over the last "
                     f"{N.STATION_DAYS} days while parked). λ₀ and λ̇₀ are a straight-line fit to the element sets of the "
                     f"last {N.FIT_DAYS} days since its last east-west manoeuvre, once λ̈'s part is taken out: at least "
                     f"{N.FIT_MIN_RECORDS} of them over {N.FIT_MIN_SPAN_DAYS:g} days, else it waits"),
             ("Curvature", f"{_m('λ̈')} is not fitted: {_m(f'λ̈ = −{TRIAX_K:g}·sin 2(λ − {STABLE_LON:g}°)·(1 + cos i)²/4')} "
                           "°/day², the pull Earth's uneven gravity (J₂₂) gives at its longitude, less for a tilted "
                           f"orbit. Where it is under {S.LON_ACCEL_MIN:g} °/day², only the drift is used")]),
        _kv([("Edge", f"the first day {_m('|λ(t) − slot|')} reaches its deadband: ±{DASHBOARD_BOX_GEO_DEG:g}° "
                      f"geostationary, ±{DASHBOARD_BOX_TILTED_DEG:g}° inclined. A satellite kept steadily off the slot "
                      "in our table is measured from its station, and its slot is to confirm"),
             ("Range", f"±{N.DATE_SPREAD_SHARE:.0%} of the days ahead, at least {N.DATE_SPREAD_MIN_DAYS} day: not a "
                       "statistical error, but room for a model that is a parabola and an operator who may manoeuvre first")]),
        _kv([("Δv a year", "the Δv of its station-keeping manoeuvres over the last 365 days, scaled to a year: east-west "
                           f"from the change in orbit size, {DV_PER_KM:g} m/s per km; north-south from the change in tilt, "
                           f"{VC_GEO_KM_S:g} km/s × Δi. Relocations, end-of-life raises and artefacts are left out; it "
                           f"needs {N.FUEL_MIN_DAYS} days of orbit data. The median is across the satellites"),
             ("Medium orbit", "the same picture with a bar per orbital plane: its RAAN offset against its limit")])])


def _plane_method(constellation, limit):
    nominal = NOMINAL.get(constellation, {})
    spacing = f", {nominal['plane_spacing_deg'].value:g}° apart" if "plane_spacing_deg" in nominal else ""
    return nutshell.method([
        _kv([("Offset", f"how far a plane's RAAN sits from the fitted pattern of equally spaced planes{spacing}: the mean "
                        "of its satellites' offsets, from the newest element sets"),
             ("Limit", f"±{limit:g}°, the dashboard's own tolerance, the one each satellite's plane check uses")]),
        _kv([("Rate", "how fast the offset changes, degrees a year: the plane's node drift from Earth's flattening (J₂), "
                      "worked out from its satellites' tilt and height, less the whole pattern's"),
             ("To limit", f"{_m('(limit − |offset|) / |rate|')} when the plane moves away from the pattern faster than "
                          f"{N.STEADY_DEG_PER_YEAR:g}° a year; a plane moving towards the pattern that fast "
                          f"is moving back; otherwise, or beyond {N.MEO_YEARS_CAP} years, steady")])])


# ---- the card ----------------------------------------------------------------------------------------------------

def _raan_q(constellation, limit):
    nominal = NOMINAL.get(constellation, {})
    spacing = nominal["plane_spacing_deg"].value if "plane_spacing_deg" in nominal else 0
    text = ns.SK_RAAN_TIP.format(constellation=constellation, spacing=spacing, limit=limit)
    return tooltip.tip_html('<span class="nut-q" aria-label="What does this mean?">?</span>', text,
                            key=f"nut_q_raan_{constellation}")


def _plane_card(name, ahead, rank):
    drift = ahead["drift"]
    if not drift:
        return None
    plane, d = closest_plane(drift)
    limit = d["offset_limit"]
    moving = sorted((y, p) for p, x in drift.items() if (y := years_to_limit(x)) is not None and y < N.MEO_YEARS_CAP)
    head = _headline(f"{abs(d['offset']):.1f}°", f"plane {escape(plane)}'s RAAN{_raan_q(name, limit)} offset, of "
                     f"±{limit:g}°", "bad" if abs(d["offset"]) > limit else "")
    if moving:
        years, first = moving[0]
        head += _headline("now" if years == 0 else f"{years * 12:.0f} mo" if years < 1 else f"{years:.0f} yr",
                          f"until plane {escape(first)} reaches its limit at today's rate",
                          "bad" if years == 0 else "warn" if years < 1 else "")
    pic = plane_picture(drift, ahead["now"]) + _as_of(next_step._day(ahead["as_of"]))
    why = head + ("<div>Earth's flattening turns every orbital plane slowly westward. A plane whose satellites differ in tilt "
           "or height turns at its own rate, so it drifts out of the equally spaced pattern towards its "
           "<mark>RAAN limit</mark>. Each bar runs from the pattern to where the plane sits <mark>today</mark>.</div>")
    return nutshell.card(rank, plane_title(name, drift), CHIP, pic, why, _plane_method(name, limit))


def _slot_card(name, ahead, rank):
    forecasts, now = list(ahead["forecasts"].values()), ahead["now"]
    drawn = rows(forecasts, now)
    if not drawn:
        return None
    first = soonest(drawn)
    head = ""
    out = [r for r in drawn if r["outside"]]
    if out:
        head += _headline(str(len(out)), "outside the longitude deadband now", "bad")
    if first:
        head += _headline(_day(first["date"]), f"{first['edge']} days from today, give or take {first['spread']} · "
                          f"{escape(first['name'])}", "warn" if first["edge"] <= N.NEAR_DAYS else "ok")
    rates = [fl["rate"] for fl in ahead["fuel"].values() if fl]
    if rates:
        head += _headline(f"{median(rates):.1f} m/s", f"Δv{nutshell.q('dv')} a satellite spends in a year, median")
    left = [f"{f['name']} ({ns.SK_NOT_DRAWN.get(f['status'], f['status'])})" for f in forecasts
            if f["status"] not in ("ok", "weak")]
    as_of = next_step._day(max(f["as_of"] for f in forecasts if f["status"] in ("ok", "weak")))
    confirm = [r["name"] for r in drawn if r["confirm"]]
    notes = ((f" Grey: {', '.join(confirm)}, {ns.SK_CONFIRM}." if confirm else "")
             + (f" Not drawn: {', '.join(left)}." if left else ""))
    pic = slot_picture(drawn, now) + _as_of(as_of, notes)
    why = head + ("<div>The Sun, the Moon and Earth's uneven gravity push each satellite toward the edge of its "
           f"<mark>longitude deadband</mark>{nutshell.q('deadband')}. At the edge it needs a burn, and fuel cannot be "
           "refilled. Each bar runs from <mark>today</mark> to the day it reaches its edge.</div>")
    return nutshell.card(rank, slot_title(name, drawn), CHIP, pic, why, _slot_method())


def card(name, result, params, rank):
    """The Station-keeping card's html, or None when nothing is worked out."""
    ahead = next_step_data.look_ahead(name, result, params)
    if judged_by_plane(name):
        return _plane_card(name, ahead, rank) if "drift" in ahead else None
    return _slot_card(name, ahead, rank) if ahead.get("forecasts") else None
