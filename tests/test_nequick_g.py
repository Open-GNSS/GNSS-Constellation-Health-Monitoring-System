"""analysis/nequick_g.py against the test values the European Commission publishes with the model (issue 1.2, Annex E)."""
import csv
from pathlib import Path

import numpy as np
import pytest

from analysis import nequick_g as ng

OFFICIAL = Path(__file__).parent / "fixtures" / "nequick_g_official_values.csv"


def _direction(lat1, lon1, h1_km, lat2, lon2, h2_km):
    """Azimuth and elevation (radians) from one point to another on the document's sphere."""
    p1, p2, east = np.radians(lat1), np.radians(lat2), np.radians(lon2 - lon1)
    ratio = (ng.EARTH_KM + h1_km) / (ng.EARTH_KM + h2_km)
    cos_d = np.sin(p1) * np.sin(p2) + np.cos(p1) * np.cos(p2) * np.cos(east)
    az = np.arctan2(np.sin(east) * np.cos(p2), np.cos(p1) * np.sin(p2) - np.sin(p1) * np.cos(p2) * np.cos(east))
    return az, np.pi / 2 - np.arctan2(np.sqrt(1 - cos_d ** 2), cos_d - ratio)


def _official():
    with OFFICIAL.open() as f:
        return [{k: float(v) for k, v in row.items()} for row in csv.DictReader(f)]


DENSE = ((0.0, 120.0, 60), (120.0, 1000.0, 200), (1000.0, 2000.0, 40), (2000.0, 8000.0, 40), (8000.0, None, 40))


def _errors(spans=None):
    out = []
    for r in _official():
        h1, h2 = r["h1_m"] / 1e3, r["h2_m"] / 1e3
        az, el = _direction(r["lat1"], r["lon1"], h1, r["lat2"], r["lon2"], h2)
        out.append(ng.stec(r["lat1"], r["lon1"], az, el, (r["a0"], r["a1"], r["a2"]), int(r["month"]), r["ut_h"], h1, h2,
                           spans=spans) - r["stec_tecu"])
    return np.array(out)


def test_official_values_are_reproduced():
    # 36 rays each at high, medium and low solar activity. The document integrates to 0.1 % below 1000 km and 1 % above.
    official = np.array([r["stec_tecu"] for r in _official()])
    assert len(official) == 108
    dense = _errors(DENSE)
    assert np.all(np.abs(dense) <= 0.01 + 0.01 * official)   # 0.01: the published values have two decimals
    used = _errors()                                         # the points the maps use: 0.2 TECU is 3 cm on E1
    assert np.abs(used).max() < 0.2 and np.sqrt((used ** 2).mean()) < 0.05


@pytest.mark.parametrize("level", [76.0, 160.0, 240.0])   # late 2026; the last with the fewer points; a strong maximum
def test_the_points_used_hold_at_every_solar_activity(level):
    rng = np.random.default_rng(1)
    lat, el = (np.degrees(np.arcsin(rng.uniform(-1, 1, 1000))), np.arcsin(rng.uniform(0.09, 1, 1000)))
    rays = (lat, rng.uniform(-180, 180, 1000), rng.uniform(0, 2 * np.pi, 1000), el, (level, 0, 0))
    for month, ut_h in ((3, 6.0), (6, 12.0), (12, 18.0)):
        assert np.abs(ng.stec(*rays, month, ut_h) - ng.stec(*rays, month, ut_h, spans=DENSE)).max() < 0.4   # 6 cm


def test_the_highest_level_still_gives_a_number():
    """Here M(3000)F2 falls to 0.878, where the document's height of the F2 peak has no value."""
    assert np.isfinite(ng.stec(13.0, 23.0, 2.7, 1.0, (400, 0, 0), 5, 18.0))


def test_three_zeros_mean_the_documents_default():
    args = (10.0, 20.0, 1.0, 0.8)
    assert ng.stec(*args, (0, 0, 0), 12, 12.0) == ng.stec(*args, (63.7, 0, 0), 12, 12.0)


@pytest.mark.parametrize("coefficients, level", [((-50, 0, 0), 0), ((900, 0, 0), 400), ((100, 1, 0.1), 160)])
def test_ionisation_level_is_held_to_its_limits(coefficients, level):
    assert ng.ionisation_level(coefficients, 20.0) == level


def test_poles_date_line_and_zenith_give_a_number_and_an_unknown_ray_stays_unknown():
    lat = np.array([90.0, -90.0, 0.0, 45.0, 0.0])
    lon = np.array([0.0, 180.0, 180.0, -180.0, 0.0])
    el = np.array([0.1, 0.5, np.pi / 2, 0.0, np.nan])
    for level in (0.0, 80.0, 400.0):
        out = ng.stec(lat, lon, 0.3, el, (level, 1e-9, 0), 12, 0.0)
        assert np.all(out[:4] > 0) and np.isnan(out[4])


def test_the_same_place_named_two_ways_gives_the_same_electrons():
    rays = np.linspace(-3, 3, 7)
    assert ng.stec(12.0, 200.0, rays, 0.4, (80, 0, 0), 6, 3.0) == pytest.approx(
        ng.stec(12.0, -160.0, rays, 0.4, (80, 0, 0), 6, 3.0))


def test_a_ray_gives_the_same_alone_and_among_thousands():
    """On Python 3.14 with numpy 2.2.6 it does not: from about 2,000 rays numpy writes over a value still in use."""
    ray = (12.2, 142.5, 4.7, 0.16, (80, 0, 0), 6, 12.0)
    assert np.all(ng.stec(np.full(9000, ray[0]), *ray[1:]) == pytest.approx(ng.stec(*ray), rel=1e-12))
