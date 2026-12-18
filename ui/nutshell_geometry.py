"""Overview's Geometry card: where the constellation alone gave a position over the last day.

A place is served when a GNSS receiver there sees enough of the constellation's satellites above the elevation mask
with PDOP low enough (ui/nutshell_settings.py "Geometry"). The headline is the share of the service area served,
averaged over the day, each grid point weighted by cos(latitude) for the area it stands for. The satellites are the
Geometry page's (ui/geometry_data.py chosen_satellites and satellites_from_history); the what-if counts those whose
operating status is not in service. BeiDou's two parts are one constellation to a receiver, so they are counted together.
"""
import json
import math
import re
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

import numpy as np
import streamlit as st
from skyfield.api import load, wgs84
from skyfield.framelib import itrs

from almanac import snapshot as almanac_snapshot
from ui import almanac_status, data, nutshell, palette, time_range
from ui import geometry_data as gd
from ui import geometry_settings as gs
from ui import nutshell_settings as ns

LAND = Path(__file__).with_name("figures") / "land.json"   # Natural Earth 110 m coastlines, as ui/figures uses them
EARTH_KM = 6371.0
WIDTH = 440   # the map's viewBox width: narrow enough that its words stay readable on a 375 px phone
_ts = load.timescale()
_TONES = {"ok": palette.OK, "warn": palette.WARN, "bad": palette.BAD}
_COMPASS = re.compile(r"^((North|South|East|West)ernmost|Capital) ")


def tone(share):
    return "ok" if share >= ns.GEO_BANDS["ok"] else "warn" if share >= ns.GEO_BANDS["warn"] else "bad"


def pct(share):
    """A share as a percentage that never rounds a little to none or nearly all to all."""
    value = 100 * share
    if 99 < value < 100:
        return f"{math.floor(value * 10) / 10:g}%"
    if 0 < value < 1:
        return f"{math.ceil(value * 10) / 10:g}%"
    return f"{round(value)}%"


def area_share(lats, day_shares):
    """Σ cos(lat)·served / Σ cos(lat): the area's share served, each point counting for the area it stands for."""
    weights = np.cos(np.radians(np.asarray(lats, float)))
    return float((weights * np.asarray(day_shares, float)).sum() / weights.sum())


def km_between(lat1, lon1, lat2, lon2):
    """Great-circle distance in km (haversine); takes arrays."""
    p1, p2, dl = np.radians(lat1), np.radians(lat2), np.radians(np.asarray(lon2) - np.asarray(lon1))
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * EARTH_KM * np.arcsin(np.sqrt(a))


def area_places(name):
    """The dashboard's places in a regional constellation's country: its key places and the cities there."""
    country, _ = ns.GEO_AREAS[name]
    return [*gs.PLACES[name].values(), *(p for city, p in gs.CITIES.items() if city.endswith(f", {country}"))]


def in_area(name, lats, lons):
    """True where a point lies in a regional constellation's service area: within its reach of a place in the country."""
    _, reach = ns.GEO_AREAS[name]
    lats, lons = np.asarray(lats, float), np.asarray(lons, float)
    inside = np.zeros(lats.shape, bool)
    for lat, lon in area_places(name):
        inside |= km_between(lats, lons, lat, lon) <= reach
    return inside


def cells(name):
    """(lats, lons) of the grid cells' centres the share is counted over: the service area, or the world."""
    step = ns.GEO_GRID_DEG["regional" if name in ns.GEO_AREAS else "global"]
    lats, lons = np.meshgrid(np.arange(-90 + step / 2, 90, step), np.arange(-180 + step / 2, 180, step), indexing="ij")
    lats, lons = lats.ravel(), lons.ravel()
    if name not in ns.GEO_AREAS:
        return lats, lons
    inside = in_area(name, lats, lons)
    return lats[inside], lons[inside]


def served(sat_km, lats, lons, mask_deg):
    """True where a receiver at each point gets a position from these satellites at one moment: GEO_MIN_SATS or more
    above the mask, and PDOP at most GEO_MAX_PDOP. sat_km: (satellites, 3) Earth-fixed positions in km.

    The maths of analysis/dop_calculations.py calculate_dop_for_location (a row of east, north, up and 1 per satellite
    in view; PDOP from the trace of (AᵀA)⁻¹), batched over the points: one call there per point and step costs about
    1.5 ms, near a minute for the world's 648 points over a day. tests/test_nutshell_geometry.py checks the two agree."""
    lats, lons = np.asarray(lats, float), np.asarray(lons, float)
    phi, lam = np.radians(lats), np.radians(lons)
    axes = (np.stack([-np.sin(lam), np.cos(lam), np.zeros_like(lam)], -1),                            # east
            np.stack([-np.sin(phi) * np.cos(lam), -np.sin(phi) * np.sin(lam), np.cos(phi)], -1),      # north
            np.stack([np.cos(phi) * np.cos(lam), np.cos(phi) * np.sin(lam), np.sin(phi)], -1))        # up
    here = wgs84.latlon(lats, lons).itrs_xyz.km.T.reshape(-1, 3)
    sight = np.asarray(sat_km, float)[None] - here[:, None]
    sight /= np.linalg.norm(sight, axis=-1, keepdims=True)
    enu = np.stack([np.einsum("psk,pk->ps", sight, axis) for axis in axes], -1)
    seen = enu[..., 2] > np.sin(np.radians(mask_deg))
    rows = np.concatenate([enu, np.ones(seen.shape + (1,))], -1) * seen[..., None]   # a satellite out of view adds nothing
    normal = np.einsum("psi,psj->pij", rows, rows)
    ok = (seen.sum(1) >= ns.GEO_MIN_SATS) & (np.abs(np.linalg.det(normal)) > 1e-10)   # dop_calculations' singular test
    out = np.zeros(len(lats), bool)
    if ok.any():
        cov = np.linalg.inv(normal[ok])
        out[ok] = np.sqrt(np.trace(cov[:, :3, :3], axis1=1, axis2=2)) <= ns.GEO_MAX_PDOP
    return out


def step_times(end):
    """The moments counted: every GEO_STEP_MINUTES over the GEO_HOURS up to `end`, oldest first."""
    count = ns.GEO_HOURS * 60 // ns.GEO_STEP_MINUTES
    return [end - timedelta(minutes=ns.GEO_STEP_MINUTES * i) for i in range(count, -1, -1)]


# ponytail: a 5° (regional) or 10° (world) grid every 30 minutes; a finer grid costs the square in time and memory.
@st.cache_data(ttl=3600, show_spinner=False, max_entries=16)
def day_shares(key, _satellites, lats, lons, end, mask_deg):
    """Each point's share of the day served. `key` names the element sets, so new ones are counted afresh."""
    if len(_satellites) < ns.GEO_MIN_SATS:
        return np.zeros(len(lats))
    times = step_times(end)
    at = _ts.from_datetimes(times)
    positions = np.stack([sat.at(at).frame_xyz(itrs).km for sat in _satellites.values()])   # (satellites, 3, times)
    hits = sum(served(positions[:, :, i], lats, lons, mask_deg).astype(float) for i in range(len(times)))
    return hits / len(times)


def _key(satellites):
    return tuple(sorted((name, float(sat.epoch.tt)) for name, sat in satellites.items()))


def counted(result, constellation, reading=None):
    """(in service, marked): the Geometry page's in-service satellites, and those left out only as not in service."""
    reading = almanac_snapshot.read_for_page() if reading is None else reading
    every = list(dict.fromkeys(result["history"]["satellite"]))
    skipped = [*result["set_aside"], *result.get("moving", {})]
    names = almanac_status.in_service_names(constellation, reading)
    in_service = gd.chosen_satellites(every, skipped, "In service", names)
    marked = [n for n in gd.chosen_satellites(every, skipped, "All") if n not in in_service and n not in skipped]
    return in_service, marked


def others_in_service(constellation, reading, load):
    """({part: {name: EarthSatellite}}, [what has no orbit data]): every other part's in-service satellites (counted),
    for the Geometry page's multi-constellation cases. load(part) is ui/data.py's load for that part. What has no orbit
    data is named, never dropped unsaid: a part whose load fails, and a satellite in service by the Almanac (every
    tracked one when it was not read), not set aside, yet without an element set."""
    out, missing = {}, []
    for part in data.SATELLITES:
        if part == constellation:
            continue
        try:
            result = load(part)
        except ValueError:
            missing.append(part)
            continue
        in_service, _ = counted(result, part, reading)
        found = gd.satellites_from_history(result["history"], in_service)
        names, skipped = almanac_status.in_service_names(part, reading), {*result["set_aside"], *result.get("moving", {})}
        missing += [name for name, norad in data.SATELLITES[part].items() if norad is not None and name not in found
                    and name not in skipped and (names is None or name in names)]
        if found:
            out[part] = found
    return out, missing


def scenarios(name, result):
    """[(button label, name in words, {satellite: EarthSatellite})], the first the one the card is about."""
    parts = {name: result}
    if name in ns.GEO_BEIDOU:   # its other part, as Overview's own line loads it (a cached ui/data.py load)
        other = next(p for p in ns.GEO_BEIDOU if p != name)
        parts[other] = data.load(other, st.session_state.get("window_days", time_range.DEFAULT_DAYS), None)
    base, extra, alone = {}, {}, {}
    reading = almanac_snapshot.read_for_page()
    for part, res in parts.items():
        in_service, marked = counted(res, part, reading)
        alone[part] = gd.satellites_from_history(res["history"], in_service)
        base.update(alone[part])
        extra.update(gd.satellites_from_history(res["history"], marked))
    words = ns.GEO_BEIDOU_NAME if name in ns.GEO_BEIDOU else name
    counted_words = ns.GEO_IN_SERVICE if reading["snapshot"] is not None else ns.GEO_STATUS_NOT_READ
    first = ns.GEO_BEIDOU_ALL if name in ns.GEO_BEIDOU else counted_words.format(names=", ".join(base))
    out = [(first, words, base)]
    if extra:
        out.append((ns.GEO_WHAT_IF.format(names=", ".join(extra), n=len(base) + len(extra)), words, {**base, **extra}))
    if name in ns.GEO_BEIDOU:
        out += [(ns.GEO_BEIDOU[part], ns.GEO_BEIDOU_PARTS[part], alone[part]) for part in ns.GEO_BEIDOU]
    return out


def title(name_words, share, regional):
    area = ns.GEO_AREA_IN_TITLE["regional" if regional else "global"]
    if share <= 0:
        return ns.GEO_TITLE["none"].format(name=name_words, area=area)
    if share >= 1:
        return ns.GEO_TITLE["all"].format(name=name_words, area=area)
    return ns.GEO_TITLE["some"].format(name=name_words, area=area, pct=pct(share))


def short_name(place):
    """"Northernmost (Siachen Glacier)" -> "Siachen Glacier"; "Urumqi (Xinjiang)" -> "Urumqi"; "Tokyo, Japan" -> "Tokyo"."""
    inner = place[place.find("(") + 1:place.rfind(")")] if _COMPASS.match(place) else place.split(" (")[0]
    return inner.split(" - ")[-1].split(", ")[0]


def _frame(lats, lons, others, step):
    """(west, east, south, north) of the map: the cells and the cities around them, or the world."""
    if step == ns.GEO_GRID_DEG["global"]:
        return -180, 180, -90, 90
    la = [*lats, *(p[0] for p in others)]
    lo = [*lons, *(p[1] for p in others)]
    snap = lambda v, up: (math.ceil if up else math.floor)(v / step) * step
    return (snap(min(lo) - step / 2, False), snap(max(lo) + step / 2, True),
            snap(min(la) - step / 2, False), snap(max(la) + step / 2, True))


def _label(x, y, text, taken, size=12):
    """Words that read over the colours: a halo in the well's colour drawn under the letters. Set right of its point,
    else left, above or below, the first that stays on the map and clear of the dots and labels in `taken` (boxes)."""
    wide = 0.58 * size * len(text)   # ponytail: an average letter width; a long name may still touch a neighbour
    spots = [(x + 7, y + 4, "start", x + 7), (x - 7, y + 4, "end", x - 7 - wide),
             (x, y - 9, "middle", x - wide / 2), (x, y + 17, "middle", x - wide / 2)]
    boxes = [(x0, x0 + wide, ty - size + 2, ty + 2) for _, ty, _, x0 in spots]   # cap height to baseline
    clear = lambda b: 0 <= b[0] and b[1] <= WIDTH and not any(b[0] < t[1] and t[0] < b[1] and b[2] < t[3] and t[2] < b[3]
                                                              for t in taken)
    pick = next((i for i, b in enumerate(boxes) if clear(b)), 0)
    taken.append(boxes[pick])
    tx, ty, anchor, _ = spots[pick]
    return nutshell.el("text", {"x": f"{tx:.1f}", "y": f"{ty:.1f}", "font_size": size, "fill": palette.INK,
                                "stroke": palette.WELL, "stroke_width": 3, "paint_order": "stroke",
                                "stroke_linejoin": "round", "text_anchor": anchor}, text)


def _land(west, east, south, north, x, y, k):
    """The coastlines over the frame, faint, so the grid reads as a map. On the world map (about 1 px a degree) points
    are whole pixels and islands under 3° across are left out, to keep the picture light."""
    rings = json.loads(LAND.read_text(encoding="utf-8"))["rings"]
    places, smallest = (0, 3) if k < 2 else (1, 0)
    paths = []
    for ring in rings:
        pts = list(zip(ring[0::2], ring[1::2]))
        lons, lats = ring[0::2], ring[1::2]
        if max(max(lons) - min(lons), max(lats) - min(lats)) < smallest:
            continue
        if not any(west - 5 <= lo <= east + 5 and south - 5 <= la <= north + 5 for lo, la in pts):
            continue
        paths.append("M" + "L".join(f"{x(lo):.{places}f} {y(la):.{places}f}" for lo, la in pts) + "Z")
    return nutshell.el("path", {"d": "".join(paths), "fill": "none", "stroke": palette.INK, "stroke_opacity": 0.45,
                                "stroke_width": 0.7, "clip_path": "url(#frame)"})


def map_svg(name, lats, lons, shares, outside, label):
    """The area as a grid, each cell coloured by its share of the day served; key places labelled; cities outside the
    area as rings with their own share. outside: [(city, lat, lon, share)]."""
    step = ns.GEO_GRID_DEG["regional" if name in ns.GEO_AREAS else "global"]
    west, east, south, north = _frame(lats, lons, [(la, lo) for _, la, lo, _ in outside], step)
    k = WIDTH / (east - west)
    height = (north - south) * k
    x, y = (lambda lon: (lon - west) * k), (lambda lat: (north - lat) * k)
    body = [f'<defs><clipPath id="frame">{nutshell.el("rect", {"width": WIDTH, "height": f"{height:.1f}"})}</clipPath></defs>']
    # Neighbouring cells of one colour in a row are one strip, and the grid's lines are drawn over them: the world's
    # 648 cells as a shape each would make the picture ten times heavier.
    strips = {}
    for la, lo, s in sorted(zip(lats, lons, shares), key=lambda c: (-c[0], c[1])):
        runs = strips.setdefault(tone(s), [])
        if runs and runs[-1][0] == la and math.isclose(runs[-1][2], lo - step):
            runs[-1][2] = lo
        else:
            runs.append([la, lo, lo])
    body += [nutshell.el("path", {"d": "".join(f"M{x(lo0 - step / 2):.1f} {y(la + step / 2):.1f}h{(lo1 - lo0 + step) * k:.1f}"
                                               f"v{step * k:.1f}h-{(lo1 - lo0 + step) * k:.1f}z" for la, lo0, lo1 in runs),
                                  "fill": _TONES[t], "fill_opacity": 0.75}) for t, runs in strips.items()]
    lines = [f"M{x(lo):.1f} 0V{height:.1f}" for lo in range(west, east + 1, step)]
    lines += [f"M0 {y(la):.1f}H{WIDTH}" for la in range(south, north + 1, step)]
    body.append(nutshell.el("path", {"d": "".join(lines), "stroke": palette.WELL, "stroke_width": 1.2}))
    body.append(_land(west, east, south, north, x, y, k))
    places = {}
    for place, point in (gs.PLACES[name] if name in ns.GEO_AREAS else gs.GLOBAL_PLACES).items():
        places.setdefault(point, place)   # one label where two places share a point (Tokyo is easternmost and capital)
    points = [*places, *((la, lo) for _, la, lo, _ in outside)]
    taken = [(x(lo) - 5, x(lo) + 5, y(la) - 5, y(la) + 5) for la, lo in points]   # no label covers a dot
    for (la, lo), place in places.items():
        body += [nutshell.el("circle", {"cx": f"{x(lo):.1f}", "cy": f"{y(la):.1f}", "r": 3, "fill": palette.INK,
                                        "stroke": palette.WELL, "stroke_width": 1.5}),
                 _label(x(lo), y(la), short_name(place), taken)]
    for city, la, lo, s in outside:
        body += [nutshell.el("circle", {"cx": f"{x(lo):.1f}", "cy": f"{y(la):.1f}", "r": 4.5, "fill": palette.WELL,
                                        "stroke": _TONES[tone(s)], "stroke_width": 2.5}),
                 _label(x(lo), y(la), f"{short_name(city)} {pct(s)}", taken)]
    return nutshell.svg(f"0 0 {WIDTH} {height:.0f}", body, label)


def _legend(regional):
    keys = [(f'<i style="background:var(--{t})"></i>', words) for t, words in ns.GEO_KEY]
    if regional:
        keys.append(('<i class="ring"></i>', ns.GEO_RING))
    return '<ul class="nut-geo-key">' + "".join(f"<li>{mark}{escape(words)}</li>" for mark, words in keys) + "</ul>"


def four_svg():
    """Four satellites in view give a position; three do not."""
    body = []
    for ox, spread, ok in ((0, (-62, -22, 22, 62), True), (170, (-58, 0, 58), False)):
        px, py, colour = ox + 80, 64, palette.OK if ok else palette.BAD
        for dx in spread:
            sx, sy = px + dx, 24 if abs(dx) > 40 else 10
            body += [nutshell.el("line", {"x1": sx, "y1": sy, "x2": px, "y2": py - 8, "stroke": colour,
                                          "stroke_opacity": 0.7, "stroke_dasharray": "none" if ok else "3 3"}),
                     nutshell.el("circle", {"cx": sx, "cy": sy, "r": 4.5, "fill": palette.INK})]
        body += [nutshell.el("rect", {"x": px - 6, "y": py - 9, "width": 12, "height": 18, "rx": 3,
                                      "fill": palette.PLATFORM, "stroke": colour}),
                 nutshell.el("text", {"x": px, "y": 88, "text_anchor": "middle", "font_size": 12, "fill": colour},
                             ns.GEO_FOUR_LABELS[0 if ok else 1])]
    return nutshell.svg("0 0 330 92", body, "Four satellites in view give a position; three do not")


def _line(words, satellites, mask):
    """Why the share is what it is: too few satellites for a position, or what "served" asks. Its ? is its own."""
    if len(satellites) < ns.GEO_MIN_SATS:
        return f"<div>{ns.GEO_SHORT.format(need=ns.GEO_MIN_SATS, name=escape(words), n=len(satellites))}</div>"
    served = ns.GEO_SERVED.format(need=ns.GEO_MIN_SATS, mask=mask, q=nutshell.q("pdop"), pdop=ns.GEO_MAX_PDOP,
                                  metres=ns.GEO_MAX_PDOP * gs.UERE_M)
    return f"<div>{served}</div>"


def card(name, result, params, rank):
    """The Geometry card's html, or None when the constellation has no places or no satellites to count."""
    if name not in gs.PLACES:
        return None
    options = scenarios(name, result)
    if not options[0][2]:
        return None
    regional = name in ns.GEO_AREAS
    mask = float((params or {}).get("elevation_mask_deg", gs.ELEVATION_MASK_DEG))
    end = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)   # the hour, as ui/data.py load
    lats, lons = cells(name)
    outside = []
    if regional:
        found = [(c, *gs.CITIES[c]) for c in ns.GEO_OUTSIDE.get(name, [])]
        away = ~in_area(name, [la for _, la, _ in found], [lo for _, _, lo in found])
        outside = [city for city, out in zip(found, away) if out]
    all_lats = tuple(float(v) for v in [*lats, *(la for _, la, _ in outside)])
    all_lons = tuple(float(v) for v in [*lons, *(lo for _, _, lo in outside)])
    country, reach = ns.GEO_AREAS.get(name, ("", 0))
    area = ns.GEO_AREA_WORDS["regional" if regional else "global"].format(country=country, km=reach)
    when = f"{end.day} {end:%b %H:%M} UTC"
    panels, shares_of_area = [], []
    for label, words, satellites in options:
        shares = day_shares(_key(satellites), satellites, all_lats, all_lons, end, mask)
        cell, ring = shares[:len(lats)], shares[len(lats):]
        share = area_share(lats, cell)
        shares_of_area.append(share)
        unit = ns.GEO_UNIT.format(area=area, name=words, end=when)
        top = (f'<div class="nut-hl"><span class="nut-num {tone(share)}">{pct(share)}</span>'
               f'<span class="nut-unit">{escape(unit)}</span></div>')
        picture = map_svg(name, lats, lons, cell, [(c, la, lo, s) for (c, la, lo), s in zip(outside, ring)],
                          f"Map of {area}, each cell coloured by the share of the 24 h to {when} that {words} alone "
                          f"gave a position there")
        panels.append((label, nutshell.split(picture + _legend(bool(outside)), top + _line(words, satellites, mask))))
    pic = nutshell.what_if(f"nut_geo_{re.sub(r'[^a-z0-9]', '_', name.lower())}", panels)
    method_q = "" if len(options[0][2]) >= ns.GEO_MIN_SATS else nutshell.q("pdop")   # PDOP named in the line, or here
    how = {"grid": ns.GEO_GRID_DEG["regional" if regional else "global"], "area": area, "step": ns.GEO_STEP_MINUTES,
           "hours": ns.GEO_HOURS, "need": ns.GEO_MIN_SATS, "mask": mask, "pdop": ns.GEO_MAX_PDOP}
    steps = [f"<div>{ns.GEO_FOUR}</div>{four_svg()}",
             f"<div>{ns.GEO_PDOP.format(q=method_q, uere=gs.UERE_M)}</div>",
             '<dl class="nut-kv">' + "".join(f"<dt>{k}</dt><dd>{v.format(**how)}</dd>" for k, v in ns.GEO_HOW.items())
             + "</dl>"]
    return nutshell.card(rank, title(options[0][1], shares_of_area[0], regional), "Geometry", pic, "", nutshell.method(steps))
