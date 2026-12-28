"""Addresses of the outside sources the pipeline reads.

Kept in one place so that a moved address is fixed once. Reliability grades
for each source belong in the source table, not here.
"""
import csv
from datetime import datetime, timezone

from evidence.settings import (CANDIDATE_SOCIAL_KIND, CANDIDATE_WORKED, CANDIDATE_X_KIND, RECENT_LAUNCH_DAYS,
                               SOURCE_CANDIDATES_FILE)

# International GNSS Service: which physical satellite is which, with history.
IGS_SATELLITE_METADATA_URL = "https://files.igs.org/pub/station/general/igs_satellite_metadata.snx"

# General Catalog of Artificial Space Objects (GCAT), Jonathan McDowell: owner, state and
# status of every catalogued object, and when each payload stopped regular operations.
# Released under CC-BY; cite it (see GCAT_CITATION in evidence/settings.py).
GCAT_OBJECTS_URL = "https://planet4589.org/space/gcat/tsv/cat/satcat.tsv"     # about 19 MB
GCAT_PAYLOADS_URL = "https://planet4589.org/space/gcat/tsv/cat/psatcat.tsv"   # about 5 MB
# GCAT's catalogue of launches that never reached orbit, for the Library page's counts (scripts/build_library_table.py).
# Archived daily with the other two GCAT files; the weekly registry job builds from the archived copies.
# The same two files for the satellites numbered from 100000, which GCAT keeps apart: every launch since 11 July 2026.
GCAT_OBJECTS_100K_URL = "https://planet4589.org/space/gcat/tsv/cat/satcat100k.tsv"     # about 0.5 MB
GCAT_PAYLOADS_100K_URL = "https://planet4589.org/space/gcat/tsv/cat/psatcat100k.tsv"   # about 0.2 MB
GCAT_FAILED_LAUNCHES_URL = "https://planet4589.org/space/gcat/tsv/cat/ftocat.tsv"   # about 0.5 MB

# CelesTrak: current orbits of every catalogued BeiDou object.
CELESTRAK_BEIDOU_URL = "https://celestrak.org/NORAD/elements/gp.php?GROUP=beidou&FORMAT=json"
# CelesTrak: current orbit record (OMM, as JSON) of every satellite in its GNSS group, about
# 170 objects. Never TLE: CelesTrak ran out of 5-digit catalogue numbers on 11 Jul 2026, and
# newer objects cannot be written as TLE. CelesTrak asks for one download per 2 hours at most.
CELESTRAK_GNSS_URL = "https://celestrak.org/NORAD/elements/gp.php?GROUP=gnss&FORMAT=json"

# Independent launch-date check for the risk job; missing GNSS entries are asked for by catalogue number.
CELESTRAK_SATCAT_URL = "https://celestrak.org/satcat/records.php?GROUP=gnss&FORMAT=csv"
CELESTRAK_SATCAT_NUMBER_URL = "https://celestrak.org/satcat/records.php?CATNR={norad}&FORMAT=csv"

# Space-Track: payloads launched in the last RECENT_LAUNCH_DAYS days and still in orbit, in a period range wide enough to
# hold every navigation orbit (evidence/recent_launches.py picks them out). Needs a login, so it is read by
# evidence/recent_launches.py, not fetched like the rest; the address is what the archive files the copy under.
SPACE_TRACK_RECENT_LAUNCHES_URL = ("https://www.space-track.org/basicspacedata/query/class/satcat/CURRENT/Y/OBJECT_TYPE/PAYLOAD"
                                   f"/LAUNCH/%3Enow-{RECENT_LAUNCH_DAYS}/PERIOD/600--1500/orderby/NORAD_CAT_ID/format/json")

# Galmon: signals heard live by a volunteer-run receiver network.
# On hold: do not read it until its maintainer has been told.
GALMON_SATELLITES_URL = "https://galmon.eu/svs.json"


def dated(address, now=None):
    """The address with {year} as this UTC year: for pages kept one per year, such as CelesTrak's NANU index."""
    return address.replace("{year}", str((now or datetime.now(timezone.utc)).year))


def candidate_rows():
    """Every candidate row, in file order, its address dated."""
    with open(SOURCE_CANDIDATES_FILE, newline="", encoding="utf-8") as handle:
        return [{**row, "address": dated(row["address"])} for row in csv.DictReader(handle)]


def working_candidates():
    """The candidate rows (issue 13) whose feed or page answered with something when checked.

    Each is provisional: collected, never deciding anything, until the team grades it.
    """
    return [row for row in candidate_rows()
            if row["check_status"] == CANDIDATE_WORKED and int(row["check_bytes"] or 0) > 0]


# What the archive job keeps a raw copy of, by group. Each group is fetched on
# its own schedule, set in .github/workflows/archive.yml. Adding an address is
# a decision for a person: it starts scheduled requests to someone else's server.
ARCHIVED_SOURCES = {
    # Official documents and files. They change rarely.
    "documents": [
        IGS_SATELLITE_METADATA_URL,
    ],
    # Whole catalogues. Large, and regenerated daily with a new date line, so every
    # fetch is a new copy: about 25 MB a day. Fetched daily for now, by decision;
    # make it less often in archive.yml when the archive's size starts to matter.
    "catalogues": [
        GCAT_OBJECTS_URL,
        GCAT_PAYLOADS_URL,
        GCAT_OBJECTS_100K_URL,
        GCAT_PAYLOADS_100K_URL,
        GCAT_FAILED_LAUNCHES_URL,   # about 0.5 MB more a day; the Library page counts launch failures from it
    ],
    # Orbit records. They change several times a day, so nearly every fetch is a new
    # copy: about 130 KB a day (guess, from 170 objects). Kept so the age of each
    # satellite's record can be measured over time, without a Space-Track login.
    "orbital": [
        CELESTRAK_GNSS_URL,
    ],
    # News feeds and pages: every candidate whose check worked (evidence/source_candidates.csv), except
    # social media. Feeds change several times a day; the cadence is being measured (issue 13).
    "news": [row["address"] for row in working_candidates() if row["kind"] not in (CANDIDATE_SOCIAL_KIND, CANDIDATE_X_KIND)],
    # Social media feeds: none since Reddit's six began to answer 404 (18 Nov 2026), so the group is not scheduled. A
    # post counts only for the link it holds (decision 5).
    "social": [row["address"] for row in working_candidates() if row["kind"] == CANDIDATE_SOCIAL_KIND],
    # X accounts, read through a paid API (evidence/x_reader.py), not fetched from x.com. Each post is the account's own.
    "x": [row["address"] for row in working_candidates() if row["kind"] == CANDIDATE_X_KIND],
    # Payloads Space-Track has tracked lately: a new navigation satellite shows here before the IGS file lists it.
    "launches": [SPACE_TRACK_RECENT_LAUNCHES_URL],
}
# Groups read from the candidate list: provisional sources, archived before the team grades them.
PROVISIONAL_GROUPS = ("news", "social", "x")


def archived_addresses(group=None):
    """The addresses of one group, or of every group when none is named."""
    groups = [group] if group else ARCHIVED_SOURCES
    return [address for name in groups for address in ARCHIVED_SOURCES[name]]
