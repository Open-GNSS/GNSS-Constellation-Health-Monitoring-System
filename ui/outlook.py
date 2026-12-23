"""The look ahead drawn, not written: what ui/next_step.py works out, as pictures for the pages.

- outlook(): a constellation's east-west station-keeping outlook. Figures first (manoeuvres due, the soonest deadband
  edge, slots to confirm), then one track per satellite from now: the drift towards the deadband edge, the window of
  its expected east-west manoeuvre, its latest date to manoeuvre and the edge itself (their names: ui/next_step_settings.py).
  The numbers are in the shared tooltip on each row.
- figures(): the figures alone, for a constellation card on Home.
- planes(): a medium-orbit constellation's planes, each one's RAAN offset against its limit and the years to reach it.
- fuel(): per satellite, Δv spent a year against a typical budget's yearly share, the years of budget left as a band,
  and the inclination against its target: every column says its scale and its ends, its number beside its bar.
"""
from html import escape

from analysis.forecast_settings import EOL_RAISE_M_S, FUEL_PRIOR_M_S_PER_YEAR, FUEL_PRIOR_RESERVE
from ui import next_step, tooltip
from ui import next_step_settings as N

# A full Δv bar: a typical station-keeping budget's share for one year of design life (analysis/fuel_use.remaining_band
# takes the budget as design life × this)
YEARLY_SHARE = FUEL_PRIOR_M_S_PER_YEAR * FUEL_PRIOR_RESERVE
NONE = '<span></span><span class="muted">–</span>'   # a cell with nothing worked out: no bar, the dash where its number goes

TONE = {"ok": "ok", "accent": "accent", "warn": "warn", "idle": "idle"}


def _at(days, horizon):
    return f"{100 * min(max(days, 0), horizon) / horizon:.1f}%"


def _as_of(text):
    return f'<span class="ol-asof">{escape(text)} · {escape(next_step.CAVEAT)}</span>' if text else ""


def _figure(value, label, tone="idle"):
    return f'<div class="ol-fig {tone}"><b class="num">{escape(str(value))}</b><span>{escape(label)}</span></div>'


def _summary(forecasts, now):
    """(due, soonest, confirm): satellites whose latest date to manoeuvre falls within NEAR_DAYS, the soonest deadband
    edge as (days, name), the satellites whose slot is to confirm."""
    worked = [f for f in forecasts if f["status"] in ("ok", "weak") and not f["confirm"]]
    def is_due(f):
        if f["status"] == "weak":   # no manoeuvre worked out: due when its edge is near (or it is already past it)
            edge = next_step._edge_days(f, now)
            return abs(f["pos"]) > f["box"] or (edge is not None and edge <= N.NEAR_DAYS)
        last = next_step._row_days(f, "last_chance", now)
        return abs(f["pos"]) > f["box"] or (last is not None and last <= N.NEAR_DAYS)
    due = [f for f in worked if is_due(f)]
    edges = sorted((e, f["name"]) for f in worked if (e := next_step._edge_days(f, now)) is not None)
    return due, (edges[0] if edges else None), [f["name"] for f in forecasts if f.get("confirm")]


def figures(forecasts, now):
    """The three figures, for a card: manoeuvres due, the soonest deadband edge, slots to confirm ('' with nothing worked out)."""
    forecasts = [f for f in forecasts if f["status"] in ("ok", "weak")]
    if not forecasts:
        return ""
    due, soonest, confirm = _summary(forecasts, now)
    out = [_figure(len(due), f"E-W manoeuvres due ≤ {N.NEAR_DAYS} d", "warn" if due else "ok")]
    if soonest:
        out.append(_figure(f"{soonest[0]} d", f"to deadband edge · {soonest[1]}",
                           "warn" if soonest[0] <= N.SOON_DAYS else "accent" if soonest[0] <= N.NEAR_DAYS else "ok"))
    if confirm:
        out.append(_figure(len(confirm), "slot to confirm", "idle"))
    return '<div class="ol-figs">' + "".join(out) + "</div>"


def _row(f, now, horizon):
    edge = next_step._edge_days(f, now)
    marks = []
    if edge is not None and edge <= horizon:
        marks.append(f'<i class="ol-drift" style="width:{_at(edge, horizon)}"></i>')
        marks.append(f'<u class="ol-edge" style="left:{_at(edge, horizon)}"></u>')
    else:
        marks.append('<i class="ol-drift far" style="width:100%"></i>')
    if f["status"] == "ok":
        ideal = f["rows"]["ideal"]
        if ideal["delta_lambda_dot_deg_per_day"] is not None:
            centre = next_step._in_days(ideal["date"], now)
            spread = max(N.DATE_SPREAD_MIN_DAYS, round(N.DATE_SPREAD_SHARE * centre))
            start, end = max(centre - spread, 0), min(centre + spread + 0.6, horizon)   # cut to the track's days
            if start < horizon:
                marks.append(f'<em class="ol-ideal" style="left:{_at(start, horizon)};'
                             f'width:{_at(end - start, horizon)}"></em>')
        last = next_step._row_days(f, "last_chance", now)
        if last is not None and not f["confirm"] and last <= horizon:
            marks.append(f'<s class="ol-last" style="left:{_at(last, horizon)}"></s>')
    tone = ("idle" if f["confirm"] else "warn" if edge is not None and edge <= N.SOON_DAYS
            else "accent" if edge is not None and edge <= N.NEAR_DAYS else "ok")
    value = ("slot to confirm" if f["confirm"] else f"{edge} d" if edge is not None and edge <= horizon
             else f"> {horizon} d")
    name = tooltip.tip_html(escape(f["name"]), next_step.satellite_card(f, now), key=f"ol-{f['name']}")   # every number behind the track
    return (f'<div class="ol-row {tone}"><span class="ol-name">{name}</span>'
            f'<span class="ol-track">{"".join(marks)}</span><span class="ol-val">{escape(value)}</span></div>')


def outlook(forecasts, now, as_of="", horizon=None):
    """A constellation's east-west outlook: the figures, a day axis, one track per satellite (soonest edge first)."""
    horizon = horizon or 2 * N.NEAR_DAYS
    shown = [f for f in forecasts if f["status"] in ("ok", "weak")]
    if not shown:
        return ""
    order = sorted(shown, key=lambda f: (bool(f["confirm"]), next_step._edge_days(f, now) is None,
                                         next_step._edge_days(f, now) or 0))
    ticks = "".join(f'<span style="left:{_at(d, horizon)}">{"now" if d == 0 else f"{d} d"}</span>'
                    for d in range(0, horizon + 1, horizon // 4))
    key = tooltip.legend(N.OUTLOOK_KEY, label="Key")
    return (f'<div class="ol"><b class="ol-title">East-west station-keeping · the {horizon} days from now</b>{figures(shown, now)}<div class="ol-head"><span class="ol-axis">{ticks}</span>{key}</div>'
            + "".join(_row(f, now, horizon) for f in order) + _as_of(as_of) + "</div>")


def planes(system, drift, as_of="", years_cap=N.MEO_YEARS_CAP, compact=False):
    """A medium-orbit constellation: one gauge per plane, its RAAN offset against its limit, and the years to reach it
    (compact: the figures alone, for a card)."""
    rows, firsts = [], []
    for plane, d in sorted((drift or {}).items()):
        limit, offset, rate = d["offset_limit"], d["offset"], d["rate"]
        moving_out = abs(rate) >= N.STEADY_DEG_PER_YEAR and (offset * rate > 0 or abs(offset) < 0.05)
        years = 0.0 if abs(offset) > limit else (limit - abs(offset)) / abs(rate) if moving_out else None
        if years is not None and years < years_cap:
            firsts.append((years, plane))
        tone = "warn" if years is not None and years < 1 else "accent" if years is not None and years < 5 else "ok"
        value = ("past limit" if years == 0.0 else next_step.plane_word(d) if years is None or years >= years_cap
                 else f"≈ {years * 12:.0f} mo" if years < 1 else f"≈ {years:.0f} yr")
        arrow = "" if not moving_out else ("→" if offset >= 0 else "←")
        card = tooltip.glance(f"Plane {plane}", [("", "RAAN offset", f"{offset:+.2f}° of ±{limit:g}°"),
                                                  ("", "Rate", f"{rate:+.3f}° per year"),
                                                  ("", "Limit reached", value)])
        rows.append(f'<div class="ol-row {tone}"><span class="ol-name">{tooltip.tip_html(escape(f"Plane {plane}"), card, key=f"pl-{system}-{plane}")}</span>'
                    f'<span class="ol-gauge"><i style="left:{50 + 50 * max(-1, min(1, offset / limit)):.1f}%">{arrow}</i></span>'
                    f'<span class="ol-val">{escape(value)}</span></div>')
    if not rows:
        return ""
    first = min(firsts) if firsts else None
    figs = (_figure(len(rows) - sum(1 for y, _ in firsts if y == 0.0), f"of {len(rows)} planes within RAAN limit", "ok")
            + (_figure(f"plane {first[1]}", f"first to its limit · ≈ {first[0]:.0f} yr" if first[0] >= 1 else "first to its limit",
                       "accent" if first[0] >= 1 else "warn") if first else _figure("none", "plane moving to its limit", "ok")))
    if compact:
        return f'<div class="ol-figs">{figs}</div>'
    return (f'<div class="ol"><b class="ol-title">Orbital planes · RAAN offset against its limit</b><div class="ol-figs">{figs}</div>'
            '<div class="ol-head"><span class="ol-axis"><span style="left:0">−limit</span><span style="left:50%">0</span>'
            '<span style="left:100%">+limit</span></span></div>' + "".join(rows) + _as_of(f"as of {next_step._day(as_of)}" if as_of else "") + "</div>")


def _years(low, high, cap):
    """'6–22 yr', '12 yr', or '> 30 yr' past the scale's end."""
    if low >= cap:
        return f"&gt; {cap} yr"
    return f"{low:.0f}–{high:.0f} yr" if round(low) != round(high) else f"{low:.0f} yr"


def _head(term, card, ends):
    """A column's head: its term, dotted under, opening what it measures; under it the bar's scale, end to end."""
    scale = "".join(f"<span>{escape(end)}</span>" for end in ends)
    return (f'<span class="fu-h">{tooltip.tip_html(escape(term), card, key=f"fu-{term}")}'
            f'<span class="fu-scale">{scale}</span></span>')


def _heads(forecasts, fuel_by_satellite):
    """The header row, each column's term (its tooltip says what it measures) and its scale's ends; then a row saying
    what each column is worked out from, so the bars can be read without a tooltip."""
    tolerances = {f["tolerance"] for f in forecasts.values() if f.get("ns")}
    edge = f"{2 * next(iter(tolerances)):g}°" if len(tolerances) == 1 else "2× tolerance"
    operator = sum(bool(fl and fl["from_budget"]) for fl in fuel_by_satellite.values())
    spent = tooltip.glance("Δv (delta-v) spent a year, m/s", [
        ("", "Δv", "the change in speed a manoeuvre gives, in metres per second: the fuel burned grows with it"),
        ("", "Counted", "its station-keeping manoeuvres found in the last 365 days, east-west and north-south; "
                        "not relocations, end of life or record errors"),
        ("", "Full bar", f"{YEARLY_SHARE:g} m/s a year, a typical budget's share for one year of design life; "
                         "amber past it")])
    left = tooltip.glance("Years of station-keeping budget left, at this year's rate", [
        ("", "Station-keeping budget", "the Δv a satellite carries to hold its slot over its life"),
        ("", "Estimate", f"a typical budget for the class ({N.DESIGN_LIFE_YEARS}-year design life, ±35%), less what "
                         "this year's rate would have spent since launch"),
        ("", "Operator's figure", "used instead where registry/bus_budgets.csv has one: "
                                  + (f"{operator} satellites here" if operator else "none yet"))])
    tilt = tooltip.glance("Inclination against its target", [
        ("", "North-south manoeuvres", "hold the inclination (the orbit's tilt) near its target: about 54 m/s per "
                                       "degree, the costliest kind"),
        ("", "East-west manoeuvres", "hold the longitude: a few m/s or less each"),
        ("", "Gauge", "middle: the target; green: its tolerance; ends: twice the tolerance off")])
    facts = {"yearly": YEARLY_SHARE, "prior": FUEL_PRIOR_M_S_PER_YEAR, "reserve": FUEL_PRIOR_RESERVE - 1,
             "life": N.DESIGN_LIFE_YEARS, "budget": N.DESIGN_LIFE_YEARS * YEARLY_SHARE,
             "raise_": "–".join(f"{v:g}" for v in EOL_RAISE_M_S)}
    notes = {key: words.format(**facts) for key, words in N.FUEL_NOTES.items()}
    notes["spent"] += N.FUEL_OWN_NOTE.format(n=operator) if operator else ""
    heads = [("Δv spent a year", spent, ("0", f"{YEARLY_SHARE:g} m/s"), "spent"),
             ("Years left", left, ("0", f"{N.YEARS_CAP}+ yr"), "left"),
             ("Inclination", tilt, (f"−{edge}", "target", f"+{edge}"), "tilt")]
    # under the heads, what each column is worked out from, in words on the page: no tooltip needed to read a bar
    return ('<div class="fu-row hd"><span>Satellite</span>' + "".join(_head(*head[:3]) for head in heads) + "</div>"
            + '<div class="fu-row notes"><span></span>'
            + "".join(f'<span data-l="{escape(term)}">{escape(notes[key])}</span>' for term, _, _, key in heads) + "</div>")


def fuel(forecasts, fuel_by_satellite, now):
    """One row per satellite, its number beside each bar: the Δv it spends a year against the yearly station-keeping
    budget assumed for its class (YEARLY_SHARE fills the bar; its operator's own yearly budget fills it instead where
    the registry has one, and the row says so), the years of station-keeping budget left as a band on 0 to
    N.YEARS_CAP, and its inclination on a gauge centred on the target (the band its tolerance, the ends twice it).
    Under the heads, what each column is worked out from, in words (N.FUEL_NOTES). '' with no rows."""
    names = [n for n, f in forecasts.items() if f.get("status") in ("ok", "weak") or fuel_by_satellite.get(n)]
    if not names:
        return ""
    cap, rows = N.YEARS_CAP, []
    for n in names:
        fl, f = fuel_by_satellite.get(n), forecasts[n]
        own = fl.get("yearly") if fl else None   # its operator's own yearly budget, where the registry has one
        full = own or YEARLY_SHARE
        rate = (f'<span class="fu-bar{" over" if fl["rate"] > full else ""}">'
                f'<i style="width:{min(100, 100 * fl["rate"] / full):.1f}%"></i></span>'
                f'<span class="num">{fl["rate"]:.1f} m/s</span>'
                + (f'<span class="fu-own">{escape(N.FUEL_OWN.format(yearly=own))}</span>' if own else "")) if fl else NONE
        if fl and fl["years"]:
            low, high = (min(y, cap) for y in fl["years"])
            width = max(6, 100 * (high - low) / cap)   # at least a visible stub, ending at the scale's end when past it
            years = (f'<span class="fu-bar band"><em style="left:{min(100 * low / cap, 100 - width):.1f}%;width:{width:.1f}%"></em></span>'
                     f'<span class="num">{_years(low, high, cap)}</span>')
        else:
            years = NONE
        ns = f.get("ns")
        if ns:
            off = (f["inclination"] - f["target"]) / (2 * f["tolerance"])
            out = abs(f["inclination"] - f["target"]) > f["tolerance"]
            card = tooltip.glance(f"{n} · north-south", [
                ("", "Target", f"{f['target']:g}° ±{f['tolerance']:g}°"),
                ("", "Correction", f"Δv ≈ {ns['correction_delta_v_m_s']:.0f} m/s to bring it back"),
                ("", "Delay cost", f"≈ {ns['delay_cost_m_s_per_day']:.2f} m/s more for each day it waits")])
            value = tooltip.tip_html(f"{f['inclination']:.2f}°", card, key=f"ns-{n}")
            incl = (f'<span class="fu-gauge{" out" if out else ""}"><em></em><i style="left:{50 + 50 * max(-1, min(1, off)):.1f}%"></i></span>'
                    f'<span class="num">{value}</span>')
        else:
            incl = NONE
        rows.append(f'<div class="fu-row"><b>{escape(n)}</b><span class="fu-cell">{rate}</span>'
                    f'<span class="fu-cell">{years}</span><span class="fu-cell">{incl}</span></div>')
    return f'<div class="fu">{_heads(forecasts, fuel_by_satellite)}{"".join(rows)}</div>'


