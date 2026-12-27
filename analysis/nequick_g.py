"""NeQuick-G, the ionosphere correction a single-frequency Galileo receiver applies: the electrons along each line of
sight, from the three coefficients Galileo broadcasts. Pure numpy, vectorised over rays; reads only its own tables.

Written from the equations of "European GNSS (Galileo) Open Service: Ionospheric Correction Algorithm for Galileo Single
Frequency Users", issue 1.2, September 2016 (https://www.gsc-europa.eu/sites/default/files/sites/all/files/
Galileo_Ionospheric_Model.pdf); "Eq." and "F." below are its equations and its Annex F. nequick_g_tables/ holds the
thirteen files attached to that document (its Annex C), unchanged: ccir11 to ccir22, the CCIR maps of January to
December, and the MODIP grid. © EU 2011-2026: gsc-europa.eu authorises reproduction and use with that credit
(https://www.gsc-europa.eu/terms-of-use). They are not under this repository's licence."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np

TABLES = Path(__file__).resolve().parent / "nequick_g_tables"
EARTH_KM = 6371.2                       # Table 2
DEFAULT_COEFFICIENTS = (63.7, 0.0, 0.0)  # section 3.1: used in place of three zeros
_TOP_KM = 23222.0                       # Galileo's height, where a ray ends when the caller gives none
# Where N is read along a ray: Gauss-Legendre points in height between these heights (km, points)
_SPANS = ((80.0, 600.0, 20), (600.0, 2000.0, 5), (2000.0, 6000.0, 3), (6000.0, None, 3))
_SPANS_ACTIVE = ((80.0, 600.0, 20), (600.0, 2000.0, 10), (2000.0, 6000.0, 10), (6000.0, None, 10))
_ACTIVE = 160.0                         # above this Az the topside is thick: _SPANS is off by up to 12 TECU at 240
_CHUNK = 4096                           # rays worked out at once, so the arrays stay in the processor's cache


@lru_cache(maxsize=None)
def _ccir(month):
    """(foF2, M(3000)F2) coefficients of a month, (2 solar levels, terms, Fourier terms): 2.5.3.2."""
    values = np.array((TABLES / f"ccir{month + 10}.txt").read_text().split(), float)
    return values[:1976].reshape(2, 76, 13), values[1976:].reshape(2, 49, 9)


@lru_cache(maxsize=None)
def _modip_grid():
    return np.array((TABLES / "modipNeQG_wrapped.txt").read_text().split(), float).reshape(39, 39)


def _exp(x):
    return np.exp(np.clip(x, -80.0, 80.0))   # F.2.12.2


def _join(f1, f2, alpha, x):
    """f1 where x > 0, f2 where x < 0, joined smoothly: F.2.12.1."""
    e = _exp(alpha * x)
    return (f1 * e + f2) / (e + 1.0)


def _third_order(z1, z2, z3, z4, x):
    """Eq. 128-138."""
    d = 2.0 * x - 1.0
    g1, g2, g3, g4 = z3 + z2, z3 - z2, z4 + z1, (z4 - z1) / 3.0
    return (9.0 * g1 - g3 + d * (9.0 * g2 - g4 + d * (g3 - g1 + d * (g4 - g2)))) / 16.0


def modip(lat_deg, lon_deg):
    """Modified dip latitude (degrees): 2.5.4.3."""
    lat, lon = np.broadcast_arrays(np.asarray(lat_deg, float), np.asarray(lon_deg, float))
    grid = _modip_grid()
    b = np.mod(lon + 180.0, 360.0) / 10.0
    column = np.minimum(b.astype(int), 35)
    a = np.clip((lat + 90.0) / 5.0, 0.0, 36.0)
    row = np.minimum(a.astype(int), 35)
    # the file's first row and column lie one step outside the globe: (row + 1, column + 1) is the cell's own corner
    across = [_third_order(*(grid[row + j, column + k] for j in range(4)), a - row) for k in range(4)]
    return np.where(np.abs(lat) >= 90.0, np.sign(lat) * 90.0, _third_order(*across, b - column))


def ionisation_level(coefficients, modip_deg):
    """Effective Ionisation Level Az at the receiver (solar flux units), held to 0-400: Eq. 17-18, sections 3.1, 3.3."""
    a0, a1, a2 = coefficients if any(coefficients) else DEFAULT_COEFFICIENTS
    return np.clip(a0 + a1 * modip_deg + a2 * modip_deg ** 2, 0.0, 400.0)


def _fourier(table, ut_h):
    """Eq. 47-51: (2 solar levels, terms) at this time of day."""
    t = np.radians(15.0 * ut_h - 180.0)
    k = np.arange(1, table.shape[2] // 2 + 1)
    return table[..., 0] + table[..., 1::2] @ np.sin(k * t) + table[..., 2::2] @ np.cos(k * t)


def _legendre(terms, grades, share, sin_modip, cos_lat, cos_lon, sin_lon):
    """Eq. 52-76: foF2 or M(3000)F2, the two solar levels blended by `share` (AzR / 100, Eq. 44 and 46)."""
    def powers(first, step, count):   # Σ c_k sin^(k−1) μ, for both solar levels, then blended
        low = high = 0.0
        for i in range(first + step * (count - 1), first - 1, -step):
            low, high = low * sin_modip + terms[0, i], high * sin_modip + terms[1, i]
        return low + (high - low) * share

    out = powers(0, 1, grades[0])
    start, c, s, p = grades[0], cos_lon, sin_lon, cos_lat
    for count in grades[1:]:
        out = out + (powers(start, 2, count) * c + powers(start + 1, 2, count) * s) * p
        start += 2 * count
        c, s, p = c * cos_lon - s * sin_lon, s * cos_lon + c * sin_lon, p * cos_lat
    return out


_GRADES_FOF2, _GRADES_M3000 = (12, 12, 9, 5, 2, 1, 1, 1, 1), (7, 8, 6, 3, 2, 1, 1)   # Eq. 63 and 71


def _epstein(x, y, z, w):
    e = _exp((w - y) / z)   # Eq. 3
    return x * e / (1.0 + e) ** 2


def _density(h, sin_lat, cos_lat, lon, az, month, ut_h, fourier):
    """Electron density (10¹¹ m⁻³) at height h km, geocentric latitude and longitude (radians): 2.5.5 and 2.5.6, with
    foF1 as F.2.9.1 joins it. az: the receiver's Az, the same all along a ray (2.5.4.4)."""
    lat_deg = np.degrees(np.arctan2(sin_lat, cos_lat))
    az_r = np.sqrt(167273.0 + (az - 63.7) * 1123.6) - 408.99   # Eq. 19
    sin_modip = np.sin(np.radians(modip(lat_deg, np.degrees(lon))))
    cos_lon, sin_lon = np.cos(lon), np.sin(lon)
    fo_f2 = _legendre(fourier[0], _GRADES_FOF2, az_r / 100.0, sin_modip, cos_lat, cos_lon, sin_lon)
    m = _legendre(fourier[1], _GRADES_M3000, az_r / 100.0, sin_modip, cos_lat, cos_lon, sin_lon)
    m = np.maximum(m, 1.0)   # only near Az 400: Eq. 78-80 have no value below 0.878, which no ionosphere reaches

    # the Sun: Eq. 20-29
    day = 30.5 * month - 15.0 + (18.0 - ut_h) / 24.0
    am = np.radians(0.9856 * day - 3.289)
    al = am + np.radians(1.916 * np.sin(am) + 0.020 * np.sin(2.0 * am) + 282.634)
    sin_sun = 0.39782 * np.sin(al)
    noon = np.radians(180.0 - 15.0 * ut_h)   # π/12 (12 − LT) = noon − longitude
    cos_chi = sin_lat * sin_sun + cos_lat * np.sqrt(1.0 - sin_sun ** 2) * (
        np.cos(noon) * cos_lon + np.sin(noon) * sin_lon)
    chi = np.degrees(np.arccos(np.clip(cos_chi, -1.0, 1.0)))
    chi_eff = _join(90.0 - 0.24 * _exp(20.0 - 0.2 * chi), chi, 12.0, chi - 86.23292796211615)

    # critical frequencies (MHz) and peak densities: Eq. 30-39, 77
    season = {1: -1, 2: -1, 11: -1, 12: -1, 5: 1, 6: 1, 7: 1, 8: 1}.get(month, 0)
    seasp = season * np.tanh(0.15 * lat_deg)   # (e^x − 1) / (e^x + 1) = tanh(x / 2)
    fo_e = np.sqrt((1.112 - 0.019 * seasp) ** 2 * np.sqrt(az) * np.cos(np.radians(chi_eff)) ** 0.6 + 0.49)
    fo_f1 = _join(1.4 * fo_e, 0.0, 1000.0, fo_e - 2.0)
    fo_f1 = _join(0.0, fo_f1, 1000.0, fo_e - fo_f1)
    fo_f1 = _join(fo_f1, 0.85 * fo_f1, 60.0, 0.85 * fo_f2 - fo_f1)
    fo_f1 = np.where(fo_f1 < 1e-6, 0.0, fo_f1)
    nm_e, nm_f1, nm_f2 = 0.124 * fo_e ** 2, 0.124 * fo_f1 ** 2, 0.124 * fo_f2 ** 2

    # peak heights and thicknesses (km): Eq. 78-89
    ratio = fo_f2 / fo_e
    ratio = _join(ratio, 1.75, 20.0, ratio - 1.75)
    hm_f2 = (1490.0 * m * np.sqrt((0.0196 * m ** 2 + 1.0) / (1.2967 * m ** 2 - 1.0))
             / (m + 0.253 / (ratio - 1.215) - 0.012) - 176.0)
    hm_e = 120.0
    hm_f1 = (hm_f2 + hm_e) / 2.0
    b2_bot = 38.5 * nm_f2 / np.exp(-3.467 + 0.857 * np.log(fo_f2 ** 2) + 2.02 * np.log(m))
    b1_top, b1_bot = 0.3 * (hm_f2 - hm_f1), 0.5 * (hm_f1 - hm_e)
    be_top = np.maximum(b1_bot, 7.0)

    # the topside: Eq. 99-106, 122-127
    if 4 <= month <= 9:
        k = 6.705 - 0.014 * az_r - 0.008 * hm_f2
    else:
        k = -7.77 + 0.097 * (hm_f2 / b2_bot) ** 2 + 0.153 * nm_f2
    k = _join(k, 2.0, 1.0, k - 2.0)
    k = _join(8.0, k, 1.0, k - 8.0)
    ha = k * b2_bot
    x = (ha - 150.0) / 100.0
    h0 = ha / ((0.041163 * x - 0.183981) * x + 1.424472)
    above = np.maximum(h - hm_f2, 0.0)
    e = _exp(above / (h0 * (1.0 + 12.5 * above / (100.0 * h0 + 0.125 * above))))
    out = 4.0 * nm_f2 * e / (1.0 + e) ** 2

    below = h <= hm_f2
    if below.any():
        out[below] = _bottomside(*(v[below] for v in (h, nm_e, nm_f1, nm_f2, fo_f1, hm_f1, hm_f2, b2_bot, b1_top,
                                                      b1_bot, be_top)))
    return out


def _bottomside(h, nm_e, nm_f1, nm_f2, fo_f1, hm_f1, hm_f2, b2_bot, b1_top, b1_bot, be_top):
    """Eq. 90-98 (the layers' amplitudes) and 109-121."""
    hm_e = 120.0
    a1 = 4.0 * nm_f2
    f2_at_e, f2_at_f1 = _epstein(a1, hm_f2, b2_bot, hm_e), _epstein(a1, hm_f2, b2_bot, hm_f1)
    a2, a3 = np.zeros_like(h), 4.0 * nm_e
    for _ in range(5):
        a2 = 4.0 * (nm_f1 - f2_at_f1 - _epstein(a3, hm_e, be_top, hm_f1))
        a2 = _join(a2, 0.8 * nm_f1, 1.0, a2 - 0.8 * nm_f1)
        a3 = 4.0 * (nm_e - _epstein(a2, hm_f1, b1_bot, hm_e) - f2_at_e)
    no_f1 = fo_f1 < 0.5
    a2 = np.where(no_f1, 0.0, a2)
    a3 = np.where(no_f1, 4.0 * (nm_e - f2_at_e), a3)
    a3 = _join(a3, 0.05, 60.0, a3 - 0.005)

    at = np.maximum(h, 100.0)
    damp = np.exp(10.0 / (1.0 + np.abs(at - hm_f2)))
    total = slope = 0.0
    for amplitude, thick, arg in (
            (a1, b2_bot, (at - hm_f2) / b2_bot),
            (a2, *_layer(at, hm_f1, b1_top, b1_bot, damp)),
            (a3, *_layer(at, hm_e, be_top, 5.0, damp))):
        e = _exp(arg)
        s = np.where(np.abs(arg) > 25.0, 0.0, amplitude * e / (1.0 + e) ** 2)
        total = total + s
        slope = slope + s * (1.0 - e) / (thick * (1.0 + e))
    z = (h - 100.0) / 10.0
    with np.errstate(invalid="ignore", divide="ignore"):
        chapman = total * _exp(1.0 - (1.0 - 10.0 * slope / total) * z - _exp(-z))
    return np.where(h >= 100.0, total, np.where(total > 0.0, chapman, 0.0))


def _layer(h, peak, top, bottom, damp):
    thick = np.where(h > peak, top, bottom)   # Eq. 109-110
    return thick, (h - peak) / thick * damp   # Eq. 112-113


def _points(spans):
    """Gauss-Legendre points and weights of each span on 0..1: [(from km, to km or None, x, w)]."""
    out = []
    for low, high, count in spans:
        x, w = np.polynomial.legendre.leggauss(count)
        out.append((low, high, (x + 1.0) / 2.0, w / 2.0))
    return out


def stec(lat_deg, lon_deg, az_rad, el_rad, coefficients, month, ut_h, height_km=0.0, top_km=_TOP_KM, spans=None):
    """Slant total electron content (TECU) from a receiver towards a satellite at azimuth and elevation (radians, on the
    document's sphere), up to top_km. lat_deg, lon_deg, az_rad, el_rad, height_km and top_km broadcast together; NaN in,
    NaN out. coefficients: Galileo's (a0, a1, a2); month 1-12; ut_h: UTC hours of the day.

    The document leaves the integration rule to the receiver (2.5.8). Here: Gauss-Legendre points in height, more of them
    in years of high solar activity."""
    lat, lon, azimuth, el, h1, h2 = np.broadcast_arrays(*(np.asarray(v, float) for v in (
        lat_deg, lon_deg, az_rad, el_rad, height_km, top_km)))
    shape = lat.shape
    rays = np.stack([v.ravel() for v in (np.radians(lat), np.radians(lon), azimuth, el, h1, h2,
                                         ionisation_level(coefficients, modip(lat, lon)))])
    known = np.isfinite(rays).all(0)
    points = _points(spans or (_SPANS_ACTIVE if np.any(rays[-1, known] > _ACTIVE) else _SPANS))
    out = np.full(known.shape, np.nan)
    fourier = tuple(_fourier(table, ut_h) for table in _ccir(month))
    at = np.flatnonzero(known)
    for first in range(0, len(at), _CHUNK):
        part = at[first:first + _CHUNK]
        out[part] = _along(rays[:, part], month, ut_h, fourier, points)
    return out.reshape(shape) if shape else float(out[0])


def _along(rays, month, ut_h, fourier, points):
    lat, lon, azimuth, el, h1, h2, az = (v[:, None] for v in rays)
    r1, sin_el, cos_el = EARTH_KM + h1, np.sin(el), np.cos(el)
    perigee2, s1 = (r1 * cos_el) ** 2, r1 * sin_el   # s: distance from the ray's closest point to the Earth's centre
    total = 0.0
    for low, high, x, w in points:
        low, high = np.maximum(low, h1), h2 if high is None else high
        h = low + (high - low) * x
        s = np.sqrt((EARTH_KM + h) ** 2 - perigee2)
        d, r = s - s1, EARTH_KM + h
        cos_d, sin_d = (r1 + d * sin_el) / r, d * cos_el / r          # the Earth angle from receiver to point
        sin_lat = np.clip(np.sin(lat) * cos_d + np.cos(lat) * sin_d * np.cos(azimuth), -1.0, 1.0)
        cos_lat = np.sqrt(1.0 - sin_lat ** 2)
        east = np.arctan2(sin_d * np.sin(azimuth), np.cos(lat) * cos_d - np.sin(lat) * sin_d * np.cos(azimuth))
        n = _density(h, sin_lat, cos_lat, lon + east, np.broadcast_to(az, h.shape), month, ut_h, fourier)
        total = total + (n * r / s * w).sum(1) * (high - low)[:, 0]   # ds = r/s dh
    return total * 1e-2   # 10¹¹ m⁻³ × km = 10¹⁴ m⁻², and 1 TECU = 10¹⁶ m⁻²
