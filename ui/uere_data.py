"""Daily position error per place and window from each satellite's own range error (scripts/uere_map.py): the four
cases the Geometry page shows (alone or multi-constellation, single or dual frequency). The page and the coverage map
read the published JSON or call day_cases; nothing here draws."""
from datetime import datetime, timedelta, timezone
from itertools import combinations

import numpy as np
import streamlit as st
from skyfield.api import load
from skyfield.framelib import itrs

from almanac.files import slot
from analysis import uere_model as um
from data import last_good
from ui import coverage_data as cd, geometry_settings as gs, nutshell_settings as ns, uere_settings as us
from ui.signal_settings import CIVIL_BANDS

TERMS = ("sis", "iono", "tropo", "noise")
_ts = load.timescale()


def day_times(day, window_minutes=None):
    """Window instants from 00:00 UTC of `day`, every window_minutes (the setting by default), for 24 hours."""
    window_minutes = window_minutes or us.UERE_WINDOW_MINUTES
    assert 1440 % window_minutes == 0, "window_minutes must divide 1440"
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    return [start + timedelta(minutes=window_minutes * i) for i in range(1440 // window_minutes)]


def dual_factors(payload):
    """{satellite: ionosphere-free noise factor}: of the open civil signals IGS stations heard it on (the signals file
    geometry_data.dual_frequency reads, its rows read the same way), the pair on two different bands (CIVIL_BANDS) with
    the smallest factor, the one a receiver would combine. Satellites heard on fewer than two bands are left out."""
    rows = payload.get("satellites") if isinstance(payload, dict) else None
    out = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or "satellite" not in row or not isinstance(row.get("signals"), dict):
            continue
        letter = str(row.get("signal_id") or "")[:1]
        bands, carriers = CIVIL_BANDS.get(letter, {}), us.SIGNAL_HZ.get(letter, {})
        heard = [name for name in row["signals"] if name in bands and name in carriers]
        pairs = [(carriers[a], carriers[b]) for a, b in combinations(heard, 2) if bands[a] != bands[b]]
        if pairs:
            out[row["satellite"]] = min(um.iono_free_factor(*pair) for pair in pairs)
    return out


def day_cases(own, others, dual, accuracy, gim, coeffs, lats, lons, times, mask_deg, map_day, own_letter,
              factors=None, kinds=None, area_at=None):
    """{case: {...}} for the four cases of gs.CASE_ROW_LABELS at every place and window: the batched call the Geometry
    page's job and the coverage map's job share.

    own: {name: EarthSatellite} the constellation's counted satellites; others: {part: {name: EarthSatellite}} every
    other constellation's (coverage_data.others_in_service); dual: names tracked on two civil bands
    (geometry_data.dual_frequency), None when that file was unreadable; accuracy: {name: (signal_id, accuracy_m)}
    (ui/data.py orbit_gap rows); gim: analysis/uere_model.read_ionex's map of map_day; coeffs: read_iono_coefficients
    of map_day's navigation file; times: the window instants (UTC); own_letter: the constellation's letter; factors:
    dual_factors' {satellite: noise factor}, a satellite not in it taking its constellation's DUAL_PAIR_HZ pair;
    kinds: the cases to work out (all four when None), as the coverage map needs only one; area_at: (lats, lons), one
    per place, that say whether it lies in a regional constellation's service area (us.SIS_IN_AREA_M), where that is not
    the place's own: a map's small square is in the area when the tile it is part of is.
    The ionosphere for a window comes from the map at the same UTC time of day on map_day.

    Each case: {"satellites": [names], "no_data": None | "unreadable" | "none", "sigma": (places, windows) metres NaN
    where there is no position, "seen": (places, windows) satellites used in view, "terms": {term: (places, windows)
    root-mean-square over the satellites used, NaN where none}, "share": {term: (places, windows) its part of sigma, the
    four adding up as a root-sum-square to it}, "pdop": (places, windows) the unweighted PDOP of the
    satellites used, "iono_without_map": satellite-windows in view whose map value was missing, "sis_assumed": [names
    with SIS_SOURCE "broadcast" that broadcast no accuracy], "flagged": [names left out: their broadcast accuracy is
    SIS_FLAG_M or more]}. A no_data case has no arrays. The signal-in-space σ comes from us.SIS_SOURCE."""
    letter_of = {name: own_letter for name in own}
    satellites = dict(own)
    for part, group in others.items():
        for name, sat in group.items():
            if name not in satellites:
                satellites[name] = sat
                letter_of[name] = us.CONSTELLATION_LETTER[part]
    names = list(satellites)
    letters = [letter_of[name] for name in names]
    sis, sis_assumed, flagged = [], [], []
    for name, letter in zip(names, letters):
        broadcast = (accuracy.get(name) or (None, None))[1]
        sent = isinstance(broadcast, (int, float)) and not isinstance(broadcast, bool) and broadcast > 0
        if sent and broadcast >= us.SIS_FLAG_M:
            flagged.append(name)
        if us.SIS_SOURCE == "broadcast" and sent:
            sis.append(float(broadcast))
        else:
            sis.append(us.SIS_PUBLISHED_M[letter])
            if us.SIS_SOURCE == "broadcast":
                sis_assumed.append(name)
    sis = np.tile(sis, (len(lats), 1))   # a row per place: a regional constellation's own area has its own figure
    for letter, metres in us.SIS_IN_AREA_M.items():
        inside = cd.in_area(us.LETTER_NAMES[letter], *(area_at or (lats, lons)))
        sis[np.ix_(inside, [x == letter and (us.SIS_SOURCE == "published" or name in sis_assumed)
                            for name, x in zip(names, letters)])] = metres
    default = {x: um.iono_free_factor(*us.DUAL_PAIR_HZ[x][:2]) for x in set(letters)}
    factor = [(factors or {}).get(name, default[letter]) for name, letter in zip(names, letters)]
    fit = np.array([name not in flagged for name in names], bool)   # a satellite flagging itself is left out
    own_col = np.array([name in own for name in names], bool) & fit
    dual_col = np.array([dual is not None and name in dual for name in names], bool)
    columns = {"own_single": own_col, "multi_single": fit, "own_dual": own_col & dual_col, "multi_dual": fit & dual_col}

    shape = (len(lats), len(times))
    out = {}
    for kind, *_ in gs.CASE_ROW_LABELS:
        if kinds is not None and kind not in kinds:
            continue
        used = [n for n, c in zip(names, columns[kind]) if c]
        if kind.endswith("dual") and dual is None:
            out[kind] = {"satellites": used, "no_data": "unreadable"}
        elif not used:
            out[kind] = {"satellites": used, "no_data": "none"}
        else:
            out[kind] = {"satellites": used, "no_data": None, "sigma": np.full(shape, np.nan),
                         "seen": np.zeros(shape, int), "terms": {t: np.full(shape, np.nan) for t in TERMS},
                         "share": {t: np.full(shape, np.nan) for t in TERMS},
                         "pdop": np.full(shape, np.nan), "no_map": np.zeros(shape, int), "iono_without_map": 0,
                         "sis_assumed": [n for n in sis_assumed if n in used],
                         # the flagged ones this case would otherwise have counted
                         "flagged": [n for n in flagged if (kind.startswith("multi") or n in own)
                                     and (kind.endswith("single") or (dual is not None and n in dual))]}
    if not names:
        return out
    positions = np.stack([sat.at(_ts.from_datetimes(times)).frame_xyz(itrs).km for sat in satellites.values()])
    leap = coeffs.get("leap_seconds", 0)
    for w, when in enumerate(times):
        on_map_day = datetime.combine(map_day, when.timetz())   # the same UTC time of day on the map's day
        enu = um.look(positions[:, :, w], lats, lons)
        view = um.in_view(enu, mask_deg)
        gps_seconds = (when.hour * 3600 + when.minute * 60 + when.second + leap) % 86400
        terms = um.range_terms(enu, lats, lons, letters, sis, gim, on_map_day, coeffs, gps_seconds, factor)
        for kind, case in out.items():
            if case["no_data"]:
                continue
            seen = view & columns[kind][None, :]
            band = "dual" if kind.endswith("dual") else "single"
            parts = {"sis": terms["sis"], "iono": terms[f"iono_{band}"], "tropo": terms["tropo"],
                     "noise": terms[f"noise_{band}"]}
            # weighted by each satellite's whole error; propagated with what is shared: one troposphere zenith error
            # mapped to every satellite, and the measured ionosphere error itself (single frequency); off the map the
            # ionosphere stays an independent guess (half the model), and dual frequency's residual is independent
            if band == "single":
                iono = [("iono", "error", terms["iono_signed"]),
                        ("iono_off_map", "variance", np.where(terms["has_map"], 0.0, parts["iono"]) ** 2)]
            else:
                iono = [("iono", "variance", parts["iono"] ** 2)]
            case["sigma"][:, w], case["pdop"][:, w], shares = um.weighted_fix(
                enu, seen, um.uere_rss(*parts.values()), letters,
                parts=[("sis", "variance", parts["sis"] ** 2), ("noise", "variance", parts["noise"] ** 2),
                       ("tropo", "shared", parts["tropo"]), *iono])
            if band == "single":   # one ionosphere share: the measured error and, off the map, the guess
                shares["iono"] = np.hypot(shares["iono"], shares.pop("iono_off_map"))
            for term in TERMS:
                case["share"][term][:, w] = shares[term]
            case["seen"][:, w] = seen.sum(1)
            with np.errstate(invalid="ignore"):
                for term, values in parts.items():
                    case["terms"][term][:, w] = np.sqrt((np.where(seen, values, 0.0) ** 2).sum(1) / seen.sum(1))
            if band == "single":
                off_map = seen & ~terms["has_map"]
                case["no_map"][:, w] = off_map.sum(1)
                case["iono_without_map"] += int(off_map.sum())
    return out


def _cm(rows):
    """Metres to whole centimetres, None where NaN."""
    return [[None if np.isnan(v) else int(round(v * 100)) for v in row] for row in rows]


def points(name):
    """(lats, lons, names): the coverage grid's cell centres (coverage_data.cells), then the constellation's key
    places and every city a reader can pick, at their own coordinates, so the Geometry page's named places read their
    own point."""
    lats, lons = cd.cells(name)
    named = {**gs.PLACES[name], **gs.CITIES}
    return (np.concatenate([lats, [p[0] for p in named.values()]]), np.concatenate([lons, [p[1] for p in named.values()]]),
            [None] * len(lats) + list(named))


def iono_words(letter, coeffs):
    """The broadcast ionosphere model a constellation's satellites were corrected with, in words."""
    stood_in = um.iono_model(letter, coeffs) != us.IONO_MODEL[letter]
    return us.IONO_NO_GAL_WORDS if stood_in else us.IONO_MODEL_WORDS[letter]


def model_words(letter, coeffs):
    """What the file says about one constellation's terms: its ionosphere model, carriers and assumed figures."""
    f1, f2, n1, n2 = us.DUAL_PAIR_HZ[letter]
    return {"iono_model": um.iono_model(letter, coeffs), "iono_words": iono_words(letter, coeffs),
            "single_carrier_mhz": us.SINGLE_CARRIER_HZ[letter] / 1e6, "dual_pair": [n1, n2],
            "if_factor": round(um.iono_free_factor(f1, f2), 4), "sis_published_m": us.SIS_PUBLISHED_M[letter],
            "sis_in_area_m": us.SIS_IN_AREA_M.get(letter), "sis_published_from": us.SIS_PUBLISHED_FROM[letter]}


def build(name, own, others, missing, dual, accuracy, gim, coeffs, day, map_day, sources, now=None, factors=None):
    """One constellation's JSON payload (version 1); metres in whole centimetres, arrays [point][window]. Raises
    ValueError when the constellation has no satellites to count (the job then keeps yesterday's file)."""
    if not own:
        raise ValueError(f"no satellites to count for {name}")
    now = datetime.now(timezone.utc) if now is None else now
    times = day_times(day)
    lats, lons, place = points(name)
    letter = us.CONSTELLATION_LETTER[name]
    cases = day_cases(own, others, dual, accuracy, gim, coeffs, lats, lons, times, gs.ELEVATION_MASK_DEG, map_day,
                      letter, factors)
    letters = {letter, *(us.CONSTELLATION_LETTER[part] for part in others)}
    regional = name in ns.GEO_AREAS
    payload_cases = {}
    for kind, case in cases.items():
        if case["no_data"]:
            payload_cases[kind] = case
            continue
        payload_cases[kind] = {"satellites": case["satellites"], "no_data": None, "sigma_cm": _cm(case["sigma"]),
                               "seen": case["seen"].tolist(),
                               "terms_cm": {t: _cm(v) for t, v in case["terms"].items()},
                               "share_cm": {t: _cm(v) for t, v in case["share"].items()},
                               "pdop_x100": _cm(case["pdop"]), "no_map": case["no_map"].tolist(),
                               "iono_without_map": case["iono_without_map"],
                               "sis_assumed": case["sis_assumed"], "flagged": case["flagged"]}
    return {
        "version": 1,
        "constellation": name,
        "made": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "day": day.isoformat(),
        "start": times[0].strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_minutes": 1440 // len(times),
        "windows": len(times),
        "mask_deg": float(gs.ELEVATION_MASK_DEG),
        "grid_deg": ns.GEO_DETAIL_DEG["regional" if regional else "global"],
        "regional": regional,
        "sources": sources,
        "sis_source": us.SIS_SOURCE,
        "models": {x: model_words(x, coeffs) for x in sorted(letters)},
        "missing": missing,
        "points": {"lat": lats.tolist(), "lon": lons.tolist(), "place": place},
        "cases": payload_cases,
    }


def published(name, day):
    """One constellation's file for one UTC day ("YYYY-MM-DD") from the Almanac, or {} when it cannot be read. "sha256" says
    which copy it is, None for an older one. Not kept as read, about 35 MB: _kept_day() keeps its numbers alone."""
    payload, sha256 = last_good.unheld(*slot(us.file_name(name, day), "uere-"))
    return {**payload, "sha256": sha256} if isinstance(payload, dict) and payload.get("version") == 1 else {}


_ARRAYS = ("sigma_cm", "pdop_x100", "seen", "no_map")   # a case's [point][window] arrays; terms_cm and share_cm hold more
_NONE = -1   # None in a kept array: no figure in the file is below 0
_kept = {}   # {constellation: (day, payload)}: one day each, about 7 MB for a global file


def _each_array(cases, change):
    """`cases` with change() made to every [point][window] array."""
    return {kind: case if case.get("no_data") else
            {**case, **{key: change(case[key]) for key in _ARRAYS if key in case},
             **{key: {t: change(v) for t, v in case[key].items()} for key in ("terms_cm", "share_cm") if key in case}}
            for kind, case in cases.items()}


def _kept_day(name, day):
    """published(name, day) with its arrays as whole numbers in NumPy, or {} when it cannot be read or is not of that
    shape. Kept, and read again only once the Almanac has another file for the day: reading one took 1.0 to 1.4 seconds
    of a visitor's wait on a server like ours (28 Dec), at each new quarter hour. While the Almanac does not answer, or its
    newer file cannot be read, the kept one stands."""
    sha256 = last_good.version(*slot(us.file_name(name, day), "uere-"))
    held_day, held = _kept.get(name, (None, {}))
    if held_day != day:
        held = {}
    if held and sha256 in (None, held.get("sha256")):
        return held
    payload = published(name, day)
    if held and not payload.get("sha256"):   # none, or an older copy from disk
        return held
    try:
        def whole(rows):
            grid = np.array(rows, float)   # None becomes NaN; rows of unequal length raise ValueError
            if grid.ndim != 2 or grid.shape[1] != payload["windows"]:
                raise ValueError("not [point][window]")
            grid = np.where(np.isnan(grid), _NONE, grid)
            return grid.astype(np.int16 if grid.max() <= np.iinfo(np.int16).max else np.int32)

        datetime.fromisoformat(payload["start"].replace("Z", "+00:00"))
        if payload["windows"] < 1 or payload["window_minutes"] <= 0:
            raise ValueError("no window in it")
        payload = {**payload, "cases": _each_array(payload["cases"], whole)}
    except (KeyError, TypeError, ValueError, AttributeError):
        return {}
    _kept[name] = day, payload
    return payload


# One shared copy per constellation and window, for every reader. Ten minutes, so the 07:15 UTC remake of today's file,
# or a late one, shows soon; a new window or day is a new key.
@st.cache_resource(ttl=600, max_entries=16, show_spinner=False)
def window(name, day, at):
    """published(name, day) cut to the one window holding `at` (UTC): every [point][window] array keeps that window
    alone, so at_place reads it as before ("windows" 1, "start" that window's). {} when the file cannot be read or is
    not of that shape. Shared, never changed by a reader."""
    payload = _kept_day(name, day)
    if not payload:
        return {}
    start = datetime.fromisoformat(payload["start"].replace("Z", "+00:00"))
    step = timedelta(minutes=payload["window_minutes"])
    w = min(max(int((at - start) // step), 0), payload["windows"] - 1)
    return {**payload, "cases": _each_array(payload["cases"], lambda grid: [[None if v == _NONE else v] for v in grid[:, w].tolist()]),
            "windows": 1, "start": (start + w * step).strftime("%Y-%m-%dT%H:%M:%SZ")}


def counted(payload, own_names):
    """The satellites of the file's own constellation it counted: those it used and those it left out as flagging
    themselves unfit. Where its own case has none fit to use, and so names none, the multi-constellation case's that
    are in own_names (every satellite of this constellation, data.SATELLITES). None where it cannot say."""
    cases = (payload or {}).get("cases") or {}
    for kind, mine in (("own_single", None), ("multi_single", set(own_names))):
        case = cases.get(kind) or {}
        names = [*(case.get("satellites") or []), *(case.get("flagged") or [])]
        if not case.get("no_data") and isinstance(case.get("satellites"), list) and all(isinstance(n, str) for n in names):
            return set(names) if mine is None else set(names) & mine
    return None


def _km(lat1, lon1, lat2, lon2):
    """Great-circle distances in km (haversine); takes arrays."""
    p1, p2, dl = np.radians(lat1), np.radians(lat2), np.radians(np.asarray(lon2) - np.asarray(lon1))
    return 2 * 6371.0 * np.arcsin(np.sqrt(np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2))


def at_place(payload, place, lat, lon, now, live_fix=True, live_seen=None):
    """The four cases at one place now, read from a published file: {"status": "ok" | "missing" | "stale", "day",
    "made", "at": the window's time ("08:45 UTC"), "km": how far the point read is from the place (0 for a named place, which is in the file), "cases":
    {kind: {"metres", "pdop" (None where no position), "seen", "terms": {term: metres}, "no_data", "used",
    "sis_assumed", "flagged"}}, "models", "sources", "sis_source"}. "stale" when the file is for another UTC day than
    `now`'s (its numbers are that day's satellites at that time), "missing" when there is none: no cases then.
    live_fix False (the page's own satellites give no position here now): this constellation alone has no metres, and
    carries "live_seen", the page's count, for the reason said."""
    if not payload:
        return {"status": "missing", "cases": {}}
    out = {key: payload.get(key) for key in ("day", "made", "models", "sources", "sis_source", "missing")}
    if payload.get("day") != now.date().isoformat():
        return {**out, "status": "stale", "cases": {}}
    points = payload["points"]
    if place in points["place"]:
        i, km = points["place"].index(place), 0.0
    else:
        far = _km(lat, lon, np.array(points["lat"]), np.array(points["lon"]))
        i = int(np.argmin(far))
        km = float(far[i])
    start = datetime.fromisoformat(payload["start"].replace("Z", "+00:00"))
    w = min(max(int((now - start).total_seconds() // (payload["window_minutes"] * 60)), 0), payload["windows"] - 1)
    cases = {}
    for kind, case in payload["cases"].items():
        if case.get("no_data"):
            cases[kind] = {"no_data": case["no_data"], "used": len(case.get("satellites", []))}
            continue
        sigma, pdop = case["sigma_cm"][i][w], case["pdop_x100"][i][w]
        live = {}
        if not live_fix and kind.startswith("own"):
            sigma = pdop = None
            live = {"live_seen": live_seen}   # the reason said is the page's; the terms and count stay the file's
        cases[kind] = {"no_data": None, "metres": None if sigma is None else sigma / 100, **live,
                       "pdop": None if pdop is None else pdop / 100, "seen": case["seen"][i][w],
                       "terms": {t: (None if v[i][w] is None else v[i][w] / 100) for t, v in case["terms_cm"].items()},
                       "share": {t: (None if v[i][w] is None else v[i][w] / 100)
                                 for t, v in (case.get("share_cm") or {}).items()},
                       "used": len(case["satellites"]), "sis_assumed": len(case.get("sis_assumed", [])),
                       "no_map": (case.get("no_map") or [[0] * (w + 1)] * (i + 1))[i][w],
                       "flagged": case.get("flagged", [])}
    at = start + timedelta(minutes=w * payload["window_minutes"])
    return {**out, "status": "ok", "km": km, "at": at.strftime("%H:%M UTC"), "cases": cases}
