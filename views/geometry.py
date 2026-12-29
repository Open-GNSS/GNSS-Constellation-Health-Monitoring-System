"""Geometry: how well the satellites' layout serves places the reader knows (position quality), where they sit in the
sky and over the ground, how their orbits trend, and how evenly inclined orbits share a track.

Position quality: "your place" and a place to compare it with, each with its satellites in view and its position error
in metres, on a map of cities coloured by theirs. Your place starts where the reader is: the browser's own position if
the reader allows it (asked once a session, kept to 0.1° and in the session only: ui/components/browser_position.py),
else the listed city nearest their time zone's city, else the constellation's default (ui/viewer_place.py). The place
to compare starts at the listed city where this constellation alone gives the lowest position error now. A place the
reader picks stands for the rest of the session, and a line under each picker says which of these it is showing.
Sky and ground follows your place until another is picked there, and shows now until a moment is asked for on
Overview's coverage graph (ui/shell.py open_sky), named in its heading with a button back to now; in view by plane is a band
per plane over the day either side of now, each satellite's passes under it. Orbit trends: a card per satellite, full
width, each opening with one computed line. How to read every picture, and DOP from first principles, is in the help at
the page's foot (ui/geometry_help.py); words on the page that it defines open a tooltip.
"""
import re
import time
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st
from skyfield.api import EarthSatellite

from analysis.raan_analysis import analyze_raan_spacing
from evidence.registry_tables import judged_by_plane
from ui import limits, data, next_step, next_step_data, reveal, shell, surfaces, systems, tooltip, viewer_place
from ui import contact, count_up, coverage_data, uere_data
from ui import nutshell_settings as ns
from ui.session_keys import GEOMETRY_JUMP
from ui import uere_settings as us
from ui.orbit_age import _day_words
from ui import geometry_data as gd
from ui import geometry_help
from ui import geometry_settings as gs
from ui.components.browser_position import KEY as POSITION, browser_position
from ui.components.reel import reel
from ui.components.sky_view import sky_view
from ui.figures import geometry as gf
from ui.picker import chosen_constellations
from almanac import snapshot as almanac_snapshot
from ui import almanac_status

CSS = Path(__file__).resolve().parent.parent / "ui" / "geometry.css"
# Every chart also takes a key that names its constellation: Streamlit stops the page at a second chart like the first,
# as two constellations without a position at the same place have under Compare.
CHART = {"config": {"displayModeBar": False}}
# A map's height is worked out from its card's width (ui/geometry.css), so it is measured again when the window changes.
MAP_CHART = {**CHART, "config": {**CHART["config"], "responsive": True}}
ALL_SATELLITES_NOTE = ("Position quality, the sky, when each satellite is in view and plane spacing count every "
                       "satellite of each constellation; the ground tracks only the picks.")
WHOLE_CONSTELLATION = ("Position quality", "Sky and ground")


def _heading(text):
    surfaces.show(f'<div class="geo-head">{text}</div>')


def _params(constellation):
    params = dict(st.session_state["params"])
    if constellation == "QZSS":
        params.setdefault("inclination_tolerance", limits.QZSS_INCLINATION_TOLERANCE)
    return params


def _zone():
    """The browser's time zone by name; None without a browser, or for a zone Python does not know."""
    return getattr(shell.viewer_zone(), "key", None)


def _cities():
    """The places the pickers offer, {name: (latitude, longitude)}: the reader's own position, under its own name,
    once the browser has given it; their time zone's city when it is not a listed one; then the world cities."""
    own, position, city = {}, st.session_state.get(POSITION), viewer_place.zone_place(_zone(), gs.CITIES)
    if position:
        own[f"{gs.YOUR_LOCATION} ({gf.latlon_words(*position, 1)})"] = position
    if city and city[0] not in gs.CITIES:
        own[f"{city[0]} ({gs.ZONE_CITY})"] = city[1]
    return {**own, **{name: gs.CITIES[name] for name in sorted(gs.CITIES)}}


def _remember_place(constellation, who):
    """A place picked by hand stands for the rest of the session: your place for every constellation, the place to
    compare for this one."""
    city = st.session_state[f"geo_{who}_{constellation}"]
    if who == "you":
        st.session_state["geo_you_picked"] = city
        _go(constellation, city, *_cities()[city], key_place=city)   # Sky and ground goes there too
        st.session_state[f"geo_followed_{constellation}"] = city
    else:
        st.session_state[f"geo_vs_picked_{constellation}"] = city


def _your_place(constellation, cities):
    """(your place, why it is that one). The place the reader picked this session; else where the reader is: the
    browser's position, their time zone's city, or the constellation's default (ui/viewer_place.py). cities: _cities()."""
    picked = st.session_state.get("geo_you_picked")
    if picked in cities:
        return picked, gs.PLACE_SOURCES["picked"]
    source, at = viewer_place.choose(st.session_state.get(POSITION), _zone(), gs.CITIES, gs.default_places(constellation)[0])
    name = next(place for place, where in cities.items() if where == at)   # the place offered at that position
    return name, gs.PLACE_SOURCES[source].format(zone=_zone())


def _compare_place(constellation, you, by_name):
    """(the place to compare with, why it is that one). The place the reader picked for this constellation; else the
    listed city, other than your place, where this constellation alone gives the lowest position error now; else,
    when none of them has one, the constellation's default, saying whether the position is missing or only its error.
    by_name: {place: its gd.dop_rows row}."""
    picked = st.session_state.get(f"geo_vs_picked_{constellation}")
    if picked in by_name:
        return picked, gs.COMPARE_SOURCES["picked"]
    best = gd.best_place([by_name[name] for name in gs.CITIES if name != you])
    if best:
        return best, gs.COMPARE_SOURCES["best"].format(constellation=systems.full_name(constellation))
    default = next(name for name in reversed(gs.default_places(constellation)) if name != you)
    source = "no_error" if any(by_name[name]["PDOP"] is not None for name in gs.CITIES if name != you) else "none"
    return default, gs.COMPARE_SOURCES[source].format(constellation=systems.full_name(constellation))


def _places(constellation, satellites, now, mask, choice):
    """(your place, the place to compare, why your place, why the other, {place: row}): the two places and every
    offered place's position quality now, on the clock's five-minute steps, so it is worked out once and kept."""
    cities = _cities()
    when = now - timedelta(minutes=now.minute % gs.CITY_STEP_MINUTES)
    by_name = {row["place"]: row for row in _with_errors(
        constellation, _city_rows(satellites, tuple(cities.items()), when, mask), now, mask, choice, list(satellites))}
    you, why_you = _your_place(constellation, cities)
    vs, why_vs = _compare_place(constellation, you, by_name)
    return you, vs, why_you, why_vs, by_name


def _picker(constellation, who, label, place, why, spots):
    """A place picker, over the line that says why it stands at that place. spots: where the two go."""
    with spots[0]:
        st.session_state[f"geo_{who}_{constellation}"] = place   # the picker stands at the place in use
        reel(label, list(_cities()), key=f"geo_{who}_{constellation}", on_change=_remember_place, args=(constellation, who))
    spots[1].html(f'<p class="geo-why">{escape(why)}</p>')


def _spot(first, later, box=None):
    """A place on the page that is filled further on in the run (in `box`). The first time it shows `later` until then;
    on a run after that, what is shown stays until its successor is ready."""
    spot = box or st.container()
    if first:
        spot = spot.empty()
        spot.html(later)
    return spot


# cache_resource, as the trend: the satellites count by their element set; the clock is on five-minute steps.
@st.cache_resource(show_spinner=False, max_entries=16,
                   hash_funcs={EarthSatellite: lambda sat: (sat.name, sat.model.satnum, sat.epoch.tt)})
def _city_rows(satellites, cities, when, mask):
    """gd.dop_rows' place, PDOP and satellites in view for every city, all worked out together."""
    pdop, seen = coverage_data.day_grid(satellites, *zip(*(at for _, at in cities)), [when], mask)
    return [{"place": place, "lat": lat, "lon": lon, "seen": int(n), "PDOP": None if np.isnan(p) else float(p)}
            for (place, (lat, lon)), p, n in zip(cities, pdop[:, 0], seen[:, 0])]


def _read(constellation, place, lat, lon, now, mask, choice, names, live_fix=True, live_seen=None):
    """The daily position-error file's four cases at one place now (ui/uere_data.py at_place). "settings" in place of
    numbers when the page's elevation mask or satellites are not those the file was worked out for, "satellites" when the page counts other
    satellites than the file did (names: the page's, whose statuses and orbit data can be newer): it says so rather than
    show another set's metres. The multi-constellation cases stay, each saying when it was worked out: this
    constellation is one part of theirs."""
    step = us.UERE_WINDOW_MINUTES   # the window's start, so every run in those 15 minutes shares one kept copy
    payload = uere_data.window(constellation, now.date().isoformat(),
                               now.replace(minute=now.minute - now.minute % step, second=0, microsecond=0))
    read = {**uere_data.at_place(payload, place, lat, lon, now, live_fix, live_seen),
            "letter": us.CONSTELLATION_LETTER[constellation],
            "mask": payload.get("mask_deg", gs.ELEVATION_MASK_DEG)}
    if read["status"] == "ok" and (mask != read["mask"] or choice != gs.SATELLITE_CHOICES[0]):
        read = {**read, "status": "settings", "cases": {}}
    elif read["status"] == "ok" and (held := uere_data.counted(payload, data.SATELLITES[constellation])) is not None and held != set(names):
        # orbit data newer than the file's can set other satellites aside (graveyard orbits): only then
        differ = sorted(held ^ set(names))
        read = {**read, "status": "satellites", "cases": {kind: case for kind, case in read["cases"].items() if kind.startswith("multi")},
                "differ": ", ".join(differ[:3]) + (f" and {len(differ) - 3} more" if len(differ) > 3 else "")}
    return read


def _with_errors(constellation, rows, now, mask, choice, names):
    """gd.dop_rows rows with "metres": this constellation alone, single frequency, now, from the daily file; None and
    "error_note" (why) where it gives none."""
    out = []
    for row in rows:
        read = _read(constellation, row["place"], row["lat"], row["lon"], now, mask, choice, names, row["PDOP"] is not None,
                     row["seen"])
        out.append({**row, "metres": read["cases"].get("own_single", {}).get("metres"),   # none without a position now
                    "error_note": gf.error_note(read, row), "no_position": gf.window_gap(read, row),
                    "read_km": read.get("km") or 0})
    return out


def _cases(constellation, places, now, mask, choice, live, names):
    """{place: the four position-error cases}, read from the daily file (ui/uere_data.py): this constellation alone
    and with every other one's in-service satellites (multi-constellation), each on single frequency and on dual
    frequency (only satellites the IGS stations tracked on two civil bands). places: {place: (lat, lon)}; live:
    {place: its gd.dop_rows row now (no metres for this constellation alone where it has no position)}."""
    out = {}
    for place, (lat, lon) in places.items():
        read = _read(constellation, place, lat, lon, now, mask, choice, names, live[place]["PDOP"] is not None,
                     live[place]["seen"])
        signals_day = _day_words((read.get("sources") or {}).get("signals_day")) or "the latest day"
        everyone = ", ".join(us.LETTER_NAMES[x] for x in (read.get("models") or {})) or "every constellation"
        counted = read["cases"].get("own_single", {}).get("used", 0)
        out[place] = []
        for kind, *_ in gs.CASE_ROW_LABELS:
            multi = kind.startswith("multi")
            out[place].append({"kind": kind, **read["cases"].get(kind, {}), "read": read, "day": signals_day,
                               "counted": read["cases"].get("multi_single" if multi else "own_single", {}).get(
                                   "used", counted),
                               "constellations": everyone if multi else systems.full_name(constellation),
                               "missing": ", ".join(read.get("missing") or []) if multi else ""})
    return out


def _stands(name):
    """Where a constellation's places stand in Compare: under everything drawn above them. The browser keeps what a place
    on the page held until something new comes, so one that moves up would stand over the numbers of the one it replaces."""
    names = list(chosen)
    return st.session_state["compare"], *names[:names.index(name) + 1]


def _position_quality(constellation, satellites, now, mask, choice, more):
    """The two places and the map, their layout first and each number in it as it is worked out; then what stands under
    them. A run after the first leaves what is shown in place until the new is ready, as Home does."""
    full, started = systems.full_name(constellation), time.monotonic()
    first = _stands(constellation) not in st.session_state["geo_shown"]
    surfaces.show(gf.too_few_line(full, list(satellites), choice, more))
    cities = _cities()
    you, why_you = _your_place(constellation, cities)
    picked = st.session_state.get(f"geo_vs_picked_{constellation}")
    likely = picked if picked in cities else next(name for name in reversed(gs.default_places(constellation)) if name != you)
    left, right = st.columns(2)
    with left:
        _picker(constellation, "you", gs.YOU_LABEL, you, why_you, (st.container(), st.container()))
    with right:
        other = (_spot(first, gf.waiting_picker(gs.COMPARE_LABEL)),
                 _spot(first, f'<p class="geo-why">{gf.later(gs.COMPARE_SOURCES["best"].format(constellation=full))}</p>'))
    cards = _spot(first, first and gf.waiting_cards((you, cities[you], True), (likely, cities[likely], likely == picked), full))
    contact.data_wanted("position", constellation)
    surfaces.show(gf.quality_legend_html())
    chart = _spot(first, gf.WAITING_MAP, st.container(key="geo_qmap_" + re.sub(r"\W", "_", constellation)))   # its own: Compare draws one per constellation

    you, vs, why_you, why_vs, by_name = _places(constellation, satellites, now, mask, choice)
    _picker(constellation, "vs", gs.COMPARE_LABEL, vs, why_vs, other)
    here, there = ((by_name[place]["lat"], by_name[place]["lon"]) for place in (you, vs))
    x_range, y_range = gf.map_ranges(list(gs.PLACES[constellation].values()), [here, there])
    rows = [row for name, row in by_name.items() if name in (you, vs)   # the map's cities: those inside it
            or (x_range[0] <= row["lon"] <= x_range[1] and y_range[0] <= row["lat"] <= y_range[1])]
    cases = _cases(constellation, {you: here, vs: there}, now, mask, choice, {place: by_name[place] for place in (you, vs)},
                   list(satellites))
    waited = first and time.monotonic() - started > count_up.SEEN_WAIT
    cards.html(gf.place_cards(by_name[you], by_name[vs], cases, full, waited))
    chart.plotly_chart(gf.quality_map(rows, by_name[you], by_name[vs], (x_range, y_range)), key=f"geo_plot_map_{constellation}", **CHART)
    st.session_state["geo_shown"] = {*st.session_state["geo_shown"], _stands(constellation)}
    key_rows = gd.dop_rows(satellites, gs.PLACES[constellation], now, mask)
    reveal.section(f"geo_dop_{constellation}", "Every DOP value at the key places",
                   f"{reveal.count(len(key_rows), 'place')} · {gf.dop_summary(key_rows)}", gf.dop_grid(key_rows))
    if all(row["GDOP"] is None for row in key_rows):
        surfaces.show(surfaces.notice("Fewer than 4 of these satellites are in view at every place, so no position "
                                      "can be worked out.", "bad"))
    _heading(f"Over the last 24 hours at {escape(you)}")
    end = now - timedelta(minutes=now.minute % gs.TREND_STEP_MINUTES)   # on the trend's own steps, so it can be kept
    summary, figure = _trend(satellites, *here, end, mask, you)
    surfaces.show(summary + gf.band_key())
    st.plotly_chart(figure, key=f"geo_plot_dop_{constellation}", **CHART)


# cache_resource, as Station-keeping's timeline: never changed after they are made. A satellite counts by its element set.
@st.cache_resource(show_spinner=False, max_entries=16,
                   hash_funcs={EarthSatellite: lambda sat: (sat.name, sat.model.satnum, sat.epoch.tt)})
def _trend(satellites, lat, lon, end, mask, place):
    """The trend's summary and chart, made once per step (15 minutes): about 3 seconds on a tenth of a CPU, less on
    the server's e2-micro."""
    series = gd.dop_series(satellites, lat, lon, end, mask)
    return gf.gdop_summary(series), gf.dop_trend(series, place)


def _choices(constellation):
    """The places the sky can be shown for by name: the reader's own position and the world cities, then the
    constellation's key places."""
    return {**_cities(), **gs.PLACES[constellation]}


def _where(constellation, you):
    """The place the sky is shown for: (name, latitude, longitude). Your place, moving with it (the browser's answer
    can come after the first draw), until the reader picks another here."""
    choices = _choices(constellation)
    state, key, followed = st.session_state, f"geo_where_{constellation}", f"geo_followed_{constellation}"
    if key not in state or state[key][0] == state.get(followed) != you:
        _go(constellation, you, *choices[you], key_place=you)
        state[followed] = you
    name, lat, lon = state[key]
    # the two inputs show the place; Streamlit forgets them while another section is shown, so they are put back
    st.session_state.setdefault(f"geo_pick_{constellation}", name if name in choices else None)
    st.session_state.setdefault(f"geo_coords_{constellation}", f"{lat:g}, {lon:g}")
    return name, lat, lon


def _go(constellation, name, lat, lon, key_place=None):
    """Show the sky above another place; the key place list and the typed coordinates follow it."""
    st.session_state[f"geo_where_{constellation}"] = (name, lat, lon)
    st.session_state[f"geo_pick_{constellation}"] = key_place
    st.session_state[f"geo_coords_{constellation}"] = f"{lat:g}, {lon:g}"
    st.session_state.pop(f"geo_error_{constellation}", None)


def _picked(constellation):
    name = st.session_state[f"geo_pick_{constellation}"]
    if name:
        _go(constellation, name, *_choices(constellation)[name], key_place=name)


def _typed(constellation):
    try:
        lat, lon = gd.parse_place(st.session_state[f"geo_coords_{constellation}"])
    except ValueError as error:
        st.session_state[f"geo_error_{constellation}"] = str(error)
        return
    _go(constellation, gf.latlon_words(lat, lon), lat, lon)


def _clicked(constellation):
    points = st.session_state[f"geo_map_{constellation}"]["selection"]["points"]
    if not points:
        return
    point = points[0]
    _go_to(constellation, *gd.clicked_place(point))


def _go_to(constellation, lat, lon):
    """Show the sky above a point, under its name when it is a place the pickers offer."""
    key_place = next((p for p, at in _choices(constellation).items() if at == (lat, lon)), None)
    _go(constellation, key_place or gf.latlon_words(lat, lon), lat, lon, key_place)


def _arrive(jump):
    """A moment asked for on Overview (ui/shell.py open_sky): Sky and ground opens at its place and time, with the
    satellites and the elevation mask its graph was worked out with."""
    name = jump["name"]
    st.session_state.update({"geo_section": "Sky and ground", "geo_satellites": gs.SATELLITE_CHOICES[0],
                             "geo_mask": gs.ELEVATION_MASK_DEG, "geo_mask_note": "", f"geo_at_{name}": (jump["when"], jump["lat"], jump["lon"])})
    _go_to(name, jump["lat"], jump["lon"])


def _graph_satellites(constellation, result, satellites, types, choice):
    """(satellites, types, what to say of them) for a moment asked for on Overview's graph, which counts both BeiDou
    parts as one constellation: the other part's come in too. Every other constellation's are the page's own."""
    if constellation not in ns.GEO_BEIDOU or choice != gs.SATELLITE_CHOICES[0]:
        return satellites, types, []
    try:
        other = data.load(next(part for part in ns.GEO_BEIDOU if part != constellation))
    except ValueError:   # no orbit data for the other part
        return satellites, types, [gs.ONE_BEIDOU.format(part=constellation)]
    return (coverage_data.counted_set(constellation, result, other=other)[2],
            {**gd.orbit_types(other["health"], other["history"]), **types}, [gs.BOTH_BEIDOU])


def _place_controls(constellation):
    """A city or key place, or a latitude and longitude typed in. The map takes clicks as well."""
    pick, typed = st.columns([1, 1])   # top: the wheel opens downward without moving the other input
    with pick:
        reel("City or key place", list(_choices(constellation)), key=f"geo_pick_{constellation}",
               placeholder="Choose a city or key place", on_change=_picked, args=(constellation,))
    with typed:
        st.text_input("Or a latitude, longitude", key=f"geo_coords_{constellation}", placeholder=gs.PLACE_EXAMPLE,
                      help=gs.PLACE_HELP, on_change=_typed, args=(constellation,))
    error = st.session_state.get(f"geo_error_{constellation}")
    if error:
        surfaces.show(surfaces.notice(error, "bad", inline=True))


def _sky_and_ground(constellation, satellites, own, types, now, mask, window, result, choice):
    """The map and the sky above the chosen place side by side (one under the other on a phone), in view by plane over
    the day either side of now, with each satellite's passes under it, then plane spacing. When no satellite rises or
    sets there in those two days (a regional constellation seen from inside its service area), one line says so and
    no picture is drawn. A medium-orbit constellation's map draws each satellite's last few hours, not a day of
    tangled tracks; names show on hover once there are many."""
    you, vs, _, _, by_name = _places(constellation, satellites, now, mask, choice)
    name, lat, lon = _where(constellation, you)
    _place_controls(constellation)
    zone = shell.viewer_zone()
    by_plane = judged_by_plane(constellation)
    asked, *graphed = st.session_state.get(f"geo_at_{constellation}") or (None,)   # a moment asked for on Overview; else now
    when = asked or now
    above, above_types, counted = (_graph_satellites(constellation, result, satellites, types, choice) if asked
                                   else (satellites, types, []))
    _heading(f"The sky above {escape(name)}" + (f" at {escape(gf.clock_words(asked, zone))}" if asked else ""))
    here = gd.dop_rows(above, {name: (lat, lon)}, when, mask)[0]
    if asked:
        st.button(gs.BACK_TO_NOW, key=f"geo_now_{constellation}", on_click=st.session_state.pop, args=(f"geo_at_{constellation}", None))
    else:
        here = _with_errors(constellation, [here], now, mask, choice, list(satellites))[0]
    at = gf.latlon_words(lat, lon)
    said = [gf.place_line(here, now=not asked), *([f"{at}."] if name != at else [gs.GRAPH_PLACE] if graphed == [lat, lon] else []),
            *counted]
    surfaces.show(f'<p class="geo-say">{" ".join(said)}</p>')
    ground, sky = st.columns([3, 2])
    with ground:
        drawn = {n: satellites[n] for n in own if n in satellites}
        tracks, now_at = (gd.ground_tracks(drawn, when, gs.TRACK_WINDOWS[1], hours=gs.TAIL_HOURS) if by_plane
                          else gd.ground_tracks(drawn, when, window))
        marked = [(gs.city_short(place), by_name[place]["lat"], by_name[place]["lon"]) for place in (you, vs)]
        figure = gf.ground_map(tracks, now_at, types, {} if by_plane else gs.PLACES[constellation], (name, lat, lon),
                               marked, labels=len(tracks) <= gs.LABEL_MAX, over="Then over" if asked else "Now over")
        card = "geo_gmap_" + re.sub(r"\W", "_", constellation)   # the map's card, as tall as its degrees make it
        with st.container(key=card):
            surfaces.show(gf.ground_map_key(list(tracks), types, places=not by_plane) + gf.map_shape_style(figure, card))
            st.plotly_chart(figure, key=f"geo_map_{constellation}", on_select=lambda: _clicked(constellation),
                            selection_mode="points", **MAP_CHART)
    with sky:
        sky_view(gd.sky_frames(above, lat, lon, when, mask), gd.sky_paths(above, lat, lon, when), above_types, mask, zone)
    rows = gd.view_windows(satellites, lat, lon, now, mask, hours=gs.SHARE_HOURS, before_hours=gs.SHARE_HOURS)

    def in_view():   # the section's body: the bands per plane first, each satellite's passes under them, one time axis
        groups = gf.by_orbit(list(satellites), types)
        times, shares = gd.share_in_view(satellites, groups, lat, lon, now, mask)
        st.plotly_chart(gf.share_bands(times, shares, now, zone), key=f"geo_plot_share_{constellation}", **CHART)
        st.plotly_chart(gf.view_timeline(rows, types, now, zone, hours=gs.SHARE_HOURS, before_hours=gs.SHARE_HOURS),
                        key=f"geo_plot_view_{constellation}", **CHART)

    if gf.nothing_rises_or_sets(rows):   # the fact in one line, and no picture of full bars
        surfaces.show(surfaces.notice(*gf.steady_view_line(systems.full_name(constellation), rows, mask, name, choice), inline=True))
    else:
        reveal.section(f"geo_view_{constellation}", f"When each satellite is in view above {name}",
                       gf.next_summary(rows, now, zone), in_view, open=True)
    _heading("Plane spacing")
    _spacing(constellation, satellites, result, choice)


def _trends(constellation, result, names, types, now, ahead=None):
    window_days = st.session_state["window_shown"]
    params = _params(constellation)
    since = pd.Timestamp((now - timedelta(days=window_days)).date())
    history = result["history"]
    history = history[history["satellite"].isin(names) & (history["EPOCH"] >= since)]
    measures = gs.MEO_TRENDS if judged_by_plane(constellation) else gs.TRENDS
    series = {column: history[["satellite", "EPOCH", column]].dropna() for column, *_ in measures if column in history}
    if measures is gs.TRENDS:
        series["central_lon"] = gd.central_longitudes(result["history"], names, since)
    end = pd.Timestamp(now).tz_localize(None)
    order = [n for _, group in gf.by_orbit(names, types) for n in group]
    for name in order:   # every card full width and as tall as the next: the graph takes most of it
        orbit = types.get(name, gs.OTHER_ORBIT)
        bands = gd.targets(constellation, name, types.get(name), params)
        line = gf.trend_line(series, name, bands, window_days, measures) or "No orbit readings in this window."
        key = tooltip.tip_html("What you are looking at", gf.trends_key(series, name, bands, measures), pill=True, key=name)
        slug = re.sub(r"\W", "_", name)
        with st.container(key=f"geo_card_{constellation}_{slug}"):
            surfaces.show(f'<div class="geo-card-head"><b>{escape(name)}</b> <span class="muted">'
                          f'{escape(gs.ORBIT_WORDS.get(orbit, orbit))}</span>{key}</div>'
                          f'<p class="geo-say">{escape(line)}</p>'
                          + (next_step.line_html(ahead[name]) if ahead and name in ahead else ""))
            st.plotly_chart(gf.satellite_trends(series, name, bands, since, end, measures), key=f"geo_plot_trend_{constellation}_{slug}", **CHART)


def _spacing(constellation, satellites, result, choice):
    if judged_by_plane(constellation):
        rows = gd.plane_rows(constellation, result["rows"])
        if (every := sum(row["count"] for row in rows)) != len(satellites) and choice == gs.SATELLITE_CHOICES[0]:
            surfaces.show(f'<p class="small">{gs.PLANES_COUNT_ALL.format(every=every, counted=len(satellites))}</p>')
        for row in rows:
            surfaces.show(gf.plane_card(row))
        return
    groups = analyze_raan_spacing(satellites)
    if not groups:
        surfaces.show(surfaces.notice("No inclined orbits here share a ground track, so there is no spacing to check.",
                                      "idle", inline=True))
    for i, group in enumerate(groups):
        card, wheel = st.columns([3, 2], vertical_alignment="center")
        with card:
            surfaces.show(gf.spacing_card(group))
            reveal.section(f"geo_spacing_{constellation}_{i}", "Each satellite's node", gf.spacing_title(group),
                           gf.spacing_table(group), open=True)
        with wheel:
            st.plotly_chart(gf.spacing_wheel(group), key=f"geo_plot_wheel_{constellation}_{i}", **CHART)


def _next_step(name, result):
    """{satellite: geometry line} for the trend cards (the constellation's outlook is drawn on Overview and
    Station-keeping, not repeated here). The look ahead is extra: when it fails the page stands without it."""
    try:
        return next_step_data.geometry_lines(name, result, st.session_state["params"])
    except Exception as error:
        surfaces.notice(f"Next steps could not be worked out: {type(error).__name__}: {error}", "warn")
        return {}


def constellation(name, picks, section, choice, mask, window, now, in_service):
    """One constellation's part of the page. `picks` limits the satellite-by-satellite pictures (None: all)."""
    if name not in gs.PLACES:   # every system on the chips has places (its own country's); a new one may not
        regional = ", ".join(list(gs.PLACES)[:-1]) + " and " + list(gs.PLACES)[-1]
        surfaces.show(surfaces.notice(f"Geometry covers {regional} only, not yet {name}.", "idle", inline=True))
        return
    result = data.load(name, st.session_state["params"])
    every = list(dict.fromkeys(result["history"]["satellite"]))
    counted = gd.chosen_satellites(every, [*result["set_aside"], *result.get("moving", {})], choice, in_service)
    left_out = [n for n in every if n not in counted]
    if left_out:
        surfaces.show(surfaces.notice(f"Left out, not known to be in service: {', '.join(left_out)}", "idle"))
    if no_data := [n for n, norad in data.SATELLITES[name].items() if norad is not None and n not in every]:
        surfaces.show(surfaces.notice(f"No orbit data, so not drawn: {', '.join(no_data)}", "warn"))
    satellites = gd.satellites_from_history(result["history"], counted)
    types = gd.orbit_types(result["health"], result["history"])
    own = [n for n in counted if picks is None or n in picks]
    if section == "Position quality":
        _position_quality(name, satellites, now, mask, choice, bool(left_out))
    elif section == "Sky and ground":
        _sky_and_ground(name, satellites, own, types, now, mask, window, result, choice)
    else:
        _trends(name, result, own, types, now, _next_step(name, result))


def _mask_in_range():
    """A mask past the range is brought to its nearest end, and the page says so: given its limits, the number input
    kept what was typed while the page answered for the mask before it."""
    typed, (low, high) = st.session_state["geo_mask"], gs.ELEVATION_MASK_RANGE
    used = st.session_state["geo_mask"] = min(max(typed, low), high)
    st.session_state["geo_mask_note"] = "" if used == typed else gs.ELEVATION_MASK_OUTSIDE.format(
        low=low, high=high, typed=f"{typed:,}".replace("-", "−"), used=used)


st.html(f"<style>{CSS.read_text(encoding='utf-8')}</style>")
with st.container(key="geo_ask"):   # no room on the page (ui/geometry.css): the frame draws nothing
    browser_position()   # asked once a session; its answer, when it comes, draws the page again
    count_up.watch()   # before the first figure comes
chosen = chosen_constellations()
if not chosen:
    surfaces.show('<p class="small">Pick satellites on the Overview to compare.</p>')
    raise shell.PageEnd

if jump := st.session_state.pop(GEOMETRY_JUMP, None):
    _arrive(jump)
section = shell.segment("geo_section", gs.SECTIONS, label="Section")
# the constellations whose places are on the page now, and where: another one, or another section, starts with its outline
st.session_state["geo_shown"] = {place for place in map(_stands, chosen) if section == gs.SECTIONS[0]} & st.session_state.get("geo_shown", set())
now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
reading = almanac_snapshot.read_for_page()
choice, mask, window = gs.SATELLITE_CHOICES[0], gs.ELEVATION_MASK_DEG, gs.TRACK_WINDOWS[0]
left, middle, right = st.columns([2, 2, 1], vertical_alignment="bottom")
if reading["snapshot"] is None:   # which satellites to count is then not known: every one of them is not the answer
    surfaces.show(f'<p class="small">{gs.NO_STATUS}</p>')
    raise shell.PageEnd
in_service_by = {c: almanac_status.in_service_names(c, reading) for c in chosen}
if any(n not in in_service_by[c] for c in chosen for n in data.SATELLITES[c]):
    with left:
        choice = shell.segment("geo_satellites", gs.SATELLITE_CHOICES, label="Satellites")
# a medium-orbit constellation's map draws the last few hours only, so the window is offered for the others
if section == "Sky and ground" and not all(judged_by_plane(name) for name in chosen):
    with middle:
        window = shell.segment("geo_track_window", gs.TRACK_WINDOWS, label="Window")
if section in ("Position quality", "Sky and ground"):
    with right:
        if "geo_mask" not in st.session_state:   # the first visit, or back from a section that has no mask
            st.session_state.update({"geo_mask": gs.ELEVATION_MASK_DEG, "geo_mask_note": ""})
        mask = st.number_input("Elevation mask (degrees)", step=1, key="geo_mask", help=gs.ELEVATION_MASK_HELP,
                               on_change=_mask_in_range)
    if note := st.session_state.get("geo_mask_note"):
        surfaces.show(surfaces.notice(note, "warn", inline=True))
if st.session_state["compare"] and section in WHOLE_CONSTELLATION and any(name in gs.PLACES for name in chosen):
    surfaces.show(f'<div class="facts"><span>{ALL_SATELLITES_NOTE}</span></div>')
try:
    for name, picks in chosen.items():
        if st.session_state["compare"]:
            _heading(escape(systems.full_name(name)))
        constellation(name, picks, section, choice, mask, window, now, in_service_by.get(name))
except ValueError as error:
    surfaces.show(surfaces.notice(str(error), "warn", inline=True))
reveal.footer(gs.HELP_KEY, gs.HELP_SUMMARY, geometry_help.body())
reveal.links()   # the foot of a position-error card opens the help at what the errors and tags mean
