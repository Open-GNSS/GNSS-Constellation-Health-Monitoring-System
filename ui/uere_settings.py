"""Constants for the daily UERE map (ui/uere_data.py, scripts/uere_map.py, analysis/uere_model.py)."""

import re
from datetime import date

# Same as the coverage map's 15-minute window, the team's suggestion; one setting once both are merged.
UERE_WINDOW_MINUTES = 15

def ionex_url(name, day):
    """The address of one source's map for one day ("YYYY-MM-DD"), or None for a source not listed."""
    at = date.fromisoformat(day)
    return next((template.format(year=at.year, doy=at.timetuple().tm_yday, week=(at - date(1980, 1, 6)).days // 7)
                 for source, template in IONEX_SOURCES if source == name), None)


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

def map_name(name, day):
    """The map's name as a page shows it: ESA's with the mark its terms ask for, and the map's year
    (navigation-office.esa.int/Terms_and_Conditions.html, read 28 Dec 2026)."""
    return f"{name} (© Navigation Support Office at ESA/ESOC {str(day)[:4]})" if name.startswith("ESA ") and day else name


CONSTELLATION_LETTER = {
    "GPS": "G",
    "Galileo": "E",
    "GLONASS": "R",
    "BeiDou-3": "C",
    "BeiDou-3 MEO": "C",
    "NavIC": "I",
    "QZSS": "J",
}

LETTER_NAMES = {"G": "GPS", "E": "Galileo", "R": "GLONASS", "C": "BeiDou", "I": "NavIC", "J": "QZSS"}

FILE_NAMES = {key: re.sub(r"[^A-Za-z0-9-]", "-", key) for key in CONSTELLATION_LETTER}


def file_name(constellation, day):
    """One constellation's file for one UTC day, e.g. GPS-2026-12-18: each day its own, so tomorrow's (made at 23:30 UTC)
    never replaces today's while today lasts."""
    return f"{FILE_NAMES[constellation]}-{day.isoformat() if hasattr(day, 'isoformat') else day}"

# Galileo OS SDD 1.3, Nov 2023, p.49, Table 34: ionosphere residual 0.03 m at 90°, 0.08 m at 5°; × M(E) gives 0.082 at 5°.
DUAL_IONO_ZENITH_M = 0.03

# ESA TM-23/1 GNSS Data Processing Vol. I, 2013, §5.4.2.1 Eq. 5.61 p.123 for m(E); Rózsa 2018 doi 10.5445/KSP/1000080241
# Eqs. 2.2–2.3 p.230 citing RTCA DO-229; ARAIM Milestone 3 Eq. (37) p.90.
TROPO_ZENITH_RESIDUAL_M = 0.12

# IS-GPS-200N §20.3.3.5.2.5 p.128: the model gives "at least a 50 percent reduction in the single-frequency user's RMS
# error" — i.e. σ = 0.5 × |d_model|; assumed.
IONO_NO_MAP_M_FACTOR = 0.5

SPEED_OF_LIGHT_M_S = 299792458.0

# QZSS takes GPS's coefficients, not the QZSA/QZSB lines of the daily files. IGS's have not changed since 24 Oct 2026 at
# the latest; DLR's are QZSS's wide-area set, not for use outside 90-180° E and 60° S-60° N (IS-QZSS-PNT-005, 5.9.3), and
# the maps go beyond. Against ESA's measured map at QZSS's named places, 6-23 Dec 2026, the correction was off by 1.8 m
# (RMS) inside that area and 2.2 m outside with GPS's, 2.6 and 2.6 m with IGS's lines, 3.3 and 4.8 m with DLR's.
IONO_MODEL = {
    "G": "klobuchar-gps",
    "J": "klobuchar-gps",
    "E": "nequick-g",      # analysis/nequick_g.py; GPS's where the day's file has no Galileo coefficients
    "C": "klobuchar-gps",
    "I": "klobuchar-gps",
    "R": "klobuchar-gps",
}

IONO_MODEL_WORDS = {
    "G": "IS-GPS-200 Klobuchar (GPSA/GPSB)",
    "J": "GPS Klobuchar, standing in for QZSS's own coefficients, which are not used",
    "E": "Galileo's own NeQuick-G",
    "C": "GPS Klobuchar, standing in for BeiDou's own model, not yet built",
    "I": "GPS Klobuchar, standing in for NavIC's own coefficients, which are not used",
    "R": "GPS Klobuchar: GLONASS broadcasts no ionosphere model; receivers commonly use GPS's",
}
IONO_NO_GAL_WORDS = "GPS Klobuchar, standing in for Galileo's NeQuick-G: the day's file has no Galileo coefficients"

SINGLE_CARRIER_HZ = {
    "G": 1575.42e6,   # L1 C/A
    "E": 1575.42e6,   # E1
    "C": 1561.098e6,  # B1I
    "J": 1575.42e6,   # L1 C/A
    "R": 1602.0e6,    # G1
    "I": 1176.45e6,   # L5: NavIC's open single-frequency service is on L5
}

# Carrier of each open civil signal, named as ui/signal_settings.py CIVIL_BANDS names them (Hz), from the same ICDs.
# GLONASS's FDMA G1 and G2 are 1602 + k × 0.5625 and 1246 + k × 0.4375 MHz by channel k: the centre stands for all.
SIGNAL_HZ = {
    "G": {"L1 C/A": 1575.42e6, "L1C": 1575.42e6, "L2C": 1227.60e6, "L5": 1176.45e6},
    "R": {"G1": 1602.0e6, "G1a": 1600.995e6, "G2": 1246.0e6, "G2a": 1248.06e6, "G3": 1202.025e6},
    "E": {"E1": 1575.42e6, "E5a": 1176.45e6, "E5b": 1207.14e6, "E5 (AltBOC)": 1191.795e6, "E6": 1278.75e6},
    "C": {"B1I": 1561.098e6, "B1C": 1575.42e6, "B2a": 1176.45e6, "B2I": 1207.14e6, "B2b": 1207.14e6,
          "B2 (a+b)": 1191.795e6, "B3I": 1268.52e6},
    "J": {"L1 C/A": 1575.42e6, "L1C": 1575.42e6, "L2C": 1227.60e6, "L5": 1176.45e6, "L6": 1278.75e6, "L6E": 1278.75e6},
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

# Where each satellite's signal-in-space error comes from: "published", the measured global RMS signal-in-space range
# error (SISRE) per constellation below, or "broadcast", each satellite's own URA/SISA. Founder's choice, pending (18 Dec
# 2026); "published" by default: on 17 Dec it put the modelled position error within about 30 % of the error measured
# from IGS observations at IISC and MIZU, while the broadcast values (an operator's conservative bound: Galileo sends
# 3.12 m for every satellite) overstated it 1.3 to 2.3 times. Either way a satellite that flags itself (SIS_FLAG_M) is
# left out.
SIS_SOURCE = "published"
SIS_SOURCE_WORDS = {"published": "measured, published", "broadcast": "broadcast by each satellite (URA/SISA)"}
# A broadcast accuracy at or over this many metres flags the satellite as unfit: IS-GPS-200N Table 20-I, URA index 15,
# "over 6144 m ... use the SV at their own risk"; NavIC sent 8192 m for one satellite on 17 Dec 2026.
SIS_FLAG_M = 6144.0
# Measured global RMS SISRE per constellation (metres), used with SIS_SOURCE "published", and with "broadcast" where a
# satellite broadcasts none (GLONASS never does):
# R: Hauschild & Montenbruck, NAVIGATION 68(2):419–432, 2021, doi 10.1002/navi.416, §2 Fig. 1 p.421, Sept 2020.
# G: Montenbruck & Steigenberger, GPS Solutions 29:33, 2025, Table 3 p.8, L1 C/A, Aug 2024.
# E: same, E1. C: same, BDS-3 B1C. J: QZSS's own measured figure not found; GPS's L1 C/A value stands in.
# I: Montenbruck, Steigenberger & Riley, ION ITM 2015, p.1 "five meter level"; 2014 data, old. From laser ranging, whose
#    stations "are located far off the service region where broadcast orbit errors result in larger projected orbit
#    errors" (p.8): the figure outside NavIC's service area.
SIS_PUBLISHED_M = {"R": 2.5, "G": 0.40, "E": 0.23, "C": 0.44, "J": 0.40, "I": 5.0}
# Inside a regional constellation's own service area (ui/coverage_data.py in_area), in place of the figure above.
# I, the same paper, p.8, a receiver at Chennai, 13-20 July 2014, IRNSS-1A and 1B: residuals with "a standard deviation of
# about 2 m, which provides an independent SISRE estimate covering both orbit and clock errors but may include residual
# ionospheric path delays". The team's decision, 26 Dec 2026. One day's check: at IISC, Bengaluru, on 20 Dec 2026, a
# receiver on NavIC alone was off by 19.9 m (3D RMS); worked out, 91.5 m with 5.0 and 36.9 m with 2.0.
SIS_IN_AREA_M = {"I": 2.0}
SIS_AREA_WORDS = "{inside:g} m inside the service area, {outside:g} m outside it"
SIS_PUBLISHED_FROM = {"R": "Hauschild and Montenbruck 2021", "G": "Montenbruck and Steigenberger 2025",
                      "E": "Montenbruck and Steigenberger 2025", "C": "Montenbruck and Steigenberger 2025",
                      "J": "GPS's figure, Montenbruck and Steigenberger 2025 (QZSS's own not found)",
                      "I": "Montenbruck, Steigenberger and Riley 2015"}

# 40.3 m³/s² × 1e16 el/m² for slant ionosphere delay in metres.
IONO_SLANT_COEFF = 40.3e16