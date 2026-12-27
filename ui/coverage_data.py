"""Daily coverage map numbers for Overview's Geometry card: each tile's PDOP and satellites in view at every window of
a UTC day (scripts/coverage_map.py). The page reads the published JSON; nothing here draws."""
from datetime import date, datetime, timedelta, timezone

import numpy as np
from skyfield.api import load
from skyfield.framelib import itrs

from almanac import snapshot as almanac_snapshot
from analysis.dop_calculations import pdop_grid
from ui import almanac_status, coverage_loss, data, geometry_data as gd, geometry_settings as gs, nutshell_settings as ns

EARTH_KM = 6371.0
_ts = load.timescale()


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
    step = ns.GEO_DETAIL_DEG["regional" if name in ns.GEO_AREAS else "global"]
    lats, lons = np.meshgrid(np.arange(-90 + step / 2, 90, step), np.arange(-180 + step / 2, 180, step), indexing="ij")
    lats, lons = lats.ravel(), lons.ravel()
    if name not in ns.GEO_AREAS:
        return lats, lons
    inside = in_area(name, lats, lons)
    return lats[inside], lons[inside]


def counted(result, constellation, reading=None, named=None):
    """The Geometry page's in-service satellites ("In service"): those the Almanac's operating status names, less the
    satellites the page sets aside or that are still moving to their slot. named: the names to take in place of those in service."""
    reading = almanac_snapshot.read_for_page() if reading is None else reading
    every = list(dict.fromkeys(result["history"]["satellite"]))
    skipped = [*result["set_aside"], *result.get("moving", {})]
    return gd.chosen_satellites(every, skipped, "In service",
                                (named or almanac_status.in_service_names)(constellation, reading))


def others_in_service(constellation, reading, load):
    """({part: {name: EarthSatellite}}, [what has no orbit data]): every other part's in-service satellites (counted),
    for the Geometry page's multi-constellation cases. load(part) is ui/data.py's load for that part. What has no orbit
    data is named, never dropped unsaid: a part whose load fails, and a satellite in service by the Almanac, not set
    aside, yet without an element set."""
    out, missing = {}, []
    for part in data.SATELLITES:
        if part == constellation:
            continue
        try:
            result = load(part)
        except ValueError:
            missing.append(part)
            continue
        found = gd.satellites_from_history(result["history"], counted(result, part, reading))
        names, skipped = almanac_status.in_service_names(part, reading), {*result["set_aside"], *result.get("moving", {})}
        missing += [name for name, norad in data.SATELLITES[part].items() if norad is not None and name not in found
                    and name not in skipped and name in names]
        if found:
            out[part] = found
    return out, missing


def _parts(name, result, other):
    """{part: its load}: BeiDou's two parts are one constellation to a receiver; `other` is the other part's load
    (loaded here if None)."""
    if name not in ns.GEO_BEIDOU:
        return {name: result}
    other_name = next(p for p in ns.GEO_BEIDOU if p != name)
    return {name: result, other_name: other if other is not None else data.load(other_name)}


def silent_set(name, result, reading=None, other=None):
    """{satellite: EarthSatellite} for those counted_set leaves out only because their operating status is not known, while
    a source says they are in use (ui/almanac_status.py silent_names): their loss is worked out too (ui/coverage_loss.py)."""
    reading, satellites = almanac_snapshot.read_for_page() if reading is None else reading, {}
    for part, res in _parts(name, result, other).items():
        satellites.update(gd.satellites_from_history(res["history"], counted(res, part, reading, almanac_status.silent_names)))
    return satellites


def counted_set(name, result, reading=None, other=None):
    """(label naming the satellites counted, name in words, {satellite: EarthSatellite}). A BeiDou part counts both
    (_parts)."""
    reading = almanac_snapshot.read_for_page() if reading is None else reading
    satellites = {}
    for part, res in _parts(name, result, other).items():
        satellites.update(gd.satellites_from_history(res["history"], counted(res, part, reading)))
    counted_words = ns.GEO_IN_SERVICE if reading["snapshot"] is not None else ns.GEO_STATUS_NOT_READ
    words = ns.GEO_BEIDOU_NAME if name in ns.GEO_BEIDOU else name
    return counted_words.format(names=", ".join(satellites)), words, satellites


def day_times(day, window_minutes):
    """Window instants from 00:00 UTC of `day`, every window_minutes, for 24 hours."""
    assert 1440 % window_minutes == 0, "window_minutes must divide 1440"
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    count = 1440 // window_minutes
    return [start + timedelta(minutes=window_minutes * i) for i in range(count)]


def day_grid(satellites, lats, lons, times, mask_deg):
    """(pdop [points, windows], seen [points, windows]): propagate once, then pdop_grid per window."""
    lats, lons = np.asarray(lats, float), np.asarray(lons, float)
    n_points, n_windows = len(lats), len(times)
    pdop = np.full((n_points, n_windows), np.nan)
    seen = np.zeros((n_points, n_windows), dtype=int)
    if not satellites:
        return pdop, seen
    at = _ts.from_datetimes(times)
    positions = np.stack([sat.at(at).frame_xyz(itrs).km for sat in satellites.values()])
    for i in range(n_windows):
        window_pdop, window_seen = pdop_grid(positions[:, :, i], lats, lons, mask_deg)
        pdop[:, i] = window_pdop
        seen[:, i] = window_seen
    return pdop, seen


def summary(pdop):
    """Per point of a [points, windows] array of one measure (NaN = no position): the day's best and worst with their
    windows, its average over the windows that gave a position, and no_fix, the count of windows that did not."""
    pdop = np.asarray(pdop, float)
    best, best_at, worst, worst_at, mean, no_fix = [], [], [], [], [], []
    for row in pdop:
        nan = np.isnan(row)
        no_fix.append(int(nan.sum()))
        if not (~nan).any():
            mean.append(None)
            best.append(None)
            best_at.append(None)
            worst.append(None)
            worst_at.append(0)
            continue
        valid = np.flatnonzero(~nan)
        mean.append(round(float(row[valid].mean()), 4))
        at_best = valid[np.argmin(row[valid])]
        best.append(round(float(row[at_best]), 4))   # 4 places: a colour never flips at a band edge
        best_at.append(int(at_best))
        if nan.any():
            worst.append(None)
            worst_at.append(int(np.flatnonzero(nan)[0]))
        else:
            at_worst = valid[np.argmax(row[valid])]
            worst.append(round(float(row[at_worst]), 4))
            worst_at.append(int(at_worst))
    return {"best": best, "best_at": best_at, "worst": worst, "worst_at": worst_at, "mean": mean, "no_fix": no_fix}


PDOP_PER_UNIT = 100   # the file keeps PDOP as whole hundredths: 1.53 is 153


def _ints(row, per_unit):
    """A day line as the file keeps it: whole steps of 1/per_unit, None for no position."""
    return [None if np.isnan(v) else int(round(v * per_unit)) for v in row]


METRES_PER_UNIT = 100   # the file keeps metres as whole centimetres: 1.44 m is 144
_CASE_UERE = {"alone/single": "own_single", "multi/single": "multi_single", "alone/dual": "own_dual",
              "multi/dual": "multi_dual"}   # ns.COVERAGE_CASE as uere-model's day_cases names it


def _metres_case(name, satellites, reading, uere, lats, lons, times, mask_deg, area_at=None):
    """uere-model's day_cases for the case the maps show (ns.COVERAGE_CASE) alone. Other constellations' satellites
    are asked for only by a multi-constellation case: a constellation alone is worked out from its own. area_at: as
    day_cases takes it."""
    from ui import uere_data, uere_settings as us   # uere_data reads this module: imported here, not at the top

    kind = _CASE_UERE[ns.COVERAGE_CASE]
    others = {}
    if kind.startswith("multi"):
        others, _ = others_in_service(name, reading, data.load)
        if name in ns.GEO_BEIDOU:   # BeiDou's two parts are both "own" here, as counted_set counts them
            for part in ns.GEO_BEIDOU:
                others.pop(part, None)
    case = uere_data.day_cases(satellites, others, uere["dual"], uere["accuracy"], uere["gim"], uere["coeffs"], lats,
                               lons, times, mask_deg, uere["map_day"], us.CONSTELLATION_LETTER[name],
                               uere["factors"], kinds=(kind,), area_at=area_at)[kind]
    if case["no_data"]:
        raise ValueError(f"no position error for {name}: {case['no_data']}")
    return case


def metres_measure(name, satellites, reading, uere, lats, lons, times, mask_deg):
    """(the case's "metres" measure, what it was made from): each point's 3D position error (1 sigma) at every window
    from uere-model's day_cases, and its best, worst and mean as summary gives them for PDOP."""
    from ui import uere_data, uere_settings as us

    case = _metres_case(name, satellites, reading, uere, lats, lons, times, mask_deg)
    sigma, letter = case["sigma"], us.CONSTELLATION_LETTER[name]
    # its own satellites in view: day_cases leaves out a satellite that flags itself, which PDOP's count keeps
    measure = {"per_unit": METRES_PER_UNIT, "values": [_ints(row, METRES_PER_UNIT) for row in sigma], **summary(sigma),
               "seen": case["seen"].tolist()}
    made_from = {"ionosphere": uere["sources"]["ionosphere"], "broadcast_model": uere["sources"]["broadcast_model"],
                 "sis_source": us.SIS_SOURCE, "iono_words": uere_data.iono_words(letter, uere["coeffs"]),
                 # its own area's figure and the one outside (us.SIS_IN_AREA_M), for the card's words; None: one everywhere
                 "sis_area_m": ([us.SIS_IN_AREA_M[letter], us.SIS_PUBLISHED_M[letter]]
                                if us.SIS_SOURCE == "published" and letter in us.SIS_IN_AREA_M else None),
                 "flagged": case["flagged"], "iono_without_map": case["iono_without_map"]}
    return measure, made_from


def drawn_centres(lats, lons, detail_deg, draw_deg):
    """(lats, lons) of the drawing squares inside each detail square centred at (lats, lons): square by square in the
    order given, each one's from south to north, west to east. Drawing square f lies in detail square f // k², k the
    number of drawing squares along a detail square's side."""
    k = round(detail_deg / draw_deg)
    if k < 1 or abs(k * draw_deg - detail_deg) > 1e-9:
        raise ValueError(f"a {detail_deg}° square does not hold whole {draw_deg}° squares")
    offsets = [-detail_deg / 2 + (j + 0.5) * draw_deg for j in range(k)]
    return ([lat + dy for lat in lats for dy in offsets for _ in offsets],
            [lon + dx for lon in lons for _ in offsets for dx in offsets])


def fine_file(name, day):
    """The drawing grid's file for one constellation and day, e.g. GPS-fine-2026-12-21 (its name ends with the day, as
    the job's clean-up keeps three days by it)."""
    return f"{file_name(name)}-fine-{day.isoformat()}"


def build_fine(name, result, day, detail, reading=None, other=None, uere=None, now=None):
    """The drawing grid's colours for one constellation's day (version 1): each square of `detail` (build's payload)
    cut into squares of ns.GEO_DRAW_DEG, each with its own best, worst and mean of the day in the measure the maps show
    (ns.GEO_MEASURE), worked out at its centre as the detail squares are. Only those three: a hover reads the detail."""
    now = datetime.now(timezone.utc) if now is None else now
    points = detail["points"]
    tiles = [i for i, city in enumerate(points["city"]) if city is None]
    lats, lons = drawn_centres([points["lat"][i] for i in tiles], [points["lon"][i] for i in tiles],
                               float(detail["grid_deg"]), ns.GEO_DRAW_DEG)
    _, _, satellites = counted_set(name, result, reading=reading, other=other)
    if not satellites:
        raise ValueError(f"no satellites to count for {name}")
    times = day_times(date.fromisoformat(detail["day"]), int(detail["window_minutes"]))
    mask_deg = float(detail["mask_deg"])
    if ns.GEO_MEASURE == "metres":
        if uere is None:
            raise ValueError("no position error inputs")
        # a small square counts as in the service area when its tile does: the tile's figures are what a hover reads
        per_tile = len(lats) // max(1, len(tiles))
        held_by = tuple(np.repeat([points[key][i] for i in tiles], per_tile) for key in ("lat", "lon"))
        values = _metres_case(name, satellites, reading, uere, lats, lons, times, mask_deg, area_at=held_by)["sigma"]
    else:
        values = day_grid(satellites, lats, lons, times, mask_deg)[0]
    day_summary = summary(values)
    return {"version": 1, "constellation": detail["constellation"], "made": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "day": detail["day"], "measure": ns.GEO_MEASURE, "case": ns.COVERAGE_CASE,
            "grid_deg": detail["grid_deg"], "draw_deg": ns.GEO_DRAW_DEG, "detail_points": len(tiles),
            # the page pairs the two files by these
            **{key: (detail.get("uere") or {}).get(key) for key in ("sis_area_m", "iono_words")},
            **{key: day_summary[key] for key in ("best", "worst", "mean")}}


def _epoch_z(sat):
    return sat.epoch.utc_datetime().replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def file_name(name):
    return ns.GEO_BEIDOU_NAME if name in ns.GEO_BEIDOU else name


def day_file(name, day):
    """One constellation's file for one UTC day, e.g. GPS-2026-12-19, as uere-data names them: tomorrow's (made at
    23:35 UTC) never replaces today's while today lasts."""
    return f"{file_name(name)}-{day.isoformat()}"


def build(name, result, day, reading=None, other=None, now=None, uere=None):
    """One constellation's coverage JSON (version 2 contract); `other` is the other BeiDou part's load result. uere:
    scripts/uere_map.py inputs(day), and the case's position error in metres is worked out beside PDOP by uere-model's
    day_cases (ui/uere_data.py); without it the file holds PDOP alone."""
    now = datetime.now(timezone.utc) if now is None else now
    regional = name in ns.GEO_AREAS
    mask_deg = float(gs.ELEVATION_MASK_DEG)
    window_minutes = ns.COVERAGE_WINDOW_MINUTES
    times = day_times(day if isinstance(day, date) else date.fromisoformat(str(day)), window_minutes)
    start = times[0]
    lats, lons = cells(name)
    outside = []
    if regional:
        found = [(c, *gs.CITIES[c]) for c in ns.GEO_OUTSIDE.get(name, [])]
        away = ~in_area(name, [la for _, la, _ in found], [lo for _, _, lo in found])
        outside = [city for city, out in zip(found, away) if out]
    all_lats = np.concatenate([lats, [la for _, la, _ in outside]]) if len(outside) else lats
    all_lons = np.concatenate([lons, [lo for _, _, lo in outside]]) if len(outside) else lons
    city_labels = [None] * len(lats) + [c for c, _, _ in outside]
    country, reach = ns.GEO_AREAS.get(name, ("", 0))
    area = ns.GEO_AREA_WORDS["regional" if regional else "global"].format(country=country, km=reach)
    grid_key = "regional" if regional else "global"
    label, words, satellites = counted_set(name, result, reading=reading, other=other)
    if not satellites:   # nothing to count: the job keeps yesterday's file rather than publish an empty map
        raise ValueError(f"no satellites to count for {name}")
    elements = {sat_name: _epoch_z(sat) for sat_name, sat in satellites.items()}
    pdop, seen = day_grid(satellites, all_lats, all_lons, times, mask_deg)
    # A set holds its cases (alone or multi, single or dual frequency; the job works out ns.COVERAGE_CASE today), each
    # its satellites in view and its measures (PDOP today; uere-model adds position error in metres beside it).
    measures = {"pdop": {"per_unit": PDOP_PER_UNIT, "values": [_ints(row, PDOP_PER_UNIT) for row in pdop], **summary(pdop)}}
    made_from = None
    if uere is not None:
        measures["metres"], made_from = metres_measure(name, satellites, reading, uere, all_lats, all_lons, times, mask_deg)
    cases = {ns.COVERAGE_CASE: {"seen": seen.tolist(), "measures": measures}}
    sets = [{"label": label, "words": words, "satellites": list(satellites), "cases": cases}]
    constellation = ns.GEO_BEIDOU_NAME if name in ns.GEO_BEIDOU else name
    day_s = start.date().isoformat()
    return {
        "version": 2,
        "constellation": constellation,
        "made": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "day": day_s,
        "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_minutes": window_minutes,
        "windows": 1440 // window_minutes,
        "mask_deg": mask_deg,
        "grid_deg": ns.GEO_DETAIL_DEG[grid_key],
        "regional": regional,
        "area": area,
        "elements": elements,
        "points": {"lat": all_lats.tolist(), "lon": all_lons.tolist(), "city": city_labels},
        "sets": sets,
        "uere": made_from,
        coverage_loss.KEY: coverage_loss.figures(satellites, lats, lons, times, mask_deg, day_grid,   # the area's own tiles only
                                                 silent_set(name, result, reading=reading, other=other)),
    }