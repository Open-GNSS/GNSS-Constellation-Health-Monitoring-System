"""A satellite's mean longitude: where it is kept, not the point under it at one instant (an inclined geosynchronous
satellite swings several degrees east and west of it each day)."""
from datetime import timedelta

import numpy as np
from skyfield.api import EarthSatellite, load, wgs84

_TS = load.timescale()


def mean_longitude(satellite, now):
    """Circular mean, in degrees east, of the point under a Skyfield satellite every 15 minutes over the 24 hours
    before `now` (a timezone-aware datetime)."""
    longitudes = [wgs84.subpoint(satellite.at(_TS.from_datetime(now - timedelta(hours=24) + timedelta(minutes=i * 15))))
                  .longitude.degrees for i in range(96)]
    radians = np.deg2rad(longitudes)
    return float(np.rad2deg(np.arctan2(np.mean(np.sin(radians)), np.mean(np.cos(radians)))))


def mean_longitude_of(line1, line2, now):
    """mean_longitude() from a TLE's two lines."""
    return mean_longitude(EarthSatellite(line1, line2, ts=_TS), now)
