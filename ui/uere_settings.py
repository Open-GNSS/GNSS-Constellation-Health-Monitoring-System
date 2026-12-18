"""Constants for the daily UERE map (ui/uere_data.py, scripts/uere_map.py, analysis/uere_model.py)."""

import re

# Same as the coverage map's 15-minute window, the team's suggestion; one setting once both are merged.
UERE_WINDOW_MINUTES = 15

# The newest map from day−1, day−2, day−3; older: no data.
IONEX_DAYS_BACK = 3

# Sources for the ionosphere map, tried in order (name, url template):
IONEX_SOURCES = (
    (
        "CODE rapid global ionosphere map",
        "https://zhw-b.s3.cloud.switch.ch/aiub/CODE/COD0OPSRAP_{year}{doy:03d}0000_01D_01H_GIM.INX.gz",
    ),
    # University of Bern AIUB, anonymous (its old ftp.aiub.unibe.ch does not resolve; www.aiub.unibe.ch/download/CODE
    # redirects here); hourly maps, about 6.5 h after the day ends (day 351 posted 06:24 UTC on 18 Dec 2026).
    (
        "ESA rapid global ionosphere map",
        "http://navigation-office.esa.int/products/gnss-products/{week}/ESA0OPSRAP_{year}{doy:03d}0000_01D_01H_GIM.INX.gz",
    ),
    # about 9 h after the day ends. IGS rapid maps are 2–9 TECU accurate (igs.org/products).
)

CONSTELLATION_LETTER = {
    "GPS": "G",
    "Galileo": "E",
    "GLONASS": "R",
    "BeiDou-3": "C",
    "BeiDou-3 MEO": "C",
    "NavIC": "I",
    "QZSS": "J",
}

FILE_NAMES = {key: re.sub(r"[^A-Za-z0-9-]", "-", key) for key in CONSTELLATION_LETTER}

# Galileo OS SDD 1.3, Nov 2023, p.49, Table 34: ionosphere residual 0.03 m at 90°, 0.08 m at 5°; × M(E) gives 0.082 at 5°.
DUAL_IONO_ZENITH_M = 0.03

# ESA TM-23/1 GNSS Data Processing Vol. I, 2013, §5.4.2.1 Eq. 5.61 p.123 for m(E); Rózsa 2018 doi 10.5445/KSP/1000080241
# Eqs. 2.2–2.3 p.230 citing RTCA DO-229; ARAIM Milestone 3 Eq. (37) p.90.
TROPO_ZENITH_RESIDUAL_M = 0.12

# IS-GPS-200N §20.3.3.5.2.5 p.128: the model gives "at least a 50 percent reduction in the single-frequency user's RMS
# error" — i.e. σ = 0.5 × |d_model|; assumed.
IONO_NO_MAP_M_FACTOR = 0.5

SPEED_OF_LIGHT_M_S = 299792458.0

IONO_MODEL = {
    "G": "klobuchar-gps",
    "J": "klobuchar-qzss",
    "E": "klobuchar-gps",
    "C": "klobuchar-gps",
    "I": "klobuchar-gps",
    "R": "klobuchar-gps",
}

IONO_MODEL_WORDS = {
    "G": "IS-GPS-200 Klobuchar (GPSA/GPSB)",
    "J": "IS-QZSS-004 Klobuchar (QZSA/QZSB, or GPS when absent)",
    "E": "GPS Klobuchar, standing in for Galileo's NeQuick-G, not yet built",
    "C": "GPS Klobuchar, standing in for BeiDou's own model, not yet built",
    "I": "GPS Klobuchar: the IGS navigation file carries no NavIC coefficients",
    "R": "GPS Klobuchar: GLONASS broadcasts no ionosphere model; receivers commonly use GPS's",
}

SINGLE_CARRIER_HZ = {
    "G": 1575.42e6,   # L1 C/A
    "E": 1575.42e6,   # E1
    "C": 1561.098e6,  # B1I
    "J": 1575.42e6,   # L1 C/A
    "R": 1602.0e6,    # G1
    "I": 1176.45e6,   # L5: NavIC's open single-frequency service is on L5
}

# Carrier of each civil band as ui/signal_settings.py CIVIL_BANDS names them, per constellation (Hz). Where a band holds
# two signals (Galileo and BeiDou "L5": E5a/B2a 1176.45 and E5b/B2b 1207.14 MHz; BeiDou "L1": B1I 1561.098 and B1C
# 1575.42 MHz) the one a dual-frequency receiver pairs (E5a, B2a, B1C) stands for the band.
BAND_HZ = {
    "G": {"L1": 1575.42e6, "L2": 1227.60e6, "L5": 1176.45e6},
    "R": {"L1": 1602.0e6, "L2": 1246.0e6, "L5": 1202.025e6},
    "E": {"L1": 1575.42e6, "L5": 1176.45e6, "L6": 1278.75e6},
    "C": {"L1": 1575.42e6, "L5": 1176.45e6, "L6": 1268.52e6},
    "J": {"L1": 1575.42e6, "L2": 1227.60e6, "L5": 1176.45e6, "L6": 1278.75e6},
    "I": {"L1": 1575.42e6, "L5": 1176.45e6, "S": 2492.028e6},
}

# The pair taken for a satellite whose bands heard are not known (the payload's "dual_pair").
DUAL_PAIR_HZ = {
    "G": (1575.42e6, 1176.45e6, "L1", "L5"),
    "E": (1575.42e6, 1176.45e6, "E1", "E5a"),
    "C": (1575.42e6, 1176.45e6, "B1C", "B2a"),
    "J": (1575.42e6, 1176.45e6, "L1", "L5"),
    "R": (1602.0e6, 1246.0e6, "G1", "G2"),
    "I": (1176.45e6, 2492.028e6, "L5", "S"),
}

# Measured global RMS signal-in-space range error from the literature (when no broadcast accuracy):
# R: Hauschild & Montenbruck, NAVIGATION 68(2):419–432, 2021, doi 10.1002/navi.416, §2 Fig. 1 p.421, Sept 2020.
# G: Montenbruck & Steigenberger, GPS Solutions 29:33, 2025, Table 3 p.8, L1 C/A, Aug 2024.
# E: same, E1. C: same, BDS-3 B1C. J: QZSS's own measured figure not found; GPS's L1 C/A value used.
# I: Montenbruck, Steigenberger & Riley, ION ITM 2015, p.1 "five meter level"; 2014 data, old.
SIS_ASSUMED_M = {"R": 2.5, "G": 0.40, "E": 0.23, "C": 0.44, "J": 0.40, "I": 5.0}

# 40.3 m³/s² × 1e16 el/m² for slant ionosphere delay in metres.
IONO_SLANT_COEFF = 40.3e16