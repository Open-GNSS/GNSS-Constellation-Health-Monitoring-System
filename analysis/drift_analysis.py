"""
Drift Analysis Module
Handles longitudinal drift calculations and drift health assessment
"""

import numpy as np
from sgp4.api import Satrec

from analysis import score_rules
from config.config import GEOSYNC_MEAN_MOTION


def calculate_longitudinal_drift(line1, line2):
    """
    How fast a satellite's mean longitude changes at its orbit record, in degrees per day (east positive).

    Mean longitude is RAAN + argument of perigee + mean anomaly - Greenwich sidereal time (analysis/burn_context.py).
    SGP4 moves the record's own elements one hour on, so the turning of the node and perigee under the Earth's
    flattening, the Moon and the Sun is in the answer; turns a day alone leave it out and read a geostationary
    satellite about 0.007 degrees a day too far west.

    One record is enough, so nothing is fitted across a manoeuvre or a gap. Measured on a year of records of 25
    satellites (25 Dec 2026): as close to the next days' longitude as the best straight line through several records,
    and far closer in the 3 days after a manoeuvre.

    Parameters:
    -----------
    line1, line2 : str
        The two lines of the record's element set. NaN is returned when either is missing or SGP4 cannot use them.
    """
    if not (isinstance(line1, str) and isinstance(line2, str) and line1 and line2):
        return np.nan
    satellite = Satrec.twoline2rv(line1, line2)
    angles = []
    for minutes in (0, 60):   # an hour, not a day: under one turn in any orbit, so the angle never wraps unseen
        if satellite.sgp4_tsince(minutes)[0]:   # SGP4 cannot place it: damaged lines, or an orbit that has come down
            return np.nan
        angles.append(satellite.Om + satellite.om + satellite.mm)
    in_an_hour = np.degrees(angles[1] - angles[0]) % 360
    return float(in_an_hour * 24 - GEOSYNC_MEAN_MOTION * 360)   # less the Earth's own rotation in a day


def longitudinal_drifts(records):
    """calculate_longitudinal_drift of every row of a table of orbit records; NaN where a row has no element set."""
    lines = records.reindex(columns=["TLE_LINE1", "TLE_LINE2"])
    return [calculate_longitudinal_drift(a, b) for a, b in zip(lines["TLE_LINE1"], lines["TLE_LINE2"])]


def assess_drift_health(drift_deg_per_day, sat_type,
                        drift_tolerance_gso=score_rules.DRIFT_TOLERANCE_GEO,
                        drift_tolerance_igso=score_rules.DRIFT_TOLERANCE_TILTED):
    """
    Assess drift health based on satellite type.
    
    Parameters:
    -----------
    drift_deg_per_day : float
        Longitudinal drift in degrees/day
    sat_type : str
        'GEO' or 'IGSO'
    drift_tolerance_gso : float
        Acceptable drift for GEO satellites (degrees/day)
    drift_tolerance_igso : float
        Acceptable drift for IGSO satellites (degrees/day)
    
    Returns:
    --------
    dict : Drift assessment with score and status
    """
    abs_drift = abs(drift_deg_per_day)
    
    if sat_type == 'GEO':
        tolerance = drift_tolerance_gso
        if abs_drift <= tolerance * 0.3:
            drift_score = 100
            drift_status = "Excellent"
            drift_color = "🟢"
        elif abs_drift <= tolerance:
            drift_score = 80
            drift_status = "Good"
            drift_color = "🟢"
        elif abs_drift <= tolerance * 2:
            drift_score = 60
            drift_status = "Fair"
            drift_color = "🟡"
        elif abs_drift <= tolerance * 5:
            drift_score = 40
            drift_status = "Poor"
            drift_color = "🟠"
        else:
            drift_score = 0
            drift_status = "Critical"
            drift_color = "🔴"
    else:  # IGSO, QZO
        tolerance = drift_tolerance_igso
        if abs_drift <= tolerance:
            drift_score = 100
            drift_status = "Normal"
            drift_color = "🟢"
        elif abs_drift <= tolerance * 2:
            drift_score = 70
            drift_status = "Elevated"
            drift_color = "🟡"
        else:
            drift_score = 40
            drift_status = "High"
            drift_color = "🟠"
    
    return {
        'drift_score': drift_score,
        'drift_status': drift_status,
        'drift_color': drift_color,
        'abs_drift': abs_drift
    }


def calculate_drift_trend(sat_df, recent_window=7):
    """
    Calculate drift trend over time.
    
    Parameters:
    -----------
    sat_df : pandas.DataFrame
        Satellite data with 'LonDrift_deg_per_day' column
    recent_window : int
        Number of recent data points to consider
    
    Returns:
    --------
    float : Drift trend (positive = increasing drift magnitude)
    """
    if len(sat_df) < 2:
        return 0
    
    if len(sat_df) >= recent_window:
        recent_drift = sat_df['LonDrift_deg_per_day'].iloc[-recent_window:].mean()
        early_drift = sat_df['LonDrift_deg_per_day'].iloc[:recent_window].mean()
    else:
        recent_drift = sat_df['LonDrift_deg_per_day'].iloc[-1]
        early_drift = sat_df['LonDrift_deg_per_day'].iloc[0]
    
    return abs(recent_drift) - abs(early_drift)


def get_drift_direction(drift_value):
    """
    Get drift direction string.
    
    Parameters:
    -----------
    drift_value : float
        Drift value in degrees/day
    
    Returns:
    --------
    str : Direction string with emoji
    """
    if drift_value > 0:
        return "Eastward ➡️"
    elif drift_value < 0:
        return "Westward ⬅️"
    else:
        return "Stable ⏸️"
