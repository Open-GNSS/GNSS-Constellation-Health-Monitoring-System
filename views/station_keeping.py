"""Station-keeping: how often each satellite's orbit is corrected, and whether the rhythm holds.

A slot-keeping constellation: the burns in the window first, then each satellite's rhythm and the burn timeline; then
the tables, each in a section (ui/reveal.py): burns per satellite, open, and every burn in the window, closed.
A medium-orbit one holds no slot: one line says so, then what does apply (its planes, the manoeuvres found).
"""
from datetime import datetime, timezone
from html import escape

import pandas as pd
import streamlit as st

from evidence.registry_tables import judged_by_plane
from ui import burn_ledger, burn_record, data, forecast_explainer, measures, next_step, next_step_data, outlook, reveal, surfaces, time_range, tooltip
from ui.figures import burns as burn_figures, forecast_marks
from ui.figures.burns import EAST_WEST, NORTH_SOUTH, burn_timeline, rhythm
from ui.picker import chosen_constellations

# What a step in the semi-major axis or the inclination is in a medium orbit, where no longitude is held
MEDIUM_WORDS = {EAST_WEST: "along-track", NORTH_SOUTH: "out-of-plane"}
PATTERN_STATUS = {"regular": "ok", "irregular": "warn", "too few": "idle"}
# What the rhythm chip says: "irregular" is kept for kinds of burn (the burn record), so the rhythm has its own words.
PATTERN_WORDS = {"regular": "steady rhythm", "irregular": "uneven rhythm", "too few": "too few"}
CHART = {"use_container_width": True, "config": {"displayModeBar": False}}


def _days(value):
    return f"{abs(value):.0f} d"


def _cycle(row):
    """How far the satellite is into its cycle: elapsed fill, the usual window (middle half of intervals) as a band,
    the median as a tick. The fill turns amber once the usual window has passed."""
    if row["due_in_days"] is None:
        return '<span class="cycle"></span>'
    scale = max(row["q3_days"], row["since_days"]) * 1.08
    at = lambda days: f"{100 * days / scale:.1f}%"
    return (f'<span class="cycle{" late" if row["late"] else ""}"><em style="left:{at(row["q1_days"])};width:{at(row["q3_days"] - row["q1_days"])}"></em>'
            f'<i style="width:{at(row["since_days"])}"></i><b style="left:{at(row["median_days"])}"></b></span>')


def _rhythm(rows):
    """One line per satellite, soonest due first: its usual east-west interval and how even it is, where it is in this
    cycle, and its north-south manoeuvres. What comes next is drawn above it (ui/outlook.py)."""
    lines = ['<div class="rh hd"><span></span><span>East-west, every</span><span>This cycle</span><span>North-south</span></div>']
    for row in sorted(rows, key=lambda r: (r["due_in_days"] is None, r["due_in_days"] or 0)):
        every = ('<span class="muted">&ndash;</span>' if row["median_days"] is None else
                 f'<b class="num">{row["median_days"]:.0f} days</b>')
        north_south = f'<span class="num">{row["ns_count"]}</span>' if row["ns_count"] else '<span class="muted">&ndash;</span>'
        lines.append(f'<div class="rh"><b>{escape(row["satellite"])}</b>'
                     f'<span class="ev">{every}{surfaces.chip(PATTERN_WORDS[row["pattern"]], PATTERN_STATUS[row["pattern"]])}</span>'
                     f'{_cycle(row)}{north_south}</div>')
    return surfaces.raised('<div class="rhythm">' + "".join(lines) + "</div>")


def _detection(p):
    """How a burn is found, with the thresholds in use, behind a pill."""
    return tooltip.tip("How a burn is found",
                       f"A burn is found where the semi-major axis jumps by {p['sma_threshold']:g} km or more "
                       f"(east-west) or the inclination by {p['inc_threshold']:g}° or more (north-south), standing out at a "
                       f"z-score of {p['z_threshold']:g} and holding for {int(p['persist_window'])} element sets.",
                       pill=True)


def _counts(results, chosen, window_days, today):
    """Burns in the window and the score's pattern, one row per satellite shown, and the burns in the window."""
    rows, recent, start = [], [], today - pd.Timedelta(days=window_days)
    for name, result in results.items():
        window = measures.in_window(result["history"], window_days, today)
        burns = result["burns"][pd.to_datetime(result["burns"]["window_end"]) >= start]
        health = {str(h["Satellite"]): h for h in result["health"].to_dict("records")}
        for satellite in chosen[name] or list(dict.fromkeys(result["history"]["satellite"])):
            own = pd.to_datetime(window.loc[window["satellite"] == satellite, "EPOCH"])
            days = (own.max() - own.min()).days if len(own) else None
            rows.append((satellite, measures.burn_row(satellite, burns, days, health.get(satellite))))
            recent.append(burns[burns["satellite"] == satellite])
    return rows, pd.concat(recent, ignore_index=True)


# cache_resource, not cache_data: a pickled Plotly figure is checked over again as it is read back, which costs what
# building it did. The figure is never changed after it is made.
@st.cache_resource(show_spinner=False, max_entries=16)
def _timeline(burns, satellites, start, end, kinds=None):
    """The burn timeline, made once per set of burns: on a small shared CPU it takes seconds to build."""
    return burn_timeline(burns, satellites, start, end, kinds)


def _kinds(tables):
    """The classified burns of every constellation shown as one table, for the timeline to colour its marks by."""
    found = [table[burn_figures.KIND_COLUMNS] for table in tables.values() if table is not None]
    return pd.concat(found, ignore_index=True) if found else None


def _ledger(results, chosen):
    """Each constellation's burn record: the 100% bar of what its burns were, then a row of marks per satellite. The burns
    are classified once (ui/burn_record.py) and kept. (classified table per constellation, its html)"""
    tables, parts = {}, []
    for name, result in results.items():
        table = tables[name] = burn_record.classified(name, result)
        if table is None:
            continue
        mine = chosen[name] or list(dict.fromkeys(result["history"]["satellite"]))
        parts.append(burn_ledger.bar(burn_record.record_of(table), f"{name}: burn record, last 365 days")
                     + burn_ledger.satellites(table, mine))
    return tables, "".join(parts)


def _events(recent, satellites, rhythm_rows, words=None):
    """Every burn in the window, one group per satellite in the timeline's order. Each group opens with the satellite's
    name, its burns by kind and its last one, marked late as the timeline marks it; then its burns, newest first: the
    timeline's mark for the kind, when it was found, and how much the orbit's size and tilt changed. The change that
    kind of burn makes is set in bold, the other muted. words: what each kind is called (MEDIUM_WORDS in a medium orbit)."""
    words = words or {}
    late = {r["satellite"]: r["late"] for r in rhythm_rows}
    lines = ['<div class="bl-row bl-hd"><span>Kind</span><span>Found at (UTC)<small>End of the window it fell in</small>'
             '</span><span>Δa<small>Semi-major axis</small></span><span>Δi<small>Inclination</small>'
             '</span></div>']
    for name in satellites:
        own = recent[recent["satellite"] == name].sort_values("window_end", ascending=False)
        if own.empty:
            continue
        ew, last = int((own["kind"] == EAST_WEST).sum()), pd.Timestamp(own["window_end"].iloc[0])
        lines.append(f'<div class="bl-sat"><b>{escape(name)}</b><span class="muted">{reveal.count(len(own), "burn")}: '
                     f'{ew} {words.get(EAST_WEST, EAST_WEST)}, {len(own) - ew} {words.get(NORTH_SOUTH, NORTH_SOUTH)} · '
                     f'last {last.day} {last:%b %Y}</span>{surfaces.chip("late", "warn") if late.get(name) else ""}</div>')
        for b in own.to_dict("records"):
            end, east_west = pd.Timestamp(b["window_end"]), b["kind"] == EAST_WEST
            lines.append(f'<div class="bl-row"><span class="kd"><i class="mk {"ew" if east_west else "ns"}"></i>'
                         f'<span>{escape(words.get(b["kind"], b["kind"]))}</span></span>'
                         f'<span class="num">{end.day} {end:%b %Y} <span class="t">{end:%H:%M}</span></span>'
                         f'<span class="num{" on" if east_west else ""}">{b["d_sma_km"]:+.3f} km</span>'
                         f'<span class="num{"" if east_west else " on"}">{b["d_inc_deg"]:+.4f}°</span></div>')
    return '<div class="bl">' + "".join(lines) + "</div>"


def _too_short(history):
    """Whether no satellite's records span the shortest range: too few element sets around a step to find a burn."""
    per_satellite = pd.to_datetime(history["EPOCH"]).groupby(history["satellite"])
    return (per_satellite.max() - per_satellite.min()).max() < pd.Timedelta(days=time_range.MIN_DAYS)


def _medium(name, result, mine, window_days, today, params):
    """A medium-orbit constellation: one line on why slot-keeping does not apply, its planes against their limits, then
    the manoeuvres found in its orbit records in the window, or one line saying none were and how much was looked in."""
    along = tooltip.tip("along-track manoeuvres", dict(forecast_explainer.MEDIUM)["Along-track manoeuvre"],
                        key=f"along-{name}")
    surfaces.show(f'<div class="notice idle" role="status"><b>{escape(name)}</b> holds no longitude slot (medium orbit): '
                  f'no east-west or north-south station-keeping. Each satellite keeps its place along its plane with '
                  f'rare {along}; its plane drifts towards a limit.</div>')
    try:
        surfaces.show(next_step_data.outlook_html(name, result, params))   # its planes: '' when none is worked out
    except Exception as error:   # extra: the manoeuvres stand without it
        surfaces.show(surfaces.notice(f"{name}: planes could not be drawn: {type(error).__name__}: {error}", "warn"))
    burns = result["burns"][result["burns"]["satellite"].isin(mine)]
    found = burns[pd.to_datetime(burns["window_end"]) >= today - pd.Timedelta(days=window_days)]
    if found.empty:
        tail = ("Burns show here once weeks of it have built up." if _too_short(result["history"])
                else "No manoeuvre found in any of it." if burns.empty
                else f"No manoeuvre found in the last {time_range.words(window_days)}.")
        surfaces.show(surfaces.notice(f"{name}. {result['history_note']} {tail}", "idle", inline=True))
        return
    newest = pd.Timestamp(found["window_end"].max())
    reveal.section(f"medium_burns_{name}", f"{name}: manoeuvres found in the orbit records",
                   f"{reveal.count(len(found), 'burn')} in the last {time_range.words(window_days)} · newest "
                   f"{newest.day} {newest:%b %Y}", _events(found, mine, [], MEDIUM_WORDS), open=True)


chosen = chosen_constellations()
if not chosen:
    surfaces.show('<p class="small">Pick satellites on the Overview to compare.</p>')
    st.stop()
try:
    results = {name: data.load(name, st.session_state["window_days"], st.session_state["params"]) for name in chosen}
except ValueError as error:
    surfaces.show(surfaces.notice(str(error), "warn", inline=True))
    st.stop()

window_days = st.session_state["window_days"]
today = pd.Timestamp(datetime.now(timezone.utc).date())
medium = {name: result for name, result in results.items() if judged_by_plane(name)}
results = {name: result for name, result in results.items() if name not in medium}
for name, result in medium.items():
    _medium(name, result, chosen[name] or list(dict.fromkeys(result["history"]["satellite"])), window_days, today,
            st.session_state["params"])
help_summary = "what Δv and years left mean, and how the next manoeuvre is dated" if results else "what applies to a medium orbit"
if not results:
    reveal.footer("forecast_how", help_summary, forecast_explainer.body(slot=False, medium=True))
    st.stop()

satellites, burns, epochs = [], [], []
for name, result in results.items():
    mine = chosen[name] or list(dict.fromkeys(result["history"]["satellite"]))
    satellites += mine
    burns.append(result["burns"][result["burns"]["satellite"].isin(mine)])
    epochs.append(pd.to_datetime(result["history"]["EPOCH"]))
burns = pd.concat(burns, ignore_index=True)
start, end = min(e.min() for e in epochs), max(e.max() for e in epochs)

counts, recent = _counts(results, chosen, window_days, today)

tables, ledger = _ledger(results, chosen)
surfaces.show(surfaces.group_head(time_range.words(window_days),
                                  f"{len(recent)} burns: {(recent['kind'] == EAST_WEST).sum()} east-west, "
                                  f"{(recent['kind'] != EAST_WEST).sum()} north-south",
                                  _detection(measures.thresholds(None, st.session_state["params"]))))
rhythm_rows = rhythm(burns, satellites, end)
try:
    ahead = {name: next_step_data.look_ahead(name, result, st.session_state["params"]) for name, result in results.items()}
except Exception as error:   # the look ahead is extra: the page's own tables and timeline stand without it
    ahead = {}
    surfaces.show(surfaces.notice(f"Next steps could not be worked out: {type(error).__name__}: {error}", "warn"))
forecasts = {n: f for a in ahead.values() for n, f in a.get("forecasts", {}).items()}
fuel = {n: f for a in ahead.values() for n, f in a.get("fuel", {}).items()}
now = next((a["now"] for a in ahead.values()), None)
for name, result in results.items():   # what should happen next, drawn once for each constellation shown
    if name in ahead and "forecasts" in ahead[name]:
        surfaces.show((f'<b class="ol-title">{escape(name)}</b>' if len(results) > 1 else "")
                      + next_step_data.outlook_html(name, result, st.session_state["params"]))
surfaces.show(_rhythm(rhythm_rows))
st.plotly_chart(forecast_marks.add_expected(_timeline(burns, satellites, start, end, _kinds(tables)),
                                            next_step.expected_burns({n: forecasts[n] for n in satellites if n in forecasts}, now)
                                            if now is not None else [], satellites, end), **CHART)
if ledger:
    surfaces.show(surfaces.raised(ledger))
late = sum(any(c["status"] == "warn" for c in cells) for _, cells in counts)
reveal.section("burns_per_satellite", "Burns per satellite",
               f"{reveal.count(len(counts), 'satellite')} · " + (f"{late} overdue" if late else "none overdue"),
               surfaces.table([("Satellite", "")] + measures.BURN_COLUMNS, counts), open=True)
if len(recent):
    newest = pd.Timestamp(recent["window_end"].max())
    reveal.section("every_burn", "Every burn in the window",
                   f"{reveal.count(len(recent), 'burn')} · newest {newest.day} {newest:%b %Y}", _events(recent, satellites, rhythm_rows))

shown = {n: forecasts[n] for n in satellites if n in forecasts}
if fuel_html := outlook.fuel(shown, fuel, now):
    rows = fuel_html.count('<div class="fu-row">')
    reveal.section("fuel_per_satellite", "Δv spent, years left and inclination, per satellite",
                   f"{reveal.count(rows, 'satellite')} · years left estimated from a typical budget", fuel_html)
reveal.footer("forecast_how", help_summary, forecast_explainer.body(slot=True, medium=bool(medium)))


