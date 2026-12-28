"""Overview's Geometry card: where the constellation alone could get a position today, read from the daily coverage file.

Each tile's best and worst of the day, in the measure ns.GEO_MEASURE names (PDOP today), are coloured by that measure's
bands (the Geometry page's). Nothing is worked out on the page: scripts/coverage_map.py writes <constellation>.json on
branch coverage-data (ui/nutshell_settings.py).
"""
import base64
import hashlib
import io
import json
import math
from functools import lru_cache, partial
import re
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path

import numpy as np
import streamlit as st
import streamlit.components.v1 as components

from almanac.files import slot
from data import last_good
from ui import geometry_settings as gs
from ui import glossary, nutshell, palette, shell, tooltip
from ui import nutshell_settings as ns
from ui.components.sky_pick import sky_pick
from ui.coverage_data import cells, day_file, drawn_centres, fine_file, km_between
from ui.figures import coast_tiles
from ui.figures.geometry import latlon_words, metre_steps

WIDTH = 440
_STATUS_COLOUR = {"ok": palette.OK, "warn": palette.WARN, "bad": palette.BAD}
_COMPASS = re.compile(r"^((North|South|East|West)ernmost|Capital|.*[Cc]ontrol ([Cc]entre|[Ss]tation)) ")   # a role, then the place
_MASK_TIP = 0


def read(file):
    """The coverage JSON for `file`, the last good copy when the Almanac does not answer, or None when there is none: not
    made yet, or never read by this process."""
    name, day = slot(file, "coverage-")
    return last_good.read(name, ns.COVERAGE_READ_EVERY_SECONDS, day)


def newest(name, today, usable=lambda doc: True):
    """The newest coverage file coverage-data keeps that is usable: today's, else yesterday's, else the day before's."""
    for back in range(ns.COVERAGE_KEPT_DAYS + 1):
        doc = read(day_file(name, today - timedelta(days=back)))
        if isinstance(doc, dict) and usable(doc):
            return doc
    return None


def fine_of(name, doc):
    """The drawing grid's colours for the detail file's day (coverage_data.build_fine): {"draw_deg", "best", "worst"},
    one value per drawing square in the measure the maps show, or None when that file is missing, is of another day or
    grid, holds another measure, or was made with other orbit and clock errors or another broadcast ionosphere model (the
    maps then draw the detail squares, and the card says so)."""
    try:
        fine = read(fine_file(name, date.fromisoformat(doc["day"])))
        squares = _tile_count(doc["points"]) * round(float(doc["grid_deg"]) / float(fine["draw_deg"])) ** 2
        if (fine["day"] != doc["day"] or float(fine["grid_deg"]) != float(doc["grid_deg"])
                or fine["measure"] != ns.GEO_MEASURE or fine["detail_points"] != _tile_count(doc["points"])
                or any(fine.get(key) != (doc.get("uere") or {}).get(key) for key in ("sis_area_m", "iono_words"))
                or not all(len(fine[key]) == squares for key in ("best", "worst"))):
            return None
        return {"draw_deg": float(fine["draw_deg"]), "best": fine["best"], "worst": fine["worst"]}
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None


def file_name(name):
    """The coverage file's constellation name: both BeiDou parts read BeiDou."""
    return ns.GEO_BEIDOU_NAME if name in ns.GEO_BEIDOU else name


def pct(share):
    """A share as a percentage that never rounds a little to none or nearly all to all."""
    value = 100 * share
    if 99 < value < 100:
        return f"{math.floor(value * 10) / 10:g}%"
    if 0 < value < 1:
        return f"{math.ceil(value * 10) / 10:g}%"
    return f"{round(value)}%"


def short_name(place):
    """"Northernmost (Siachen Glacier)" -> "Siachen Glacier"; "Galileo Control Centre (Fucino, Italy)" -> "Fucino";
    "Tokyo, Japan" -> "Tokyo"."""
    inner = place[place.find("(") + 1:place.rfind(")")] if _COMPASS.match(place) else place.split(" (")[0]
    return inner.split(" - ")[-1].split(", ")[0]


def mask_q(mask_deg):
    """A ? beside the elevation mask, with this file's degrees."""
    global _MASK_TIP
    _MASK_TIP += 1
    lead, items, note, _, term = ns.TIPS["mask"]
    body = tooltip.glance(lead, [("", about, words.format(mask=mask_deg)) for about, words in items], note,
                          foot_html=glossary.foot(term))
    return tooltip.tip_html('<span class="nut-q" aria-label="What does this mean?">?</span>', body,
                            key=f"nut_q_mask_{_MASK_TIP}")


def measure():
    """The settings of the measure the maps show (ns.GEO_MEASURES)."""
    return ns.GEO_MEASURES[ns.GEO_MEASURE]


def said():
    """The measure's words for the settings' templates: {measure}."""
    return {"measure": measure()["name"]}


def bands():
    """[(band word, low, high, status)] of the measure the maps show. PDOP: the Geometry page's quality bands
    (config DOP_QUALITY_THRESHOLDS, gs.QUALITY_STATUS). Metres: the position-error scale Geometry's numbers use
    (gs.METRE_SCALE), its "status" a colour."""
    if ns.GEO_MEASURE == "metres":
        return metre_steps()
    if ns.GEO_MEASURE != "pdop":
        raise ValueError(f"no bands for the measure {ns.GEO_MEASURE!r}")
    return [(band.lower(), low, high, gs.QUALITY_STATUS[band]) for band, (low, high) in gs.DOP_BANDS["PDOP"].items()]


def stepped():
    """True when the maps' measure is drawn in discrete colour steps (metres), not status shades (PDOP)."""
    return ns.GEO_MEASURE == "metres"


def _band(value):
    """The band a value falls in: low <= value < high, as assess_dop_quality reads them; past the last, the last."""
    return next((b for b in bands() if b[1] <= value < b[2]), bands()[-1])


def _status_span(status):
    """(lowest, highest) value of the bands a status covers, kept inside the measure's bottom and top: past the top
    every value is drawn alike."""
    m, edges = measure(), [edge for _, low, high, st_ in bands() if st_ == status for edge in (low, high)]
    return max(min(edges), m["bottom"]), min(max(edges), m["top"])


def band_fill(value):
    """(fill colour, opacity) for a value, or None for no position: the Geometry page's status colour for its band,
    shaded along that status's span (ns.GEO_SHADE), so PDOP 1.1 and 3.6 differ though both are "ok". Metres: its
    step's own colour, grey for no position."""
    if stepped():
        return (gs.METRE_NONE, 1.0) if value is None else (_band(value)[3], 1.0)
    if value is None:
        return palette.BAD, ns.GEO_SHADE["bad"][1]
    status = _band(value)[3]
    low, high = _status_span(status)
    start, end = ns.GEO_SHADE[status]
    share = min(max((value - low) / (high - low), 0.0), 1.0)
    return _STATUS_COLOUR[status], round(start + (end - start) * share, 2)


def band_word(value):
    """The band in words, lower case, or 'no position'."""
    return "no position" if value is None else _band(value)[0]


def status_tone(value):
    """ok, warn or bad for a value, or bad with no position; idle (the text colour) for metres, whose colour is its
    step's square."""
    if stepped():
        return "idle"
    return "bad" if value is None else _band(value)[3]


def chart_edges():
    """What the tile's day chart draws (_COV_SCRIPT): {"floor": its lowest top, "edges": [[edge, word, status]]}, the
    first m["chart_edges"] band edges above the scale's bottom, each named by the band under it and coloured by the one
    above, as the Geometry page's DOP graph draws them (PDOP: excellent below 2, good below 5, moderate below 10)."""
    m, listed = measure(), bands()
    edges = [[high, "" if stepped() else word, listed[i + 1][3]]   # a step's edge is named by its number alone
             for i, (word, _, high, _) in enumerate(listed[:-1]) if high > m["bottom"]]
    return {"floor": m["chart_floor"], "edges": edges[:m["chart_edges"]]}


def shown(value, places=None):
    """A value as the card writes it: the measure's decimals (or `places`) and its unit."""
    m = measure()
    return f"{value:.{m['places'] if places is None else places}f}{m['unit']}"


def encode_day(series, per_unit):
    """A day line packed for the page (data-p): per moment two hex digits, the value in the measure's steps up to 254,
    ff = no position. `series` holds the file's integers (value × per_unit) or None."""
    per_step = round(per_unit * measure()["step"], 9)   # 100 × 0.1 is 10, not 10.000000000000002: 115 packs as 12
    return "".join("ff" if v is None else f"{min(254, round(v / per_step)):02x}" for v in series)


def decode_day(blob):
    """encode_day read back, in the measure's units."""
    step = measure()["step"]
    return [None if blob[i:i + 2] == "ff" else round(int(blob[i:i + 2], 16) * step, 6) for i in range(0, len(blob), 2)]


_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def encode_seen(series):
    """Per-window one base-36 digit for data-s."""
    return "".join(_B36[min(35, int(s))] for s in series)


def decode_seen(blob):
    return [_B36.index(ch) for ch in blob]


def _day_words(day_iso):
    """'17 Dec', with the year when it is not this year's (a year-old file must not read as today's date)."""
    d = date.fromisoformat(day_iso)
    return f"{d.day} {d:%b}" + ("" if d.year == datetime.now(timezone.utc).year else f" {d.year}")


def _when_word(day_iso, today):
    return ns.GEO_WHEN_TODAY if date.fromisoformat(day_iso) == today else ns.GEO_WHEN_DAY.format(date=_day_words(day_iso))


def point_name(city, lat, lon):
    return short_name(city) if city else latlon_words(lat, lon, places=0)


def nearest_place(name, lat, lon):
    """'Delhi, 310 km away': the nearest of the dashboard's named places (the constellation's key places and the world
    cities, ui/geometry_settings.py), so a tile reads as somewhere a reader knows."""
    named = {**gs.CITIES, **{short_name(p): point for p, point in gs.PLACES.get(name, {}).items()}}
    names = list(named)
    km = km_between(lat, lon, np.array([named[c][0] for c in names]), np.array([named[c][1] for c in names]))
    nearest = int(np.argmin(km))
    return ns.GEO_NEAREST.format(place=gs.city_short(names[nearest]), km=round(float(km[nearest]), -1))


def _tile_count(points):
    return sum(1 for city in points["city"] if city is None)


def area_no_fix_share(lats, no_fix):
    """Σ cos(lat)·[no_fix>0] / Σ cos(lat) over tiles."""
    weights = np.cos(np.radians(np.asarray(lats, float)))
    hits = np.asarray(no_fix, int) > 0
    return float((weights * hits).sum() / weights.sum()) if weights.sum() else 0.0


def title(name_words, alone, points, area, day_iso, today):
    """The card heading from this set's alone slice."""
    return headline(alone, points, area, name_words, day_iso, today)[0]


def headline(alone, points, area, name_words, day_iso, today):
    """(title, headline html, tone of the big number). The big number is the area's worst of the day; when some
    tile has no position at some moment, it is the share of the area that had none (cos(latitude) weighted)."""
    n = _tile_count(points)
    lats = points["lat"][:n]
    bests, worsts, fixes = alone["best"][:n], alone["worst"][:n], alone["no_fix"][:n]
    when = _when_word(day_iso, today)
    share = area_no_fix_share(lats, fixes)
    if all(b is None for b in bests):
        title = ns.GEO_TITLE_NONE.format(name=name_words, area=area, when=when)
        top = (f'<div class="nut-hl"><span class="nut-num bad">{escape(ns.GEO_NONE_NUM)}</span>'
               f'<span class="nut-unit">{escape(ns.GEO_UNIT_NONE.format(area=area, when=when))}</span></div>')
        return title, top, "bad"
    best_i = min((i for i in range(n) if bests[i] is not None), key=lambda i: bests[i])
    if share > 0:
        title = ns.GEO_TITLE_SOME.format(name=name_words, area=area, when=when, pct=pct(share))
        big, tone, unit = pct(share), "bad", ns.GEO_UNIT_SOME.format(area=area, when=when)
    else:
        worst_i = max(range(n), key=lambda i: worsts[i])
        few = max(measure()["places"] - 1, 0)   # the title rounds one place more
        title = ns.GEO_TITLE_RANGE.format(name=name_words, area=area, when=when, best=shown(bests[best_i], few),
                                          worst=shown(worsts[worst_i], few), **said())
        big, tone = shown(worsts[worst_i]), status_tone(worsts[worst_i])
        unit = ns.GEO_UNIT_WORST.format(**said(), area=area, when=when, where=_where(points, worst_i),
                                        time=_window_hhmm(alone["_start"], alone["_win"], alone["worst_at"][worst_i]))
    best_line = ns.GEO_UNIT_BEST.format(value=shown(bests[best_i]), where=_where(points, best_i),
                                        time=_window_hhmm(alone["_start"], alone["_win"], alone["best_at"][best_i]))
    top = (f'<div class="nut-hl"><span class="nut-num {tone}">{escape(big)}</span>'
           f'<span class="nut-unit">{escape(unit)}</span></div><p class="nut-line">{escape(best_line)}</p>')
    return title, top, tone


def _where(points, i):
    return point_name(points["city"][i], points["lat"][i], points["lon"][i])


def _window_hhmm(start_iso, win_min, index):
    start = datetime.fromisoformat(start_iso.replace("Z", "+00:00"))
    return (start + timedelta(minutes=int(index) * win_min)).strftime("%H:%M")


def _frame(lats, lons, others, step):
    if step == ns.GEO_DETAIL_DEG["global"]:
        return -180, 180, -90, 90
    la = [*lats, *(p[0] for p in others)]
    lo = [*lons, *(p[1] for p in others)]
    snap = lambda v, up: (math.ceil if up else math.floor)(v / step) * step
    return (snap(min(lo) - step / 2, False), snap(max(lo) + step / 2, True),
            snap(min(la) - step / 2, False), snap(max(la) + step / 2, True))


def _label(x, y, text, taken, sizes=(12, 10)):
    """A place's name beside its dot, at the first of eight spots around it that runs into no other name or dot, a
    smaller size tried when none is clear at the first, and nothing when none is at either (its dot still marks it),
    so names never run over each other."""
    clear = lambda b: 0 <= b[0] and b[1] <= WIDTH and not any(b[0] < t[1] and t[0] < b[1] and b[2] < t[3] and t[2] < b[3]
                                                              for t in taken)
    for size in sizes:
        wide = 0.58 * size * len(text)
        spots = [(x + 7, y + 4, "start", x + 7), (x - 7, y + 4, "end", x - 7 - wide),
                 (x, y - 9, "middle", x - wide / 2), (x, y + 17, "middle", x - wide / 2),
                 (x + 5, y - 6, "start", x + 5), (x - 5, y - 6, "end", x - 5 - wide),
                 (x + 5, y + 15, "start", x + 5), (x - 5, y + 15, "end", x - 5 - wide)]
        boxes = [(x0, x0 + wide, ty - size + 2, ty + 2) for _, ty, _, x0 in spots]
        pick = next((i for i, b in enumerate(boxes) if clear(b)), None)
        if pick is not None:
            taken.append(boxes[pick])
            tx, ty, anchor, _ = spots[pick]
            return nutshell.el("text", {"x": f"{tx:.1f}", "y": f"{ty:.1f}", "font_size": size, "fill": palette.INK,
                                        "stroke": palette.WELL, "stroke_width": 3, "paint_order": "stroke",
                                        "stroke_linejoin": "round", "text_anchor": anchor}, text)
    return ""


def _merged(parts):
    """The rings of some parts, each row's whole squares that touch drawn as one rectangle (a world of 2.5° squares
    has about 7,000 at sea): the same area, far fewer corners."""
    whole, rings = {}, []
    for part in parts:
        (x0, y0), (x1, y1) = part[0][0], part[0][2 % len(part[0])]
        if len(part) > 1 or part[0] != [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]:   # not a whole square
            rings += part
            continue
        whole.setdefault((y0, y1), []).append((x0, x1))
    for (y0, y1), spans in whole.items():
        spans.sort()
        start, end = spans[0]
        for a, b in spans[1:] + [(None, None)]:
            if a is not None and abs(a - end) < 1e-6:
                end = b
                continue
            rings.append([(start, y0), (end, y0), (end, y1), (start, y1)])
            start, end = a, b
    return rings


@lru_cache(maxsize=32)   # one small picture per map and day: a rerun of the page draws it again from here
def _colours(lats, lons, values, step, west, north, cols, rows, width, height):
    """The squares' colours as one picture laid over the map: each square its own value's colour in its own pixel,
    stretched without blending, so no colour stands for a value that was not worked out; no square, no colour."""
    from PIL import Image
    picture = Image.new("RGBA", (cols, rows), (0, 0, 0, 0))
    pixels = picture.load()
    fill = {value: band_fill(value)[0] for value in set(values)}   # each value's colour once, not every square's
    for lat, lon, value in zip(lats, lons, values):
        colour = fill[value]
        pixels[round((lon - west) / step - 0.5), round((north - lat) / step - 0.5)] = (
            *(int(colour[i:i + 2], 16) for i in (1, 3, 5)), 255)
    png = io.BytesIO()
    picture.save(png, "PNG", optimize=True)
    return (f'<image href="data:image/png;base64,{base64.b64encode(png.getvalue()).decode("ascii")}" x="0" y="0" '
            f'width="{width}" height="{height:.2f}" preserveAspectRatio="none" style="image-rendering:pixelated"/>')


def _gap(step, k):
    """The line between two neighbouring squares of `step` degrees, `k` map units to a degree (ns.GEO_GAP_SHARE)."""
    return round(min(ns.GEO_GAP_SHARE * step * k, ns.GEO_COAST_GAP), 2)


# The world's coast on the drawing grid, worked out ahead: it takes a laptop half a second. Any change to
# what it is made from (ui/figures/land.json, coast_tiles.py, the grid) fails tests/test_coast_tiles.py until it is made
# again with `python -m ui.nutshell_geometry`. The regional grids take a few hundredths of a second, so they are not kept.
WORLD_COAST = Path(__file__).parent / "figures" / "coast_world.json"


def world_grid():
    """The grid a world map is drawn in, as _cut_lines takes it."""
    step = ns.GEO_DETAIL_DEG["global"]
    lats, lons = drawn_centres(*(axis.tolist() for axis in cells("GPS")), step, ns.GEO_DRAW_DEG)
    return -180, 180, -90, 90, WIDTH / 360, ns.GEO_DRAW_DEG, tuple(zip(lats, lons))


def _grid_id(*grid):
    return hashlib.sha256(repr(grid).encode()).hexdigest()


def _worked_out(*grid):
    """The coast on one grid of tiles (coast_tiles.coast) as the paths the map draws."""
    land = coast_tiles.coast(*grid)
    return {"sea": coast_tiles.path(_merged(land["sea"]), closed=True), "edges": coast_tiles.path(land["edges"]),
            "coast": coast_tiles.path(land["cuts"] + land["uncut"]), "outside": coast_tiles.path(land["outside"])}


def _coast_paths(*grid):
    """_worked_out, or the same from WORLD_COAST when it was made for this very grid."""
    if grid[:4] == (-180, 180, -90, 90):
        kept = json.loads(WORLD_COAST.read_text(encoding="utf-8"))
        if kept["grid"] == _grid_id(*grid):
            return kept
    return _worked_out(*grid)


@lru_cache(maxsize=16)
def _cut_lines(west, east, south, north, k, step, centres, tile_gap):
    """What the picture draws over the tiles: the sea's parts faded a little toward the page (ns.GEO_SEA_FADE says how
    far), then the gap between neighbouring tiles (`tile_gap` wide, none at 0) and, where the coast crosses a tile, the
    gap between its parts. The coast too fine to cut a tile is a gap too, so it runs on unbroken. The coast itself is a
    line only where the map has no tile."""
    land = _coast_paths(west, east, south, north, k, step, centres)
    by_width = {tile_gap: land["edges"]} if tile_gap else {}   # one path per width: where the two meet, one stroke
    by_width[ns.GEO_COAST_GAP] = by_width.get(ns.GEO_COAST_GAP, "") + land["coast"]
    drawn = [nutshell.el("path", {"d": land["sea"],
                                  "fill": palette.WELL, "fill_rule": "evenodd", "fill_opacity": ns.GEO_SEA_FADE})]
    drawn += [nutshell.el("path", {"d": lines, "fill": "none", "stroke": palette.TILE_GAP,
                                   "stroke_width": wide, "stroke_linejoin": "round"}) for wide, lines in by_width.items()]
    if land["outside"]:
        drawn.append(nutshell.el("path", {"d": land["outside"], "fill": "none", "stroke": palette.INK,
                                          "stroke_opacity": 0.9, "stroke_width": 0.9, "stroke_linejoin": "round"}))
    return tuple(drawn)   # kept per grid: the coast and the grid do not change from day to day


def band_css(pdop):
    """band_fill as a CSS colour that follows the theme: the status's variable mixed with transparency."""
    colour, opacity = band_fill(pdop)
    if stepped():
        return colour
    status = next(k for k, v in _STATUS_COLOUR.items() if v == colour)
    return f"color-mix(in srgb, var(--{status}) {round(100 * opacity)}%, transparent)"


def pdop_line(doc, i):
    """The quieter line under a tile's metres: its PDOP of the day from the same file, or "" when the maps show PDOP
    or the file has none."""
    if ns.GEO_MEASURE == "pdop":
        return ""
    try:
        pdop = doc["sets"][0]["cases"][ns.COVERAGE_CASE]["measures"]["pdop"]
        values = {k: pdop[k][i] for k in ("best", "mean", "worst")}
    except (KeyError, IndexError, TypeError):
        return ""
    return ns.GEO_PDOP_LINE.format(**{k: ns.GEO_NONE_NUM if v is None else f"{v:.2f}" for k, v in values.items()})


def map_html(name, doc, alone, label, colour_by, *, now_min="", carry=True, fine=None):
    """One map of the area: each tile a span painted by its `colour_by` value of the day ("best" or "worst"), under a
    picture of the gaps between tiles and along the coast, and the places (an image takes no hover, so the spans take it
    through it: a tile the coast cuts in parts is one span, so it keeps one value, one hover and one click).
    carry: the tiles hold their day for the floating detail; a second map of the same tiles leaves it to the first."""
    points, step = doc["points"], float(doc["grid_deg"])
    n = _tile_count(points)
    lats, lons = points["lat"][:n], points["lon"][:n]
    outside = [(points["city"][i], points["lat"][i], points["lon"][i], i)
               for i in range(n, len(points["lat"])) if points["city"][i]]
    west, east, south, north = _frame(lats, lons, [(la, lo) for _, la, lo, _ in outside], step)
    k = WIDTH / (east - west)
    height = (north - south) * k
    x, y = (lambda lon: (lon - west) * k), (lambda lat: (north - lat) * k)
    if fine:   # the drawing grid's squares, under the detail squares a hover reads
        draw = fine["draw_deg"]
        fine_lats, fine_lons = drawn_centres(lats, lons, step, draw)
        body = [_colours(tuple(fine_lats), tuple(fine_lons), tuple(fine[colour_by]), draw, west, north, round((east - west) / draw),
                         round((north - south) / draw), WIDTH, height),
                *_cut_lines(west, east, south, north, k, draw, tuple(zip(fine_lats, fine_lons)), _gap(draw, k))]
    else:
        body = list(_cut_lines(west, east, south, north, k, step, tuple(zip(lats, lons)), _gap(step, k)))
    errors = area_words(doc)
    beyond = ns.GEO_BEYOND.format(errors=errors) if errors else ""
    places = {}
    for place, point in gs.PLACES[name].items():
        places.setdefault(point, place)   # one label where two places share a point
    dots = [*places, *((la, lo) for _, la, lo, _ in outside)]
    taken = [(x(lo) - 4, x(lo) + 4, y(la) - 4, y(la) + 4) for la, lo in dots]   # a dot, its edge included
    # named in order of weight where room is short: the capital, the control centre, the extremes, then other cities
    weight = lambda item: next((i for i, mark in enumerate(("Capital", "ontrol", "ernmost")) if mark in item[1]), 3)
    for (la, lo), place in sorted(places.items(), key=weight):
        body += [nutshell.el("circle", {"cx": f"{x(lo):.1f}", "cy": f"{y(la):.1f}", "r": 3, "fill": palette.INK,
                                        "stroke": palette.WELL, "stroke_width": 1.5}),
                 _label(x(lo), y(la), short_name(place), taken)]
    for city, la, lo, _ in outside:   # the ring is drawn here; its colour is the span under it
        body += [nutshell.el("circle", {"cx": f"{x(lo):.1f}", "cy": f"{y(la):.1f}", "r": 6, "fill": "none",
                                        "stroke": palette.INK, "stroke_width": 1.2}),
                 _label(x(lo), y(la), short_name(city), taken)]
    tiles = []
    for i in range(len(points["lat"])):
        la, lo = points["lat"][i], points["lon"][i]
        best, worst, mean = alone["best"][i], alone["worst"][i], alone["mean"][i]
        city = bool(points["city"][i])
        name_i = point_name(points["city"][i], la, lo)
        left, top, wide, tall = ((x(lo) - 6, y(la) - 6, 12, 12) if city else
                                 (x(lo - step / 2), y(la + step / 2), step * k, step * k))
        # no tabindex: a tap that focused the span could scroll the page and close the detail it opened
        attrs = {"class": "cov-tile city" if city else "cov-tile", "role": "img", "data-i": str(i),
                 "style": (f"left:{100 * left / WIDTH:.3f}%;top:{100 * top / height:.3f}%;"
                           f"width:{100 * wide / WIDTH:.3f}%;height:{100 * tall / height:.3f}%"
                           # drawn finer, the picture over the tiles carries the colours
                           + ("" if fine and not city else f";background:{band_css(best if colour_by == 'best' else worst)}")),
                 "aria-label": (f"{name_i}: best {measure()['name']} {_value_words(best)}, average {measure()['name']} "
                                f"{'no position all day' if mean is None else _value_words(mean)}, worst {_value_words(worst)}")}
        if fine and not city:   # its centre: the page script finds the drawn square under the pointer inside it
            attrs["data-ll"] = f"{la:g},{lo:g}"
        if carry:
            attrs.update({"data-name": name_i, "data-near": beyond if city else nearest_place(name, la, lo), "data-at": f"{la:g},{lo:g}", "data-p": encode_day(alone["values"][i], alone["per_unit"]),
                          "data-s": encode_seen(alone["seen"][i]),
                          # as stored (4 places): printed to 2 in the detail, its band judged on this value
                          "data-b": "" if best is None else f"{best:g}", "data-w": "" if worst is None else f"{worst:g}",
                          "data-m": "" if mean is None else f"{mean:g}",   # the job's average, never worked out here
                          "data-bi": "" if alone["best_at"][i] is None else str(alone["best_at"][i]),
                          "data-wi": "" if alone["worst_at"][i] is None else str(alone["worst_at"][i]),
                          "data-n": str(alone["no_fix"][i]), "data-x": pdop_line(doc, i)})
        tiles.append("<span " + " ".join(f'{k}="{escape(v, quote=True)}"' for k, v in attrs.items()) + "></span>")
    svg_html = nutshell.svg(f"0 0 {WIDTH} {height:.2f}", body, label)
    head = svg_html.index(">") + 1   # inside the picture's box, before the image, so the spans sit under it
    m = measure()
    words = {"measure": m["name"], "unit": m["unit"], "places": m["places"], "step": m["step"],
             "captions": {**{k: v.format(**said()) for k, v in ns.GEO_PAIR_CAPTIONS.items()},
                          "mean": ns.GEO_MEAN_CAPTION.format(**said())},
             "short": ns.GEO_HOVER_WORDS, "sky": ns.GEO_SKY_BUTTON,
             "bands": [[high if high != float("inf") else 1e9, word, status] for word, _, high, status in bands()],
             "chart": chart_edges(),
             **({"foot": ns.GEO_FINE_FOOT.format(deg=f"{step:g}")} if fine else {})}
    if fine:   # the drawn square under the pointer, outlined on both maps (_COV_SCRIPT)
        tiles.append('<span class="cov-sub" hidden></span>')
    finer = f' data-k="{round(step / fine["draw_deg"])}" data-draw="{fine["draw_deg"]:g}"' if fine else ""
    return (f'<div class="cov-map{" fine" if fine else ""}"{finer} data-start="{escape(doc["start"], quote=True)}" data-win="{int(doc["window_minutes"])}" '
            f'data-now="{escape(now_min, quote=True)}" data-words="{escape(json.dumps(words), quote=True)}">'
            f'{svg_html[:head]}{"".join(tiles)}{svg_html[head:]}</div>')


def _value_words(value):
    return "no position at some moment" if value is None else f"{shown(value)}, {band_word(value)}"


def key_svg():
    """The key, as one picture: the scale the tiles are shaded on, the measure's bottom to its top (log, so 1 to 2 is
    as wide as 10 to 20) and no position, the band edges marked with their numbers and words."""
    if stepped():
        return _step_key()
    el, body, m = nutshell.el, [], measure()
    left, right, bar_y, bottom, top = 8, 262, 6, m["bottom"], m["top"]
    x = lambda v: left + (right - left) * math.log(min(max(v, bottom), top) / bottom) / math.log(top / bottom)
    for i in range(120):
        v0, v1 = bottom * (top / bottom) ** (i / 120), bottom * (top / bottom) ** ((i + 1) / 120)
        colour, opacity = band_fill((v0 + v1) / 2)
        body.append(el("rect", {"x": f"{x(v0):.2f}", "y": bar_y, "width": f"{x(v1) - x(v0):.2f}", "height": 12,
                                "fill": colour, "fill_opacity": opacity, "shape_rendering": "crispEdges"}))
    colour, opacity = band_fill(None)
    body += [el("rect", {"x": right + 10, "y": bar_y, "width": 26, "height": 12, "fill": colour, "fill_opacity": opacity}),
             el("text", {"x": right + 23, "y": bar_y + 26, "fill": palette.MUTED, "font_size": 10, "text_anchor": "middle"},
                ns.GEO_KEY_NONE)]
    for word, low, high, _ in bands():
        if high <= bottom or low >= top:   # off the scale (PDOP's "ideal", under 1)
            continue
        if low >= bottom:
            body += [el("line", {"x1": f"{x(low):.1f}", "x2": f"{x(low):.1f}", "y1": bar_y - 2, "y2": bar_y + 14,
                                 "stroke": palette.INK, "stroke_width": 1}),
                     el("text", {"x": f"{x(low):.1f}", "y": bar_y + 26, "fill": palette.INK, "font_size": 10,
                                 "text_anchor": "middle"}, f"{low:g}")]
        body.append(el("text", {"x": f"{(x(low) + x(high)) / 2:.1f}", "y": bar_y + 40, "fill": palette.MUTED,
                                "font_size": 10, "text_anchor": "middle"}, word))
    body += [el("text", {"x": left, "y": bar_y + 56, "fill": palette.MUTED, "font_size": 10}, ns.GEO_KEY_SCALE.format(**said()))]
    return f'<div class="cov-key">{nutshell.svg("0 0 310 66", body, ns.GEO_KEY_LABEL.format(**said()))}</div>'


def _step_key():
    """The key for a stepped measure: one square per step with its range, then no position in grey."""
    el, body = nutshell.el, []
    for i, (words, _, _, colour) in enumerate([*bands(), (ns.GEO_KEY_NONE, 0, 0, gs.METRE_NONE)]):
        x, y = 8 + 112 * (i % 4), 6 + 24 * (i // 4)   # two rows of four, so the words stay readable
        body += [el("rect", {"x": x, "y": y, "width": 16, "height": 16, "rx": 3, "fill": colour}),
                 el("text", {"x": x + 22, "y": y + 13, "fill": palette.INK, "font_size": 12}, words)]
    body.append(el("text", {"x": 8, "y": 70, "fill": palette.MUTED, "font_size": 11}, ns.GEO_KEY_SCALE.format(**said())))
    return f'<div class="cov-key cov-key-steps">{nutshell.svg("0 0 456 76", body, ns.GEO_KEY_LABEL.format(**said()))}</div>'


def four_svg():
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


# Files before 21 Dec also hold "uere_m", an assumed 5 m range error: it is never read (data or no data).
_NEEDED = ("day", "start", "window_minutes", "windows", "mask_deg", "grid_deg", "area", "points", "sets")


def day_of(doc):
    """The card's set's case (ns.COVERAGE_CASE) in the measure the maps show (ns.GEO_MEASURE): {"values" (the file's
    integers, value × per_unit, None for no position), "per_unit", "best", "best_at", "worst", "worst_at", "mean",
    "no_fix", "seen"}, one entry per point. None when the file does not hold them."""
    try:
        case = doc["sets"][0]["cases"][ns.COVERAGE_CASE]
        day = {"seen": case["seen"], **case["measures"][ns.GEO_MEASURE]}   # a measure's own seen, where it has one
    except (KeyError, IndexError, TypeError, AttributeError):
        return None
    return day if all(key in day for key in _DAY_KEYS) else None


_DAY_KEYS = ("values", "per_unit", "best", "best_at", "worst", "worst_at", "mean", "no_fix", "seen")


def _file_day_mode(doc, today):
    """today, yesterday, old, or missing: missing also when the file lacks what the card reads, this measure and case
    among it (the card then says the file could not be read, rather than vanish)."""
    if not isinstance(doc, dict) or any(key not in doc for key in _NEEDED) or day_of(doc) is None:
        return "missing"
    try:
        file_day = date.fromisoformat(doc["day"])
    except (KeyError, ValueError, TypeError):
        return "missing"
    if file_day == today:
        return "today"
    if (today - file_day).days == ns.COVERAGE_OLDEST_DAYS:
        return "yesterday"
    return "old"


def _panel(name, doc, sset, today, *, now_min="", fine=None):
    """The card's face: the headline, then two maps side by side on one colour scale, each tile's best of the day
    and its worst (small multiples). A click on a tile turns the face to that tile's day (_COV_SCRIPT fills .cov-detail,
    which shares the maps' grid cell, so the card keeps its size); its Back button turns it back."""
    alone = {**day_of(doc), "_start": doc["start"], "_win": int(doc["window_minutes"])}
    words, area, day = sset["words"], doc["area"], _day_words(doc["day"])
    title, top, _ = headline(alone, doc["points"], area, words, doc["day"], today)
    mode = _file_day_mode(doc, today)
    day_label = f"Today, {day} UTC" if mode == "today" else f"{day} UTC"
    day_line = (ns.GEO_DAY_NOW.format(day_label=day_label, now=f"{datetime.now(timezone.utc):%H:%M}")
                if mode == "today" and now_min != "" else day_label)
    stale = f'<p class="nut-line">{escape(ns.GEO_STALE_LINE.format(date=day))}</p>' if mode == "yesterday" else ""
    if fine is None:   # the drawing grid's file is missing or not this day's: the detail squares are drawn
        coarse = ns.GEO_DRAWN_COARSE.format(grid=f"{float(doc['grid_deg']):g}", draw=f"{ns.GEO_DRAW_DEG:g}")
        stale += f'<p class="nut-line">{escape(coarse)}</p>'
    m = said()
    foot = f'{stale}<p class="nut-line">{escape(ns.GEO_MAP_HINT.format(**m))} · {escape(day_line)}</p>'
    maps = "".join(
        f'<figure class="cov-fig"><figcaption>{escape(caption.format(**m))}</figcaption>'
        f'{map_html(name, doc, alone, ns.GEO_MAP_LABEL.format(**m, which=which, area=area, name=words, day=day), which, now_min=now_min, carry=which == "best", fine=fine)}'
        f'</figure>' for which, caption in ns.GEO_PAIR_CAPTIONS.items())
    detail = (f'<div class="cov-detail" role="region" aria-live="polite" data-words="{escape(words, quote=True)}" hidden>'
              f'</div>')
    return title, (f'<div class="cov-panel"><div class="cov-maps">{top}<div class="cov-pair">{maps}</div>{key_svg()}'
                   f'{foot}</div>{detail}</div>')


def card(name, result, params, rank):
    """The Geometry card's html, or None when the constellation has no places on the Geometry page."""
    del result, params  # the coverage file carries the satellites counted
    if name not in gs.PLACES and name not in ns.GEO_BEIDOU:
        return None
    today = datetime.now(timezone.utc).date()
    doc = newest(name, today)
    mode = _file_day_mode(doc, today)
    words = ns.GEO_BEIDOU_NAME if name in ns.GEO_BEIDOU else name
    if mode in ("old", "missing"):
        line = ns.GEO_NEWEST_FILE.format(date=_day_words(doc["day"])) if mode == "old" else ns.GEO_UNREADABLE
        title = ns.GEO_NO_MAP_TITLE.format(name=words)
        pic = f"<p class='nut-line'>{escape(line)}</p>"
        return nutshell.card(rank, title, "Geometry", pic, "", nutshell.method(_method_table(doc if mode == "old" else None, name)))
    now_min = ""
    if mode == "today":
        start = datetime.fromisoformat(doc["start"].replace("Z", "+00:00"))
        now_min = str(min(1440, max(0, int((datetime.now(timezone.utc) - start).total_seconds() // 60))))
    title, panel = _panel(name, doc, doc["sets"][0], today, now_min=now_min, fine=fine_of(name, doc))
    return nutshell.card(rank, title, "Geometry", panel, "", nutshell.method(_method_table(doc, name)))


def _made_from(doc):
    """What the file's metres were made from, for the method's words: the signal-in-space source, the named ionosphere map
    with its day and the broadcast model it was corrected with (uere-model's inputs)."""
    from ui import uere_settings as us
    made = (doc or {}).get("uere") or {}
    iono = made.get("ionosphere") or {}
    sis = us.SIS_SOURCE_WORDS.get(made.get("sis_source"), ns.GEO_NO_DATA)
    area = area_words(doc)
    return {"sis": f"{sis}: {area}" if area else sis, "iono": us.map_name(iono.get("name") or ns.GEO_NO_DATA, iono.get("day")),
            "iono_day": _day_words(iono["day"]) if iono.get("day") else ns.GEO_NO_DATA,
            "iono_model": f"broadcast model ({escape(made['iono_words'])})" if made.get("iono_words") else "broadcast model"}


def area_words(doc):
    """The orbit and clock errors a regional file's metres took inside its service area and outside it, in words; ""
    for a file with one figure everywhere (every other constellation's, and NavIC's made before 27 Dec 2026)."""
    from ui import uere_settings as us
    try:
        inside, outside = (float(metres) for metres in doc["uere"]["sis_area_m"])
    except (KeyError, TypeError, ValueError):
        return ""
    return us.SIS_AREA_WORDS.format(inside=inside, outside=outside)


def _method_table(doc, name):
    mask = float(doc["mask_deg"]) if doc else gs.ELEVATION_MASK_DEG
    mq = mask_q(mask)
    made = ""
    if doc and doc.get("made"):
        made = datetime.fromisoformat(doc["made"].replace("Z", "+00:00")).strftime("%d %b %H:%M")
    grid = doc["grid_deg"] if doc else ns.GEO_DETAIL_DEG["regional" if name in ns.GEO_AREAS else "global"]
    area = doc["area"] if doc else ""
    window = doc["window_minutes"] if doc else ns.COVERAGE_WINDOW_MINUTES
    grid, area, window, made = (escape(str(v)) for v in (grid, area, window, made))
    counted = escape(doc["sets"][0]["label"]) if doc and doc.get("sets") else ns.GEO_NO_DATA
    words = {**said(), "grid": grid, "draw": f"{ns.GEO_DRAW_DEG:g}", "area": area, "window": window, "need": ns.GEO_MIN_SATS, "mask": mask, "q": mq,
             "made": made or ns.GEO_NO_DATA, "counted": counted}
    explain, tip = ns.GEO_MEASURE_METHOD[ns.GEO_MEASURE]
    steps = [f"<div>{ns.GEO_FOUR}</div>{four_svg()}",
             f"<div>{explain.format(q=nutshell.q(tip), **_made_from(doc))}</div>",
             '<dl class="nut-kv cov-how">' + "".join(f"<dt>{k}</dt><dd>{v.format(**words)}</dd>" for k, v in ns.GEO_HOW.items())
             + "</dl>"]
    return steps


_COV_SCRIPT = r"""<script>
const page = window.parent.document;
if (!page.getElementById("cov-detail-10")) {
  const script = page.createElement("script"); script.id = "cov-detail-10";
  script.textContent = `(function () {
  // The coverage card (ui/nutshell_geometry.py): hovering a tile outlines it on both maps; a click turns the card's face
  // to that tile's day, drawn in the space the maps take (so the card keeps its size), and Back turns it back.
  const doc = document;
  // Each map carries the measure it shows (data-words): its name, unit, decimals, the step its day lines are packed in,
  // the captions, and its bands as [upper edge, word, status] (ui/nutshell_geometry.py map_html).
  const BACK = "__BACK__", NO_DATA = "__NO_DATA__", CHART_LINE = "__CHART_LINE__";
  const wordsOf = (map) => JSON.parse(map.dataset.words);
  const band = (W, v) => W.bands.find((b) => v < b[0]) || W.bands[W.bands.length - 1];
  const tone = (s) => (["ok", "warn", "bad"].includes(s) ? s : "idle");   // only a status the stylesheet knows
  // a stepped measure (metres) names its step by colour: a small square before the number, the text stays ink
  const sw = (s) => (/^#[0-9a-f]{6}$/i.test(s) ? '<i class="cov-sw" style="background:' + s + '"></i>' : "");
  const ink = (s, part) => (/^#[0-9a-f]{6}$/i.test(s) ? (part ? "var(--muted)" : s) : "var(--" + tone(s) + part + ")");
  const valueAt = (W, p, i) => { const h = p.substr(i * 2, 2); return h === "ff" ? null : Math.round(parseInt(h, 16) * W.step * 1e6) / 1e6; };
  const hhmm = (start, minutes) => { const t = new Date(start.getTime() + minutes * 60000);
    return String(t.getUTCHours()).padStart(2, "0") + ":" + String(t.getUTCMinutes()).padStart(2, "0"); };
  const span = (m) => ((m >= 60 ? Math.floor(m / 60) + " h " : "") + (m % 60 ? (m % 60) + " min" : "")).trim();
  const esc = (t) => String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const source = (tile) => tile.dataset.p !== undefined ? tile :
    tile.closest(".cov-panel").querySelector('.cov-tile[data-p][data-i="' + tile.dataset.i + '"]');
  function outline(tile, on) {
    const panel = tile.closest(".cov-panel"); if (!panel) return;
    for (const t of panel.querySelectorAll('.cov-tile[data-i="' + tile.dataset.i + '"]')) t.classList.toggle("hl", on);
  }
  // A map drawn finer (data-k drawn squares along a tile's side, each data-draw degrees): the drawn square at the
  // pointer's share (x, y) across and down a tile centred at (lat, lon), as its column, row and centre.
  function smallSquare(lat, lon, k, draw, x, y) {
    const c = Math.min(k - 1, Math.max(0, Math.floor(x * k))), r = Math.min(k - 1, Math.max(0, Math.floor(y * k)));
    return {c, r, lat: lat + k * draw / 2 - (r + 0.5) * draw, lon: lon - k * draw / 2 + (c + 0.5) * draw};
  }
  const deg = (v, pos, neg) => Math.abs(Math.round(v * 100) / 100) + "\u00b0 " + (v < 0 ? neg : pos);
  const finer = (tile) => tile.dataset.ll !== undefined && tile.closest(".cov-map.fine");
  function aim(tile, e) {   // outline the drawn square under the pointer on both maps; its tile's day is what it reads
    const map = tile.closest(".cov-map"), panel = tile.closest(".cov-panel"), r = tile.getBoundingClientRect();
    const [lat, lon] = tile.dataset.ll.split(",").map(Number), k = +map.dataset.k;
    const s = smallSquare(lat, lon, k, +map.dataset.draw, (e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height);
    for (const twin of panel.querySelectorAll('.cov-map.fine .cov-tile[data-i="' + tile.dataset.i + '"]')) {
      const box = twin.closest(".cov-map").querySelector(".cov-sub"), at = (key) => parseFloat(twin.style[key]);
      Object.assign(box.style, {left: at("left") + at("width") * s.c / k + "%", top: at("top") + at("height") * s.r / k + "%",
                                width: at("width") / k + "%", height: at("height") / k + "%"});
      box.hidden = false;
    }
    tile.dataset.small = deg(s.lat, "N", "S") + ", " + deg(s.lon, "E", "W");
    float(tile, tile.dataset.small);
  }
  function float(tile, name) {   // a small label over the hovered tile: its best, average and worst, as the job stored them
    const map = tile.closest(".cov-map"), src = source(tile); if (!map || !src) return;
    const W = wordsOf(map), d = src.dataset, n = +d.n, total = d.s.length;
    let label = map.querySelector(".cov-hover");
    if (!label) { label = doc.createElement("div"); label.className = "cov-hover"; label.setAttribute("aria-hidden", "true"); map.appendChild(label); }
    const row = (k, v) => '<div><span>' + esc(W.short[k]) + '</span><b class="' + (v === "" ? "nodata" : tone(band(W, +v)[2])) + '">' +
      (v === "" ? NO_DATA : sw(band(W, +v)[2]) + (+v).toFixed(W.places) + esc(W.unit) +
        (sw(band(W, +v)[2]) ? " <small>" + esc(band(W, +v)[1]) + "</small>" : "")) + "</b></div>";   // a step names its range
    label.innerHTML = "<strong>" + esc(name || d.name) + "</strong>" + row("best", d.b) + row("mean", d.m) + row("worst", d.w) +
      (d.x ? "<small>" + esc(d.x) + "</small>" : "") + (n ? "<small>no position at " + n + " of " + total + " moments</small>" : "") +
      (name && W.foot ? "<small>" + esc(W.foot) + "</small>" : "");
    label.hidden = false;
    // placed by the map's box, over the tile (under it near the top), inside the map's edges: nothing on the page moves
    const m = map.getBoundingClientRect(), t = tile.getBoundingClientRect(), w = label.offsetWidth, h = label.offsetHeight;
    let top = t.top - m.top - h - 6; if (top < 0) top = Math.min(t.bottom - m.top + 6, m.height - h);
    label.style.left = Math.max(0, Math.min(m.width - w, t.left - m.left + t.width / 2 - w / 2)) + "px";
    label.style.top = Math.max(0, top) + "px";
  }
  function sink(root) { for (const l of root.querySelectorAll(".cov-hover")) l.hidden = true; }
  function number(W, label, value, at, words) {
    if (value === "") return '<div><small>' + esc(label) + '</small><b class="nodata">' + NO_DATA + '</b><span>' + esc(words) + '</span></div>';
    const b = band(W, +value);   // the stored value's band: PDOP 4.9962 is good, though it prints as 5.00
    return '<div><small>' + esc(label) + '</small><b class="num ' + tone(b[2]) + '">' + sw(b[2]) + (+value).toFixed(W.places) + esc(W.unit) + '</b><span>' + esc(b[1] + " · at " + at + " UTC") + '</span></div>';
  }
  function mean(W, value, over) {   // the day's average: over the moments with a position, and how many had none
    if (value === "") return '<div><small>' + esc(W.captions.mean) + '</small><b class="nodata">' + NO_DATA + '</b><span>no position all day</span></div>';
    const b = band(W, +value);
    return '<div><small>' + esc(W.captions.mean) + '</small><b class="num ' + tone(b[2]) + '">' + sw(b[2]) + (+value).toFixed(W.places) + esc(W.unit) + '</b><span>' + esc(b[1] + " · " + over) + '</span></div>';
  }
  function chart(d, map, wide, tall) {
    const W = wordsOf(map), cap = 254 * W.step;
    const win = +map.dataset.win, start = new Date(map.dataset.start), n = d.s.length;
    const nowMin = map.dataset.now === "" ? null : +map.dataset.now;
    const values = Array.from({length: n}, (_, i) => valueAt(W, d.p, i)), seen = Array.from(d.s, (c) => parseInt(c, 36));
    // from 0 to the day's highest, at least the measure's floor (PDOP: 6), at most the packed cap
    const top = Math.min(cap, Math.max(W.chart.floor, Math.ceil(Math.max(0, ...values.filter((v) => v !== null)))));
    const L = 34, R = 12, T = 18, bars = 46, lineH = tall - bars - 34;
    const x = (i) => L + (wide - L - R) * i / n, y = (v) => T + lineH * (1 - Math.min(v, top) / top);
    let g = '<svg viewBox="0 0 ' + wide + " " + tall + '" width="' + wide + '" height="' + tall + '" role="img" aria-label="' + esc(W.measure) + ' over the day">';
    let run = -1;
    for (let i = 0; i <= n; i++) {   // stretches without a position: shaded and named
      if (i < n && values[i] === null) { if (run < 0) run = i; continue; }
      if (run >= 0) { g += '<rect x="' + x(run) + '" y="' + T + '" width="' + (x(i) - x(run)) + '" height="' + lineH + '" fill="var(--bad)" fill-opacity="0.18"/>';
        if (x(i) - x(run) > 60) g += '<text x="' + (x(run) + 4) + '" y="' + (T + 14) + '" fill="var(--muted)" font-size="12">no position</text>';
        run = -1; }
    }
    // each band edge in the colour of the band above it, as the Geometry page's DOP graph draws them
    let lastY = Infinity;   // an edge closer than 14 px to the one under it is left out: its label would overlap
    for (const [edge, word, status] of W.chart.edges) { if (edge >= top || lastY - y(edge) < 14) continue; lastY = y(edge);
      g += '<line x1="' + L + '" x2="' + (wide - R) + '" y1="' + y(edge) + '" y2="' + y(edge) + '" stroke="' + ink(status, "") + '" stroke-dasharray="3 4"/>';
      g += '<text x="' + (wide - R) + '" y="' + (y(edge) - 4) + '" fill="' + ink(status, "-ink") + '" font-size="12" text-anchor="end">' + esc((word ? word + " below " : "") + edge + W.unit) + '</text>';
    }
    for (const v of [0, top]) g += '<text x="' + (L - 6) + '" y="' + (y(v) + 4) + '" fill="var(--muted)" font-size="12" text-anchor="end">' + (v === cap ? Math.floor(cap) + "+" : v) + '</text>';
    let path = "", gap = true;
    values.forEach((v, i) => { if (v === null) { gap = true; return; } path += (gap ? "M" : "L") + x(i).toFixed(1) + " " + y(v).toFixed(1); gap = false; });
    g += '<path d="' + path + '" fill="none" stroke="var(--ink)" stroke-width="2"/>';
    if (d.m) { const ym = y(+d.m);   // the day's average, as the job stored it
      g += '<line x1="' + L + '" x2="' + (wide - R) + '" y1="' + ym + '" y2="' + ym + '" stroke="var(--ink)" stroke-opacity="0.6" stroke-dasharray="8 4"/>';
      g += '<text x="' + (L + 4) + '" y="' + (ym - 5) + '" fill="var(--ink)" font-size="12" font-weight="600" stroke="var(--surface)" stroke-width="4" paint-order="stroke">' + esc(W.short.mean + " " + (+d.m).toFixed(W.places) + W.unit) + '</text>'; }
    if (d.b) g += '<circle cx="' + x(+d.bi) + '" cy="' + y(+d.b) + '" r="5" fill="var(--ok)"/>';
    if (d.w) g += '<circle cx="' + x(+d.wi) + '" cy="' + y(+d.w) + '" r="5" fill="none" stroke="var(--ink)" stroke-width="2"/>';
    for (const h of [0, 6, 12, 18, 24]) g += '<text x="' + x(h * 60 / win) + '" y="' + (T + lineH + 16) + '" fill="var(--muted)" font-size="12" text-anchor="' + (h === 0 ? "start" : h === 24 ? "end" : "middle") + '">' + String(h).padStart(2, "0") + ":00</text>";
    const most = Math.max(8, ...seen), base = tall - 2, barTop = tall - bars + 8;
    for (let i = 0; i < n; i++) { const h = (base - barTop) * seen[i] / most;
      g += '<rect x="' + x(i) + '" y="' + (base - h) + '" width="' + Math.max(1, x(i + 1) - x(i) - 1) + '" height="' + h + '" fill="var(--' + (seen[i] < 4 ? "bad" : "muted") + ')" fill-opacity="0.55"/>'; }
    const four = base - (base - barTop) * 4 / most;
    g += '<line x1="' + L + '" x2="' + (wide - R) + '" y1="' + four + '" y2="' + four + '" stroke="var(--bad)" stroke-dasharray="2 3"/>';
    g += '<text x="' + (L - 6) + '" y="' + (four + 4) + '" fill="var(--muted)" font-size="12" text-anchor="end">4</text>';
    if (nowMin !== null) { const nx = x(nowMin / win);
      g += '<line x1="' + nx + '" x2="' + nx + '" y1="' + (T - 4) + '" y2="' + base + '" stroke="var(--accent)" stroke-width="2"/>';
      g += '<text x="' + nx + '" y="' + (T - 6) + '" fill="var(--accent-ink)" font-size="12" font-weight="600" text-anchor="' + (nx > wide - 70 ? "end" : nx < 70 ? "start" : "middle") + '">now ' + hhmm(start, nowMin) + " UTC</text>"; }
    // over the picture, placed by moment(): the hovered moment's dotted line and time, the clicked one's solid line and its button
    return {html: '<div class="cov-chart">' + g + '</svg><i class="cov-line" hidden></i><i class="cov-line pin" hidden></i>' +
        '<div class="cov-at" aria-hidden="true" hidden></div><button type="button" class="cov-sky" hidden></button></div>',
      plot: {W, L, R, T, wide, top, n, win, start, values, seen, base, foot: T + lineH, at: d.at}};
  }
  // the moment under the pointer: x px across a graph wide px wide with L and R px beside its day of n moments
  function momentAt(x, L, R, wide, n) { return Math.min(n - 1, Math.max(0, Math.round((x - L) / (wide - L - R) * n))); }
  function moment(chart, e, pin) {   // hover: a line and its time; a click also keeps the line and brings up the button
    const p = chart.plot, box = chart.getBoundingClientRect(), k = box.width / p.wide;
    const i = momentAt((e.clientX - box.left) / k, p.L, p.R, p.wide, p.n), x = (p.L + (p.wide - p.L - p.R) * i / p.n) * k;
    const time = hhmm(p.start, i * p.win), v = p.values[i];
    const [line, pinned, label, sky] = [".cov-line:not(.pin)", ".cov-line.pin", ".cov-at", ".cov-sky"].map((s) => chart.querySelector(s));
    const across = (el) => { el.style.left = Math.max(0, Math.min(box.width - el.offsetWidth, x - el.offsetWidth / 2)) + "px"; };
    for (const l of pin ? [line, pinned] : [line]) { l.hidden = false;
      Object.assign(l.style, {left: x + "px", top: p.T * k + "px", height: (p.base - p.T) * k + "px"}); }
    label.innerHTML = "<b>" + time + " UTC</b> " + (v === null ? "no position" : esc(v.toFixed(p.W.places) + p.W.unit)) + " · " + p.seen[i] + " in view";
    label.hidden = false; across(label);
    if (!pin) return;
    const [lat, lon] = p.at.split(",").map(Number);
    sky.dataset.go = JSON.stringify({lat, lon, at: new Date(p.start.getTime() + i * p.win * 60000).toISOString()});
    sky.textContent = p.W.sky.replace("{time}", time); sky.hidden = false; across(sky);
    // clear of the day's line at that moment: under the time when the line is low there, else at the graph's foot
    sky.style.top = (v !== null && v < p.top / 2 ? p.T * k + 8 : p.foot * k - sky.offsetHeight - 6) + "px";
  }
  function why(d, win, start) {   // the reason a number is missing, from the tile's own windows
    const n = d.s.length, gaps = [];
    for (let i = 0; i < n; i++) if (d.p.substr(i * 2, 2) === "ff") gaps.push(i);
    if (!gaps.length) return "";
    const fewest = Math.min(...gaps.map((i) => parseInt(d.s[i], 36)));
    const reason = fewest < 4 ? "no position: " + fewest + " in view, 4 needed" : "no position: satellites too bunched to solve";
    return reason + " · " + gaps.length + " of " + n + " moments (" + span(gaps.length * win) + "), first at " + hhmm(start, gaps[0] * win) + " UTC";
  }
  function open(tile, name) {
    const src = source(tile); if (!src) return;
    const panel = tile.closest(".cov-panel"), maps = panel.querySelector(".cov-maps"), box = panel.querySelector(".cov-detail");
    const map = src.closest(".cov-map"), d = src.dataset, win = +map.dataset.win, start = new Date(map.dataset.start), W = wordsOf(map);
    const missing = why(d, win, start), n = +d.n, total = d.s.length;
    const over = n ? "over " + (total - n) + " of " + total + " moments; " + n + " without a position" : "over all " + total + " moments";
    sink(panel);
    box.innerHTML = '<div class="cov-dh"><div><b>' + esc(name || d.name) + "</b><small>" + esc(d.near || "") + "</small></div>" +
      '<button type="button" class="cov-back">&larr; ' + BACK + "</button></div>" +
      '<div class="cov-nums">' + number(W, W.captions.best, d.b, d.b ? hhmm(start, +d.bi * win) : "", missing || "no position all day") +
      mean(W, d.m, over) + number(W, W.captions.worst, d.w, d.w ? hhmm(start, +d.wi * win) : "", missing) + "</div>" +
      (d.x ? '<p class="nut-line">' + esc(d.x) + "</p>" : "") + (name && W.foot ? '<p class="nut-line">' + esc(W.foot) + "</p>" : "");
    box.hidden = false; panel.classList.add("open");
    const wide = Math.max(280, box.clientWidth), tall = Math.max(200, maps.offsetHeight - box.offsetHeight - 12);
    const drawn = chart(d, map, wide, tall);
    box.insertAdjacentHTML("beforeend", drawn.html + '<p class="nut-line">' + CHART_LINE + "</p>");
    box.querySelector(".cov-chart").plot = drawn.plot;
    box.querySelector(".cov-back").focus({preventScroll: true});
  }
  function shut(panel) {
    if (!panel || !panel.classList.contains("open")) return;
    panel.classList.remove("open"); sink(panel); const box = panel.querySelector(".cov-detail"); box.hidden = true; box.innerHTML = "";
  }
  doc.addEventListener("pointerover", (e) => { const t = e.target.closest && e.target.closest(".cov-tile");
    if (t && finer(t)) aim(t, e); else if (t) { outline(t, true); float(t); } });
  const chartOf = (e) => e.target.closest && !e.target.closest(".cov-sky") && e.target.closest(".cov-chart");
  doc.addEventListener("pointermove", (e) => { const t = e.target.closest && e.target.closest(".cov-tile"); if (t && finer(t)) aim(t, e);
    const c = e.pointerType !== "touch" && chartOf(e); if (c) moment(c, e, false); });
  doc.addEventListener("pointerout", (e) => { const c = chartOf(e);   // off the graph, or onto its button
    if (c && chartOf({target: e.relatedTarget || doc}) !== c) for (const s of [".cov-line:not(.pin)", ".cov-at"]) c.querySelector(s).hidden = true;
    const t = e.target.closest && e.target.closest(".cov-tile");
    if (t) { outline(t, false); const map = t.closest(".cov-map"); if (map) sink(map);
      for (const box of (t.closest(".cov-panel") || doc).querySelectorAll(".cov-sub")) box.hidden = true; } });
  doc.addEventListener("click", (e) => {
    const back = e.target.closest && e.target.closest(".cov-back"); if (back) { shut(back.closest(".cov-panel")); return; }
    const c = chartOf(e); if (c) { moment(c, e, true); return; }
    const t = e.target.closest && e.target.closest(".cov-tile"); if (t) open(t, finer(t) ? t.dataset.small : "");
  });
  // a click or tap off the graph lets the clicked moment go: pointerup, as an iPhone sends no click from plain page
  // and a scroll never ends in one; captured, so nothing on the page can keep it back
  doc.addEventListener("pointerup", (e) => { if (e.target.closest && e.target.closest(".cov-chart")) return;
    for (const el of doc.querySelectorAll(".cov-line, .cov-at, .cov-sky")) el.hidden = true; }, true);
  doc.addEventListener("keydown", (e) => { if (e.key === "Escape") for (const p of doc.querySelectorAll(".cov-panel.open")) shut(p); });
})();`;
  page.head.appendChild(script);
}
</script>"""


def install(name):
    """Install the coverage card's page script once per Overview page (each map carries its measure's words), and the
    frame that takes the moment clicked on a tile's graph to the sky of constellation `name` (ui/shell.py open_sky)."""
    sky_pick(partial(shell.open_sky, name))
    components.html(_COV_SCRIPT.replace("__BACK__", escape(ns.GEO_BACK)).replace("__NO_DATA__", escape(ns.GEO_NO_DATA))
                    .replace("__CHART_LINE__", escape(ns.GEO_CHART_LINE)),
                    height=0)


if __name__ == "__main__":
    made = {"grid": _grid_id(*world_grid()), **_worked_out(*world_grid())}
    WORLD_COAST.write_text(json.dumps(made, indent=0) + "\n", encoding="utf-8")
