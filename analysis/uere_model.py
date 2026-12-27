"""Per-satellite range error and weighted position error; pure numpy, no I/O except parsing text."""
from __future__ import annotations

import math
from collections import Counter
from datetime import datetime, timedelta, timezone

import numpy as np
from skyfield.api import wgs84

from analysis import nequick_g
from ui import uere_settings as us

_KLOBUCHAR_L1_HZ = 1575.42e6


def read_ionex(text):
    """Parse an IONEX file into epochs, lat/lon grids, and TEC in TECU."""
    lines = text.splitlines()
    lat1 = lat2 = dlat = lon1 = lon2 = dlon = None
    exponent = -1
    height_km = 450.0
    radius_km = 6371.0
    declared = None
    for line in lines:
        if "END OF HEADER" in line:
            break
        if "LAT1 / LAT2 / DLAT" in line:
            parts = line.split()[:3]
            lat1, lat2, dlat = float(parts[0]), float(parts[1]), float(parts[2])
        elif "LON1 / LON2 / DLON" in line:
            parts = line.split()[:3]
            lon1, lon2, dlon = float(parts[0]), float(parts[1]), float(parts[2])
        elif "EXPONENT" in line and "END" not in line:
            try:
                exponent = int(line.split()[0])
            except (IndexError, ValueError):
                pass
        elif "HGT1" in line and "/" in line:
            height_km = float(line.split()[0])
        elif "BASE RADIUS" in line:
            radius_km = float(line.split()[0])
        elif "# OF MAPS IN FILE" in line:
            declared = int(line.split()[0])
    if lat1 is None:
        raise ValueError("IONEX header missing latitude grid")
    nlat = int(round((lat2 - lat1) / dlat)) + 1
    nlon = int(round((lon2 - lon1) / dlon)) + 1
    lats = np.array([lat1 + i * dlat for i in range(nlat)])
    lons = np.array([lon1 + i * dlon for i in range(nlon)])

    epochs, maps = [], []
    i = 0
    while i < len(lines):
        line = lines[i]
        if "EXPONENT" in line[60:] and "END OF HEADER" not in line:   # holds from here on, across map types (IONEX 1.1)
            exponent = int(line.split()[0])
        if "START OF TEC MAP" not in line:
            i += 1
            continue
        cur_map = np.full((nlat, nlon), np.nan)
        cur_epoch = None
        i += 1
        while i < len(lines) and "END OF TEC MAP" not in lines[i]:
            row_line = lines[i]
            if "EXPONENT" in row_line[60:]:   # a new exponent holds from here on (IONEX 1.1)
                exponent = int(row_line.split()[0])
                i += 1
                continue
            if "EPOCH OF CURRENT MAP" in row_line:
                year, month, day, hour, minute, second = (int(x) for x in row_line.split()[:6])
                # IONEX writes the next day's midnight as hour 24
                cur_epoch = (datetime(year, month, day, tzinfo=timezone.utc)
                             + timedelta(hours=hour, minutes=minute, seconds=second))
                i += 1
                continue
            if "LAT/LON1" in row_line:
                lat = float(row_line[2:8])
                row_idx = int(round((lat - lat1) / dlat))
                values = []
                i += 1
                while len(values) < nlon and i < len(lines):
                    data = lines[i]
                    if "END OF TEC MAP" in data or "LAT/LON1" in data or "EPOCH OF CURRENT MAP" in data:
                        break
                    for c in range(0, len(data), 5):
                        field = data[c : c + 5].strip()
                        if not field or not field.lstrip("-").isdigit():
                            continue
                        val = int(field)
                        values.append(np.nan if val == 9999 else val * (10**exponent))
                        if len(values) >= nlon:
                            break
                    i += 1
                cur_map[row_idx, : min(nlon, len(values))] = values[:nlon]
                continue
            i += 1
        if cur_epoch is not None:
            epochs.append(cur_epoch)
            maps.append(cur_map)
        i += 1
    if not maps or (declared is not None and len(maps) != declared):   # cut short: refused, so the next source is tried
        raise ValueError(f"IONEX has {len(maps)} TEC maps, declares {declared}")
    tec = np.stack(maps)
    return {"epochs": epochs, "lats": lats, "lons": lons, "tec": tec, "height_km": height_km, "radius_km": radius_km}


def _blend(a, b, t):
    """(1 − t) a + t b, where a weight of zero takes nothing from its side, so a missing value there does not blank the
    answer; a missing value with weight stays missing."""
    return np.where(t == 0, a, np.where(t == 1, b, (1 - t) * a + t * b))


def vtec(gim, when, lat_deg, lon_deg):
    """VTEC in TECU at the pierce points: bilinear in latitude and longitude, linear in time between the two maps
    around `when` (held at the first or last map outside them). NaN where a value it needs is missing. Takes arrays; a
    scalar in gives a float out.

    ponytail: plain linear time interpolation; IONEX's rotated-map method matters for 2-hour maps, these are hourly."""
    lat = np.asarray(lat_deg, float)
    lon = np.asarray(lon_deg, float)
    lats, lons, tec, epochs = gim["lats"], gim["lons"], gim["tec"], gim["epochs"]
    if not epochs:
        return np.full(lat.shape, np.nan) if lat.ndim else float("nan")
    seconds = np.array([(e - epochs[0]).total_seconds() for e in epochs])   # maps need not be evenly spaced
    now = min(max((when - epochs[0]).total_seconds(), 0.0), seconds[-1])
    k0 = min(int(np.searchsorted(seconds, now, side="right")) - 1, max(len(epochs) - 2, 0))
    k1 = min(k0 + 1, len(epochs) - 1)
    tk = 0.0 if k1 == k0 else (now - seconds[k0]) / (seconds[k1] - seconds[k0])
    known = np.isfinite(lat) & np.isfinite(lon)
    lat, lon = np.where(known, lat, lats[0]), np.where(known, lon, lons[0])   # a NaN place reads a cell, then is NaN
    # latitude: fractional row (the grid may run north to south), held at the edge rows
    i = np.clip((lat - lats[0]) / (lats[1] - lats[0]), 0, len(lats) - 1)
    i0 = np.minimum(np.floor(i).astype(int), len(lats) - 2)
    ti = i - i0
    # longitude: wrap on the distinct columns (a grid may repeat its first column as its last, at +360°)
    step = lons[1] - lons[0]
    columns = len(lons) - 1 if np.isclose(lons[-1] - lons[0], 360.0) else len(lons)
    j = np.mod((lon - lons[0]) / step, columns)
    j0 = np.minimum(np.floor(j).astype(int), columns - 1)
    j1 = (j0 + 1) % columns
    tj = j - j0

    def at(m):
        z = tec[m]
        return _blend(_blend(z[i0, j0], z[i0, j1], tj), _blend(z[i0 + 1, j0], z[i0 + 1, j1], tj), ti)

    out = np.where(known, _blend(at(k0), at(k1), tk), np.nan)
    return float(out) if out.ndim == 0 else out


def mapping(el_rad, radius_km, height_km):
    """Thin-shell mapping function M(E) = 1 / sqrt(1 − (R cos E / (R + h))²): slant over vertical delay."""
    x = radius_km * np.cos(el_rad) / (radius_km + height_km)
    return 1.0 / np.sqrt(1.0 - x * x)


def slant_delay_m(vtec_tecu, mapping_m, carrier_hz):
    """Slant ionospheric delay in metres on carrier f (Hz): 40.3·10¹⁶ × VTEC (TECU) × M(E) / f²."""
    return us.IONO_SLANT_COEFF * vtec_tecu * mapping_m / (carrier_hz * carrier_hz)


def pierce_point(lat_rad, lon_rad, az_rad, el_rad, radius_km, height_km):
    """(lat, lon) in radians where the line of sight crosses the shell at height_km (ESA TM-23/1 §5.4.1)."""
    psi = np.pi / 2.0 - el_rad - np.arcsin(radius_km * np.cos(el_rad) / (radius_km + height_km))
    phi = np.arcsin(np.clip(np.sin(lat_rad) * np.cos(psi) + np.cos(lat_rad) * np.sin(psi) * np.cos(az_rad), -1, 1))
    # the longitude offset by atan2, exact on the sphere, also when the line crosses a pole (arcsin stops at 90°)
    return phi, lon_rad + np.arctan2(np.sin(psi) * np.sin(az_rad),
                                     np.cos(psi) * np.cos(lat_rad) - np.sin(psi) * np.sin(lat_rad) * np.cos(az_rad))


def tropo_sigma_m(el_rad):
    """1σ troposphere residual after a standard model (m): 0.12 m × 1.001 / sqrt(0.002001 + sin²E), RTCA DO-229."""
    return us.TROPO_ZENITH_RESIDUAL_M * 1.001 / np.sqrt(0.002001 + np.sin(el_rad) ** 2)


def iono_free_factor(f1, f2):
    """Noise amplification of the ionosphere-free combination of carriers f1 and f2 (either order), equal noise on
    both: sqrt(f1⁴ + f2⁴) / |f1² − f2²|, the square root of ARAIM Milestone 3 Eq. (37)'s variance factor."""
    return math.sqrt(f1**4 + f2**4) / abs(f1**2 - f2**2)


def _parse_fortran_floats(text, count=4):
    """Read `count` Fortran D exponents from column 5 of a RINEX header line."""
    out = []
    for k in range(count):
        start = 5 + k * 12
        field = text[start : start + 12].replace("D", "E").replace("d", "E")
        out.append(float(field))
    return out


def read_iono_coefficients(nav_text):
    """Broadcast ionosphere coefficients from RINEX header IONOSPHERIC CORR lines."""
    coeffs = {}
    bdsa, bdsb = [], []
    for line in nav_text.splitlines():
        if "LEAP SECONDS" in line[60:]:
            coeffs["leap_seconds"] = int(line[:6])   # GPS time minus UTC, for the model's GPS time of day
            continue
        if "IONOSPHERIC CORR" not in line:
            continue
        label = line[0:4].strip()
        if label in ("GPSA", "GPSB", "QZSA", "QZSB"):
            coeffs[label] = _parse_fortran_floats(line)
        elif label == "GAL":
            coeffs["GAL"] = _parse_fortran_floats(line, count=3)
        elif label in ("BDSA", "BDSB"):
            vals = tuple(_parse_fortran_floats(line))
            (bdsa if label == "BDSA" else bdsb).append(vals)
    if bdsa:
        coeffs["BDSA"] = list(Counter(bdsa).most_common(1)[0][0])
    if bdsb:
        coeffs["BDSB"] = list(Counter(bdsb).most_common(1)[0][0])
    return coeffs


def klobuchar_m(alpha, beta, lat_deg, lon_deg, az_rad, el_rad, seconds_of_day):
    """Klobuchar ionospheric delay in metres on L1; vectorised over places."""
    # IS-GPS-200: E and lat in semicircles, azimuth in radians; t = UTC seconds of day standing in for GPS time of day.
    scalar = np.isscalar(lat_deg) and np.isscalar(lon_deg) and np.isscalar(az_rad) and np.isscalar(el_rad)
    lat = np.atleast_1d(np.asarray(lat_deg, float))
    lon = np.atleast_1d(np.asarray(lon_deg, float))
    az = np.atleast_1d(np.asarray(az_rad, float))
    el = np.atleast_1d(np.asarray(el_rad, float))
    t_gps = np.atleast_1d(np.asarray(seconds_of_day, float))
    shape = np.broadcast_shapes(lat.shape, lon.shape, az.shape, el.shape, t_gps.shape)
    lat = np.broadcast_to(lat, shape)
    lon = np.broadcast_to(lon, shape)
    az = np.broadcast_to(az, shape)
    el = np.broadcast_to(el, shape)
    t_gps = np.broadcast_to(t_gps, shape)

    phi_u = np.radians(lat)
    lam_u = np.radians(lon)
    e_semi = el / math.pi
    psi = 0.0137 / (e_semi + 0.11) - 0.022
    phi_i = phi_u / math.pi + psi * np.cos(az)
    phi_i = np.clip(phi_i, -0.416, 0.416)
    lam_i = lam_u / math.pi + psi * np.sin(az) / np.cos(phi_i * math.pi)
    phi_m = phi_i + 0.064 * np.cos((lam_i - 1.617) * math.pi)
    t = (4.32e4 * lam_i + t_gps) % 86400.0
    f = 1.0 + 16.0 * (0.53 - e_semi) ** 3

    beta = np.asarray(beta, float)
    alpha = np.asarray(alpha, float)
    per = sum(beta[n] * phi_m**n for n in range(4))
    per = np.where(per < 72000.0, 72000.0, per)
    amp = sum(alpha[n] * phi_m**n for n in range(4))
    amp = np.where(amp < 0.0, 0.0, amp)
    x = 2.0 * math.pi * (t - 50400.0) / per
    night = f * 5e-9
    day = f * (5e-9 + amp * (1.0 - x**2 / 2.0 + x**4 / 24.0))
    t_iono = np.where(np.abs(x) < 1.57, day, night)
    out = t_iono * us.SPEED_OF_LIGHT_M_S
    return float(np.asarray(out).reshape(-1)[0]) if scalar else out


def noise_sigma_single_m(el_rad):
    """1σ receiver noise and multipath on one carrier (m), ASSUMED: EU-US WG-C ARAIM Milestone 3 Report (25 Feb 2016),
    Annex A.VI.1, Eq. (37), p.90, airborne multipath (DO-229) and AAD-A receiver noise. An aviation-grade receiver: a
    phone's is larger."""
    theta = np.degrees(el_rad)
    return np.hypot(0.13 + 0.53 * np.exp(-theta / 10.0), 0.15 + 0.43 * np.exp(-theta / 6.9))


def iono_model(letter, coeffs):
    """The broadcast ionosphere model a constellation's satellites are corrected with (us.IONO_MODEL's key): GPS's where
    the day's file has no Galileo coefficients."""
    model = us.IONO_MODEL[letter]
    return "klobuchar-gps" if model == "nequick-g" and "GAL" not in coeffs else model


def look(sat_km, lats, lons):
    """Unit lines of sight in east, north, up: (places, satellites, 3). A satellite with no position (NaN) stays NaN.
    The frame of ui/nutshell_geometry.served and analysis/dop_calculations.pdop_grid."""
    lats, lons = np.asarray(lats, float), np.asarray(lons, float)
    phi, lam = np.radians(lats), np.radians(lons)
    axes = (np.stack([-np.sin(lam), np.cos(lam), np.zeros_like(lam)], -1),                            # east
            np.stack([-np.sin(phi) * np.cos(lam), -np.sin(phi) * np.sin(lam), np.cos(phi)], -1),      # north
            np.stack([np.cos(phi) * np.cos(lam), np.cos(phi) * np.sin(lam), np.sin(phi)], -1))        # up
    here = wgs84.latlon(lats, lons).itrs_xyz.km.T.reshape(-1, 3)
    sight = np.asarray(sat_km, float).reshape(-1, 3)[None] - here[:, None]
    sight /= np.linalg.norm(sight, axis=-1, keepdims=True)
    return np.stack([np.einsum("psk,pk->ps", sight, axis) for axis in axes], -1)


def in_view(enu, mask_deg):
    """True where a satellite is above the elevation mask (a NaN position is out of view)."""
    return np.nan_to_num(enu[..., 2], nan=-1.0) > np.sin(np.radians(mask_deg))


def range_terms(enu, lats, lons, letters, sis, gim, map_when, coeffs, seconds_of_day, dual_factor=None):
    """Each satellite's 1σ range error terms in metres at each place, (places, satellites) arrays, NaN out of view:
    sis, iono_single, iono_dual, tropo, noise_single, noise_dual; iono_signed (the single-frequency error itself,
    map less model, 0 off the map); and has_map (bool: the map had a value).

    letters: each satellite's constellation letter; sis: each satellite's signal-in-space σ (metres), or one row of
    them per place; dual_factor: each satellite's ionosphere-free noise factor (default: its constellation's
    DUAL_PAIR_HZ pair). The ionosphere is the measured map at map_when (UTC) minus the letter's broadcast model: GPS's
    at seconds_of_day (GPS time of day), Galileo's at map_when."""
    above = in_view(enu, 0)   # above the horizon; the elevation mask is the caller's
    el = np.where(above, np.arcsin(np.clip(np.nan_to_num(enu[..., 2]), -1, 1)), np.nan)
    az = np.arctan2(enu[..., 0], enu[..., 1])
    lat = np.radians(np.asarray(lats, float))[:, None]
    lon = np.radians(np.asarray(lons, float))[:, None]
    r_km, h_km = gim["radius_km"], gim["height_km"]
    m_e = mapping(el, r_km, h_km)
    ipp_lat, ipp_lon = pierce_point(lat, lon, az, el, r_km, h_km)
    vertical = vtec(gim, map_when, np.degrees(ipp_lat), np.degrees(ipp_lon))
    letters = np.asarray(letters)
    single_hz = np.array([us.SINGLE_CARRIER_HZ[x] for x in letters])
    model = np.full(el.shape, np.nan)
    for letter in set(letters.tolist()):
        cols = letters == letter
        if iono_model(letter, coeffs) == "nequick-g":
            ut_h = map_when.hour + map_when.minute / 60 + map_when.second / 3600
            model[:, cols] = us.IONO_SLANT_COEFF / _KLOBUCHAR_L1_HZ ** 2 * nequick_g.stec(
                np.degrees(lat), np.degrees(lon), az[:, cols], el[:, cols], coeffs["GAL"], map_when.month, ut_h)
        else:
            model[:, cols] = klobuchar_m(coeffs["GPSA"], coeffs["GPSB"], np.degrees(lat), np.degrees(lon), az[:, cols],
                                         el[:, cols], seconds_of_day)
    model *= (_KLOBUCHAR_L1_HZ / single_hz) ** 2   # the L1 delay moved to each satellite's single carrier
    has_map = np.isfinite(vertical) & np.isfinite(el)
    measured = slant_delay_m(vertical, m_e, single_hz)
    iono_single = np.where(has_map, np.abs(measured - model), us.IONO_NO_MAP_M_FACTOR * np.abs(model))
    iono_signed = np.where(has_map, measured - model, 0.0)   # the error itself, same sign over much of the sky
    noise = noise_sigma_single_m(el)
    factor = (np.array([iono_free_factor(*us.DUAL_PAIR_HZ[x][:2]) for x in letters]) if dual_factor is None
              else np.asarray(dual_factor, float))
    return {"sis": np.where(np.isfinite(el), np.asarray(sis, float), np.nan),
            "iono_single": iono_single, "iono_signed": iono_signed, "iono_dual": us.DUAL_IONO_ZENITH_M * m_e,
            "tropo": tropo_sigma_m(el),
            "noise_single": noise, "noise_dual": noise * factor, "has_map": has_map}


def weighted_fix(enu, seen, sigma, groups=None, independent=None, common=None, bias=None, parts=None):
    """(σ_3D, PDOP) per place: the 1σ 3D position error from weighted least squares, W = diag(1/σ_i²),
    σ_3D = sqrt(trace of the position block of (AᵀWA)⁻¹), and the unweighted PDOP; NaN where there is no position.

    seen: (places, satellites) the satellites used; sigma: their 1σ range errors; groups: each satellite's
    constellation (any labels), one receiver clock unknown per constellation, as a multi-constellation receiver solves
    for each system's time offset (inter-system bias); None is one clock for all. A position exists only where the
    UNWEIGHTED layout passes every test of analysis/dop_calculations.calculate_dop_values (3 + one per clock or more in
    view, condition number, determinant, positive variances, GDOP ≥ PDOP ≥ HDOP and VDOP, GDOP ≤ 100), batched, so with
    one constellation a place gets a figure exactly where the Geometry page gets a PDOP. With every σ_i equal to s,
    σ_3D = PDOP × s.

    The receiver weights by sigma (W); the error it is left with need not be independent across satellites. With
    independent (each satellite's own variance, metres²), common (a per-satellite 1σ shared by all: one zenith error
    mapped to each, covariance c cᵀ) and bias (an error vector itself, metres: the measured ionosphere residual, the
    same sign over much of the sky), σ_3D² = trace of the position block of K R Kᵀ + |K b|²,
    K = (AᵀWA)⁻¹AᵀW, R = diag(independent) + c cᵀ. Without them R = W⁻¹ and σ_3D² = trace (AᵀWA)⁻¹. Independent errors
    shrink as satellites are added; shared ones do not, which is why a multi-constellation fix measured at IISC on 17
    Dec 2026 was only 1.25 times better than GPS alone.

    parts: [(name, how, values)] in place of independent/common/bias, how "variance" (each satellite's own, metres²),
    "shared" (as common) or "error" (as bias); then a third value is returned, {name: its share of σ_3D per place}, the
    shares adding up as a root-sum-square to σ_3D."""
    labels = np.zeros(seen.shape[1], int) if groups is None else np.unique(np.asarray(groups), return_inverse=True)[1]
    clocks = np.eye(labels.max() + 1)[labels]                                   # (satellites, clocks): one-hot
    ones = np.broadcast_to(clocks, seen.shape + clocks.shape[1:])
    rows = np.where(seen[..., None], np.concatenate([np.nan_to_num(enu), ones], -1), 0.0)
    in_view = (seen[..., None] & (clocks[None] > 0)).any(1)                      # (places, clocks) with a satellite
    count = seen.sum(1)
    pad = np.zeros((len(seen), rows.shape[-1]))
    pad[:, 3:] = ~in_view                                                        # a clock with nothing in view: fixed
    normal = np.einsum("psi,psj->pij", rows, rows) + pad[:, :, None] * np.eye(rows.shape[-1])
    sigma = np.where(seen, sigma, 1.0)
    ok = (count >= 3 + in_view.sum(1)) & np.isfinite(sigma).all(1) & (sigma > 0).all(1)
    ok[ok] = (np.linalg.cond(normal[ok]) <= 1e8) & (np.abs(np.linalg.det(normal[ok])) >= 1e-10)
    sigma_3d, pdop = np.full(len(seen), np.nan), np.full(len(seen), np.nan)
    if not ok.any():
        return (sigma_3d, pdop, {name: np.full(len(seen), np.nan) for name, _, _ in parts}) if parts is not None else (
            sigma_3d, pdop)
    cov = np.diagonal(np.linalg.inv(normal[ok]), axis1=1, axis2=2)   # east, north, up, then each clock
    time = np.where(in_view[ok], cov[:, 3:], 0.0).sum(1)
    g, p, h, v = (np.sqrt(np.clip(x, 0, None)) for x in (cov[:, :3].sum(1) + time, cov[:, :3].sum(1),
                                                          cov[:, :2].sum(1), cov[:, 2]))
    sound = (cov > 0).all(1) & (g >= p - 0.001) & (p >= h - 0.001) & (p >= v - 0.001) & (g <= 100.0)
    good = np.flatnonzero(ok)[sound]
    weighted = rows[good] / sigma[good][..., None]
    cov_w = np.linalg.inv(np.einsum("psi,psj->pij", weighted, weighted) + pad[good][:, :, None] * np.eye(rows.shape[-1]))
    split = list(parts or [])
    if independent is not None or common is not None:
        split += [("own", "variance", independent if independent is not None else sigma ** 2)]
    split += [("shared", "shared", common)] if common is not None else []
    split += [("error", "error", bias)] if bias is not None else []
    shares = {name: np.full(len(seen), np.nan) for name, _, _ in (parts or [])}
    if not split:
        sigma_3d[good] = np.sqrt(np.trace(cov_w[:, :3, :3], axis1=1, axis2=2))
    else:
        gain = np.einsum("pij,psj->pis", cov_w, rows[good] / sigma[good][..., None] ** 2)[:, :3]   # K, position rows
        pick = lambda x: np.where(seen[good], np.broadcast_to(np.asarray(x, float), seen.shape)[good], 0.0)
        var = np.zeros(len(good))
        for name, how, values in split:
            part = ((gain ** 2 * pick(values)[:, None]).sum((1, 2)) if how == "variance"
                    else (np.einsum("pis,ps->pi", gain, pick(values)) ** 2).sum(1))
            var += part
            if name in shares:
                shares[name][good] = np.sqrt(part)
        sigma_3d[good] = np.sqrt(var)
    pdop[good] = p[sound]
    return (sigma_3d, pdop, shares) if parts is not None else (sigma_3d, pdop)


def position_sigma_grid(sat_km, sigma, lats, lons, mask_deg, groups=None):
    """(σ_3D, PDOP, satellites in view) per place at one moment; sigma (places, satellites) metres. See weighted_fix."""
    enu = look(sat_km, lats, lons)
    seen = in_view(enu, mask_deg)
    sigma_3d, pdop = weighted_fix(enu, seen, np.broadcast_to(np.asarray(sigma, float), seen.shape), groups)
    return sigma_3d, pdop, seen.sum(1)


def uere_rss(*terms):
    """Root-sum-square of 1σ terms."""
    return np.sqrt(sum(np.square(t) for t in terms))
