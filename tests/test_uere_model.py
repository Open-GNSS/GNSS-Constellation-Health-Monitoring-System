"""The per-satellite range error model (analysis/uere_model.py), each term pinned to a published or hand-worked value.

The IONEX excerpt is ESA's rapid global ionosphere map for 17 Dec 2026 (ESA0OPSRAP_20263510000_01D_01H_GIM.INX.gz,
navigation-office.esa.int), its first two hourly maps cut to latitudes 25° to 20° N."""
import math
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest

from analysis import uere_model as um
from analysis.dop_calculations import calculate_dop_values

FIXTURE = Path(__file__).parent / "fixtures" / "ionex_esa_rapid_2026351_india.inx"
L1, L2, L5 = 1575.42e6, 1227.60e6, 1176.45e6


def test_ionex_reads_the_real_excerpt():
    gim = um.read_ionex(FIXTURE.read_text())
    assert gim["height_km"] == 450.0 and gim["radius_km"] == 6371.0
    assert [e.hour for e in gim["epochs"]] == [0, 1]
    assert list(gim["lats"]) == [25.0, 22.5, 20.0]
    assert gim["lons"][0] == -180.0 and gim["lons"][-1] == 180.0 and len(gim["lons"]) == 73
    # 22.5° N, 85° E and 90° E at 00:00 UTC: 46 and 41 in the file, × 10^-1 (EXPONENT -1)
    row = list(gim["lats"]).index(22.5)
    assert gim["tec"][0, row, 53] == pytest.approx(4.6)
    assert gim["tec"][0, row, 54] == pytest.approx(4.1)


def test_vtec_interpolates_between_grid_points_and_maps():
    gim = um.read_ionex(FIXTURE.read_text())
    t0 = gim["epochs"][0]
    assert um.vtec(gim, t0, 22.5, 87.5) == pytest.approx((4.6 + 4.1) / 2)
    halfway = t0 + (gim["epochs"][1] - t0) / 2
    row = list(gim["lats"]).index(22.5)
    assert um.vtec(gim, halfway, 22.5, 85.0) == pytest.approx((gim["tec"][0, row, 53] + gim["tec"][1, row, 53]) / 2)


def test_one_tecu_on_l1_is_16_centimetres():
    # 40.3 × 10^16 / f², f = 1575.42 MHz: 0.1624 m per TECU (zenith, M = 1)
    assert um.slant_delay_m(1.0, 1.0, L1) == pytest.approx(0.16237, abs=1e-5)
    # NavIC's single frequency is L5: (1575.42 / 1176.45)² = 1.793 times L1
    assert um.slant_delay_m(1.0, 1.0, L5) / um.slant_delay_m(1.0, 1.0, L1) == pytest.approx((L1 / L5) ** 2)


@pytest.mark.parametrize("elevation, expected", [(90, 1.0), (30, 1.7008), (5, 2.7296), (0, 2.7995)])
def test_thin_shell_mapping_at_450_km(elevation, expected):
    # M(E) = 1 / sqrt(1 − (R cos E / (R + h))²), R 6371 km, h 450 km
    assert um.mapping(math.radians(elevation), 6371.0, 450.0) == pytest.approx(expected, abs=1e-4)


def test_pierce_point_overhead_is_the_place_itself():
    lat, lon = um.pierce_point(math.radians(22.57), math.radians(88.36), 0.0, math.pi / 2, 6371.0, 450.0)
    assert math.degrees(lat) == pytest.approx(22.57) and math.degrees(lon) == pytest.approx(88.36)


@pytest.mark.parametrize("elevation, expected", [(90, 0.12), (30, 0.2393), (5, 1.2262)])
def test_troposphere_residual_follows_do_229(elevation, expected):
    # RTCA DO-229 A.4.2.4: 0.12 m × 1.001 / sqrt(0.002001 + sin²E)
    assert um.tropo_sigma_m(math.radians(elevation)) == pytest.approx(expected, abs=1e-4)


@pytest.mark.parametrize("pair, expected", [((L1, L2), 2.978), ((L1, L5), 2.588)])
def test_ionosphere_free_noise_factor(pair, expected):
    # sqrt(f1⁴ + f2⁴) / (f1² − f2²): the noise of the ionosphere-free combination over one frequency's
    assert um.iono_free_factor(*pair) == pytest.approx(expected, abs=1e-3)


def _sky(rng, n):
    """n satellites at GPS height spread over the sky above 22.57° N, 88.36° E: Earth-fixed km."""
    from skyfield.api import wgs84
    here = wgs84.latlon(22.57, 88.36).itrs_xyz.km
    up = here / np.linalg.norm(here)
    out = []
    while len(out) < n:
        v = rng.normal(size=3)
        v /= np.linalg.norm(v)
        if v @ up > 0.2:
            out.append(here + 22000 * v)
    return np.array(out)


def test_equal_errors_give_pdop_times_the_error():
    sats = _sky(np.random.default_rng(1), 8)
    sigma, pdop, seen = um.position_sigma_grid(sats, np.full((1, 8), 3.0), [22.57], [88.36], 5)
    assert seen[0] == 8
    assert sigma[0] == pytest.approx(pdop[0] * 3.0)


def test_unweighted_pdop_matches_the_geometry_page_routine():
    from skyfield.api import wgs84
    sats = _sky(np.random.default_rng(2), 7)
    here = wgs84.latlon(22.57, 88.36)
    phi, lam = math.radians(22.57), math.radians(88.36)
    east = np.array([-math.sin(lam), math.cos(lam), 0])
    north = np.array([-math.sin(phi) * math.cos(lam), -math.sin(phi) * math.sin(lam), math.cos(phi)])
    up = np.array([math.cos(phi) * math.cos(lam), math.cos(phi) * math.sin(lam), math.sin(phi)])
    sight = sats - here.itrs_xyz.km
    sight /= np.linalg.norm(sight, axis=1, keepdims=True)
    rows = np.array([[s @ east, s @ north, s @ up, 1] for s in sight if s @ up > math.sin(math.radians(5))])
    _, pdop, _ = um.position_sigma_grid(sats, np.ones((1, 7)), [22.57], [88.36], 5)
    assert pdop[0] == pytest.approx(calculate_dop_values(rows)["PDOP"])


def test_three_satellites_give_no_position():
    sats = _sky(np.random.default_rng(3), 3)
    sigma, pdop, seen = um.position_sigma_grid(sats, np.ones((1, 3)), [22.57], [88.36], 5)
    assert seen[0] == 3 and np.isnan(sigma[0]) and np.isnan(pdop[0])


def test_a_satellite_with_a_huge_error_counts_as_left_out():
    sats = _sky(np.random.default_rng(4), 8)
    sigma = np.full((1, 8), 2.0)
    sigma[0, 0] = 1e6
    with_bad, _, _ = um.position_sigma_grid(sats, sigma, [22.57], [88.36], 5)
    without, _, _ = um.position_sigma_grid(sats[1:], sigma[:, 1:], [22.57], [88.36], 5)
    assert with_bad[0] == pytest.approx(without[0], rel=1e-6)


def test_weighting_never_does_worse_than_the_worst_error_times_pdop():
    sats = _sky(np.random.default_rng(5), 9)
    sigma = np.random.default_rng(6).uniform(0.5, 6.0, size=(1, 9))
    weighted, pdop, _ = um.position_sigma_grid(sats, sigma, [22.57], [88.36], 5)
    assert sigma.min() * pdop[0] - 1e-9 <= weighted[0] <= sigma.max() * pdop[0] + 1e-9


# Real header lines of the IGS merged navigation file for 17 Dec 2026 (BRDC00IGS_R_20263510000_01D_MN.rnx, BKG).
HEADER = """\
GAL    1.1200D+02 -2.5781D-01 -3.1738D-03                   IONOSPHERIC CORR
GPSA   1.3970D-08 -1.4901D-08 -5.9605D-08  1.1921D-07       IONOSPHERIC CORR
GPSB   1.1878D+05 -2.4576D+05  0.0000D+00  8.5197D+05       IONOSPHERIC CORR
BDSA   2.6077D-08 -5.2154D-08 -3.5763D-07  8.3447D-07 W 02  IONOSPHERIC CORR
BDSA   3.4459D-08  2.2352D-08 -8.3447D-07  1.4901D-06 M 05  IONOSPHERIC CORR
BDSA   2.6077D-08 -5.2154D-08 -3.5763D-07  8.3447D-07 W 06  IONOSPHERIC CORR
BDSB   1.1059D+05  6.5536D+04 -1.1141D+06  9.1750D+05 W 02  IONOSPHERIC CORR
BDSB   1.5770D+05 -8.0282D+05  5.0463D+06 -3.9322D+06 M 05  IONOSPHERIC CORR
BDSB   1.1059D+05  6.5536D+04 -1.1141D+06  9.1750D+05 W 06  IONOSPHERIC CORR
QZSA   1.6764D-08  1.4901D-08 -2.9802D-07 -5.9605D-07       IONOSPHERIC CORR
QZSB   1.2698D+05  9.8304D+04 -1.3107D+05  3.3423D+06       IONOSPHERIC CORR
                                                            END OF HEADER
"""


def test_broadcast_ionosphere_coefficients_from_the_header():
    coeffs = um.read_iono_coefficients(HEADER)
    assert coeffs["GPSA"] == pytest.approx([1.3970e-08, -1.4901e-08, -5.9605e-08, 1.1921e-07])
    assert coeffs["GPSB"] == pytest.approx([1.1878e05, -2.4576e05, 0.0, 8.5197e05])
    assert coeffs["QZSB"][3] == pytest.approx(3.3423e06)
    assert coeffs["GAL"] == pytest.approx([1.1200e02, -2.5781e-01, -3.1738e-03])
    assert coeffs["BDSA"] == pytest.approx([2.6077e-08, -5.2154e-08, -3.5763e-07, 8.3447e-07])   # the most frequent set
    assert "IRNA" not in coeffs


def _klobuchar_reference(alpha, beta, lat_deg, lon_deg, az_rad, el_rad, seconds_of_day):
    """IS-GPS-200 §20.3.3.5.2.5 on L1, scalar metres (speed of light × seconds)."""
    c = 299792458.0
    phi_u = math.radians(lat_deg)
    lam_u = math.radians(lon_deg)
    e_semi = math.degrees(el_rad) / 180.0
    psi = 0.0137 / (e_semi + 0.11) - 0.022
    phi_i = phi_u / math.pi + psi * math.cos(az_rad)
    phi_i = max(-0.416, min(0.416, phi_i))
    lam_i = lam_u / math.pi + psi * math.sin(az_rad) / math.cos(phi_i * math.pi)
    phi_m = phi_i + 0.064 * math.cos((lam_i - 1.617) * math.pi)
    t = (4.32e4 * lam_i + seconds_of_day) % 86400.0
    f = 1.0 + 16.0 * (0.53 - e_semi) ** 3
    per = sum(beta[n] * phi_m**n for n in range(4))
    if per < 72000:
        per = 72000
    amp = sum(alpha[n] * phi_m**n for n in range(4))
    if amp < 0:
        amp = 0
    x = 2 * math.pi * (t - 50400.0) / per
    if abs(x) < 1.57:
        t_iono = f * (5e-9 + amp * (1.0 - x**2 / 2.0 + x**4 / 24.0))
    else:
        t_iono = f * 5e-9
    return t_iono * c


@pytest.mark.parametrize(
    "lat, lon, az, el, seconds",
    [
        (22.57, 88.36, 1.2, math.radians(75), 43200.0),    # day, high elevation
        (22.57, 88.36, 0.5, math.radians(12), 7200.0),     # night, low elevation
        (35.0, 139.7, 2.0, math.radians(45), 50400.0),     # midday, medium elevation
    ],
)
def test_klobuchar_matches_is_gps_200(lat, lon, az, el, seconds):
    coeffs = um.read_iono_coefficients(HEADER)
    alpha, beta = coeffs["GPSA"], coeffs["GPSB"]
    ref = _klobuchar_reference(alpha, beta, lat, lon, az, el, seconds)
    got = float(um.klobuchar_m(alpha, beta, lat, lon, az, el, seconds))
    assert got == pytest.approx(ref, rel=1e-9)


def test_noise_at_zenith_and_horizon():
    assert um.noise_sigma_single_m(math.radians(90)) == pytest.approx(math.sqrt(0.13**2 + 0.15**2), rel=1e-3)
    mp_5 = 0.13 + 0.53 * math.exp(-5 / 10)
    n_5 = 0.15 + 0.43 * math.exp(-5 / 6.9)
    assert um.noise_sigma_single_m(math.radians(5)) == pytest.approx(math.sqrt(mp_5**2 + n_5**2), rel=1e-6)


def test_the_noise_factor_is_positive_whichever_carrier_comes_first():
    # NavIC's pair is L5 (1176.45 MHz) and S (2492.028 MHz): the higher carrier second must not flip the sign
    assert um.iono_free_factor(1176.45e6, 2492.028e6) == pytest.approx(1.3183, abs=1e-4)


def test_a_satellite_below_the_horizon_gives_no_terms_and_no_crash():
    # Grok review: at Singapore a satellite at −43° elevation, 10° azimuth puts the pierce point on the pole (NaN
    # longitude), which crashed vtec and skipped the whole constellation's file
    el, az = math.radians(-43.0), math.radians(10.0)
    enu = np.array([[[math.cos(el) * math.sin(az), math.cos(el) * math.cos(az), math.sin(el)],
                     [0.0, 0.0, 1.0]]])
    gim = um.read_ionex(FIXTURE.read_text())
    coeffs = um.read_iono_coefficients(HEADER)
    from datetime import datetime, timezone
    terms = um.range_terms(enu, [1.35], [103.82], ["G", "G"], [2.0, 2.0], gim,
                           datetime(2026, 12, 17, 0, 30, tzinfo=timezone.utc), coeffs, 1800)
    assert np.isnan(terms["iono_single"][0, 0]) and np.isnan(terms["sis"][0, 0])
    assert np.isfinite(terms["iono_single"][0, 1])
    assert np.isnan(um.vtec(gim, gim["epochs"][0], np.array([np.nan, 22.5]), np.array([0.0, 87.5]))[0])


def test_a_pierce_point_across_the_pole_lands_on_the_far_side():
    # 85° N looking north at 10° elevation: the line crosses the pole, so the pierce point lies on the meridian 180°
    # away. (arcsin form of the longitude offset cannot exceed 90° and put it on the near side.)
    psi = math.pi / 2 - math.radians(10) - math.asin(6371 * math.cos(math.radians(10)) / 6821)
    lat, lon = um.pierce_point(math.radians(85.0), math.radians(20.0), 0.0, math.radians(10), 6371.0, 450.0)
    assert math.degrees(lat) == pytest.approx(180 - 85 - math.degrees(psi), abs=1e-6)
    assert (math.degrees(lon) - 200.0) % 360 == pytest.approx(0, abs=1e-6)


def test_an_epoch_written_as_hour_24_is_the_next_midnight():
    # IONEX allows hour 24 for the next day's 00:00 (Grok review: Python's datetime refuses it, which threw the map away)
    text = FIXTURE.read_text().replace("  2026    12    17     1     0     0                        EPOCH OF CURRENT MAP",
                                       "  2026    12    17    24     0     0                        EPOCH OF CURRENT MAP")
    gim = um.read_ionex(text)
    assert gim["epochs"][1] == datetime(2026, 12, 18, 0, tzinfo=timezone.utc)


def _three_maps(values, hours=(0, 1, 2)):
    lats, lons = np.array([25.0, 22.5, 20.0]), np.arange(-180, 181, 5.0)
    return {"epochs": [datetime(2026, 12, 17, h, tzinfo=timezone.utc) for h in hours], "lats": lats, "lons": lons,
            "tec": np.stack([np.full((3, 73), float(v)) for v in values]), "height_km": 450.0, "radius_km": 6371.0}


def test_a_missing_value_with_no_weight_does_not_blank_the_answer():
    # gpt-6-astra review: at exactly 00:00 a missing 01:00 map blanked a complete 00:00 one (0 × NaN)
    gim = _three_maps([100.0, np.nan, 5.0])
    assert um.vtec(gim, gim["epochs"][0], 22.5, 87.5) == pytest.approx(100.0)
    assert np.isnan(um.vtec(gim, gim["epochs"][0] + (gim["epochs"][1] - gim["epochs"][0]) / 2, 22.5, 87.5))
    exact = _three_maps([10.0, 10.0, 10.0])
    exact["tec"][0, 1, 54] = np.nan   # 22.5° N, 90° E missing: 85° E itself is still read
    assert um.vtec(exact, exact["epochs"][0], 22.5, 85.0) == pytest.approx(10.0)


def test_maps_at_uneven_times_interpolate_between_their_own_epochs():
    # gpt-6-astra review: maps at 00, 01 and 03 h with 0, 10, 30 TECU gave 30 at 02 h, not 20
    gim = _three_maps([0.0, 10.0, 30.0], hours=(0, 1, 3))
    assert um.vtec(gim, datetime(2026, 12, 17, 2, tzinfo=timezone.utc), 22.5, 87.5) == pytest.approx(20.0)


def test_an_exponent_inside_a_map_applies_from_there_on():
    # gpt-6-astra review: the last EXPONENT line in the file rescaled every map
    lines = FIXTURE.read_text().splitlines(keepends=True)
    second = [i for i, line in enumerate(lines) if "EPOCH OF CURRENT MAP" in line][1]
    lines.insert(second + 1, "    -2".ljust(60) + "EXPONENT\n")
    gim = um.read_ionex("".join(lines))
    row = list(gim["lats"]).index(22.5)
    assert gim["tec"][0, row, 53] == pytest.approx(4.6)
    assert gim["tec"][1, row, 53] < 1.0


def test_leap_seconds_come_from_the_navigation_header():
    coeffs = um.read_iono_coefficients(HEADER.replace("                                                            END OF HEADER",
                                                      "    18                                                      LEAP SECONDS\n"
                                                      "                                                            END OF HEADER"))
    assert coeffs["leap_seconds"] == 18


def test_an_exponent_between_maps_also_holds_from_there_on():
    lines = FIXTURE.read_text().splitlines(keepends=True)
    second = [i for i, line in enumerate(lines) if "START OF TEC MAP" in line][1]
    lines.insert(second, "    -2".ljust(60) + "EXPONENT\n")
    gim = um.read_ionex("".join(lines))
    row = list(gim["lats"]).index(22.5)
    assert gim["tec"][1, row, 53] == pytest.approx(0.78)


def test_a_grid_without_the_repeated_last_column_wraps_too():
    # gpt-6-astra review: LON1/LON2/DLON 0/355/5, column k holds k TECU: 355° is 71, 357.5° halfway back to 0
    gim = {"epochs": [datetime(2026, 12, 17, tzinfo=timezone.utc)], "lats": np.array([25.0, 20.0]),
           "lons": np.arange(0, 360, 5.0), "tec": np.tile(np.arange(72.0), (1, 2, 1)), "height_km": 450.0,
           "radius_km": 6371.0}
    assert um.vtec(gim, gim["epochs"][0], 22.5, 355.0) == pytest.approx(71.0)
    assert um.vtec(gim, gim["epochs"][0], 22.5, -2.5) == pytest.approx(35.5)


def test_a_file_with_fewer_maps_than_it_declares_is_refused():
    # gpt-6-astra review: a file cut after its first map was taken as the whole day
    text = FIXTURE.read_text()
    cut = text[:text.index("END OF TEC MAP") + len("END OF TEC MAP")] + "\n"
    with pytest.raises(ValueError):
        um.read_ionex(cut)


def test_one_clock_per_constellation_as_a_multi_constellation_receiver_solves():
    # the master's hand check (18 Dec): a multi-constellation fix needs each system's time offset as an unknown
    sats = _sky(np.random.default_rng(20), 10)
    groups = ["G"] * 6 + ["E"] * 4
    sigma = np.full((1, 10), 2.0)
    shared, _, _ = um.position_sigma_grid(sats, sigma, [22.57], [88.36], 5)
    own, pdop, _ = um.position_sigma_grid(sats, sigma, [22.57], [88.36], 5, groups)
    # by hand: rows [e, n, u, 1 if G, 1 if E]
    enu = um.look(sats, [22.57], [88.36])[0]
    A = np.hstack([enu, np.array([[g == "G", g == "E"] for g in groups], float)])
    assert own[0] == pytest.approx(2.0 * np.sqrt(np.trace(np.linalg.inv(A.T @ A)[:3, :3])))
    assert own[0] >= shared[0] and pdop[0] == pytest.approx(own[0] / 2.0)
    # one constellation: the same as one clock for all
    alone, _, _ = um.position_sigma_grid(sats, sigma, [22.57], [88.36], 5, ["G"] * 10)
    assert alone[0] == pytest.approx(shared[0])
    # a constellation with one satellite in view adds a clock and a range: it tells the position nothing
    one_e = ["G"] * 9 + ["E"]
    lone, _, _ = um.position_sigma_grid(sats, sigma, [22.57], [88.36], 5, one_e)
    gps_only, _, _ = um.position_sigma_grid(sats[:9], sigma[:, :9], [22.57], [88.36], 5)
    assert lone[0] == pytest.approx(gps_only[0])
    # 3 + 2 clocks unknowns: four satellites from two constellations give no position
    four, _, _ = um.position_sigma_grid(sats[:4], sigma[:, :4], [22.57], [88.36], 5, ["G", "G", "E", "E"])
    assert np.isnan(four[0])


def test_an_error_shared_by_every_satellite_goes_into_the_clock_and_a_mapped_one_does_not_shrink():
    sats = _sky(np.random.default_rng(21), 9)
    enu = um.look(sats, [22.57], [88.36])
    seen = um.in_view(enu, 5)
    sigma = np.full((1, 9), 1.0)
    base, _ = um.weighted_fix(enu, seen, sigma, independent=np.zeros((1, 9)))
    assert base[0] == pytest.approx(0.0, abs=1e-12)
    # the same 3 m on every range is a clock error: the position does not move
    flat, _ = um.weighted_fix(enu, seen, sigma, independent=np.zeros((1, 9)), bias=np.full((1, 9), 3.0))
    assert flat[0] == pytest.approx(0.0, abs=1e-9)
    # a zenith error mapped to each satellite moves the position, and 30 more satellites do not average it away
    mapping = 1 / np.sin(np.arcsin(enu[0, :, 2]))
    few, _ = um.weighted_fix(enu, seen, sigma, independent=np.zeros((1, 9)), common=0.12 * mapping[None])
    many_sats = np.vstack([sats, _sky(np.random.default_rng(22), 30)])
    enu_many = um.look(many_sats, [22.57], [88.36])
    many, _ = um.weighted_fix(enu_many, um.in_view(enu_many, 5), np.full((1, 39), 1.0), independent=np.zeros((1, 39)),
                              common=0.12 / enu_many[0, :, 2][None])
    lone_few, _ = um.weighted_fix(enu, seen, sigma)
    lone_many, _ = um.weighted_fix(enu_many, um.in_view(enu_many, 5), np.full((1, 39), 1.0))
    assert few[0] > 0.01 and many[0] / few[0] > 0.9    # shared: no smaller with four times the satellites
    assert lone_many[0] / lone_few[0] < 0.7             # independent: shrinks
    # without shared errors the old answer: R = W⁻¹
    plain, _ = um.weighted_fix(enu, seen, np.full((1, 9), 2.0))
    same, _ = um.weighted_fix(enu, seen, np.full((1, 9), 2.0), independent=np.full((1, 9), 4.0))
    assert same[0] == pytest.approx(plain[0])
