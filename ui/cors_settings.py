"""The daily CORS station check: where its files come from, how it solves them and where it publishes, in one place.

Measured position error per constellation at open IGS stations, per 15-minute window (scripts/cors_check.py). The station
list with its reference coordinates is evidence/cors_stations.csv (written by scripts/build_cors_stations.py).
Change a value here by pull request. Nothing else needs editing.
"""
from pathlib import Path

from ui.geometry_settings import ELEVATION_MASK_DEG
from ui.signal_settings import FILE_SOURCES as _SIGNAL_FILE_SOURCES
from ui.uere_settings import LETTER_NAMES, UERE_WINDOW_MINUTES

STATIONS_CSV = Path(__file__).resolve().parent.parent / "evidence" / "cors_stations.csv"

# Each station's daily 30-second RINEX 3 observation file, tried in this order: BKG's IGS data centre, then Geoscience
# Australia's open S3 copy (both anonymous; GA holds the Asia-Pacific stations, checked for IISC and DARW on day 354 of
# 2026). The same rule as signal_settings.FILE_SOURCES, whose BKG address this reuses.
OBS_SOURCES = (
    _SIGNAL_FILE_SOURCES[0],
    ("GA", "https://ga-gnss-data-rinex-v1.s3.ap-southeast-2.amazonaws.com/public/daily/{year}/{doy:03d}/"
           "{code}_R_{year}{doy:03d}0000_01D_30S_MO.crx.gz"),
)

# IGc20 (ITRF2020-u2024), the IGS reference frame: station positions at epoch 2020.0 with velocities, and the list of
# discontinuities that says which solution holds on a given day. Read by the station-list builder; the discontinuity
# list is read again on every run, so a station that has moved since the list was built is not compared.
IGC20_URL = "https://files.igs.org/pub/station/coord/IGc20/"
IGC20_FILES = {"coordinates": "IGc20.ssc", "solutions": "soln_IGc20.snx", "post_seismic": "psd_IGc20.snx"}

# RTKLIB-EX (rtklibexplorer, BSD-2-clause), single-point mode, built from this tag in the job and cached.
RTKLIB_REPO = "https://github.com/rtklibexplorer/RTKLIB"
RTKLIB_TAG = "v2.5.1"
RTKLIB_COMMIT = "62d4677ed8425a4e2748c6d390b500d1afb493fc"
# One constellation at a time: single point (-p 0), Earth-fixed x/y/z out (-e), time as a calendar date (-t), the
# Geometry page's elevation mask (-m) so measured and modelled count the same satellites. RTKLIB's defaults do the
# rest: broadcast orbits and clocks, the GPS Klobuchar ionosphere for every constellation, Saastamoinen troposphere.
# In single-point mode rnx2rtkp applies no antenna offset (src/pntpos.c has no antenna model; the RINEX header's
# ANTENNA: DELTA H/E/N is read only when an antenna type of "*" is configured), so its position is the antenna
# reference point: the reference adds the eccentricity to the marker to match (analysis/cors_check.reference_position).
SOLVER_ARGS = ("-p", "0", "-e", "-t", "-m", f"{ELEVATION_MASK_DEG:g}")
SOLVER_WORDS = (f"RTKLIB-EX {RTKLIB_TAG} rnx2rtkp, single point, one constellation at a time; broadcast orbits and "
                f"clocks, GPS Klobuchar ionosphere for all, Saastamoinen troposphere, {ELEVATION_MASK_DEG:g}° mask")
SOLVER_SECONDS = 300   # one constellation's day for one station takes under a second; past this it is stuck

# The constellations solved, and those reported with no data and why.
CONSTELLATIONS = ("G", "R", "E", "C", "I")
NO_DATA = {"J": "no QZSS measure chosen yet: a position from QZSS satellites alone is not possible from these "
                "stations (at most 3 to 4 in view)"}
assert set(CONSTELLATIONS) | set(NO_DATA) == set(LETTER_NAMES), "every constellation is solved or says why not"

WINDOW_MINUTES = UERE_WINDOW_MINUTES   # the same windows as the modelled position error

# Published as cors-YYYY-MM-DD.json on its own branch, one commit replaced each run; the last KEEP_DAYS days kept.
BRANCH = "cors-data"
KEEP_DAYS = 7
URL = ("https://raw.githubusercontent.com/Open-GNSS/GNSS-Constellation-Health-Monitoring-System/" + BRANCH +
       "/{file}")


def file_name(day):
    """The published file for the UTC day `day`."""
    return f"cors-{day.isoformat()}.json"


# Who to credit, as dotted-underline links: the IGS and its station operators, and the data centre that served the file.
CREDIT = {"IGS": "https://network.igs.org/{code}", "BKG": "https://igs.bkg.bund.de/root_ftp/IGS/obs/{year}/{doy:03d}/",
          "GA": "https://data.gnss.ga.gov.au/docs/home/gnss-data.html"}
