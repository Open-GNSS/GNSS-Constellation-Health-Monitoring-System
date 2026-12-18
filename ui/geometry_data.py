"""The Geometry page's numbers, worked out with the existing analysis functions (analysis/dop_calculations.py,
analysis/raan_analysis.py). Nothing here draws, and nothing reads the clock: the caller passes the time.

Satellites are placed from each one's newest element set in the history (orbit history data plus any fresh rows),
the same rows the other pages use.
"""
import re
from datetime import timedelta, timezone

import numpy as np
import pandas as pd
from skyfield.api import EarthSatellite, load, wgs84

from analysis.dop_calculations import calculate_dop_for_location
from analysis.meo_geometry import plane_drift
from config.meo_nominal import NOMINAL
from analysis.raan_analysis import circular_mean_deg
from config.config import (BEIDOU3_SERVICE_REQUIREMENTS, DEFAULT_PARAMS, NAVIK_SERVICE_REQUIREMENTS, R_EARTH,
                           QZSS_SERVICE_REQUIREMENTS)
from ui import geometry_settings as gs
from ui.signal_settings import CIVIL_BANDS

REQUIREMENTS = {"NavIC": NAVIK_SERVICE_REQUIREMENTS, "QZSS": QZSS_SERVICE_REQUIREMENTS,
                "BeiDou-3": BEIDOU3_SERVICE_REQUIREMENTS}
DOP_KEYS = [key for key, _, _ in gs.DOP_MEASURES]
_ts = load.timescale()


def satellites_from_history(history, names):
    """{name: EarthSatellite} from each named satellite's newest element set that has its two lines."""
    rows = history[history["satellite"].isin(names)].dropna(subset=["TLE_LINE1", "TLE_LINE2"])
    newest = rows.loc[rows.groupby("satellite")["EPOCH"].idxmax()]
    return {row.satellite: EarthSatellite(row.TLE_LINE1, row.TLE_LINE2, row.satellite, _ts)
            for row in newest.itertuples()}


def orbit_types(health, history):
    """{name: 'GEO' | 'IGSO' | 'QZO'}: the health table's type, else the history's own (for satellites set aside)."""
    newest = history.sort_values("EPOCH").drop_duplicates("satellite", keep="last")   # each one's newest row
    types = dict(zip(newest["satellite"], newest["type"]))
    types.update(dict(zip(health["Satellite"], health["Type"])))
    return types


def chosen_satellites(names, set_aside, choice, in_service=None):
    """The satellites the page counts: all of them, or ("In service") those whose operating status is in service, less
    those set aside. in_service None means the status was not read: then only the set-aside ones are left out."""
    if choice == "All":
        return list(names)
    return [n for n in names if n not in set_aside and (in_service is None or n in in_service)]


def error_metres(dop, uere_m=gs.UERE_M):
    """The position error a DOP value gives, in metres: DOP x the error of one distance measurement (None without a DOP)."""
    return None if dop is None else dop * uere_m


def dop_rows(satellites, places, when, mask_deg, uere_m=gs.UERE_M):
    """One row per place: place, lat, lon, seen (satellites in view), each DOP value (None without a position), and
    metres (the 3D position error, PDOP × uere_m) and ground_metres (HDOP × uere_m)."""
    rows = []
    for place, (lat, lon) in places.items():
        dop, seen, _ = calculate_dop_for_location(satellites, lat, lon, when, elevation_mask_deg=mask_deg)
        values = {key: (dop[key] if dop else None) for key in DOP_KEYS}
        rows.append({"place": place, "lat": lat, "lon": lon, "seen": len(seen), **values,
                     "metres": error_metres(values["PDOP"], uere_m),
                     "ground_metres": error_metres(values["HDOP"], uere_m)})
    return rows


def dual_frequency(payload):
    """The set of satellite names whose tracked signals cover at least two different civil bands that day, or None when
    the payload has no satellites list (unreadable). Malformed rows are skipped, as ui/signals_view.py does."""
    rows = payload.get("satellites") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return None
    tracked = {}   # a satellite can have a row per signal ID it was heard under that day: its bands are put together
    for row in rows:
        if not isinstance(row, dict) or "satellite" not in row or not isinstance(row.get("signals"), dict):
            continue
        bands = CIVIL_BANDS.get(str(row.get("signal_id") or "")[:1], {})
        tracked.setdefault(row["satellite"], set()).update(bands[name] for name in row["signals"] if name in bands)
    return {name for name, found in tracked.items() if len(found) >= 2}


def best_place(rows):
    """The place with the lowest position error among dop_rows' rows (the first of equals); None when none of them
    has a position."""
    fixed = [row for row in rows if row["metres"] is not None]
    return min(fixed, key=lambda row: row["metres"])["place"] if fixed else None


def _steps(start, hours, step_minutes):
    return [start + timedelta(minutes=i * step_minutes) for i in range(int(hours * 60 / step_minutes) + 1)]


def dop_series(satellites, lat, lon, end, mask_deg, hours=gs.TREND_HOURS, step_minutes=gs.TREND_STEP_MINUTES):
    """DOP and satellites in view at one place over the `hours` before `end`: a table with a row per step."""
    rows = []
    for when in _steps(end - timedelta(hours=hours), hours, step_minutes):
        dop, seen, _ = calculate_dop_for_location(satellites, lat, lon, when, elevation_mask_deg=mask_deg)
        rows.append({"time": when, "seen": len(seen), **{key: (dop[key] if dop else None) for key in DOP_KEYS}})
    return pd.DataFrame(rows)


def sky_frames(satellites, lat, lon, start, mask_deg, hours=gs.SKY_HOURS, step_minutes=gs.SKY_STEP_MINUTES):
    """Where each satellite in view sits in the sky at one place, a frame per step from `start`.

    [{"time", "gdop" (None without a position), "satellites": [(name, azimuth, elevation), ...]}]."""
    frames = []
    for when in _steps(start, hours, step_minutes):
        dop, names, positions = calculate_dop_for_location(satellites, lat, lon, when, elevation_mask_deg=mask_deg)
        # positions leaves out satellites it could not place, so pair the ones in view with the names in view
        above = [p for p in positions if p["elevation"] > mask_deg]
        seen = [(name, p["azimuth"], p["elevation"]) for name, p in zip(names, above)]
        frames.append({"time": when, "gdop": dop["GDOP"] if dop else None, "satellites": seen})
    return frames


def sky_paths(satellites, lat, lon, start, hours=gs.SKY_HOURS, step_minutes=gs.SKY_STEP_MINUTES):
    """Where each satellite sits in the sky at one place, a step at a time from `start` (the steps of sky_frames):
    {name: (azimuths, elevations)} in degrees, below the horizon as well."""
    steps, observer = _ts.from_datetimes(_steps(start, hours, step_minutes)), wgs84.latlon(lat, lon)
    paths = {}
    for name, sat in satellites.items():
        elevation, azimuth, _ = (sat - observer).at(steps).altaz()
        paths[name] = (list(azimuth.degrees), list(elevation.degrees))
    return paths


def ground_tracks(satellites, now, window, hours=gs.TRACK_HOURS, step_minutes=gs.TRACK_STEP_MINUTES):
    """({name: {"time", "lat", "lon", "height"}} over the next or past day, {name: (lat, lon) now}).

    lat and lon are the point on the ground under the satellite, in degrees; height is km above the ground there."""
    start = now if window == gs.TRACK_WINDOWS[0] else now - timedelta(hours=hours)
    times = _steps(start, hours, step_minutes)
    steps, at_now = _ts.from_datetimes(times), _ts.from_datetime(now)
    tracks, here = {}, {}
    for name, sat in satellites.items():
        under = wgs84.geographic_position_of(sat.at(steps))
        tracks[name] = {"time": times, "lat": list(under.latitude.degrees), "lon": list(under.longitude.degrees),
                        "height": list(under.elevation.km)}
        point = wgs84.subpoint_of(sat.at(at_now))
        here[name] = (point.latitude.degrees, point.longitude.degrees)
    return tracks, here


def windows_from(above, times):
    """[(rise, set), ...] from a True/False per time step: each stretch of True from its first step to the first step
    below the mask after it (so a pass seen at one step still lasts one step). A stretch still running at the end of
    `times` ends at the last step (the picture gives even that a step's width)."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], np.asarray(above, dtype=int), [0]))))
    last = len(times) - 1
    return [(times[start], times[min(end, last)]) for start, end in zip(edges[0::2], edges[1::2])]


def view_windows(satellites, lat, lon, start, mask_deg, hours=gs.NEXT_HOURS, step_minutes=gs.NEXT_STEP_MINUTES,
                 before_hours=0):
    """When each satellite is above the elevation mask at one place over the next `hours` (and the `before_hours`
    before `start`), to the step.

    [{"satellite", "in_view" (above the mask at `start`), "windows": [(rise, set), ...], "throughout" (one window
    covers the whole span: it neither rises nor sets in it)}]; a window under way when the span starts starts there,
    and one still going at its end ends there."""
    times = _steps(start - timedelta(hours=before_hours), hours + before_hours, step_minutes)
    at_start = before_hours * 60 // step_minutes
    steps, observer = _ts.from_datetimes(times), wgs84.latlon(lat, lon)
    rows = []
    for name, sat in satellites.items():
        above = (sat - observer).at(steps).altaz()[0].degrees > mask_deg   # strictly above, as position quality counts
        windows = windows_from(above, times)
        rows.append({"satellite": name, "in_view": bool(above[at_start]), "windows": windows,
                     "throughout": windows == [(times[0], times[-1])]})
    return rows


def share_in_view(satellites, groups, lat, lon, now, mask_deg, hours=gs.SHARE_HOURS, step_minutes=gs.SHARE_STEP_MINUTES):
    """What share of each group's satellites is above the elevation mask at one place, a step at a time from `hours`
    before `now` to `hours` after it. groups: [(group, [names])], as figures.geometry.by_orbit gives them.

    (times, [{"group", "names" (those with a position), "share": [0 to 1 per step]}]); a group with none is left out."""
    times = _steps(now - timedelta(hours=hours), 2 * hours, step_minutes)
    steps, observer = _ts.from_datetimes(times), wgs84.latlon(lat, lon)
    above = {}
    for name, sat in satellites.items():
        above[name] = np.asarray((sat - observer).at(steps).altaz()[0].degrees) > mask_deg   # strictly, as everywhere
    out = []
    for group, names in groups:
        names = [n for n in names if n in above]
        if names:
            out.append({"group": group, "names": names, "share": list(np.mean([above[n] for n in names], axis=0))})
    return times, out


def _from(row, now):
    """The windows under way at `now` or still to come (all of them without a `now`): those that set after it."""
    return [window for window in row["windows"] if now is None or window[1] > now]


def next_rise(row, now=None):
    """When a satellite next comes into view (after the window it is in now, if it is in view): None if it does not."""
    ahead = _from(row, now)
    later = ahead[1:] if row["in_view"] else ahead
    return later[0][0] if later else None


def timeline_order(rows, now=None):
    """In view now first (setting soonest first), then the rest by their next rise; those not in view again last."""
    def key(row):
        ahead = _from(row, now)
        if row["in_view"]:
            return (0, ahead[0][1])
        return (1, ahead[0][0]) if ahead else (2, 0)
    return sorted(rows, key=key)


_COORDINATE = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*°?\s*([NSEW]?)", re.IGNORECASE)


def parse_place(text):
    """(latitude, longitude) in degrees from what a reader typed: '28.61, 77.21', '28.61 77.21' or
    '28.61 N, 77.21 E'. South and west are negative. Anything else raises a ValueError that says, in plain words,
    what to change."""
    parts = [p for p in re.split(r"\s*[,;]\s*|\s+(?=[+-]?\d)", (text or "").strip()) if p]
    if not parts:
        raise ValueError(f"Enter a latitude and a longitude, for example {gs.PLACE_EXAMPLE}.")
    if len(parts) != 2:
        raise ValueError(f"Enter two numbers, latitude then longitude, for example {gs.PLACE_EXAMPLE}.")
    values = []
    for part, (name, signs, limit) in zip(parts, (("Latitude", "NS", 90), ("Longitude", "EW", 180))):
        found = _COORDINATE.fullmatch(part)
        if not found:
            raise ValueError(f"{name}: “{part}” is not a number of degrees.")
        value, letter = float(found[1]), found[2].upper()
        if letter and letter not in signs:
            raise ValueError(f"{name} is {' or '.join(signs)}, not {letter}: latitude first, then longitude.")
        if letter and value < 0:
            raise ValueError(f"{name}: use a minus sign or {signs[1]}, not both.")
        value = -value if letter == signs[1] else value
        if abs(value) > limit:
            raise ValueError(f"{name} must be between -{limit} and {limit} degrees; {value:g} is outside that.")
        values.append(value)
    return tuple(values)


def central_longitudes(history, names, since):
    """The central longitude of each satellite's ground track, from one element set a week since `since`.

    As app.py's historical central longitude: a day of track around the element set's epoch, its circular mean.
    A table: satellite, EPOCH, central_lon (degrees east, -180 to 180)."""
    rows = history[history["satellite"].isin(names) & (history["EPOCH"] >= since)].dropna(subset=["TLE_LINE1", "TLE_LINE2"])
    out = []
    for name, own in rows.groupby("satellite"):
        week = own["EPOCH"].dt.isocalendar()
        for row in own.groupby([week["year"], week["week"]]).first().itertuples():
            epoch = row.EPOCH.tz_localize(timezone.utc) if row.EPOCH.tzinfo is None else row.EPOCH
            times = _steps(epoch - timedelta(hours=gs.CENTRAL_LON_HALF_HOURS), 2 * gs.CENTRAL_LON_HALF_HOURS,
                           gs.CENTRAL_LON_STEP_MINUTES)[:-1]
            sat = EarthSatellite(row.TLE_LINE1, row.TLE_LINE2, name, _ts)
            lons = wgs84.subpoint(sat.at(_ts.from_datetimes(times))).longitude.degrees
            out.append({"satellite": name, "EPOCH": row.EPOCH, "central_lon": (circular_mean_deg(lons) + 180) % 360 - 180})
    return pd.DataFrame(out, columns=["satellite", "EPOCH", "central_lon"])


def targets(constellation, name, orbit_type, params):
    """What each trend should be for one satellite: {history column: (low, high)}, only where a target is set.

    Tilt: the configured range, else the target plus or minus the satellite's own inclination tolerance, else the
    constellation's. Height: the configured semi-major axis, less Earth's radius, plus or minus its tolerance.
    Drift: within the drift tolerance for its orbit type. Centre: its slot's longitude plus or minus the configured
    tolerance."""
    p = {**DEFAULT_PARAMS, **params}
    req = REQUIREMENTS.get(constellation, {}).get(name, {})
    out = {}
    target = req.get("inclination", req.get("inclination_target_deg"))
    if "inclination_target_deg_range" in req:
        out["INCLINATION"] = tuple(req["inclination_target_deg_range"])
    elif target is not None:
        tol = req.get("inclination_tol_deg", p["inclination_tolerance"])
        out["INCLINATION"] = (target - tol, target + tol)
    if "sma_km" in req:
        out["altitude_km"] = (req["sma_km"] - R_EARTH - req["sma_tol_km"], req["sma_km"] - R_EARTH + req["sma_tol_km"])
    drift = p["drift_tolerance_gso"] if orbit_type == "GEO" else gs.DRIFT_TOLERANCE_IGSO
    out["LonDrift_deg_per_day"] = (-drift, drift)
    slot = req.get("longitude", req.get("central_longitude_deg"))
    if slot is not None and "longitude_tol_deg" in req:
        out["central_lon"] = (slot - req["longitude_tol_deg"], slot + req["longitude_tol_deg"])
    elif slot is not None:
        out["central_lon"] = (slot, slot)
    return out


def clicked_place(point):
    """(latitude, longitude) of a click on the ground map. The click layer's squares carry their (lat, lon); tracks and
    markers carry words, so for those the point's own position is used."""
    custom = point.get("customdata")
    numbers = custom is not None and len(custom) == 2 and all(isinstance(v, (int, float)) for v in custom)
    return tuple(custom) if numbers else (point["y"], point["x"])


def plane_rows(system, meo_rows):
    """[{plane, count, spacing_deg, offset, offset_limit, rate, gap, gap_limit}] for a medium-orbit system, one per plane,
    from analysis.meo_geometry's rows (the Overview's own): how far each plane's node is from planes spaced
    `spacing_deg` apart (360 / planes: 120 for BeiDou-3, GLONASS and Galileo, 60 for GPS). Ground-track groups
    (analysis/raan_analysis.py) cannot be made for a medium orbit, which goes round the Earth twice a day."""
    spacing = NOMINAL[system]["plane_spacing_deg"].value
    return [{"plane": plane, "count": sum(row["plane"] == plane for row in meo_rows), "spacing_deg": spacing, **drift}
            for plane, drift in sorted(plane_drift(system, meo_rows).items())]
