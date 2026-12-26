"""
Configuration file for NavIC Comprehensive Monitoring System
Contains all constants, satellite data, and configuration parameters
"""

from evidence.registry_tables import (dashboard_satellites, dashboard_satellites_not_in_registry, dashboard_systems,
                                       registry_name)

# Constants
MU = 398600.4418  # km^3/s^2
R_EARTH = 6378.137  # km, at the equator (WGS 84): every altitude here is a height above the equator
GEOSYNC_MEAN_MOTION = 1.00273790935  # revolutions/day for perfect geostationary orbit (= 86400 / 86164.09053)

# Orbital altitude thresholds (km)
GEO_NOMINAL_ALTITUDE = 35786.0  # Nominal GEO altitude (km)
GEO_ALTITUDE_TOLERANCE = 100.0  # Normal operational tolerance (±100 km)
GRAVEYARD_ORBIT_THRESHOLD = 36000.0  # Altitude above which satellite is likely in graveyard orbit
GRAVEYARD_ORBIT_MIN = 35986.0  # Minimum graveyard orbit altitude (GEO + 200 km)

# Which satellites the dashboard tracks, and their NORAD IDs, come from the registry:
# registry/dashboard_satellites.csv (names, kept by a person) and
# registry/satellites.csv (NORAD IDs, built from the IGS satellite metadata file).
NAVIK_SATS = dashboard_satellites("NavIC")

# The medium Earth orbit (MEO) systems, in the order the constellation chips show them.
MEO_SYSTEMS = tuple(row["page_name"] for row in dashboard_systems() if row["orbit_kind"] == "global")

# Tracked satellites the registry does not list, by the constellation name the dashboard
# shows. Normally empty. The dashboard runs without them and says so in a notice.
TRACKED_NOT_IN_REGISTRY = {
    "NavIC": dashboard_satellites_not_in_registry("NavIC"),
    "QZSS": dashboard_satellites_not_in_registry("QZSS"),
    "BeiDou-3": dashboard_satellites_not_in_registry(registry_name("BeiDou-3")),
    **{system: dashboard_satellites_not_in_registry(system) for system in MEO_SYSTEMS},
}

# The medium Earth orbit (MEO) systems, judged by orbital plane (analysis/meo_geometry.py), not by
# longitude slot. Their nominal orbits are in config/meo_nominal.py. The dashboard tracks every
# registry satellite with a signal ID today but those in registry/left_out.csv; tests/test_meo_data.py keeps the list in step.
MEO_SATS = {system: dashboard_satellites(system) for system in MEO_SYSTEMS}

# Every satellite of the generation each regional dashboard page shows, for the 3D view's "All":
# (the registry's constellation name, how its block names start). The block is the design generation;
# "" takes every block.
GENERATIONS = {row["page_name"]: (row["registry_name"], row["generation_prefix"])
               for row in dashboard_systems() if row["orbit_kind"] == "regional"}

# The registry's plane letter -> the kind of orbit it names. A plane given as a number is a
# MEO plane, named after its slots' letter (BeiDou-3 plane 1 holds slots A-1 to A-8).
PLANE_KINDS = {"G": "GEO", "I": "IGSO"}
MEO_KIND = "MEO"

# Each constellation's places of interest: its country's capital, four extreme points and the constellation's control
# centre (the founder's pick of 21 Dec: no launch sites), in internationally recognised territory. Coordinates from the
# page named above each list, read on 21 Dec 2026; Wikipedia's own sources for Russia and China, never their
# government or operator sites.

# India's extreme geographical points for DOP analysis (the team's list). Guhar Moti and Kibithu corrected from
# https://en.wikipedia.org/wiki/Guhar_Moti and https://en.wikipedia.org/wiki/Kibithu; Siachen, which India
# administers and Pakistan disputes, stays as the team chose.
INDIA_EXTREME_POINTS = {
    "Northernmost (Siachen Glacier)": (35.5, 77.0),
    "Southernmost (Indira Point)": (6.75, 93.85),
    "Easternmost (Kibithu)": (28.28, 97.02),
    "Westernmost (Guhar Moti)": (23.71, 68.54),
    "Capital (Delhi)": (28.7, 77.1)
}

# Japan, all its undisputed territory (QZSS serves the remote islands): https://en.wikipedia.org/wiki/Extreme_points_of_Japan
# and each place's own page. Hateruma, inhabited, as the southernmost rather than Okinotorishima, whose standing as an
# island is contested. QZSS's main master control station is at Hitachi-Ota, Kobe its backup
# (https://www.gpsworld.com/the-status-of-qzss/); its position is the city's.
JAPAN_KEY_POINTS = {
    "Northernmost (Cape Sōya, Wakkanai, Hokkaido)": (45.52, 141.94),
    "Southernmost (Hateruma, Okinawa)": (24.07, 123.78),
    "Easternmost (Minamitorishima)": (24.29, 153.98),
    "Westernmost (Yonaguni, Okinawa)": (24.46, 122.99),
    "Capital (Tokyo)": (35.69, 139.69),
    "QZSS master control station (Hitachi-Ota, Ibaraki)": (36.54, 140.53)
}

# China's key geographical points for BeiDou-3 DOP analysis (the team's list; both BeiDou-3 parts take it). Extremes
# corrected from https://en.wikipedia.org/wiki/Extreme_points_of_China: the southern tip of Hainan, the undisputed
# southernmost point, in place of Sansha on the Paracels, which Vietnam and Taiwan also claim.
CHINA_KEY_POINTS = {
    "Northernmost (Mohe, Heilongjiang)": (53.55, 123.27),
    "Southernmost (Hainan, near Sanya)": (18.16, 109.57),
    "Easternmost (Fuyuan, Heilongjiang)": (47.74, 134.77),
    "Westernmost (Pamirs, Xinjiang)": (39.38, 73.50),
    "Capital (Beijing)": (39.9, 116.4),
    "Shanghai": (31.2, 121.5),
    "Guangzhou": (23.1, 113.3),
    "Chengdu": (30.7, 104.1),
    "Urumqi (Xinjiang)": (43.8, 87.6),
    "Lhasa (Tibet)": (29.7, 91.1)
}

# The United States, all 50 states: https://en.wikipedia.org/wiki/Extreme_points_of_the_United_States. Attu lies across
# the date line, so its longitude is east. GPS's Master Control Station: https://en.wikipedia.org/wiki/Schriever_Space_Force_Base
US_KEY_POINTS = {
    "Northernmost (Utqiagvik, Alaska)": (71.30, -156.77),
    "Southernmost (Ka Lae, Hawaii)": (18.91, -155.68),
    "Easternmost (West Quoddy Head, Maine)": (44.82, -66.95),
    "Westernmost (Attu Island, Alaska)": (52.92, 172.44),
    "Capital (Washington, D.C.)": (38.90, -77.02),
    "GPS Master Control Station (Schriever SFB, Colorado)": (38.80, -104.53)
}

# The European Union in Europe, its outermost regions left out: https://en.wikipedia.org/wiki/Extreme_points_of_the_European_Union
# and each place's own page. Cape Greco in the government-controlled area of Cyprus. Brussels, seat of the Commission
# (the EU has no capital). The Galileo Control Centre that runs the navigation mission:
# https://en.wikipedia.org/wiki/Fucino_Space_Centre
EU_KEY_POINTS = {
    "Northernmost (Nuorgam, Finland)": (70.08, 27.88),
    "Southernmost (Gavdos, Greece)": (34.83, 24.08),
    "Easternmost (Cape Greco, Cyprus)": (35.00, 34.02),
    "Westernmost (Dunmore Head, Ireland)": (52.11, -10.48),
    "Capital (Brussels)": (50.85, 4.35),
    "Galileo Control Centre (Fucino, Italy)": (41.98, 13.60)
}

# Russia, internationally recognised territory (none of these is in the Kuril Islands or Crimea):
# https://en.wikipedia.org/wiki/Extreme_points_of_Russia. Cape Dezhnev, the mainland's easternmost point, across the date
# line (https://en.wikipedia.org/wiki/Cape_Dezhnyov). The system control centre at Krasnoznamensk, in the ground
# segment's table at https://en.wikipedia.org/wiki/GLONASS; its position is the town's.
RUSSIA_KEY_POINTS = {
    "Northernmost (Cape Fligely, Franz Josef Land)": (81.84, 59.24),
    "Southernmost (Ragdan, Dagestan)": (41.22, 47.86),
    "Easternmost (Cape Dezhnev, Chukotka)": (66.08, -169.65),
    "Westernmost (Vistula Spit, Kaliningrad)": (54.46, 19.64),
    "Capital (Moscow)": (55.76, 37.62),
    "GLONASS control centre (Krasnoznamensk)": (55.60, 37.04)
}

# NavIC service requirements (target longitudes and inclinations)
# GEO satellites (inclination ~5°): 32.5°E, 83°E, 131.5°E
# GEO satellites (inclination ~29-30°): 55°E (2 sats), 111.75°E (2 sats)
NAVIK_SERVICE_REQUIREMENTS = {
    "IRNSS-1A": {"longitude": 55.0, "inclination": 29.0},      # IGSO: "at 55 deg East longitude with 29 deg inclination", https://www.isro.gov.in/IRNSS_1A.html
    "IRNSS-1B": {"longitude": 55.0, "inclination": 29.0},      # GEO
    "IRNSS-1C": {"longitude": 83.0, "inclination": 5.0},       # GEO
    "IRNSS-1D": {"longitude": 111.75, "inclination": 30.0},    # GEO
    "IRNSS-1E": {"longitude": 111.75, "inclination": 29.0},    # GEO
    "IRNSS-1F": {"longitude": 32.5, "inclination": 5.0},       # GEO
    "IRNSS-1G": {"longitude": 129.5, "inclination": 5.1},      # GEO (messaging-only; navigation services via NVS-1)
    "IRNSS-1I": {"longitude": 55.0, "inclination": 29.0},      # GEO
    "NVS-01": {"longitude": 131.5, "inclination": 5.0},        # GEO
    "NVS-03": {"longitude": 111.75, "inclination": 30.0},      # IGSO: ISRO's stated slot and 29.98°; its record kept it at 111.76° E (28 Nov 2026). The IGS file says "117E": Home's "Slot listed elsewhere"
}

QZSS_SATS = dashboard_satellites("QZSS")

# QZSS service/target requirements (per provided specifications)
# Semi-major axis 42164 km ±10 km, eccentricity < 0.099, period ≈ 23h56m
# IGSO trio: inclination 39–41°, argument of perigee 270° ±1°, central track 139°E ±5°
# GEO members: inclination 0°, QZS-3 at 127°E, QZS-6 at 90.5°E
QZSS_SERVICE_REQUIREMENTS = {
    "QZS-1R (Michibiki-1R)": {
        "type": "IGSO",
        "central_longitude_deg": 148.0, "longitude_tol_deg": 5.0,
        "inclination_target_deg_range": (39.0, 47.0),
        "arg_perigee_deg": 270.0, "arg_perigee_tol_deg": 1.0,
        "sma_km": 42164.0, "sma_tol_km": 10.0,
        "ecc_max": 0.099
    },
    "QZS-2 (Michibiki-2)": {
        "type": "IGSO",
        "central_longitude_deg": 139.0, "longitude_tol_deg": 5.0,
        "inclination_target_deg_range": (39.0, 47.0),
        "arg_perigee_deg": 270.0, "arg_perigee_tol_deg": 1.0,
        "sma_km": 42164.0, "sma_tol_km": 10.0,
        "ecc_max": 0.099
    },
    "QZS-4 (Michibiki-4)": {
        "type": "IGSO",
        "central_longitude_deg": 139.0, "longitude_tol_deg": 5.0,
        "inclination_target_deg_range": (39.0, 47.0),
        "arg_perigee_deg": 270.0, "arg_perigee_tol_deg": 1.0,
        "sma_km": 42164.0, "sma_tol_km": 10.0,
        "ecc_max": 0.099
    },
    "QZS-3 (Michibiki-3)": {
        "type": "GEO",
        "central_longitude_deg": 127.0, "longitude_tol_deg": 0.5,
        "inclination_target_deg": 0.0, "inclination_tol_deg": 0.5,
        "sma_km": 42164.0, "sma_tol_km": 10.0,
        "ecc_max": 0.099
    },
    "QZS-6 (Michibiki-6)": {
        "type": "GEO",
        "central_longitude_deg": 90.5, "longitude_tol_deg": 0.5,
        "inclination_target_deg": 0.0, "inclination_tol_deg": 0.5,
        "sma_km": 42164.0, "sma_tol_km": 10.0,
        "ecc_max": 0.099
    },
    # QZS-6's tolerances around the IGS file's slot (175W, registry/satellites.csv). On 8 Nov 2026 it sat at 174.8W
    # with 2.9 degrees inclination, so it may still be in check-out: its inclination score shows that.
    "QZS-7 (Michibiki-7)": {
        "type": "GEO",
        "central_longitude_deg": -175.0, "longitude_tol_deg": 0.5,
        "inclination_target_deg": 0.0, "inclination_tol_deg": 0.5,
        "sma_km": 42164.0, "sma_tol_km": 10.0,
        "ecc_max": 0.099
    },
}

# Typical maintenance cadence for QZSS (about once every six months)
QZSS_MAINTENANCE_NOTE = "Orbit correction maneuvers occur roughly once every six months."

# BeiDou-3 Satellite NORAD IDs (IGSO and GEO satellites only)
# Note: NORAD IDs need to be filled in with actual values from Space-Track
# BEIDOU3_SATS = {
#     # Only include BeiDou-3 (BDS-3) satellites — remove BeiDou-1/2 (Compass) entries
#     # GEO Satellites (BeiDou-3)
#     "BeiDou-3 G1": 43683,      # BEIDOU-3 G1 (GEO)
#     "BeiDou-3 G2": 45344,      # BEIDOU-3 G2 (GEO)
#     "BeiDou-3 G3": 45807,      # BEIDOU-3 G3 (GEO)
#     "BeiDou-3 G4": 56564,      # BEIDOU-3 G4 (GEO; launched 2023)

#     # IGSO Satellites (BeiDou-3)
#     "BeiDou-3 I1": 44204,      # BEIDOU-3 IGSO-1
#     "BeiDou-3 I2": 44337,      # BEIDOU-3 IGSO-2
#     "BeiDou-3 I3": 44709,      # BEIDOU-3 IGSO-3
# }


# BEIDOU3_SERVICE_REQUIREMENTS = {
#     # Service requirements for BeiDou-3 satellites only
#     "BeiDou-3 I1": {
#         "type": "IGSO",
#         "central_longitude_deg": 120.0, "longitude_tol_deg": 5.0,
#         "inclination_target_deg": 55.0, "inclination_tol_deg": 1.0,
#         "sma_km": 42164.0, "sma_tol_km": 10.0,
#         "ecc_max": 0.05
#     },
#     "BeiDou-3 I2": {
#         "type": "IGSO",
#         "central_longitude_deg": 120.0, "longitude_tol_deg": 5.0,
#         "inclination_target_deg": 55.0, "inclination_tol_deg": 1.0,
#         "sma_km": 42164.0, "sma_tol_km": 10.0,
#         "ecc_max": 0.05
#     },
#     "BeiDou-3 I3": {
#         "type": "IGSO",
#         "central_longitude_deg": 120.0, "longitude_tol_deg": 5.0,
#         "inclination_target_deg": 55.0, "inclination_tol_deg": 1.0,
#         "sma_km": 42164.0, "sma_tol_km": 10.0,
#         "ecc_max": 0.05
#     },
#     # GEO satellites
#     "BeiDou-3 G1": {
#         "type": "GEO",
#         "central_longitude_deg": 140.0, "longitude_tol_deg": 0.5,
#         "inclination_target_deg": 0.0, "inclination_tol_deg": 0.5,
#         "sma_km": 42164.0, "sma_tol_km": 10.0,
#         "ecc_max": 0.05
#     },
#     "BeiDou-3 G2": {
#         "type": "GEO",
#         "central_longitude_deg": 80.0, "longitude_tol_deg": 0.5,
#         "inclination_target_deg": 0.0, "inclination_tol_deg": 0.5,
#         "sma_km": 42164.0, "sma_tol_km": 10.0,
#         "ecc_max": 0.05
#     },
#     "BeiDou-3 G3": {
#         "type": "GEO",
#         "central_longitude_deg": 110.5, "longitude_tol_deg": 0.5,
#         "inclination_target_deg": 0.0, "inclination_tol_deg": 0.5,
#         "sma_km": 42164.0, "sma_tol_km": 10.0,
#         "ecc_max": 0.05
#     },
#     "BeiDou-3 G4": {
#         "type": "GEO",
#         "central_longitude_deg": 160.0, "longitude_tol_deg": 0.5,
#         "inclination_target_deg": 0.0, "inclination_tol_deg": 0.5,
#         "sma_km": 42164.0, "sma_tol_km": 10.0,
#         "ecc_max": 0.05
#     }  # G4 launched to 160°E (backup); swapped to 140°E Apr 2026
# }


BEIDOU3_SATS = dashboard_satellites(registry_name("BeiDou-3"))

def _igso(central_longitude_deg):
    """A BeiDou IGSO satellite's targets: the BeiDou-3 IGSO tolerances below, around its own crossing longitude."""
    return {"type": "IGSO", "central_longitude_deg": central_longitude_deg, "longitude_tol_deg": 5.0,
            "inclination_target_deg": 55.0, "inclination_target_deg_range": (52.0, 58.0), "inclination_tol_deg": 3.0,
            "sma_km": 42164.0, "sma_tol_km": 10.0, "ecc_max": 0.05}


BEIDOU3_SERVICE_REQUIREMENTS = {
    # The BeiDou-2 and BeiDou-3 test IGSO satellites still broadcasting (added 8 Nov 2026); each central longitude
    # is its slot in the IGS file (registry/satellites.csv: 094E, 112E, 096E).
    "BeiDou-2 IGSO-6": _igso(94.0),
    "BeiDou-2 IGSO-7": _igso(112.0),
    "BeiDou-3S IGSO-2S": _igso(96.0),
    "BeiDou-3 I1": {
        "type": "IGSO",
        "central_longitude_deg": 118.0,
        "longitude_tol_deg": 5.0,
        "inclination_target_deg": 55.0,
        "inclination_target_deg_range": (52.0, 58.0),
        "inclination_tol_deg": 3.0,
        "sma_km": 42164.0,
        "sma_tol_km": 10.0,
        "ecc_max": 0.05
    },
    "BeiDou-3 I2": {
        "type": "IGSO",
        "central_longitude_deg": 118.0,
        "longitude_tol_deg": 5.0,
        "inclination_target_deg": 55.0,
        "inclination_target_deg_range": (52.0, 58.0),
        "inclination_tol_deg": 3.0,
        "sma_km": 42164.0,
        "sma_tol_km": 10.0,
        "ecc_max": 0.05
    },
    "BeiDou-3 I3": {
        "type": "IGSO",
        "central_longitude_deg": 118.0,
        "longitude_tol_deg": 5.0,
        "inclination_target_deg": 55.0,
        "inclination_target_deg_range": (52.0, 58.0),
        "inclination_tol_deg": 3.0,
        "sma_km": 42164.0,
        "sma_tol_km": 10.0,
        "ecc_max": 0.05
    },
    "BeiDou-3 G1": {
        "type": "GEO",
        # G1 (PRN 4) was originally stationed at 140°E. As part of a
        # coordinated slot swap with G4 (announced Apr 2026 by CSNO),
        # G1 now occupies the 160°E position — the constellation's
        # designated spare slot.
        "central_longitude_deg": 160.0,
        "longitude_tol_deg": 0.5,
        "inclination_target_deg": 0.0,
        "inclination_target_deg_range": (-3.0, 3.0),
        "inclination_tol_deg": 3.0,
        "sma_km": 42164.0,
        "sma_tol_km": 10.0,
        "ecc_max": 0.05
    },
    "BeiDou-3 G2": {
        "type": "GEO",
        "central_longitude_deg": 80.0,
        "longitude_tol_deg": 0.5,
        "inclination_target_deg": 0.0,
        "inclination_target_deg_range": (-3.0, 3.0),
        "inclination_tol_deg": 3.0,
        "sma_km": 42164.0,
        "sma_tol_km": 10.0,
        "ecc_max": 0.05
    },
    "BeiDou-3 G3": {
        "type": "GEO",
        "central_longitude_deg": 110.5,
        "longitude_tol_deg": 0.5,
        "inclination_target_deg": 0.0,
        "inclination_target_deg_range": (-3.0, 3.0),
        "inclination_tol_deg": 3.0,
        "sma_km": 42164.0,
        "sma_tol_km": 10.0,
        "ecc_max": 0.05
    },
    "BeiDou-3 G4": {
        # G4 was launched to 160°E as BeiDou-3's first backup (May 2023).
        # Per CSNO's Apr 2026 re-designation, G4 now occupies 140°E and
        # carries PRN 1, while 160°E is the constellation's spare slot.
        "type": "GEO",
        "central_longitude_deg": 140.0,
        "longitude_tol_deg": 0.5,
        "inclination_target_deg": 0.0,
        "inclination_target_deg_range": (-3.0, 3.0),
        "inclination_tol_deg": 3.0,
        "sma_km": 42164.0,
        "sma_tol_km": 10.0,
        "ecc_max": 0.05
    },
}

# BeiDou-3 maintenance note
BEIDOU3_MAINTENANCE_NOTE = "BeiDou-3 IGSO and GEO satellites provide regional coverage over Asia-Pacific."

# BeiDou-3 GEO slot swap notification
# CSNO announced (Apr 2026) that G4 (PRN 1) now occupies 140°E and
# G1 (PRN 4) occupies 160°E. The 160°E position is the spare slot.
BEIDOU3_SLOT_SWAP_NOTE = (
    "**BeiDou-3 GEO Slot Swap**\n\n"
    "G1 and G4 have exchanged positions per the China Satellite Navigation "
    "Office's (CSNO) April 2026 re-designation:\n\n"
    "• **G4** (PRN 1) now occupies **140°E** (prime slot)\n"
    "• **G1** (PRN 4) now occupies **160°E** (constellation spare slot)\n\n"
    "This was a coordinated swap — G4 departed 160°E first, maintaining "
    "continuous occupancy at 140°E, followed by G1's repositioning to "
    "160°E. The dashboard's longitude deviation scores reflect these "
    "new designations."
)

# Commissioning / active dates for satellites (use for analysis windows)
# Dates should be YYYY-MM-DD. Add entries for recently commissioned satellites.
COMMISSION_DATES = {
    "QZS-6 (Michibiki-6)": "2025-02-01",
    "NVS-01": "2023-12-18",
    "IRNSS-1I": "2021-01-29",
}

# Space-Track API configuration
LOGIN_URL = "https://www.space-track.org/ajaxauth/login"

# Inactive satellites (for DOP calculations)
# IRNSS-1B is operational, but IRNSS-1C, 1D, 1E, 1F, and 1G are messaging-only (no navigation services)
# (Navigation services for the 1G slot are now provided by NVS-1)
INACTIVE_SATELLITES = ["IRNSS-1C", "IRNSS-1D", "IRNSS-1E", "IRNSS-1F", "IRNSS-1G"]

# Default analysis parameters
DEFAULT_PARAMS = {
    "z_threshold": 3.5,
    "sma_threshold": 1.5,  # SMA Change (km) - updated for NavIC
    "inc_threshold": 0.1,  # Inclination Change (°) - updated for NavIC
    "persist_window": 2,
    "inclination_tolerance": 1.0,
    "drift_tolerance_gso": 0.05,
    "min_maneuvers_per_month": 1,
    "max_maneuvers_per_month": 8,
    "maneuver_uniformity_threshold": 0.8,
    "elevation_mask_deg": 5,
    "timestep_minutes": 15,
    "prop_duration_days": 1.5
}

# DOP quality thresholds based on Isik et al. (2020)
# Source: Isik, Oguz Kagan; Hong, Juhyeon; Petrunin, Ivan; Tsourdos, Antonios (25 August 2020).
# "Integrity Analysis for GPS-Based Navigation of UAVs in Urban Environment". 
# Robotics. 9 (3): 66. doi:10.3390/robotics9030066.

# DOP quality assessment thresholds
DOP_QUALITY_THRESHOLDS = {
    'GDOP': {
        'Ideal': (0, 1),
        'Excellent': (1, 2),
        'Good': (2, 5),
        'Moderate': (5, 10),
        'Fair': (10, 20),
        'Poor': (20, float('inf'))
    },
    'PDOP': {
        'Ideal': (0, 1),
        'Excellent': (1, 2),
        'Good': (2, 5),
        'Moderate': (5, 10),
        'Fair': (10, 20),
        'Poor': (20, float('inf'))
    },
    'HDOP': {
        'Ideal': (0, 1),
        'Excellent': (1, 2),
        'Good': (2, 5),
        'Moderate': (5, 10),
        'Fair': (10, 20),
        'Poor': (20, float('inf'))
    },
    'VDOP': {
        'Ideal': (0, 2),
        'Excellent': (2, 3),
        'Good': (3, 5),
        'Moderate': (5, 10),
        'Fair': (10, 15),
        'Poor': (15, float('inf'))
    }
}

# For backward compatibility with existing code
DOP_QUALITY_LEVELS = {
    'Ideal': 1,
    'Excellent': 2,
    'Good': 4,
    'Moderate': 6,
    'Fair': 8,
    'Poor': float('inf')
}
