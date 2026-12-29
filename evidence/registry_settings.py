"""The registry tables' file names and column lists, in one place.

The tables are plain text in registry/ so that every change shows up as a
line-by-line difference a person can review. Their readers import these
names from here; see registry/README.md.
"""
from pathlib import Path

REGISTRY_DIR = Path(__file__).resolve().parent.parent / "registry"

REGISTRY_SATELLITES_FILE = "satellites.csv"
REGISTRY_SATELLITE_COLUMNS = ["svn", "constellation", "block", "cospar_id", "catalogue_no",
                              "signal_id_now", "plane", "slot", "note"]

REGISTRY_SIGNAL_IDS_FILE = "signal_ids.csv"
REGISTRY_SIGNAL_ID_COLUMNS = ["svn", "signal_id", "valid_from", "valid_to", "note"]
# How a signal ID passing to another spacecraft is told apart (evidence/master_map.py signal_id_changes): two
# spacecraft that each take the other's signal ID within SWAP_DAYS of the change swapped them; an old holder that takes
# another signal ID within MOVE_DAYS was reassigned; one that holds none afterwards was retired and replaced.
SIGNAL_ID_SWAP_DAYS = 7
SIGNAL_ID_MOVE_DAYS = 30

# Built by scripts/build_registry.py: satellites CelesTrak's GNSS group lists before the IGS file does, in
# satellites.csv's columns, each under a stand-in SVN (system letter, "-", catalogue number). A row leaves when the
# IGS file lists its catalogue number.
REGISTRY_SIGHTINGS_FILE = "sightings.csv"
# CelesTrak names that make a sighting, by system: how its GNSS group names each system's satellites today (GPS
# "GPS BIII-9 (PRN 01)", GLONASS "COSMOS 2620 (709K)", Galileo "GSAT0234 (GALILEO 34)", BeiDou "BEIDOU-3 M23 (C45)", QZSS
# "QZS-6 (QZSS/PRN 200)", NavIC "NVS-03 (IRNSS-1L)"). The augmentation satellites in the group (EGNOS, WAAS, GAGAN, SDCM)
# belong to none of these and match none. The IGS file took weeks to list NVS-03; it can be as slow for any system.
SIGHTING_NAMES = {"GPS": r"^GPS ", "GLONASS": r"^COSMOS \d+ \(", "Galileo": r"^GSAT0\d+", "BeiDou": r"^BEIDOU-",
                  "QZSS": r"^QZS-", "NavIC": r"^(IRNSS|NVS)-"}

REGISTRY_UNIDENTIFIED_FILE = "unidentified.csv"   # payloads in a navigation orbit that no other registry table lists
REGISTRY_UNIDENTIFIED_COLUMNS = ["catalogue_no", "name", "cospar_id", "launched", "orbit", "period_minutes",
                                 "inclination_degrees"]

# Kept by hand: a launch date the IGS file has wrong, with the date it gives, the right one and who says so.
REGISTRY_LAUNCH_CORRECTIONS_FILE = "launch_corrections.csv"

# Kept by hand: one row is one statement about one planned launch, by one source (ui/planned_launches.py, registry/README.md).
REGISTRY_PLANNED_LAUNCHES_FILE = "planned_launches.csv"
# Built by scripts/count_rocket_launches.py: how each rocket that carries navigation satellites has done.
REGISTRY_ROCKETS_FILE = "rockets.csv"
REGISTRY_ROCKET_COLUMNS = ["rocket", "results", "last_missed_on", "counted_on", "source_link"]
ROCKET_TYPES = {"Vulcan": r"Vulcan", "Ariane 6": r"Ariane 6", "GSLV Mk II": r"GSLV Mk II$"}   # its types in the launch list; not GSLV Mk III
ROCKET_OF_A_FLIGHT = {"GSLV-F": "GSLV Mk II"}   # a flight named by its number: the start of the name, its rocket

REGISTRY_CONSTELLATIONS_FILE = "constellations.csv"  # kept by hand: system letter -> constellation
# Kept by hand: which satellites the dashboard tracks, in display order, and its name for each.
REGISTRY_DASHBOARD_SATELLITES_FILE = "dashboard_satellites.csv"
REGISTRY_DASHBOARD_SATELLITE_COLUMNS = ["svn", "dashboard_name", "added"]
REGISTRY_DASHBOARD_SYSTEMS_FILE = "dashboard_systems.csv"  # kept by hand: one row per dashboard page system
# The tracked list that must stay in step with today's signal IDs when the registry is rebuilt.
REGISTRY_DASHBOARD_TRACKED_SYSTEMS = ("GPS", "GLONASS", "Galileo")
# Kept by hand: satellites with a signal ID today that the dashboard leaves out on purpose, each with why and a source.
# Every satellite with a signal ID is either tracked or listed here (tests/test_registry_coverage.py).
# Kept by hand: each signal and service an operator declares for one satellite design (block), with the document it
# is declared in; the Overview's tiles set the signals heard against it (ui/signals_view.py).
REGISTRY_SIGNALS_DECLARED_FILE = "signals_declared.csv"
REGISTRY_SIGNALS_DECLARED_COLUMNS = ["constellation", "block", "kind", "name", "band_mhz", "access", "declared_by",
                                     "source_link", "note"]
REGISTRY_LEFT_OUT_FILE = "left_out.csv"
# The blocks (satellites.csv) of satellites flown to test a design, never part of the service: tracked, but not counted in
# the constellation's score, silent or not. BDS-3S: "the experimental / validation constellation for BeiDou-3", five
# satellites launched 2015 and 2016 (Wikipedia, List of BeiDou satellites, read 25 Dec 2026).
REGISTRY_TEST_BLOCKS = ("BDS-3S",)
REGISTRY_LEFT_OUT_COLUMNS = ["svn", "name", "reason", "source"]
# Kept by hand: satellites that lost atomic clocks in orbit, each with what failed, when and a named source. The
# constellation's page shows the count beside its clock score, which judges only today's satellites.
REGISTRY_CLOCK_RECORD_FILE = "clock_record.csv"
REGISTRY_CLOCK_RECORD_COLUMNS = ["svn", "name", "what", "when", "source_name", "source_link"]
# Kept by hand: every satellite that left service and has not come back, with the day and a named source. An empty day is one
# that was never part of the main constellation. The chance that a satellite stops is worked out from it (analysis/stop_chance.py).
REGISTRY_STOPS_FILE = "stops.csv"
REGISTRY_STOPS_COLUMNS = ["svn", "name", "stopped_on", "what", "source_name", "source_link"]
# Kept by hand: what a named source says a satellite is used for, in its own words, and whether that means it is in use
# (yes or no). The Almanac holds these as decided facts; pages read them there (almanac/facts.py), never from this file.
REGISTRY_DECLARED_USE_FILE = "declared_use.csv"
REGISTRY_DECLARED_USE_COLUMNS = ["svn", "name", "what", "in_use", "when", "source_name", "source_link"]
NEW_ON_DASHBOARD_DAYS = 30  # a tracked satellite is shown as "new" on the dashboard for this many days

# Built from the General Catalog of Artificial Space Objects (GCAT): owner and status per satellite.
REGISTRY_CATALOGUE_FILE = "catalogue.csv"
# Our column name -> the catalogue's own column name. Values are kept exactly as the catalogue writes them.
GCAT_OBJECT_COLUMNS = {"cospar_id": "Piece", "name": "PLName", "owner": "Owner", "state": "State",
                       "status": "Status", "orbit_class": "OpOrbit"}                               # satcat.tsv
GCAT_PAYLOAD_COLUMNS = {"last_known_active": "TLast", "operations_ended": "TOp", "mission_result": "Result"}  # psatcat.tsv
REGISTRY_CATALOGUE_COLUMNS = ["svn", *GCAT_OBJECT_COLUMNS, *GCAT_PAYLOAD_COLUMNS]

# Column name -> how to say it to a reader who does not write software.
REGISTRY_COLUMN_PLAIN_NAMES = {
    "constellation": "constellation",
    "block": "design generation",
    "cospar_id": "launch designator",
    "catalogue_no": "catalogue number",
    "signal_id_now": "signal ID",
    "plane": "plane",
    "slot": "slot",
    "note": "note",
}

REGISTRY_DESIGN_LIFE_FILE = "design_life.csv"
REGISTRY_DESIGN_LIFE_COLUMNS = ["block", "years", "source", "url", "other_years", "other_source"]
REGISTRY_BUS_BUDGETS_FILE = "bus_budgets.csv"
REGISTRY_BUS_BUDGET_COLUMNS = ["satellite", "design_life_years", "budget_m_s", "source_name", "source_link", "confidence"]
