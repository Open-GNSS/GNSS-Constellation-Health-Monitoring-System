"""Daily coverage map numbers for Overview's Geometry card: each tile's PDOP and satellites in view at every window of
a UTC day (scripts/coverage_map.py). The page reads the published JSON; nothing here draws."""
from datetime import date, datetime, timedelta, timezone

import numpy as np
from skyfield.api import load
from skyfield.framelib import itrs

from almanac import snapshot as almanac_snapshot
from analysis.dop_calculations import pdop_grid
from ui import almanac_status, data, geometry_data as gd, geometry_settings as gs, nutshell_settings as ns, time_range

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
    step = ns.GEO_GRID_DEG["regional" if name in ns.GEO_AREAS else "global"]
    lats, lons = np.meshgrid(np.arange(-90 + step / 2, 90, step), np.arange(-180 + step / 2, 180, step), indexing="ij")
    lats, lons = lats.ravel(), lons.ravel()
    if name not in ns.GEO_AREAS:
        return lats, lons
    inside = in_area(name, lats, lons)
    return lats[inside], lons[inside]


def counted(result, constellation, reading=None):
    """The Geometry page's in-service satellites ("In service"): those the Almanac's operating status names, less the
    satellites the page sets aside or that are still moving to their slot."""
    reading = almanac_snapshot.read_for_page() if reading is None else reading
    every = list(dict.fromkeys(result["history"]["satellite"]))
    skipped = [*result["set_aside"], *result.get("moving", {})]
    return gd.chosen_satellites(every, skipped, "In service", almanac_status.in_service_names(constellation, reading))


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
        found = gd.satellites_from_history(result["history"], counted(result, part, reading))
        names, skipped = almanac_status.in_service_names(part, reading), {*result["set_aside"], *result.get("moving", {})}
        missing += [name for name, norad in data.SATELLITES[part].items() if norad is not None and name not in found
                    and name not in skipped and (names is None or name in names)]
        if found:
            out[part] = found
    return out, missing


def counted_set(name, result, window_days=None, reading=None, other=None):
    """(label naming the satellites counted, name in words, {satellite: EarthSatellite}). BeiDou's two parts are one
    constellation to a receiver, so a BeiDou part counts both: `other` is the other part's load (loaded here if None)."""
    window_days = time_range.DEFAULT_DAYS if window_days is None else window_days
    parts = {name: result}
    if name in ns.GEO_BEIDOU:
        other_name = next(p for p in ns.GEO_BEIDOU if p != name)
        parts[other_name] = other if other is not None else data.load(other_name, window_days, None)
    reading = almanac_snapshot.read_for_page() if reading is None else reading
    satellites = {}
    for part, res in parts.items():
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


def _epoch_z(sat):
    return sat.epoch.utc_datetime().replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def file_name(name):
    return ns.GEO_BEIDOU_NAME if name in ns.GEO_BEIDOU else name


def build(name, result, day, reading=None, other=None, now=None):
    """One constellation's coverage JSON (version 1 contract); `other` is the other BeiDou part's load result."""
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
    pdop_measure = {"per_unit": PDOP_PER_UNIT, "values": [_ints(row, PDOP_PER_UNIT) for row in pdop], **summary(pdop)}
    cases = {ns.COVERAGE_CASE: {"seen": seen.tolist(), "measures": {"pdop": pdop_measure}}}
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
        "uere_m": float(gs.UERE_M),
        "grid_deg": ns.GEO_GRID_DEG[grid_key],
        "regional": regional,
        "area": area,
        "elements": elements,
        "points": {"lat": all_lats.tolist(), "lon": all_lons.tolist(), "city": city_labels},
        "sets": sets,
    }