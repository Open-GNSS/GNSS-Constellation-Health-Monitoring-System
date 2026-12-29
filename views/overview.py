"""Overview: is each satellite healthy and in its slot? One constellation, or satellites picked across constellations.

The satellites first (flat, in 3D, or a tile each), then the health card and the cards for risk, news and the rest, each with
its finding first; then the details, each in a section, one open at a time
(ui/reveal.py): per orbit type a table of each satellite's numbers against its limits, the first open, then the orbit records'
age, closed; the page's help at its foot. What is missing or left out goes to the notices
inbox (ui/notices.py), not the page.
"""
import re
from html import escape
from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from analysis.commissioning import SETTLING_DAYS
from config.config import TRACKED_NOT_IN_REGISTRY
from evidence.registry_tables import judged_by_plane, left_out_notice, new_on_dashboard
from ui import (almanac_status, calm, contact, data, home_data, limits, measures, meo_overview, nutshell, nutshell_geometry,
                nutshell_health, nutshell_news, nutshell_station, official_status, orbit_age, orbit_section, marks,
                next_step, next_step_data, palette, reveal, satellite_score, scores, shell, signals_view, surfaces, systems,
                three_measures, time_range, tooltip)
from ui.data import SATELLITES
from ui.figures.constellation_3d import slot_legend
from ui.figures.slot_rows import as_number, slot_words
from ui.orbit_section import CHIP_STATUS, PARTS
from ui import news as dashboard_news
from ui.overview_settings import SLOT_CONFIRM, SLOT_CONFIRM_WHY
from ui.picker import picker
from ui.system_summary import _stage, in_slot_and_healthy, whole


def _tile(health, slot, age_html="", name_html="", confirm=False, typed=True, calm=False, next_step=None,
          signals=None, checks=None, forecast=None, operating=None, as_of="", notice=None,
          notice_place=None, weakest_words=None, reading=None):
    """(tile html, whether it counts as healthy and in its slot) for one health row and its slot row. typed: say the
    orbit type on the tile (not where the tiles are already grouped by it)."""
    score = as_number(health.get("Overall Score"))
    scored = [(label, as_number(health.get(column))) for label, column in PARTS]
    scored = [part for part in scored if part[1] is not None]
    state = slot["state"] if slot else palette.SLOT_UNKNOWN
    args = (
        str(health["Satellite"]), str(health.get("Type", "")) if typed else "", score,
        re.sub(r"^[^A-Za-z]+", "", str(health.get("Health Status", ""))),
        SLOT_CONFIRM if confirm else slot_words(slot), "idle" if confirm else CHIP_STATUS[state],
        min(scored, key=lambda part: part[1]) if scored else None,
    )
    weak = args[6]
    html = surfaces.calm_tile(   # the calm card works out its own orbit word: no band word (args[3])
        *args[:3], *args[4:], age_html=age_html, name_html=name_html, style="deadband", next_step=next_step, signals=signals,
        checks=checks, forecast=forecast, operating=operating, as_of=as_of, notice=notice, scored=reading,
        notice_place=notice_place, weakest_words=(weakest_words(weak[0], health) or "") if weakest_words and weak else "") \
        if calm else \
        surfaces.tile(*args, age_html=age_html, name_html=name_html, scored=reading)
    return html, in_slot_and_healthy(score, state)


def _tiles(result, tags=None, name_marks=None, confirm=(), typed=True, calm=False, next_steps=None, signals=None,
           checks=None, forecasts=None, operating=None, as_of="", notices=None,
           notice_place=None, weakest_words=None, scored=None):
    """Everything the page draws from one constellation's result.

    Returns {name: (tile html, counts as healthy, health row or None)} in the order shown, and the slot rows
    (with the satellites set aside) for the picture. Satellites set aside have no health row. name_marks:
    {satellite: a mark after its name} (the clock record's); confirm: the satellites whose slot is to confirm, said so
    on their tile and in the slot picture instead of "off its slot".
    """
    positions_rows = orbit_section.attempt("slot rows", orbit_section.positions_and_rows, result["health"],
                                           result["set_aside"], orbit_section.designated_longitude, result["history"])
    rows = [{**row, "confirm": row["name"] in confirm} for row in (positions_rows[1] if positions_rows else [])]
    slots = {row["name"]: row for row in rows}
    tags, name_marks = tags or {}, name_marks or {}
    next_steps, signals, checks, forecasts = next_steps or {}, signals or {}, checks or {}, forecasts or {}
    operating = operating or {}
    notices = {**(notices or {}), **{name: said["notice"] for name, said in operating.items() if said.get("notice")}}   # what decided wins
    scored = scored or {}
    tiles = {}
    for health in result["health"].to_dict("records"):
        name = str(health["Satellite"])
        tiles[name] = (*_tile(health, slots.get(name), tags.get(name, ""), name_marks.get(name, ""), name in confirm,
                              typed, calm, next_steps.get(name), signals.get(name), checks.get(name),
                              forecasts.get(name), operating.get(name), as_of, notices.get(name),
                              notice_place, weakest_words, scored.get(name)), health)
    for name in result["set_aside"]:
        html = surfaces.calm_tile(name, slot=palette.SLOT_LEFT, slot_status=CHIP_STATUS[palette.SLOT_LEFT],
                                  age_html=tags.get(name, ""), name_html=name_marks.get(name, ""), style="deadband",
                                  signals=signals.get(name), checks=checks.get(name),
                                  operating=operating.get(name), as_of=as_of, notice=notices.get(name),
                                  notice_place=notice_place, scored=scored.get(name)) if calm else surfaces.tile(
            name, slot=palette.SLOT_LEFT, slot_status=CHIP_STATUS[palette.SLOT_LEFT], age_html=tags.get(name, ""),
            name_html=name_marks.get(name, ""), scored=scored.get(name))
        tiles[name] = (html, False, None)
    for name in result.get("moving", {}):
        html = surfaces.calm_tile(name, slot=_stage(result, name), slot_status="accent", unscored="new, not scored yet",
                                  age_html=tags.get(name, ""), name_html=name_marks.get(name, ""), style="deadband",
                                  signals=signals.get(name), checks=checks.get(name),
                                  operating=operating.get(name), as_of=as_of, notice=notices.get(name),
                                  notice_place=notice_place, scored=scored.get(name)) if calm else surfaces.tile(
            name, slot=_stage(result, name), slot_status="accent", unscored="new, not scored yet",
            age_html=tags.get(name, ""), name_html=name_marks.get(name, ""), scored=scored.get(name))
        tiles[name] = (html, False, None)
    return tiles, rows


def _grid(htmls, min_px=250):
    surfaces.show(f'<div class="calm-grid sat-grid" style="--calm-min:{int(min_px)}px">{"".join(htmls)}</div>')


def _gaps(constellation, result, today):
    """Notices for what is missing, so that nothing is left out in silence."""
    if new := new_on_dashboard(constellation, today):
        surfaces.show(surfaces.notice(new, "accent"))
    if left := left_out_notice(constellation):
        surfaces.show(surfaces.notice(left, "accent"))
    moving = result.get("moving", {})
    if moving:
        named = ", ".join(f"{name} ({_stage(result, name)}, first orbit record {_day(since)})" for name, since in moving.items())
        surfaces.show(surfaces.notice(
            f"On its way to its slot, not scored yet: {named}. A new satellite is raised and drifted along the belt for "
            "weeks, so its drift and manoeuvres are expected. It is scored once it is parked in its slot.", "accent"))
    if settling := result.get("settling"):
        held = ", ".join(f"{name} (from {_day(day)})" for name, day in settling.items())
        surfaces.show(surfaces.notice(
            f"Scored on every check except its manoeuvre pattern: {held}. A satellite parked under {SETTLING_DAYS} days ago "
            "has too few days of station-keeping for its upkeep and regularity, so those two wait; its score is made "
            "from the other parts.", "accent"))
    shown = set(result["health"]["Satellite"]) | set(result["set_aside"]) | set(moving)
    no_data = [name for name, norad in SATELLITES[constellation].items() if norad is not None and name not in shown]
    unlisted = TRACKED_NOT_IN_REGISTRY[constellation]
    for text in (*result["warnings"],
                 *([f"No orbit data: {', '.join(no_data)}"] if no_data else []),
                 *([f"Awaiting a registry update: {', '.join(unlisted)}"] if unlisted else []),
                 *([f"Scored on four parts, no current position against the slot: {', '.join(unplaced)}"]
                   if (unplaced := _unplaced(result["health"])) else [])):
        surfaces.show(surfaces.notice(text, "warn"))


def _unplaced(health):
    """Satellites with a slot but no longitude score: their overall score uses the other four parts."""
    return [str(h["Satellite"]) for h in health.to_dict("records")
            if as_number(h.get("Designated Lon (°)")) is not None and as_number(h.get("Lon Deviation Score")) is None]


def _meta(result, window, window_days, today):
    """A small muted chip for the window ("90 d · 1,381 records"), its dates and the year the scores read in the shared
    tooltip."""
    start = today - pd.Timedelta(days=window_days)
    spans = [str(p).split(" to ") for p in result["health"].get("Pattern Analysis Period", []) if " to " in str(p)]
    shown = window[~window["satellite"].isin([*result["set_aside"], *result.get("moving", {})])]
    items = [("", "Window", f"{_day(start)} to {_day(today)}"), ("", "Orbit records", f"{len(shown):,}")]
    if spans:
        items.append(("", "Scores read", f"{_day(min(a for a, _ in spans))} to {_day(max(b for _, b in spans))}"))
    return tooltip.tip_html(surfaces.chip(f"{window_days} d · {len(shown):,} records", "idle"),
                            tooltip.glance(time_range.words(window_days), items), key="overview_meta")


def _day(value):
    day = pd.Timestamp(value)
    return f"{day.day} {day:%b %Y}"


def _types(names, result, classes):
    """{satellite: orbit type} for `names`: the health row's type, else (set aside) the type its mean tilt gives."""
    of = {str(h["Satellite"]): str(h.get("Type")) for h in result["health"].to_dict("records")}
    by_tilt = {c["satellite"]: c["type"] for c in classes}
    return {n: of.get(n) or by_tilt.get(n, "Unclassified") for n in names}


def _table_rows(chosen, params, window, confirm=None):
    """(name, cells) for each (constellation, result, health row), with the drift spread over the window. confirm:
    {satellite: degrees kept from the slot in our table} for those whose slot is to confirm: their mean longitude says
    so instead of "outside"."""
    spread, confirm = measures.spreads(window), confirm or {}
    out = []
    for c, r, h in chosen:
        name = str(h["Satellite"])
        cells = measures.row(h, c, params, r["history"], spread.get(name))
        if name in confirm:
            lon = cells[2]
            cells[2] = {**lon, "status": "idle", "word": "to confirm",
                        "note": " · ".join(filter(None, [lon["note"], SLOT_CONFIRM_WHY.format(off=confirm[name])]))}
        out.append((name, cells))
    return out


def _measures(key, rows, title="Each satellite against its limits", open=True, group=None):
    """The table of each satellite's numbers against its limits, with the summary saying how many are outside a
    limit and which columns (the tiles above carry each satellite's result)."""
    outside, which = measures.outside(rows)
    summary = f"{reveal.count(len(rows), 'satellite')} · " + (f"{outside} outside a limit: {', '.join(which)}" if outside
                                                              else "all within limits")
    reveal.section(key, title, summary, surfaces.table([("Satellite", "")] + measures.COLUMNS, rows, head_tips=True), open=open, group=group)


def _slot_picture(rows, result, name, measured):
    """The slots against their satellites, flat or in 3D."""
    switch, legend = st.columns([1, 1], vertical_alignment="center")
    with switch:
        view = shell.segment("slot_view", ["Flat", "3D"], label="View")
    if view == "Flat":   # the 3D view carries its own key under the picture
        confirm = [(palette.IDLE, f"{SLOT_CONFIRM}: kept steadily off the slot in our table; drawn with a ?"),
                   (palette.BAD, "silent, or not usable, wherever it stands", "ring"),
                   (palette.IDLE, "no data, wherever it stands", "ring")]
        legend.html(f'<div class="right">{tooltip.legend(slot_legend() + confirm, "Slot legend")}</div>')
    orbit_section.render_belt(rows, view, result["history"],
                              satellite_score.in_table(result["health"], measured["readings"]), name,
                              almanac_status.names_in_service(measured["sats"]))


def _system_line(name, params):
    """For one part of a system with several (ui/systems.py): the whole system's score and count, then a button for each
    part with its own, which opens that part. Nothing for a system that is one part. The other parts are counted at the
    default limits."""
    system = systems.system_of(name)
    if len(systems.SYSTEMS[system]) == 1:
        return
    read = []
    for part in systems.SYSTEMS[system]:
        try:
            read.append(scores.summary(part, params))   # the same limits for every part, as on Home
        except scores.MissingInput:   # no part has a score: the page says so, never "0 of 0"
            raise
        except Exception:   # that part's own page says why it cannot be read
            pass
    both = whole(system, read)
    score = (surfaces.chip(f"{system} score {both['score']} of 100", surfaces.band(both["score"]))
             if both["score"] is not None else "")   # the same number as Home's card
    words = almanac_status.count_words(both, "healthy and in place, across its parts")
    surfaces.show(f'<div class="sysline"><b>{marks.mark(system)}{escape(system)}</b>{score}<span class="num">{both["healthy"]} of {both["total"]}</span>'
            f'<span class="muted">{escape(words)}</span></div>')
    with st.container(key="parts", horizontal=True):
        for part, (label, count, of), (_, score) in zip((summary["name"] for summary in read), both["parts"], both["part_scores"]):
            band = surfaces.band(score) if score is not None else "idle"   # the key carries the number's colour (ui/theme.css)
            st.button(f"{label} **{score if score is not None else '–'}** {count} of {of} healthy and in place",
                      key=f"part_{band}_{'here' if part == name else 'other'}_{systems.SYSTEMS[system].index(part)}",
                      on_click=shell.open_system, args=(part,))
        surfaces.show(f'<p class="small">{escape(three_measures.PARTS_WORDS.format(system=system))}</p>')


def _next_step(name, result, params):
    """({satellite: tile line}, {satellite: degrees kept from its table slot}, {satellite: forecast data}).

    The look ahead is extra: when it fails the page stands without it and the inbox says so.
    """
    try:
        ahead = next_step_data.look_ahead(name, result, params)
        # edge_days counts from the forecast's own newest record; the card shows days from now, as the tile line does
        forecasts = {n: {**f, "edge_days": next_step._edge_days(f, ahead["now"])}
                     for n, f in ahead.get("forecasts", {}).items()}
        confirm = {n: abs((f["station_lon"] - f["slot"] + 180) % 360 - 180)
                   for n, f in forecasts.items() if f.get("confirm")}
        return next_step_data.tile_lines(name, result, params), confirm, forecasts
    except Exception as error:
        surfaces.notice(f"Next steps could not be worked out: {type(error).__name__}: {error}", "warn")
        return {}, {}, {}


def _sections(name, result, params):
    """What the constellation means for users: Geometry, Station-keeping and News side by side (ui/nutshell.py), each
    ending in a button to its page. A card that cannot be made is left out."""
    makers = {"geometry": nutshell_geometry.card, "station": nutshell_station.card, "news": nutshell_news.card}
    nutshell.row([(key, page, nutshell.attempt(makers[key], name, result, params, None))
                  for key, page in nutshell.ns.ORDER])


def _method(*shown):
    """The page's help at its foot: what the score of each constellation shown weighs and takes for granted (Home's help
    says the rest)."""
    if scored := [measured for measured in shown if measured.get("score") is not None]:
        said = [(measured["name"], *nutshell_health.method(measured)) for measured in scored]
        summary = said[0][1] if len(said) == 1 else "what each constellation's score weighs"
        body = said[0][2] if len(said) == 1 else "".join(f"<h4>{escape(name)}</h4>{html}" for name, _, html in said)
        reveal.footer(nutshell.ns.METHOD_KEY, summary, body, group=reveal.OVERVIEW)
    reveal.links()   # its sections open one at a time, and the tooltips' links to the help


def constellation(name, window_days, params):
    """One constellation: each satellite first (the tiles per orbit type), then its health (the score, who is scored
    and healthy as a heat map, what one more passing satellite would add, the finding at the foot), the slot picture,
    what it means for users (Geometry, Station-keeping, News), the evidence (every table), then how the score is
    made."""
    result = data.load(name, params)
    nutshell.styles()
    _system_line(name, params)
    ahead, confirm, forecasts = _next_step(name, result, params)
    measured = scores.summary(name, params)   # the one source of the score Home shows too
    operator_notices, notice_place = dashboard_news.operator_notices(name)
    calm.links()
    nutshell_geometry.install(name)
    if judged_by_plane(name):   # judged by orbital plane, not longitude slot
        meo_overview.page(name, result, measured, nutshell_health.verdict, nutshell_health.funnel(measured, result),
                          notices=operator_notices, notice_place=notice_place)
        _sections(name, result, params)
        signals_view.section(name)
        meo_overview.evidence(name, result)
        _method(measured)
        return
    today = pd.Timestamp(datetime.now(timezone.utc).date())
    window = measures.in_window(result["history"], window_days, today)
    classes = measures.classified(window, name)
    tags = orbit_age.calm_tags(name, result)
    tiles, rows = _tiles(result, tags, three_measures.clock_marks(name), confirm, typed=False, calm=True,
                         next_steps=ahead, signals=signals_view.tile_pips(name), checks=three_measures.tile_checks(measured, orbit_age.stale(name, result), confirm),
                         forecasts=forecasts, operating=measured.get("operating"),
                         as_of=measured.get("almanac_line", ""), notices=operator_notices,
                         notice_place=notice_place,
                         weakest_words=lambda label, health: measures.part_words(label, health, name, params),
                         scored=measured["readings"])
    groups = measures.grouped(_types(tiles, result, classes))
    for kind, names in groups.items():   # each satellite first
        count = f"{len(names)} satellite{'s' if len(names) > 1 else ''}"
        surfaces.show(surfaces.group_head(kind, " · ".join(filter(None, [count, limits.ORBIT_TYPES.get(kind)]))))
        _grid((tiles[n][0] for n in names), 260 if kind in ("GEO", "IGSO") else 250)
    surfaces.show(nutshell_health.verdict(
        measured, three_measures.header(measured, measured["healthy"], measured["total"],
                                        "healthy and in their slot", _meta(result, window, window_days, today),
                                        official_status.line(name), with_sum=False),
        nutshell_health.funnel(measured, result, confirm), confirm))
    if almanac_status.any_unknown(measured):   # the line goes by itself once every status is known
        contact.data_wanted("health", name)
    from almanac import snapshot as almanac_snapshot
    from ui import almanac_risk
    surfaces.show(almanac_risk.card_html(name, almanac_snapshot.read_for_page(), measured["readings"]))
    _gaps(name, result, today.date())
    if rows:
        _slot_picture(rows, result, name, measured)
    _sections(name, result, params)
    signals_view.section(name)
    contact.data_wanted("signals", name)
    for at, (kind, names) in enumerate(groups.items()):
        scored = [(name, result, tiles[n][2]) for n in names if tiles[n][2] is not None]
        if scored:
            _measures(f"overview_measures_{kind}", _table_rows(scored, params, window, confirm),
                      f"{kind} satellites against their limits", open=not at, group=reveal.OVERVIEW)
    orbit_age.show(name, result)
    _method(measured)


def compare(window_days, params):
    """Satellites picked across constellations: their tiles side by side, then their score parts in step."""
    chosen, measured, summaries = [], [], []
    picks = picker()
    for name, picked in picks.items():
        result = data.load(name, params)
        try:
            summaries.append(scores.summary(name, params))
            readings = summaries[-1]["readings"]   # the scores its page shows
        except scores.MissingInput as error:   # one constellation's own file: the others keep theirs
            if error.every:
                raise
            surfaces.show(surfaces.notice(f"{name}: {error}", "warn", inline=True))
            continue
        tags = orbit_age.tags(name, result)
        tiles = meo_overview.tiles(result, tags, scored=readings) if judged_by_plane(name) else \
            _tiles(result, tags, confirm=home_data.slots_to_confirm(name, params), scored=readings)[0]
        chosen += [(s, *tiles[s]) for s in picked if s in tiles]
        if not judged_by_plane(name):   # the limits table is for slot-keeping satellites
            measured += [(name, result, tiles[s][2]) for s in picked if s in tiles and tiles[s][2] is not None]
    if not chosen:
        surfaces.show('<p class="small">Add satellites to compare.</p>')
        return
    parts = PARTS + (meo_overview.PARTS if any(judged_by_plane(name) for name in picks) else [])
    columns = [[as_number(health.get(column)) if health else None for _, column in parts] for *_, health in chosen]
    rows = [(label, [column[i] for column in columns]) for i, (label, _) in enumerate(parts)]
    surfaces.show(surfaces.compare_grid([html for _, html, _, _ in chosen], surfaces.parts_matrix(rows)))
    if measured:
        today = pd.Timestamp(datetime.now(timezone.utc).date())
        window = pd.concat([measures.in_window(r["history"], window_days, today) for _, r, _ in measured])
        _measures("compare_measures", _table_rows(measured, params, window))
    nutshell.styles()   # the help's look
    _method(*summaries)


try:
    if st.session_state["compare"]:
        compare(st.session_state["window_shown"], st.session_state["params"])
    else:
        constellation(st.session_state["scope"], st.session_state["window_shown"], st.session_state["params"])
except ValueError as error:
    surfaces.show(surfaces.notice(str(error), "warn", inline=True))
