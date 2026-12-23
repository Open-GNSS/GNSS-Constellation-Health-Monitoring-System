"""The master map canvas: the records it is built from, the safety of embedding them, and the page's rules."""
import json
import re
from pathlib import Path

import pytest

from data.catalogue_number import tle_catalogue_number
from evidence.catalogue_check import disagreements
from evidence.registry_tables import read_table
from reviewed_registry import read_reviewed
from evidence.settings import (
    MAP_WARN,
    SCHEME_ORBIT_FEED
)
from evidence.registry_settings import (
    REGISTRY_CATALOGUE_FILE,
    REGISTRY_SATELLITES_FILE,
    REGISTRY_SIGHTINGS_FILE
)
from ui.country_settings import COUNTRY_NAMES, COUNTRY_NOT_GIVEN
from ui import palette
from ui.components.master_map import PAGE_FILE, master_map_html, master_map_records
from evidence.master_map import orbit_feed_checked, orbit_feed_names
from evidence.registry_settings import (
    REGISTRY_DASHBOARD_SATELLITES_FILE,
    REGISTRY_SIGNAL_IDS_FILE
)
from evidence.settings import (MAP_IDLE, NOT_YET_KNOWN, SCHEME_COSPAR, SCHEME_NORAD, SCHEME_SIGNAL_ID, SOURCE_IGS,
                               SOURCE_SIGHTING)
from ui.master_map_settings import IDENTITY_WORDS, SIGHTING_WORDS, SOURCE_NAMES

HOSTILE = "</script><script>alert(1)</script>"
FIXTURE_HISTORY_DIR = Path(__file__).resolve().parent / "fixtures" / "orbit_history"


def _fixture_feed_rows():
    rows = []
    taken = None
    for path in sorted(FIXTURE_HISTORY_DIR.glob("*_tles.json")):
        feed = json.loads(path.read_text(encoding="utf-8"))
        stamp = feed.get("timestamp")
        if isinstance(stamp, str):
            taken = max(taken, stamp) if taken else stamp
        lines = (feed.get("tle_data") or "").splitlines()
        for first in range(0, len(lines) - 2, 3):
            name, line_one = lines[first].strip(), lines[first + 1]
            number = tle_catalogue_number(line_one[2:7])
            if line_one.startswith("1 ") and number is not None:
                rows.append({"NORAD_CAT_ID": str(number), "OBJECT_NAME": name})
    return rows, taken


@pytest.fixture(scope="module")
def real():
    feed_rows, feed_taken = _fixture_feed_rows()
    return {"satellites": read_table(REGISTRY_SATELLITES_FILE), "sightings": read_table(REGISTRY_SIGHTINGS_FILE),
            "catalogue": read_table(REGISTRY_CATALOGUE_FILE),
            "tracked": read_table(REGISTRY_DASHBOARD_SATELLITES_FILE),
            "signal_ids": read_table(REGISTRY_SIGNAL_IDS_FILE), "feed_names": orbit_feed_names(feed_rows),
            "feed_checked": orbit_feed_checked(feed_rows, feed_taken), "feed_taken": feed_taken}


@pytest.fixture(scope="module")
def records(real):
    return master_map_records(real)


@pytest.fixture(scope="module")
def reviewed_records(real):
    """The records as the registry stood on 18 Dec 2026, for the tests below that name a satellite."""
    tables = {"satellites": REGISTRY_SATELLITES_FILE, "catalogue": REGISTRY_CATALOGUE_FILE,
              "tracked": REGISTRY_DASHBOARD_SATELLITES_FILE, "signal_ids": REGISTRY_SIGNAL_IDS_FILE}
    return master_map_records({**real, **{key: read_reviewed(name) for key, name in tables.items()}})


def test_one_record_per_spacecraft(records, real):
    listed = real["satellites"] + real["sightings"]
    assert [r["svn"] for r in records] == [row["svn"] for row in listed]


def test_a_sighting_reaches_the_map_marked_as_one(real):
    nvs03 = {"svn": "I-101228", "constellation": "NavIC", "block": "", "cospar_id": "2026-245A",
             "catalogue_no": "101228", "signal_id_now": "", "plane": "", "slot": "",
             "note": "Launched 2026-10-30; NVS-03 (IRNSS-1L)"}
    # CelesTrak's name carries a bracket, as BeiDou names carry their signal ID; here it is another name.
    untracked = [row for row in real["tracked"] if row["svn"] != "I-101228"]   # the dashboard tracks it now; here it is only seen
    page = master_map_html({**real, "sightings": [nvs03], "tracked": untracked,
                            "feed_names": {**real["feed_names"], 101228: "NVS-03 (IRNSS-1L)"}})
    payload = json.loads(re.search(r'id="map-data">(.*?)</script>', page, re.S).group(1))
    record = payload["records"][-1]
    assert (record["svn"], record["name"], record["sighting"]) == ("I-101228", "NVS-03 (IRNSS-1L)", SIGHTING_WORDS)
    said = {i["scheme"]: i for i in record["identifiers"]}
    assert said[SCHEME_NORAD]["value"] == "101228" and said[SCHEME_COSPAR]["value"] == "2026-245A"
    assert said[SCHEME_SIGNAL_ID]["value"] == NOT_YET_KNOWN == record["signal_id"] and said[SCHEME_SIGNAL_ID]["sources"] == []
    # Its numbers came from CelesTrak's GNSS group; the IGS file is never said to hold them.
    sources = [s["source"] for i in record["identifiers"] for s in i["sources"] if s["status"] != MAP_IDLE]
    assert SOURCE_NAMES[SOURCE_SIGHTING] in sources and SOURCE_NAMES[SOURCE_IGS] not in sources
    assert all(r["sighting"] == "" for r in payload["records"][:-1])


def test_c217_carries_the_out_of_date_orbit_feed_name(reviewed_records, real):
    c217 = next(r for r in reviewed_records if r["svn"] == "C217")
    feed = [i for i in c217["identifiers"] if i["scheme"] == SCHEME_ORBIT_FEED]
    assert len(feed) == 1 and feed[0]["status"] == MAP_WARN
    assert (feed[0]["issuer"], feed[0]["checked"]) == ("CelesTrak", real["feed_taken"][:10])
    assert len(c217["periods"]) >= 2


def test_a_record_carries_what_the_far_hover_card_says(reviewed_records):
    found = {r["svn"]: r for r in reviewed_records}
    assert (found["C217"]["signal_id"], found["C217"]["identity"]) == ("C04", IDENTITY_WORDS["two sources agree"])
    assert found["J008"]["identity"] == IDENTITY_WORDS["one source only"]


def test_countries_are_named_in_full(records, real):
    states = {row["svn"]: row["state"] for row in real["catalogue"]}
    for record in records:
        assert record["country"] == COUNTRY_NAMES.get(states.get(record["svn"], ""), COUNTRY_NOT_GIVEN)
    # The catalogue can lag the registry; those satellites are shown as "not given".
    assert {record["country"] for record in records if record["svn"] not in states} <= {COUNTRY_NOT_GIVEN}
    assert {r["country"] for r in records} >= {"India", "China", "United States", "Russia"}


def test_a_card_says_why_the_two_sources_disagree_and_is_silent_otherwise(records, reviewed_records, real):
    said = {r["svn"]: r["disagreement"] for r in reviewed_records}
    assert said["I004"] and said["I011"]        # the catalogue and the IGS file differ on whether they are in service
    assert said["J008"] == "" and said["C217"] == ""   # one source only is not a disagreement
    # The cards and the catalogue check agree on which satellites disagree (one card per satellite, however many lines):
    # checked on the live tables.
    said = {r["svn"]: r["disagreement"] for r in records}
    found = disagreements(real["satellites"], real["catalogue"])
    named = {line.split()[0] for heading, lines in found.items() if heading != "In the registry, not in the catalogue yet"
             for line in lines}
    assert {svn for svn, text in said.items() if text} == named


def test_every_constellation_on_the_map_has_a_colour(records):
    assert {r["constellation"] for r in records} <= set(palette.CONSTELLATION_COLOURS)


def test_a_hostile_name_cannot_break_out_of_the_script(real):
    hostile = {**real, "tracked": [{"svn": "C217", "dashboard_name": HOSTILE}]}
    page = master_map_html(hostile)
    assert HOSTILE not in page and "</script><script>" not in page
    assert page.count("<script") == 2 and page.count("</script>") == 2
    payload = re.search(r'id="map-data">(.*?)</script>', page, re.S).group(1)
    assert any(r["name"] == HOSTILE for r in json.loads(payload)["records"])  # it survives, as text


def test_every_colour_placeholder_is_filled(real):
    page = master_map_html(real)
    assert not re.search(r"__[A-Z_]+__", page)
    assert "--platform:" in page and "--warn:" in page


def test_the_page_has_no_stock_dropdown_and_no_outside_address():
    source = PAGE_FILE.read_text(encoding="utf-8")
    assert "<select" not in source.lower() and 'role="listbox"' in source
    assert not re.search(r"https?://|//cdn|@import", source)


def test_a_six_digit_catalogue_number_is_read_from_its_alpha5_tle_field():
    from data.catalogue_number import tle_catalogue_number
    assert tle_catalogue_number("56759") == 56759
    assert tle_catalogue_number("A1228") == 101228          # NVS-03
    assert tle_catalogue_number("Z9999") == 339999
    assert tle_catalogue_number("I1228") is None and tle_catalogue_number("     ") is None
