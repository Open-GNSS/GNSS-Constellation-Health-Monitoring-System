"""Station-keeping, told as three chapters, each opening with a finding from today's data, then its picture, then one
plain line (the words: ui/station_settings.py; the parts: ui/station_story.py):

1. Burn detection and history: every manoeuvre found in the time range chosen at the top, per satellite, on one time
   axis from the start of that range to now, with what is expected after it. The heading's count, the axis, the
   timeline's finding and the list under it all take that one range. A new satellite's manoeuvres before it parked
   (result["commissioning_burns"]) are drawn with their own mark and counted apart: they are not station-keeping.
2. Burn patterns and safety limits: each satellite's usual interval between east-west manoeuvres and how even it is,
   where it sits in its longitude deadband today, and which manoeuvres were routine and which were not. It reads the
   last 365 days, as the score does, whatever the range, and its heading says so.
3. Projections, estimates and analysis: when the next east-west manoeuvre is expected and the latest date it can
   still keep the satellite inside its deadband; Δv spent, years of propellant left (an estimate) and inclination.

The method behind each chapter, the picture of how a manoeuvre is found first, is in the help at the page's foot
(ui/forecast_explainer.py). A medium-orbit constellation holds no slot: the first two chapters, as they apply (the
manoeuvres found; its planes against their limits, and why no manoeuvre is dated).
"""
from datetime import datetime, timezone
from html import escape

import pandas as pd
import streamlit as st

from analysis.signed import signed
from analysis import burn_class_settings
from analysis.burn_classes import ARTEFACT
from evidence.registry_tables import judged_by_plane
from ui import (burn_ledger, burn_record, data, forecast_explainer, glossary, measures, next_step, next_step_data,
                nutshell_station, outlook, reveal, shell, surfaces, time_range, tooltip)
from ui import station_settings as W
from ui import station_story as story
from ui.figures import burns as burn_figures, forecast_marks
from ui.figures.burns import EAST_WEST, NORTH_SOUTH, burn_timeline, rhythm
from ui.picker import chosen_constellations

CHART = {"use_container_width": True, "config": {"displayModeBar": False}}
KEYS = ["satellite", "kind", "window_end"]   # what tells one burn from another


def _days(history):
    """{satellite: days its orbit records span}."""
    epoch = pd.to_datetime(history["EPOCH"]).groupby(history["satellite"])
    return {name: int(days) for name, days in (epoch.max() - epoch.min()).dt.days.items()}


def _found(result, table):
    """The burns found, without the steps the classifier reads as record errors: those are not manoeuvres, and the
    burn record says how many were left out."""
    burns = result["burns"]
    if table is None or not (table["burn_class"] == ARTEFACT).any():
        return burns
    stamp = lambda frame: frame[KEYS].assign(window_end=pd.to_datetime(frame["window_end"], utc=True))
    errors = set(map(tuple, stamp(table[table["burn_class"] == ARTEFACT]).to_numpy()))
    return burns[[tuple(row) not in errors for row in stamp(burns).to_numpy()]]


def _raised(result, mine):
    """The manoeuvres that raised and parked the new satellites among `mine` (analysis/history_run.commissioning_burns),
    times as naive UTC; None when the result has none (a medium-orbit one never has)."""
    frame = result.get("commissioning_burns")
    if frame is None or not len(frame):
        return None
    frame = frame[frame["satellite"].isin(mine)].copy()
    for column in ("window_start", "window_end", "parked"):
        frame[column] = pd.to_datetime(frame[column], utc=True).dt.tz_localize(None)
    return frame if len(frame) else None


def _counts(results, chosen, window_days, today, found, start, year):
    """The score's view of each satellite shown: the burns in the time range (`found` from `start`, as the timeline and
    the list have them) and the pattern the score reads, against how many the page found in the `year`."""
    rows = []
    burns = found[pd.to_datetime(found["window_end"]) >= start]
    for name, result in results.items():
        window, new = measures.in_window(result["history"], window_days, today), measures.new_satellites(result)
        health = {str(h["Satellite"]): h for h in result["health"].to_dict("records")}
        for satellite in chosen[name] or list(dict.fromkeys(result["history"]["satellite"])):
            own = pd.to_datetime(window.loc[window["satellite"] == satellite, "EPOCH"])
            days = (own.max() - own.min()).days if len(own) else None
            rows.append((satellite, measures.burn_row(satellite, burns, days, health.get(satellite), year, new.get(satellite))))
    return rows


# cache_resource, not cache_data: a pickled Plotly figure is checked over again as it is read back, which costs what
# building it did. The figure is never changed after it is made.
@st.cache_resource(show_spinner=False, max_entries=16)
def _timeline(burns, satellites, start, end, kinds=None, records=None, raised=None):
    """The burn timeline, made once per set of burns and time range: on a small shared CPU it takes seconds to build."""
    return burn_timeline(burns, satellites, start, end, kinds, records, raised)


def _kinds(tables):
    """The classified burns of every constellation shown as one table, for the timeline to colour its marks by."""
    found = [table[burn_figures.KIND_COLUMNS] for table in tables.values() if table is not None]
    return pd.concat(found, ignore_index=True) if found else None


def _events(recent, satellites, rhythm_rows, words=None, kinds=None):
    """Every burn in the window, one group per satellite in the timeline's order. Each group opens with the satellite's
    name, its burns by kind and its last one, marked when its cycle has run past its usual interval, as the timeline
    marks it; then its burns, newest first: the timeline's mark for the kind, when it was found, and how much the
    orbit's size and tilt changed. The change that kind of burn makes is set in bold, the other muted. words: what
    each kind is called (W.MEDIUM_WORDS in a medium orbit). A step found in both kinds has a row for each, the
    second saying it is the same step. kinds: the classified burns (_kinds): a burn in it opens what
    it was, why, how sure that is and each test behind it."""
    recent = burn_figures.with_classes(
        recent.assign(window_end=pd.to_datetime(recent["window_end"], utc=True).dt.tz_localize(None)), kinds)
    words = words or {}
    late = {r["satellite"]: r["late"] for r in rhythm_rows}
    lines = ['<div class="bl-row bl-hd"><span>Kind</span><span>Found at (UTC)<small>End of the window it fell in</small>'
             '</span><span>Δa<small>Semi-major axis, record to record</small></span><span>Δi<small>Inclination</small>'
             '</span></div>']
    for name in satellites:
        own = recent[recent["satellite"] == name].sort_values("window_end", ascending=False)
        if own.empty:
            continue
        ew, last = int((own["kind"] == EAST_WEST).sum()), pd.Timestamp(own["window_end"].iloc[0])
        lines.append(f'<div class="bl-sat"><b>{escape(name)}</b><span class="muted">{reveal.count(len(own), "manoeuvre")}: '
                     f'{ew} {words.get(EAST_WEST, EAST_WEST)}, {len(own) - ew} {words.get(NORTH_SOUTH, NORTH_SOUTH)} · '
                     f'last {last.day} {last:%b %Y}</span>'
                     f'{surfaces.chip("past its usual interval", "warn") if late.get(name) else ""}</div>')
        before = None
        for b in own.sort_values(["window_end", "kind"], ascending=[False, True]).to_dict("records"):
            end, east_west = pd.Timestamp(b["window_end"]), b["kind"] == EAST_WEST
            same, before = W.SAME_STEP if end == before else "", end
            tested = "".join(f'<span class="tt-item"><b>{escape(label)}</b> <span class="tt-v">{escape(said)}</span></span>'
                             for label, said in burn_figures.tests_of(b))
            row = (f'<span class="kd"><i class="mk {"ew" if east_west else "ns"}"></i>'
                   f'<span>{same}{escape(words.get(b["kind"], b["kind"]))}</span></span>'
                   f'<span class="num">{end.day} {end:%b %Y} <span class="t">{end:%H:%M}</span></span>'
                   f'<span class="num{" on" if east_west else ""}">{signed(b["d_sma_km"], 3)} km</span>'
                   f'<span class="num{"" if east_west else " on"}">{signed(b["d_inc_deg"], 4)}°</span>')
            lines.append(f'<details><summary class="bl-row">{row}</summary><span class="tt-items">{tested}</span></details>'
                         if tested else f'<div class="bl-row">{row}</div>')
    return '<div class="bl">' + "".join(lines) + "</div>"


def _too_short(history):
    """Whether no satellite's records span the shortest range: too few element sets around a step to find a burn."""
    per_satellite = pd.to_datetime(history["EPOCH"]).groupby(history["satellite"])
    return (per_satellite.max() - per_satellite.min()).max() < pd.Timedelta(days=time_range.MIN_DAYS)


def _medium(name, result, mine, window_days, today, params, of=""):
    """A medium-orbit constellation, in the chapters that apply: the manoeuvres found in its orbit records in the
    window (or one line saying none were, and how much was looked in) under the picture of how one is found; its
    planes against their limits; and one line on why nothing is projected. of: its name, when others are shown too."""
    window = time_range.words(window_days)
    burns = result["burns"][result["burns"]["satellite"].isin(mine)]
    found = burns[pd.to_datetime(burns["window_end"]) >= today - pd.Timedelta(days=window_days)]
    finding = (W.MEDIUM_FOUND.format(name=name, found=story.count(len(found), "manoeuvre"), window=window) if len(found)
               else W.MEDIUM_TOO_SHORT.format(name=name) if _too_short(result["history"])
               else W.MEDIUM_NONE_EVER.format(name=name) if burns.empty else W.MEDIUM_NONE.format(name=name, window=window))
    surfaces.show(story.chapter(W.HISTORY, finding, first=True, of=of))
    along = tooltip.tip_html("along-track manoeuvres", escape(dict(forecast_explainer.MEDIUM)["Along-track manoeuvre"])
                             + glossary.foot("along-track-manoeuvre"), key=f"along-{name}")
    surfaces.show(f'<div class="notice idle" role="status">{W.MEDIUM_LINE.format(name=escape(name), along=along)}</div>')
    if found.empty:   # how much was looked in
        tail = "Manoeuvres show here once weeks of it have built up." if _too_short(result["history"]) else ""
        surfaces.show(surfaces.notice(f"{name}. {result.get('history_note') or ''} {tail}".strip(), "idle", inline=True))
    else:
        newest = pd.Timestamp(found["window_end"].max())
        reveal.section(f"medium_burns_{name}", f"{name}: manoeuvres found in the orbit records",
                       f"{reveal.count(len(found), 'manoeuvre')} in the last {window} · newest "
                       f"{newest.day} {newest:%b %Y}", _events(found, mine, [], W.MEDIUM_WORDS), open=True)
    try:   # its planes: the one closest to its limit is the finding; nothing drawn when none is worked out
        drift = next_step_data.look_ahead(name, result, params).get("drift")
        surfaces.show(story.chapter(W.PATTERNS, nutshell_station.plane_title(name, drift) if drift
                                    else W.MEDIUM_PLANES.format(name=name), of=of))
        surfaces.show(next_step_data.outlook_html(name, result, params))
    except Exception as error:   # extra: the manoeuvres stand without it
        surfaces.show(story.chapter(W.PATTERNS, W.MEDIUM_PLANES.format(name=name), of=of))
        surfaces.show(surfaces.notice(f"{name}: planes could not be drawn: {type(error).__name__}: {error}", "warn"))
    surfaces.show(story.line(escape(W.MEDIUM_AHEAD_LINE)))


chosen = chosen_constellations()
if not chosen:
    surfaces.show('<p class="small">Pick satellites on the Overview to compare.</p>')
    raise shell.PageEnd
params = st.session_state["params"]
try:
    results = {name: data.load(name, params) for name in chosen}
except ValueError as error:
    surfaces.show(surfaces.notice(str(error), "warn", inline=True))
    raise shell.PageEnd

window_days = st.session_state["window_shown"]
today = pd.Timestamp(datetime.now(timezone.utc).date())
thresholds = measures.thresholds(None, params)
medium = {name: result for name, result in results.items() if judged_by_plane(name)}
results = {name: result for name, result in results.items() if name not in medium}
for name, result in medium.items():
    _medium(name, result, chosen[name] or list(dict.fromkeys(result["history"]["satellite"])), window_days, today, params,
            of=name if len(chosen) > 1 else "")
own_chapters = ", ".join(results) if medium else ""   # each medium-orbit constellation told its own chapters first
if not results:
    reveal.footer(W.HELP_KEY, "how a manoeuvre is found, and what applies to a medium orbit",
                  forecast_explainer.body(slot=False, medium=True, thresholds=thresholds, words=W.MEDIUM_WORDS))
    reveal.links()   # the tooltips' links to the help
    raise shell.PageEnd

# ---- what the chapters are drawn from --------------------------------------------------------------------------------
tables = {name: burn_record.classified(name, result) for name, result in results.items()}
satellites, burns, epochs, records, raised, aside = [], [], [], {}, [], []
for name, result in results.items():
    mine = chosen[name] or list(dict.fromkeys(result["history"]["satellite"]))
    found = _found(result, tables[name])
    satellites += mine
    burns.append(found[found["satellite"].isin(mine)])
    epochs.append(pd.to_datetime(result["history"]["EPOCH"]))
    records.update(_days(result["history"]))
    raised.append(_raised(result, mine))
    aside += [satellite for satellite in result["set_aside"] if satellite in mine]
burns = pd.concat(burns, ignore_index=True)
raised = [frame for frame in raised if frame is not None]
raised = pd.concat(raised, ignore_index=True) if raised else None
end, clock = max(e.max() for e in epochs), burn_record._now(None)
# chapter 1 takes the time range chosen at the top: from its first day (never later than the day before the newest
# element set) to now. Chapter 2 takes the year the score reads, which is also where a range of a year begins.
window = time_range.words(window_days).removeprefix("1 ")   # "the last year", not "the last 1 year"
year_start = clock - pd.Timedelta(days=burn_class_settings.WINDOW_DAYS)
start = min(story.range_start(window_days, today, clock), end.normalize() - pd.Timedelta(days=1))
recent = burns[pd.to_datetime(burns["window_end"]) >= start]
raised_recent = raised[raised["window_end"] >= start] if raised is not None else None
year = burns[pd.to_datetime(burns["window_end"]) > year_start]
rhythm_rows = rhythm(year, satellites, end)
try:
    ahead = {name: next_step_data.look_ahead(name, result, params) for name, result in results.items()}
except Exception as error:   # the look ahead is extra: the page's own pictures stand without it
    ahead = {}
    surfaces.show(surfaces.notice(f"Next steps could not be worked out: {type(error).__name__}: {error}", "warn"))
forecasts = {n: f for a in ahead.values() for n, f in a.get("forecasts", {}).items() if n in satellites}
fuel = {n: f for a in ahead.values() for n, f in a.get("fuel", {}).items()}
now = next((a["now"] for a in ahead.values()), None)

# ---- 1. burn detection and history: the time range chosen at the top -------------------------------------------------
surfaces.show(story.chapter(W.HISTORY, story.found_claim(results, recent, window, raised_recent), first=not medium, of=own_chapters))
with st.container(key="sk_timeline"):
    surfaces.show(story.claim(story.timeline_claim(recent, satellites, window, raised_recent, aside))
                  + story.timeline_key(raised_recent is not None and len(raised_recent)))
    looked_in = {name: min(window_days, records.get(name, window_days)) for name in satellites}
    # every burn held goes in: those before the range are not drawn, but give the gaps and each current cycle
    figure = _timeline(burns, satellites, start, end, _kinds(tables), looked_in, raised)
    st.plotly_chart(forecast_marks.add_expected(figure, next_step.expected_burns(forecasts, now) if now is not None else [],
                                                satellites, end, now), **CHART)
    surfaces.show(story.raised_lines(raised_recent, recent, clock) + story.aside_lines(aside, tables.values()))
if len(recent):
    newest = pd.Timestamp(recent["window_end"].max())
    reveal.section("every_burn", W.EVERY_BURN.format(window=window),
                   f"{reveal.count(len(recent), 'manoeuvre')} · newest {newest.day} {newest:%b %Y}",
                   _events(recent, satellites, rhythm_rows, kinds=_kinds(tables)))

# ---- 2. burn patterns and safety limits: the year the score reads ----------------------------------------------------
dated = {name: story.dated(table if table is None else table[table["satellite"].isin(satellites)]) for name, table in tables.items()}
class_counts = story.class_counts(dated.values(), clock)
care = {name: passes for table in tables.values() if table is not None for name, passes in burn_record.care_of(table).items()}
parked = dict(raised.groupby("satellite")["parked"].first()) if raised is not None else {}
surfaces.show(story.chapter(W.PATTERNS, story.rhythm_claim(results, rhythm_rows, forecasts.values()), of=own_chapters))
surfaces.show(surfaces.raised(story.patterns(rhythm_rows, forecasts, class_counts, care, now, parked)
                              + story.line(escape(W.PATTERN_LINE))))
ledger = ""
for name, table in dated.items():
    record, own = burn_record.record_of(table), set(table["satellite"]) if table is not None else set()
    own_counts = {satellite: n for satellite, n in class_counts.items() if satellite in own}
    ledger += burn_ledger.bar(record, (f"{name}: " if len(results) > 1 else "") + story.record_claim(record, own_counts),
                              story.record_detail(record, own_counts))
if ledger:
    surfaces.show(surfaces.raised(ledger + story.line(escape(W.RECORD_LINE))))
counts = _counts(results, chosen, window_days, today, burns, start, year)
new = [satellite for result in results.values() for satellite in measures.new_satellites(result) if satellite in satellites]
reads = W.SCORE_READS + (W.SCORE_READS_NEW.format(names=story.listed(new), them="it" if len(new) == 1 else "them") if new else "")
late = sum(any(c["status"] == "warn" for c in cells) for _, cells in counts)
reveal.section("burns_per_satellite", W.SCORE_TABLE,
               f"{reveal.count(len(counts), 'satellite')} · " + (f"{late} overdue" if late else "none overdue"),
               surfaces.table([("Satellite", "")] + measures.BURN_COLUMNS, counts) + story.line(escape(reads)))

# ---- 3. projections, estimates and analysis --------------------------------------------------------------------------
titles = []
for name in results:
    looked = [f for n, f in ahead.get(name, {}).get("forecasts", {}).items() if n in satellites] if now is not None else []
    whose = f"picked {name}" if chosen[name] else name   # under Compare it speaks for the picked satellites only
    titles.append("; ".join(filter(None, [nutshell_station.slot_title(whose, looked, now), nutshell_station.confirm_near(looked, now)]))
                  if nutshell_station.rows(looked, now) else W.AHEAD_NONE.format(names=name))
surfaces.show(story.chapter(W.AHEAD, "; ".join(titles), of=own_chapters))
for name, result in results.items():   # what should happen next, drawn once for each constellation shown
    if "forecasts" in ahead.get(name, {}):
        surfaces.show((f'<b class="ol-title">{escape(name)}</b>' if len(results) > 1 else "")
                      + next_step_data.outlook_html(name, result, params, only=satellites))
surfaces.show(story.line(escape(W.AHEAD_LINE)))
if fuel_html := outlook.fuel(forecasts, fuel, now):
    shown = {name: fuel.get(name) for name in forecasts}
    surfaces.show(surfaces.raised(story.claim(story.fuel_claim(shown)) + fuel_html))
reveal.footer(W.HELP_KEY, "how a manoeuvre is found, what Δv and years left mean, and how the next manoeuvre is dated",
              forecast_explainer.body(slot=True, medium=bool(medium), thresholds=thresholds,
                                      operator=sum(bool(own and own["from_budget"]) for own in fuel.values())))
reveal.links()   # the tooltips' links to the help
