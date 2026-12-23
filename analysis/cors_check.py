"""Measured position error at a reference station: its published position, the solver's positions, and the error per
window. Pure functions; scripts/cors_check.py fetches the files and runs the solver.

Error = solved position - published position, turned into local east, north and up at the station. H = sqrt(E² + N²)
(horizontal), V = |U| (vertical). Each window reports the median (50th) and 95th percentile of H and V over the epochs
solved in it, the median satellite count and the share of the receiver's recorded epochs that gave a position.
"""
import math
from datetime import datetime, timedelta, timezone

import numpy as np

A_M = 6378137.0                 # GRS80 / WGS84 semi-major axis (the IGS frames use GRS80; the difference is < 0.1 mm)
F = 1 / 298.257222101           # GRS80 flattening
E2 = F * (2 - F)
YEAR_DAYS = 365.25              # IGS velocities are per Julian year


def lat_lon(xyz):
    """(latitude, longitude) in degrees of an Earth-fixed position in metres (GRS80, iterated to < 1e-12 rad)."""
    x, y, z = xyz
    p = math.hypot(x, y)
    lat = math.atan2(z, p * (1 - E2))
    for _ in range(10):
        n = A_M / math.sqrt(1 - E2 * math.sin(lat) ** 2)
        lat_next = math.atan2(z + E2 * n * math.sin(lat), p)
        if abs(lat_next - lat) < 1e-12:
            lat = lat_next
            break
        lat = lat_next
    return math.degrees(lat), math.degrees(math.atan2(y, x))


def enu_rotation(lat_deg, lon_deg):
    """3×3 matrix turning an Earth-fixed difference into local (east, north, up) at the place."""
    lat, lon = math.radians(lat_deg), math.radians(lon_deg)
    sl, cl, sp, cp = math.sin(lon), math.cos(lon), math.sin(lat), math.cos(lat)
    return np.array([[-sl, cl, 0.0], [-sp * cl, -sp * sl, cp], [cp * cl, cp * sl, sp]])


def reference_position(row, when):
    """The station's antenna reference point, Earth-fixed metres, at `when` (UTC datetime): the published marker position
    at its epoch, moved by its velocity, plus the antenna's height and offsets above the marker (eccentricity, up/north/
    east). The solver gives the antenna's position when no antenna offset is passed to it, so this is what it is compared
    with. `row`: a station row of evidence/cors_stations.csv (strings)."""
    epoch = datetime.fromisoformat(row["epoch"]).replace(tzinfo=timezone.utc)
    years = (when - epoch).total_seconds() / 86400 / YEAR_DAYS
    marker = np.array([float(row[k]) for k in ("x", "y", "z")]) + years * np.array([float(row[k]) for k in ("vx", "vy", "vz")])
    lat, lon = lat_lon(marker)
    une = [float(row[k] or 0) for k in ("ecc_u", "ecc_n", "ecc_e")]
    return marker + enu_rotation(lat, lon).T @ np.array([une[2], une[1], une[0]])


def read_positions(text, leap_seconds):
    """[(UTC datetime, Earth-fixed xyz metres, satellites used)] from rnx2rtkp's x/y/z-ecef output with calendar time
    (-e -t), its own lines starting "%" skipped. Times in GPS time (the default) are turned into UTC with `leap_seconds`
    (GPS time minus UTC); times already in UTC are kept. Only single-point solutions (quality 5) are kept."""
    shift = None
    rows = []
    for line in text.splitlines():
        if line.startswith("%"):
            words = line[1:].split()
            if words and words[0] in ("GPST", "UTC") and "x-ecef(m)" in words:
                shift = timedelta(seconds=leap_seconds if words[0] == "GPST" else 0)
            continue
        if not line.strip():
            continue
        if shift is None:
            raise ValueError("not rnx2rtkp x/y/z-ecef output with calendar time: no '%  GPST  x-ecef(m)' header line")
        f = line.split()
        if int(f[5]) != 5:
            continue
        when = datetime.strptime(f"{f[0]} {f[1]}", "%Y/%m/%d %H:%M:%S.%f").replace(tzinfo=timezone.utc) - shift
        rows.append((when, np.array([float(f[2]), float(f[3]), float(f[4])]), int(f[6])))
    return rows


def recorded_epochs(rinex_text, leap_seconds):
    """[UTC datetime] of every epoch the receiver recorded (RINEX 3 epoch lines with flag 0 or 1), from GPS time.
    Raises ValueError when a line cannot be read or none is found."""
    shift = timedelta(seconds=leap_seconds)
    out = []
    for line in rinex_text.splitlines():
        if line.startswith(">"):
            f = line[1:].split()   # year month day hour minute second flag satellites
            if len(f) >= 7 and f[6] in ("0", "1"):
                y, mo, d, h, mi = (int(v) for v in f[:5])
                out.append(datetime(y, mo, d, h, mi, tzinfo=timezone.utc) + timedelta(seconds=float(f[5])) - shift)
    if not out:
        raise ValueError("no epoch lines read from the observation file")
    return out


def recorded_constellations(rinex_text):
    """The constellation letters the receiver recorded at least one satellite of (RINEX 3 satellite lines)."""
    return {line[0] for line in rinex_text.partition("END OF HEADER")[2].splitlines() if line[:1].isalpha()}


def sigma_3d(h50, v50):
    """The 1σ 3D error that normal errors with these medians have: σ per horizontal axis = H50 / 1.1774 (the median of a
    2-axis Rayleigh), σ up = V50 / 0.6745 (the median of |normal|), σ_3D = sqrt(2 σ_h² + σ_v²). The figure the model's
    one-standard-deviation position error is compared with (uere-model check at IISC, 17 Dec 2026)."""
    return math.sqrt(2 * (h50 / 1.1774) ** 2 + (v50 / 0.6745) ** 2)


def _r(value, places=2):
    return None if value is None else round(float(value), places)


def _stats(h, v, sats, solved, recorded):
    if not recorded:
        return None
    if not solved:
        return {"h50": None, "h95": None, "v50": None, "v95": None, "sats": None, "availability": 0.0}
    return {"h50": _r(np.percentile(h, 50)), "h95": _r(np.percentile(h, 95)), "v50": _r(np.percentile(v, 50)),
            "v95": _r(np.percentile(v, 95)), "sats": _r(np.median(sats), 1),
            "availability": _r(min(solved / recorded, 1.0), 3)}


def summarise(positions, recorded, reference, day, window_minutes):
    """The day's and each window's error statistics for one constellation at one station.

    positions: read_positions' rows; recorded: recorded_epochs' times; reference: reference_position's xyz; day: the UTC
    date; window_minutes divides 1440. Rows outside the UTC day are left out. Returns {"epochs_solved",
    "epochs_recorded", "h50", "h95", "v50", "v95", "sats50", "availability", "sigma_3d", "windows": {key: [one per
    window]}}; a window the receiver recorded nothing in is null in every list, one it recorded in but gave no position
    has availability 0 and null errors. With no position all day the day's error keys are null."""
    assert 1440 % window_minutes == 0, "window_minutes must divide 1440"
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    count = 1440 // window_minutes

    def window(when):
        k = (when - start).total_seconds() // (window_minutes * 60)
        return int(k) if 0 <= k < count else None

    lat, lon = lat_lon(reference)
    rot = enu_rotation(lat, lon)
    kept = [(window(t), rot @ (xyz - reference), n) for t, xyz, n in positions if window(t) is not None]
    rec = [window(t) for t in recorded if window(t) is not None]
    h = np.array([math.hypot(e[0], e[1]) for _, e, _ in kept])
    v = np.array([abs(e[2]) for _, e, _ in kept])
    n = np.array([s for _, _, s in kept])
    k = np.array([w for w, _, _ in kept], dtype=int)
    rec_counts = np.bincount(np.array(rec, dtype=int), minlength=count) if rec else np.zeros(count, int)

    keys = ("h50", "h95", "v50", "v95", "sats", "availability")
    windows = {key: [] for key in keys}
    for w in range(count):
        mask = k == w
        s = _stats(h[mask], v[mask], n[mask], int(mask.sum()), int(rec_counts[w]))
        for key in keys:
            windows[key].append(None if s is None else s[key])
    day_stats = _stats(h, v, n, len(kept), len(rec)) or {key: None for key in keys}
    return {"epochs_solved": len(kept), "epochs_recorded": len(rec),
            "h50": day_stats["h50"], "h95": day_stats["h95"], "v50": day_stats["v50"], "v95": day_stats["v95"],
            "sats50": day_stats["sats"], "availability": day_stats["availability"],
            "sigma_3d": _r(sigma_3d(day_stats["h50"], day_stats["v50"])) if day_stats["h50"] is not None else None,
            "windows": windows}



# IGc20 files (SINEX): https://files.igs.org/pub/station/coord/IGc20/. Times are YY:DDD:SSSSS, 00:000:00000 = open.
def snx_time(text):
    """A SINEX time as a UTC datetime, or None for 00:000:00000 (open-ended)."""
    yy, doy, sec = (int(v) for v in text.split(":"))
    if yy == 0 and doy == 0 and sec == 0:
        return None
    year = 2000 + yy if yy < 50 else 1900 + yy
    return datetime(year, 1, 1, tzinfo=timezone.utc) + timedelta(days=doy - 1, seconds=sec)


def _blocks(text):
    """{block name: [data lines]} of a SINEX file, comment lines left out."""
    out, name = {}, None
    for line in text.splitlines():
        if line.startswith("+"):
            name = line[1:].strip()
            out.setdefault(name, [])
        elif line.startswith("-"):
            name = None
        elif name and line.strip() and not line.startswith("*"):
            out[name].append(line)
    return out


def parse_coordinates(text):
    """IGc20.ssc: {code: {"solutions": {soln: {"x".."vz": metres, metres a year, "epoch": datetime}}, "eccentricity":
    [(start, end, up, north, east)]}}."""
    blocks, out = _blocks(text), {}
    for line in blocks.get("SOLUTION/ESTIMATE", []):
        f = line.split()
        kind, code, soln = f[1], f[2], int(f[4])
        key = {"STAX": "x", "STAY": "y", "STAZ": "z", "VELX": "vx", "VELY": "vy", "VELZ": "vz"}.get(kind)
        if key:
            entry = out.setdefault(code, {"solutions": {}, "eccentricity": []})["solutions"].setdefault(soln, {})
            entry[key] = float(f[8])
            entry["epoch"] = snx_time(f[5])
    for line in blocks.get("SITE/ECCENTRICITY", []):
        f = line.split()
        if f[0] in out and f[6] == "UNE":
            out[f[0]]["eccentricity"].append((snx_time(f[4]), snx_time(f[5]), float(f[7]), float(f[8]), float(f[9])))
    return out


def parse_solutions(text):
    """soln_IGc20.snx: {code: [(soln, start, end)]} for the position solutions (type P), the periods a soln holds.
    Raises ValueError when the text holds no discontinuity block (an error page served in its place)."""
    out = {}
    for line in _blocks(text).get("SOLUTION/DISCONTINUITY", []):
        f = line.split()
        if len(f) >= 7 and f[6] == "P":
            out.setdefault(f[0], []).append((int(f[2]), snx_time(f[4]), snx_time(f[5])))
    if not out:
        raise ValueError("not IGc20's discontinuity list: no SOLUTION/DISCONTINUITY lines")
    return out


def parse_post_seismic(text):
    """psd_IGc20.snx: the station codes whose IGc20 position needs a post-seismic deformation model."""
    return {line.split()[2] for line in _blocks(text).get("SOLUTION/ESTIMATE", [])}


def solution_on(periods, when):
    """The soln number whose period holds `when`, or None."""
    for soln, start, end in periods:
        if (start is None or start <= when) and (end is None or when < end):
            return soln
    return None
