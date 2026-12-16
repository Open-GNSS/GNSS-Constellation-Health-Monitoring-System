"""Build deterministic synthetic orbit history fixtures for tests.

This replaces redistributed raw rows with synthetic element sets while preserving
the fixture shape and satellite catalogue IDs the tests expect.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from sgp4.api import Satrec, WGS72, jday
from sgp4.exporter import export_tle


UTC = timezone.utc
START = datetime(2025, 10, 4, 0, 0, tzinfo=UTC)
END = datetime(2026, 10, 4, 0, 0, tzinfo=UTC)
START_DATE = "2025-10-04"
END_DATE = "2026-10-04"
TIMESTAMP = "2026-10-04T04:20:00+00:00"
SEED = 20261004
ORIGINATOR = "synthetic (tests/fixtures/make_orbit_history.py)"

MU = 398600.4418
GEOSYNC_MEAN_MOTION = 1.00273790935
DRIFT_PER_KM = -0.012842
LON_ACCEL_K = 0.0017
LON_ACCEL_STABLE = 75.1

# One satellite drifts out of its deadband and stays out.
CASE_DRIFT_OUT_OF_DEADBAND = ("navic", "NVS-01")
# The day in the fixture window when the drift-out case leaves its normal control cycle.
CASE_DRIFT_OUT_START_DAY = 249
# One satellite's records stop 61 days before the fixture window ends.
CASE_RECORDS_STOP_61_DAYS_EARLY = ("navic", "IRNSS-1F")
# One satellite includes north-south inclination burns.
CASE_NORTH_SOUTH_BURN = ("beidou3", "BeiDou-3 G2")
# One satellite includes an irregular, unplanned-looking east-west burn cluster.
CASE_IRREGULAR_BURN = ("qzss", "QZS-2 (Michibiki-2)")
# One satellite moves slots during the window with a relocation pair.
CASE_MOVED_SLOTS = ("beidou3", "BeiDou-3 G1")
# One satellite has an inclination step out-and-back after a records gap, which is classifier artefact territory.
CASE_INCLINATION_ARTEFACT = ("beidou3", "BeiDou-3 I3")
# One satellite performs late graveyard raises; every detected burn is an end-of-life burn.
CASE_END_OF_LIFE = ("navic", "IRNSS-1D")
# One satellite first appears mid-window (commissioning-time records begin later).
CASE_COMMISSIONING_MID_WINDOW = ("qzss", "QZS-6 (Michibiki-6)")


@dataclass(frozen=True)
class SatSpec:
    name: str
    norad: int
    object_id: str
    launch_date: str | None
    object_name: str
    slot_lon: float
    inclination_deg: float
    eccentricity: float
    step_hours: int
    burn_period_days: float


def _specs() -> dict[str, list[SatSpec]]:
    return {
        "navic": [
            SatSpec("IRNSS-1B", 39635, "2014-017A", "2014-04-04", "IRNSS-1B", 55.0, 29.0, 0.0020, 8, 30.0),
            SatSpec("IRNSS-1C", 40269, "2014-061A", "2014-10-15", "IRNSS-1C", 83.0, 5.0, 0.0018, 8, 31.0),
            SatSpec("IRNSS-1D", 40547, "2015-018A", "2015-03-28", "IRNSS-1D", 111.75, 30.0, 0.0022, 8, 29.0),
            SatSpec("IRNSS-1E", 41241, "2016-003A", "2016-01-20", "IRNSS-1E", 111.75, 29.0, 0.0021, 8, 29.0),
            SatSpec("IRNSS-1F", 41384, "2016-015A", "2016-03-10", "IRNSS-1F", 32.5, 5.0, 0.0016, 12, 34.0),
            SatSpec("IRNSS-1G", 41469, "2016-027A", "2016-04-28", "IRNSS-1G", 129.5, 5.1, 0.0004, 8, 28.0),
            SatSpec("IRNSS-1I", 43286, "2018-035A", "2018-04-11", "IRNSS-1I", 55.0, 29.0, 0.0020, 8, 30.0),
            SatSpec("NVS-01", 56759, "2023-076A", "2023-05-29", "NVS-01 (IRNSS-1J)", 131.5, 5.0, 0.0007, 8, 29.0),
        ],
        "qzss": [
            SatSpec("QZS-1R (Michibiki-1R)", 49336, "2021-096A", "2021-10-26", "QZS-1R (QZSS/PRN 196)", 148.0, 41.0, 0.075, 8, 35.0),
            SatSpec("QZS-2 (Michibiki-2)", 42738, "2017-028A", "2017-06-01", "QZS-2 (QZSS/PRN 194)", 139.0, 41.0, 0.075, 6, 34.0),
            SatSpec("QZS-3 (Michibiki-3)", 42917, "2017-048A", "2017-08-19", "QZS-3 (QZSS/PRN 199)", 127.0, 0.2, 0.0008, 8, 33.0),
            SatSpec("QZS-4 (Michibiki-4)", 42965, "2017-062A", "2017-10-09", "QZS-4 (QZSS/PRN 195)", 139.0, 41.5, 0.075, 8, 35.0),
            SatSpec("QZS-6 (Michibiki-6)", 62876, "2025-023A", "2025-02-02", "QZS-6 (QZSS/PRN 200)", 90.5, 0.3, 0.0010, 8, 33.0),
        ],
        "beidou3": [
            SatSpec("BeiDou-3 G1", 43683, "2018-085A", "2018-11-01", "BEIDOU-3 G1 (C59)", 160.0, 0.6, 0.0009, 8, 30.0),
            SatSpec("BeiDou-3 G2", 45344, "2020-017A", "2020-03-09", "BEIDOU-3 G2 (C60)", 80.0, 1.3, 0.0008, 8, 29.0),
            SatSpec("BeiDou-3 G3", 45807, "2020-040A", "2020-06-23", "BEIDOU-3 G3 (C61)", 110.5, 0.4, 0.0008, 8, 29.0),
            SatSpec("BeiDou-3 G4", 56564, "2023-066A", "2023-05-17", "BEIDOU-3 G4 (C62)", 140.0, 0.5, 0.0008, 8, 29.0),
            SatSpec("BeiDou-3 I1", 44204, "2019-023A", "2019-04-20", "BEIDOU-3 IGSO-1 (C38)", 118.0, 55.0, 0.025, 8, 40.0),
            SatSpec("BeiDou-3 I2", 44337, "2019-035A", "2019-06-24", "BEIDOU-3 IGSO-2 (C39)", 118.0, 55.2, 0.024, 8, 40.0),
            SatSpec("BeiDou-3 I3", 44709, "2019-073A", "2019-11-04", "BEIDOU-3 IGSO-3 (C40)", 118.0, 54.8, 0.024, 8, 40.0),
        ],
    }


def _wrap180(x: float) -> float:
    return ((x + 180.0) % 360.0) - 180.0


def _gmst_deg(epoch: datetime) -> float:
    days = (epoch - datetime(2000, 1, 1, 12, tzinfo=UTC)).total_seconds() / 86400.0
    t = days / 36525.0
    return (280.46061837 + 360.98564736629 * days + 0.000387933 * t * t) % 360.0


def _semi_major_axis_km(mean_motion_rev_per_day: float) -> float:
    radians_per_second = mean_motion_rev_per_day * 2.0 * math.pi / 86400.0
    return (MU / (radians_per_second ** 2.0)) ** (1.0 / 3.0)


def _tle_lines(
    satnum: int,
    epoch: datetime,
    inclination_deg: float,
    raan_deg: float,
    argp_deg: float,
    mean_anomaly_deg: float,
    mean_motion_rev_per_day: float,
    eccentricity: float,
) -> tuple[str, str]:
    jd, fr = jday(epoch.year, epoch.month, epoch.day, epoch.hour, epoch.minute, epoch.second + epoch.microsecond / 1e6)
    sat = Satrec()
    sat.sgp4init(
        WGS72,
        "i",
        satnum,
        (jd + fr) - 2433281.5,
        0.0,
        0.0,
        0.0,
        float(eccentricity),
        math.radians(argp_deg),
        math.radians(inclination_deg),
        math.radians(mean_anomaly_deg),
        mean_motion_rev_per_day * 2.0 * math.pi / 1440.0,
        math.radians(raan_deg),
    )
    return export_tle(sat)


def _synthetic_rows(spec: SatSpec, rng: np.random.Generator) -> list[dict]:
    start, end = START, END
    if (spec.name,) == (CASE_RECORDS_STOP_61_DAYS_EARLY[1],):
        end = END - timedelta(days=61)
    if (spec.name,) == (CASE_END_OF_LIFE[1],):
        end = END - timedelta(days=3)
    if (spec.name,) == (CASE_COMMISSIONING_MID_WINDOW[1],):
        start = START + timedelta(days=200)

    period = timedelta(hours=spec.step_hours)
    epochs = []
    now = start
    while now <= end:
        if not _in_record_gap(spec.name, now):
            epochs.append(now)
        now += period

    raan = _raan_for(spec)
    argp = 270.0 if spec.eccentricity >= 0.05 else 0.0
    slot = spec.slot_lon
    lon = slot + (2.6 if spec.name == CASE_END_OF_LIFE[1] else rng.uniform(-0.2, 0.2))
    drift = 0.02 if _slot_accel(slot) < 0 else -0.02
    target_drift = drift
    inclination = spec.inclination_deg
    locked_slot = spec.name == "BeiDou-3 G2"

    explicit_burns = _explicit_burns(spec.name)
    ns_steps = _inclination_steps(spec.name)
    burn_index = 0
    ns_index = 0
    next_regular = start + timedelta(days=spec.burn_period_days)

    rows: list[dict] = []
    previous = None
    for epoch in epochs:
        if previous is not None:
            dt_days = (epoch - previous).total_seconds() / 86400.0
            if locked_slot:
                days = (epoch - start).total_seconds() / 86400.0
                omega = 2.0 * math.pi / 45.0
                lon = slot + 0.3 * math.sin(omega * days)
                drift = 0.3 * omega * math.cos(omega * days)
            else:
                drift += _slot_accel(slot) * dt_days
                lon = _wrap180(lon + drift * dt_days)

        # CASE_MOVED_SLOTS: 140E -> 160E relocation with a paired large burn.
        if spec.name == CASE_MOVED_SLOTS[1] and epoch >= START + timedelta(days=215):
            slot = 160.0

        if spec.name == CASE_DRIFT_OUT_OF_DEADBAND[1] and epoch >= START + timedelta(days=CASE_DRIFT_OUT_START_DAY):
            drift = -0.22
        elif not locked_slot:
            while burn_index < len(explicit_burns) and epoch >= explicit_burns[burn_index][0]:
                drift += DRIFT_PER_KM * explicit_burns[burn_index][1]
                burn_index += 1

            if epoch >= next_regular and not _regular_burn_paused(spec.name, epoch):
                delta_a = (target_drift - drift) / DRIFT_PER_KM
                delta_a = float(np.clip(delta_a, -5.0, 5.0))
                drift += DRIFT_PER_KM * delta_a
                next_regular += timedelta(days=spec.burn_period_days)

        while ns_index < len(ns_steps) and epoch >= ns_steps[ns_index][0]:
            inclination += ns_steps[ns_index][1]
            ns_index += 1

        mean_motion = GEOSYNC_MEAN_MOTION + drift / 360.0

        eccentricity = spec.eccentricity
        sma = _semi_major_axis_km(mean_motion)
        mean_anomaly = (lon + _gmst_deg(epoch) - raan - argp) % 360.0
        incl_for_tle = max(0.01, min(179.9, inclination))
        line1, line2 = _tle_lines(spec.norad, epoch, incl_for_tle, raan, argp, mean_anomaly, mean_motion, eccentricity)
        rows.append(
            {
                "EPOCH": epoch.replace(tzinfo=None).isoformat(timespec="microseconds"),
                "MEAN_MOTION": round(mean_motion, 8),
                "ECCENTRICITY": round(eccentricity, 7),
                "INCLINATION": round(incl_for_tle, 4),
                "RA_OF_ASC_NODE": round(raan, 4),
                "ARG_OF_PERICENTER": round(argp, 4),
                "MEAN_ANOMALY": round(mean_anomaly, 4),
                "SEMIMAJOR_AXIS": round(sma, 3),
                "NORAD_CAT_ID": spec.norad,
                "OBJECT_NAME": spec.object_name,
                "OBJECT_ID": spec.object_id,
                "LAUNCH_DATE": spec.launch_date,
                "ORIGINATOR": ORIGINATOR,
                "TLE_LINE0": f"0 {spec.object_name}",
                "TLE_LINE1": line1,
                "TLE_LINE2": line2,
            }
        )
        previous = epoch
    return rows


def _slot_accel(lon_deg: float) -> float:
    return -LON_ACCEL_K * math.sin(math.radians(2.0 * (lon_deg - LON_ACCEL_STABLE)))


def _raan_for(spec: SatSpec) -> float:
    if spec.name == "BeiDou-3 I1":
        return 20.0
    if spec.name == "BeiDou-3 I2":
        return 140.0
    if spec.name == "BeiDou-3 I3":
        return 260.0
    return (spec.norad * 0.137) % 360.0


def _explicit_burns(name: str) -> list[tuple[datetime, float]]:
    if name == CASE_MOVED_SLOTS[1]:
        return [
            (START + timedelta(days=200.0), -106.0),
            (START + timedelta(days=214.7), +107.0),
        ]
    if name == CASE_END_OF_LIFE[1]:
        return [
            # Keep disposal burns outside the dashboard's 90-day window, and
            # only one inside the last-365-day pattern window.
            (START + timedelta(days=1.0), +310.0),
            (START + timedelta(days=6.0), +310.0),
        ]
    if name == CASE_IRREGULAR_BURN[1]:
        base = START + timedelta(days=300.0)
        return [(base + timedelta(days=d), a) for d, a in ((0.0, -6.7), (0.7, +5.2), (1.4, +11.7), (2.3, -4.5))]
    return []


def _regular_burn_paused(name: str, epoch: datetime) -> bool:
    if name == CASE_END_OF_LIFE[1]:
        return True
    if name == CASE_MOVED_SLOTS[1]:
        return START + timedelta(days=194) <= epoch <= START + timedelta(days=236)
    if name == CASE_IRREGULAR_BURN[1]:
        return START + timedelta(days=297) <= epoch <= START + timedelta(days=306)
    return False


def _in_record_gap(name: str, epoch: datetime) -> bool:
    if name != CASE_INCLINATION_ARTEFACT[1]:
        return False
    return START + timedelta(days=150) <= epoch <= START + timedelta(days=176)


def _inclination_steps(name: str) -> list[tuple[datetime, float]]:
    if name == "BeiDou-3 G1":
        return [(START + timedelta(days=70), -0.30)]
    if name == "BeiDou-3 G3":
        return [(START + timedelta(days=95), -0.28)]
    if name == CASE_NORTH_SOUTH_BURN[1]:
        return [
            (START + timedelta(days=120), -0.50),
            (START + timedelta(days=245), -0.45),
        ]
    if name == CASE_INCLINATION_ARTEFACT[1]:
        return [
            (START + timedelta(days=176), +0.20),
            (START + timedelta(days=201), -0.20),
        ]
    if name == "IRNSS-1B":
        return [
            (START + timedelta(days=170), -0.18),
            (START + timedelta(days=310), +0.16),
        ]
    return []


def _nvs03_rows(rng: np.random.Generator) -> list[dict]:
    spec = SatSpec("NVS-03", 101228, "2026-245A", "2026-10-30", "NVS-03 (IRNSS-1L)", 111.75, 30.0, 0.74, 12, 0.0)
    rows = []
    epochs = [datetime(2026, 10, 30, 13, 17, 9, 535776, tzinfo=UTC) + timedelta(hours=h) for h in (0, 8, 60, 84, 108)]
    raan, argp = (spec.norad * 0.137) % 360.0, 0.0
    lon = spec.slot_lon - 28.0
    drift = 2.2
    for idx, epoch in enumerate(epochs):
        if idx > 0:
            dt = (epoch - epochs[idx - 1]).total_seconds() / 86400.0
            lon = _wrap180(lon + drift * dt)
            drift = max(0.35, drift - 0.3 * dt)
        ecc = 0.74 if idx < 2 else 0.22
        mean_motion = 2.14 if idx < 2 else 1.12
        sma = _semi_major_axis_km(mean_motion)
        mean_anomaly = (lon + _gmst_deg(epoch) - raan - argp) % 360.0
        line1, line2 = _tle_lines(spec.norad, epoch, spec.inclination_deg, raan, argp, mean_anomaly, mean_motion, ecc)
        rows.append(
            {
                "EPOCH": epoch.replace(tzinfo=None).isoformat(timespec="microseconds"),
                "MEAN_MOTION": round(mean_motion, 8),
                "ECCENTRICITY": round(ecc, 7),
                "INCLINATION": spec.inclination_deg,
                "RA_OF_ASC_NODE": round(raan, 4),
                "ARG_OF_PERICENTER": round(argp, 4),
                "MEAN_ANOMALY": round(mean_anomaly, 4),
                "SEMIMAJOR_AXIS": round(sma, 3),
                "NORAD_CAT_ID": spec.norad,
                "OBJECT_NAME": spec.object_name,
                "OBJECT_ID": spec.object_id,
                "LAUNCH_DATE": spec.launch_date,
                "ORIGINATOR": ORIGINATOR,
                "TLE_LINE0": f"0 {spec.object_name}",
                "TLE_LINE1": line1,
                "TLE_LINE2": line2,
            }
        )
    return rows


def _write_gp_history(base: Path, constellation: str, specs: list[SatSpec], rng: np.random.Generator) -> dict[str, list[dict]]:
    satellites = {spec.name: _synthetic_rows(spec, rng) for spec in specs}
    payload = {
        "constellation": constellation,
        "timestamp": TIMESTAMP,
        "start_date": START_DATE,
        "end_date": END_DATE,
        "satellites": satellites,
    }
    path = base / f"{constellation}_gp_history.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return satellites


def _write_tles(base: Path, constellation: str, specs: list[SatSpec], satellites: dict[str, list[dict]]) -> None:
    blocks = []
    for spec in specs:
        if constellation == "navic" and spec.name in {"IRNSS-1D", "IRNSS-1F"}:
            continue
        rows = satellites.get(spec.name) or []
        if not rows:
            continue
        newest = rows[-1]
        blocks.extend([spec.object_name, newest["TLE_LINE1"], newest["TLE_LINE2"]])
    payload = {
        "constellation": constellation,
        "timestamp": TIMESTAMP,
        "tle_data": "\n".join(blocks),
        "satellites": {spec.name: spec.norad for spec in specs},
    }
    (base / f"{constellation}_tles.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    rng = np.random.default_rng(SEED)
    base = Path(__file__).resolve().parent / "orbit_history"
    base.mkdir(parents=True, exist_ok=True)

    for constellation, specs in _specs().items():
        satellites = _write_gp_history(base, constellation, specs, rng)
        _write_tles(base, constellation, specs, satellites)

    nvs_path = Path(__file__).resolve().parent / "nvs03_gp_rows.json"
    nvs_path.write_text(json.dumps(_nvs03_rows(rng), indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
