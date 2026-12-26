"""
The health assessment of one constellation from the orbit history data, without app.py's screen.

app.py does this work inside its Streamlit script (load the orbit history, set aside
graveyard satellites, analyse the 365-day pattern, assess health, then work out each
satellite's longitude against its slot and rescore). Importing app.py would run that
script, so the steps are here as plain functions. The dashboard calls
`assess_constellation` and gets the same numbers app.py shows; `tests/test_history_run.py`
checks that against the scores recorded from app.py.

Nothing here reads the clock: the caller passes `now`.
"""

from collections import Counter
from datetime import timedelta, timezone

import numpy as np
import pandas as pd
from skyfield.api import EarthSatellite, load

from analysis import commissioning
from analysis.burn_classes import classify
from analysis import score_rules
from analysis.drift_analysis import longitudinal_drifts
from analysis.health_assessment import assess_satellite_health_with_drift
from analysis.maneuver_detection import detect_navik_maneuvers
from analysis.mean_longitude import mean_longitude
from config.config import (
    BEIDOU3_SATS, BEIDOU3_SERVICE_REQUIREMENTS, DEFAULT_PARAMS, GRAVEYARD_ORBIT_MIN,
    NAVIK_SATS, QZSS_SATS, QZSS_SERVICE_REQUIREMENTS, R_EARTH,
)
from data.orbit_history import orbit_history_metadata, load_orbit_history

_CONSTELLATIONS = {
    "NavIC": (NAVIK_SATS, None),
    "QZSS": (QZSS_SATS, QZSS_SERVICE_REQUIREMENTS),
    "BeiDou-3": (BEIDOU3_SATS, BEIDOU3_SERVICE_REQUIREMENTS),
}

# A satellite with no orbit record in this many days is left out of the scores: app.py's range as it opens.
SCORED_WITHIN_DAYS = 90

_ts = load.timescale()


def load_orbit_history_as_dataframes(constellation: str, sat_dict: dict, fresh=None) -> list:
    """Copy of app.py's load_orbit_history_as_dataframes (same behaviour); app.py cannot be
    imported without running its Streamlit script. `fresh` ({norad: [rows]}, from data.celestrak)
    is added to each satellite's history records, leaving out epochs already there. With no history
    file the fresh rows alone are used (the MEO systems have one only for satellites CelesTrak publishes no orbit for)."""
    all_dfs = []
    sat_data = (load_orbit_history(constellation) or {}).get('satellites') or {}
    fresh = fresh or {}

    for sat_name, norad_id in sat_dict.items():
        records = sat_data.get(sat_name, [])
        held = {record.get('EPOCH') for record in records}
        records = records + list({row['EPOCH']: row for row in fresh.get(norad_id, []) if row['EPOCH'] not in held}.values())
        if not records:
            continue

        df = pd.DataFrame(records)

        rename_map = {
            'epoch': 'EPOCH',
            'inclination': 'INCLINATION',
            'semimajor_axis': 'SEMIMAJOR_AXIS',
            'mean_motion': 'MEAN_MOTION',
            'ra_of_asc_node': 'RA_OF_ASC_NODE',
            'arg_of_pericenter': 'ARG_OF_PERICENTER',
            'mean_anomaly': 'MEAN_ANOMALY',
            'eccentricity': 'ECCENTRICITY',
            'tle_line1': 'TLE_LINE1',
            'tle_line2': 'TLE_LINE2',
            'object_name': 'OBJECT_NAME'
        }
        for old_col, new_col in rename_map.items():
            if old_col in df.columns and new_col not in df.columns:
                df.rename(columns={old_col: new_col}, inplace=True)

        df['EPOCH'] = pd.to_datetime(df['EPOCH'])
        df['INCLINATION'] = df['INCLINATION'].astype(float)

        if 'MEAN_MOTION' in df.columns:
            df['MEAN_MOTION'] = df['MEAN_MOTION'].astype(float)
        df['LonDrift_deg_per_day'] = longitudinal_drifts(df)

        df['type'] = df['INCLINATION'].apply(lambda x: score_rules.orbit_type(x, None))   # GEO or IGSO here; QZO is named in the health step

        mean_incl = df['INCLINATION'].mean()
        df['mean_inclination'] = mean_incl
        df['maintained'] = df['INCLINATION'].apply(lambda x: abs(x - mean_incl) <= 0.3)
        df['satellite'] = sat_name

        if 'SEMIMAJOR_AXIS' in df.columns:
            df['SEMIMAJOR_AXIS'] = df['SEMIMAJOR_AXIS'].astype(float)
            df['altitude_km'] = df['SEMIMAJOR_AXIS'] - R_EARTH
        else:
            df['SEMIMAJOR_AXIS'] = np.nan
            df['altitude_km'] = np.nan

        df = df.sort_values('EPOCH').reset_index(drop=True)
        all_dfs.append(df)

    return all_dfs


def get_graveyard_satellites(df_all) -> set:
    """Copy of app.py's get_graveyard_satellites (same behaviour); same reason."""
    graveyard_sats = set()

    for sat_name in df_all['satellite'].unique():
        sat_df = df_all[df_all['satellite'] == sat_name]

        if 'altitude_km' not in sat_df.columns or sat_df['altitude_km'].isna().all():
            continue

        current_altitude = sat_df['altitude_km'].iloc[-1]

        if current_altitude >= GRAVEYARD_ORBIT_MIN:
            graveyard_sats.add(sat_name)

    return graveyard_sats


def _detect(sat_df, p):
    return detect_navik_maneuvers(
        sat_df,
        sma_col='SEMIMAJOR_AXIS',
        inc_col='INCLINATION',
        z_thresh=p["z_threshold"],
        sma_abs_thresh_km=p["sma_threshold"],
        inc_abs_thresh_deg=p["inc_threshold"],
        persist_window=int(p["persist_window"]),
    )


def _add_longitude(health_df, satellites_dop, now, warnings):
    """app.py's longitude step: 24-hour mean longitude per satellite, its deviation from
    the designated slot, the longitude score, and the overall score recalculated with it."""
    for _col in ['Current Mean Lon (°)', 'Lon Slot Deviation (°)', 'Lon Deviation Score']:
        if _col in health_df.columns:
            health_df[_col] = pd.to_numeric(health_df[_col], errors='coerce')

    for idx, row in health_df.iterrows():
        sat_name = row['Satellite']
        designated_lon = row['Designated Lon (°)']
        if sat_name not in satellites_dop or designated_lon == "N/A":
            continue
        try:
            current_mean_lon = mean_longitude(satellites_dop[sat_name], now)

            diff = current_mean_lon - float(designated_lon)
            while diff > 180:
                diff -= 360
            while diff < -180:
                diff += 360
            longitude_deviation = diff

            health_df.at[idx, 'Current Mean Lon (°)'] = round(current_mean_lon, 2)
            health_df.at[idx, 'Lon Slot Deviation (°)'] = round(longitude_deviation, 2)

            abs_dev = abs(longitude_deviation)
            sat_type = row['Type']
            lon_score = score_rules.longitude_score(abs_dev, sat_type)
            health_df.at[idx, 'Lon Deviation Score'] = round(lon_score, 1)

            # Overall Score over all five parts. The health module's score used weights summing
            # to 0.85 (longitude left out); longitude (0.15) is folded back in here.
            _weights = dict(score_rules.WEIGHTS)
            _components = {}
            for _k, _col in [('inc', '_inc_score'), ('maintenance', '_maintenance_score'),
                             ('uniformity', '_uniformity_score'), ('drift', '_drift_score')]:
                _v = row.get(_col)
                if _v is not None and not (isinstance(_v, float) and np.isnan(_v)):
                    _components[_k] = float(_v)

            _original_score = float(row['Overall Score'])
            if len(_components) >= 1:
                _components['longitude'] = float(lon_score)
                _total_w = sum(_weights[k] for k in _components)
                _new_score = sum(_components[k] * _weights[k] for k in _components) / _total_w
            else:
                _new_score = _original_score * 0.85 + float(lon_score) * 0.15

            health_df.at[idx, 'Overall Score'] = round(_new_score, 1)
            health_df.at[idx, 'Health Status'] = (f"{score_rules.status_emoji(_new_score)} "
                                                  f"{score_rules.status_word(_new_score)}")

            new_remark = score_rules.longitude_remark(abs_dev, longitude_deviation, sat_type, designated_lon)
            current_remarks = health_df.at[idx, 'Remarks']
            health_df.at[idx, 'Remarks'] = f"{current_remarks} | {new_remark}" if current_remarks else new_remark
        except Exception as e:
            # app.py shows this on screen and carries on; here it is returned in `warnings`.
            warnings.append(f"Longitude calculation failed for {sat_name}: {e}")


def satellites_from_history_rows(df_all_full, sat_dict):
    """{satellite name: EarthSatellite} from each tracked satellite's newest history row."""
    satellites_dop = {}
    for sat_name in sat_dict:
        sat_rows = df_all_full[df_all_full["satellite"] == sat_name]
        if sat_rows.empty:
            continue
        newest = sat_rows.sort_values("EPOCH").iloc[-1]
        line1, line2 = newest.get("TLE_LINE1"), newest.get("TLE_LINE2")
        if not line1 or not line2:
            continue
        try:
            satellites_dop[sat_name] = EarthSatellite(line1, line2, sat_name, _ts)
        except Exception:
            continue
    return satellites_dop


BURN_COLUMNS = ['satellite', 'kind', 'window_start', 'window_end', 'd_sma_km', 'd_inc_deg']
# What the classifier (analysis/burn_classes.py) also needs of the detector: the persistent change either side of the burn.
BURN_DETAIL_COLUMNS = BURN_COLUMNS + ['pre_sma_med', 'post_sma_med', 'pre_inc_med', 'post_inc_med']


def _burn_rows(sat_name, det, keep):
    """One row per manoeuvre the detector found in one satellite's records, for those keep(its time) holds for."""
    rows = []
    for i in det.index[det['MANEUVER']]:
        if i == 0 or not keep(det.at[i, 'EPOCH']):
            continue
        for flag, kind in (('EW_MANEUVER', 'east-west'), ('NS_MANEUVER', 'north-south')):
            if det.at[i, flag]:
                rows.append({
                    'satellite': sat_name,
                    'kind': kind,
                    'window_start': det.at[i - 1, 'EPOCH'],
                    'window_end': det.at[i, 'EPOCH'],
                    'd_sma_km': float(det.at[i, 'dSMA']),
                    'd_inc_deg': float(det.at[i, 'dINC']),
                    'pre_sma_med': float(det.at[i, 'pre_sma_med']),
                    'post_sma_med': float(det.at[i, 'post_sma_med']),
                    'pre_inc_med': float(det.at[i, 'pre_inc_med']),
                    'post_inc_med': float(det.at[i, 'post_inc_med']),
                })
    return rows


def burns_detailed(df_all_full, p, moving=()):
    """One row per detected manoeuvre in each satellite's whole orbit history, with the detector's before and after
    medians of the semi-major axis and inclination (signed persistent change = post - pre).

    A satellite on its way to its slot has none yet, and one that has parked has none from before it parked:
    the burns that raised it are not station-keeping (they are in commissioning_burns).
    """
    rows = []
    for sat_name in df_all_full['satellite'].unique():
        if sat_name in moving:
            continue
        sat_df = df_all_full[df_all_full['satellite'] == sat_name].sort_values('EPOCH').reset_index(drop=True)
        parked = commissioning.commissioned_on(df_all_full, sat_name)
        # the step that ends at its first settled record is the one that parked it: not station-keeping
        rows += _burn_rows(sat_name, _detect(sat_df, p), lambda at: parked is None or at > parked)
    return pd.DataFrame(rows, columns=BURN_DETAIL_COLUMNS)


COMMISSIONING_COLUMNS = BURN_COLUMNS + ['parked']


def commissioning_burns(df_all_full, p, moving=()):
    """The manoeuvres burns_detailed leaves out: those that raised a new satellite's orbit and stopped its drift at its
    slot, and any since it parked while it is still settling in (moving). Found the same way, but not station-keeping,
    so never scored; kept so a page can show them as what they were instead of "no manoeuvre found". 'parked' is the
    first settled record (commissioning.commissioned_on), or NaT while the satellite is still on its way.
    """
    rows = []
    for sat_name in df_all_full['satellite'].unique():
        parked = commissioning.commissioned_on(df_all_full, sat_name)
        if sat_name not in moving and parked is None:
            continue
        sat_df = df_all_full[df_all_full['satellite'] == sat_name].sort_values('EPOCH').reset_index(drop=True)
        if sat_name not in moving and commissioning.launched_long_before(sat_df):
            continue   # in orbit for years: its first record is a bad one, not a transfer orbit
        found = _burn_rows(sat_name, _detect(sat_df, p), lambda at: sat_name in moving or at <= parked)
        rows += [{**row, 'parked': parked if parked is not None else pd.NaT} for row in found]
    return pd.DataFrame(rows, columns=BURN_DETAIL_COLUMNS + ['parked'])[COMMISSIONING_COLUMNS]


def burns(df_all_full, p, moving=()):
    """burns_detailed without the before and after medians: the one list of burns every consumer reads."""
    return burns_detailed(df_all_full, p, moving)[BURN_COLUMNS]


def burn_classes_of(result, constellation):
    """What kind each burn in assess_constellation's `result` was (analysis/burn_classes.classify). Read by the burn record in the constellation score (ui/burn_record.py), not by the per-satellite score."""
    return classify(result['burns_detailed'], result['history'], constellation)


def assess_constellation(constellation, now, params=None, fresh=None):
    """Health of every tracked satellite of `constellation` as app.py shows it.

    `now` is a timezone-aware datetime. `params` overrides DEFAULT_PARAMS (app.py's
    sidebar defaults; QZSS's inclination tolerance defaults to 4.0 as in the sidebar).
    Dates follow app.py's, taken in UTC: a satellite is scored when it has an orbit record in the SCORED_WITHIN_DAYS
    days up to today, and pattern analysis uses the 365 days up to `now`. The time range a reader picks is not asked
    for: it sets what a page shows, never who is scored.

    `fresh` ({norad: [history rows]}, from data.celestrak) is merged onto the orbit history, and
    the newest of those rows places the satellite for the longitude step.

    Returns {'health', 'set_aside', 'moving', 'history', 'burns', 'burns_detailed', 'commissioning_burns', 'data_time',
    'warnings'};
    `burns_detailed` is `burns` with the detector's before and after medians, for burn_classes_of (not run here: the pages that need
    the kinds run it once and keep it, ui/burn_record.py). `moving` is {satellite: day of
    its first orbit record} for each new one still being moved to its slot (analysis/commissioning.py): left out of the scores.
    Raises ValueError for an unknown constellation, no orbit history data, or no records that recent.
    """
    if constellation not in _CONSTELLATIONS:
        raise ValueError(f"Unknown constellation {constellation!r}; expected one of {list(_CONSTELLATIONS)}")
    if now.tzinfo is None:
        raise ValueError("`now` must be timezone-aware")
    sat_dict, service_reqs = _CONSTELLATIONS[constellation]
    p = {**DEFAULT_PARAMS, **(params or {})}
    if "inclination_tolerance" not in (params or {}):
        p["inclination_tolerance"] = score_rules.default_inclination_tolerance(constellation)
    warnings = []

    gp_meta = orbit_history_metadata(constellation)
    if not gp_meta['available']:
        raise ValueError(f"No orbit history data for {constellation}")
    all_dfs = load_orbit_history_as_dataframes(constellation, sat_dict, fresh)
    if not all_dfs:
        raise ValueError(f"History data for {constellation} could not be loaded")
    df_all_full = pd.concat(all_dfs, ignore_index=True, sort=False)

    now = now.astimezone(timezone.utc)
    end_date = now.date()
    start_date = end_date - timedelta(days=SCORED_WITHIN_DAYS)
    user_start = pd.Timestamp(start_date.strftime("%Y-%m-%d"))
    user_end = pd.Timestamp(end_date.strftime("%Y-%m-%d"))
    df_all = df_all_full[(df_all_full['EPOCH'] >= user_start) &
                         (df_all_full['EPOCH'] <= user_end + pd.Timedelta(days=1))]
    if df_all.empty:
        raise ValueError(f"No history {constellation} data between {start_date} and {end_date}")
    graveyard_sats = get_graveyard_satellites(df_all)
    moving = commissioning.moving_to_slot(df_all_full, now)   # new, and still being moved to its slot on purpose
    settling = commissioning.settling_in(df_all_full, now)    # parked lately: scored, its burn pattern held
    df_all = df_all[~df_all['satellite'].isin(graveyard_sats | set(moving))]

    pattern_start_ts = pd.Timestamp((now - timedelta(days=365)).strftime("%Y-%m-%d"))
    pattern_end_ts = pd.Timestamp(now.strftime("%Y-%m-%d"))
    pattern_data = {}
    for sat_name in [s for s, n in sat_dict.items() if n is not None and s not in moving]:
        try:
            sat_df = df_all_full[df_all_full['satellite'] == sat_name].copy()
            if sat_df.empty:
                pattern_data[sat_name] = None
                continue
            pattern_df = sat_df[(sat_df['EPOCH'] >= pattern_start_ts) &
                                (sat_df['EPOCH'] <= pattern_end_ts + pd.Timedelta(days=1))].copy()
            if pattern_df.empty:
                pattern_df = sat_df.copy()  # all available orbit history data for this satellite
            pattern_df = pattern_df.sort_values('EPOCH').reset_index(drop=True)
            detected = _detect(pattern_df, p)
            pattern_data[sat_name] = {'df': pattern_df, 'maneuvers': detected[detected['MANEUVER']].copy()}
        except Exception:
            pattern_data[sat_name] = None

    date_counter = Counter()
    for pdata in pattern_data.values():
        if pdata is None:
            continue
        try:
            for d in pd.to_datetime(pdata['df']['EPOCH']).dt.date.unique().tolist():
                date_counter[d] += 1
        except Exception:
            continue
    # QZS-7 (8 Nov 2026): satellites with no observations yet must not raise the expected-count bar.
    min_required = max(1, int(0.75 * sum(pdata is not None for pdata in pattern_data.values())))
    deployed_dates = {d for d, cnt in date_counter.items() if cnt >= min_required} or None

    health_assessments = []
    for sat_name in sorted(df_all['satellite'].unique()):
        sat_df = df_all[df_all['satellite'] == sat_name].copy()

        if pattern_data.get(sat_name) is not None:
            health_sat_df = pattern_data[sat_name]['df'].copy()
            health_maneuvers = pattern_data[sat_name]['maneuvers'].copy()
        else:
            health_sat_df = sat_df.copy()
            detected = _detect(sat_df, p)
            health_maneuvers = detected[detected['MANEUVER']].copy()

        if deployed_dates is not None and not health_sat_df.empty:
            try:
                health_sat_df['EPOCH_date'] = pd.to_datetime(health_sat_df['EPOCH']).dt.date
                filtered_df = health_sat_df[health_sat_df['EPOCH_date'].isin(deployed_dates)].drop(columns=['EPOCH_date'])
                if not filtered_df.empty:
                    health_sat_df = filtered_df.reset_index(drop=True)
                if not health_maneuvers.empty:
                    health_maneuvers['EPOCH_date'] = pd.to_datetime(health_maneuvers['EPOCH']).dt.date
                    fm = health_maneuvers[health_maneuvers['EPOCH_date'].isin(deployed_dates)].drop(columns=['EPOCH_date'])
                    if not fm.empty:
                        health_maneuvers = fm.reset_index(drop=True)
            except Exception:
                pass  # as app.py: fall back to the unfiltered data

        health_assessments.append(assess_satellite_health_with_drift(
            sat_name, health_sat_df, health_maneuvers,
            p["inclination_tolerance"], p["min_maneuvers_per_month"],
            p["max_maneuvers_per_month"], p["maneuver_uniformity_threshold"],
            p["drift_tolerance_gso"], service_requirements=service_reqs,
            constellation_name=constellation,
            pattern_maneuvers=health_maneuvers,
            pattern_df=health_sat_df,
            commissioned=commissioning.commissioned_on(df_all_full, sat_name),
            pattern_held_until=settling.get(sat_name),
        ))
    health_df = pd.DataFrame(health_assessments)

    satellites_dop = satellites_from_history_rows(df_all_full, sat_dict)
    if satellites_dop:
        _add_longitude(health_df, satellites_dop, now, warnings)
    else:
        if not df_all_full.empty:
            warnings.append("Orbit history holds no usable element sets for the tracked satellites; longitude not calculated")
        else:
            warnings.append("No history element sets; longitude not calculated")

    return {
        'health': health_df,
        'set_aside': sorted(graveyard_sats),
        'moving': {name: moving[name].strftime('%Y-%m-%d') for name in sorted(moving)},
        'settling': {name: settling[name].strftime('%Y-%m-%d') for name in sorted(settling)},
        'history': df_all_full,
        'burns_detailed': (detailed := burns_detailed(df_all_full, p, moving)),
        'burns': detailed[BURN_COLUMNS],
        'commissioning_burns': commissioning_burns(df_all_full, p, moving),
        'data_time': gp_meta['timestamp'],
        'now': now,   # the time the health table's mean longitudes end at
        'warnings': warnings,
    }
