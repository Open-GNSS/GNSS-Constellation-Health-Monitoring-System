"""Facts a person approves in registry/: the rows the Almanac is told, and the one way pages and jobs read them back."""
import json
import logging
import math
import re
from datetime import datetime
from typing import Callable, NamedTuple

from almanac import settings, snapshot as almanac_snapshot
from evidence.registry_settings import (REGISTRY_BUS_BUDGETS_FILE, REGISTRY_DASHBOARD_SATELLITES_FILE,
                                        REGISTRY_DECLARED_USE_FILE, REGISTRY_DESIGN_LIFE_FILE, REGISTRY_HELD_LONGITUDES_FILE,
                                        REGISTRY_LAUNCH_CORRECTIONS_FILE, REGISTRY_SATELLITES_FILE,
                                        REGISTRY_SIGHTINGS_FILE)
from evidence.registry_tables import launch_corrected_from, launch_date, read_table
from evidence.sources import IGS_SATELLITE_METADATA_URL

LOG = logging.getLogger(__name__)


class Fact(NamedTuple):
    files: tuple    # the registry tables a person approves, in the order `rows` takes them
    rows: Callable  # those tables' rows -> (svn, source, value, valid from, evidence): what the Almanac is told
    readers: tuple  # the names that read the tables: nothing else may use them (tests/test_almanac_facts.py)


def _midnight(day):
    return f"{day.isoformat()}T00:00:00Z"


def declared_use(table):
    """What a named source says each satellite is used for."""
    for row in table:
        yield (row["svn"], settings.ISRO_SOURCE, row["what"], _midnight(datetime.strptime(row["when"], "%d %b %Y").date()),
               {"file": f"registry/{REGISTRY_DECLARED_USE_FILE}", **row})


def launches(satellites, sightings, corrections):
    """Each satellite's launch day: the IGS file's, and a person's correction of it. A corrected note holds both days."""
    fixes = {row["svn"]: row for row in corrections}
    for row in (*satellites, *sightings):
        if not (launched := launch_date(row["note"])):
            continue
        igs_date = launch_corrected_from(row["note"])
        yield (row["svn"], settings.IGS_SOURCE, igs_date or launched.isoformat(), f"{igs_date or launched.isoformat()}T00:00:00Z",
               {"date": igs_date or launched.isoformat(), "source": "IGS satellite metadata file via registry/satellites.csv",
                "link": IGS_SATELLITE_METADATA_URL, "line": row["note"]})
        if igs_date:
            yield (row["svn"], settings.LAUNCH_CORRECTION_SOURCE, launched.isoformat(), _midnight(launched),
                   {"date": launched.isoformat(), "igs_date": igs_date, "correction": fixes.get(row["svn"]), "line": row["note"],
                    "source": f"registry/launch_corrections.csv via registry/satellites.csv (the IGS file has {igs_date})"})


def _years(text, svn):
    years = float(text)
    if not math.isfinite(years) or years <= 0:
        raise ValueError(f"{svn}: invalid design life")
    return years


def design_lives(satellites, sightings, blocks, budgets, dashboard):
    """The design life published for each satellite's generation, and one published for the satellite itself."""
    by_block, own = {row["block"]: row for row in blocks}, {row["satellite"]: row for row in budgets}
    names = {row["svn"]: row["dashboard_name"] for row in dashboard}
    for row in (*satellites, *sightings):
        svn, launched = row["svn"], launch_date(row["note"])
        block = by_block.get(row["block"], {})
        override = own.get(svn) or own.get(names.get(svn)) or {}
        since = _midnight(launched) if launched else "1970-01-01T00:00:00Z"   # a design's figure: true all its life
        shared = {"block": block, "override": override}
        if block.get("years"):
            years = _years(block["years"], svn)
            yield (svn, settings.BLOCK_LIFE_SOURCE, f"{years:g}", since,
                   {**shared, "years": years, "source": block["source"], "file": f"registry/{REGISTRY_DESIGN_LIFE_FILE}"})
        if override.get("design_life_years"):
            years = _years(override["design_life_years"], svn)
            yield (svn, settings.SATELLITE_LIFE_SOURCE, f"{years:g}", since,
                   {**shared, "years": years, "source": override["source_name"], "file": f"registry/{REGISTRY_BUS_BUDGETS_FILE}"})


def held_longitudes(table):
    """The longitude each regional satellite is held at. Pages build their targets from the same table when they start
    (config/config.py), before any network read; the check after every update compares the two."""
    for row in table:
        yield (row["svn"], settings.HELD_LONGITUDE_SOURCE, f"{float(row['longitude_deg']):g}",
               _midnight(datetime.strptime(row["when"], "%d %b %Y").date()),
               {"file": f"registry/{REGISTRY_HELD_LONGITUDES_FILE}", **row})


FACTS = {
    settings.DECLARED_USE_KIND: Fact((REGISTRY_DECLARED_USE_FILE,), declared_use, ("REGISTRY_DECLARED_USE_FILE",)),
    settings.LAUNCH_KIND: Fact((REGISTRY_SATELLITES_FILE, REGISTRY_SIGHTINGS_FILE, REGISTRY_LAUNCH_CORRECTIONS_FILE), launches,
                               ("REGISTRY_LAUNCH_CORRECTIONS_FILE", "launch_date(", "launch_corrected_from(")),
    settings.DESIGN_LIFE_KIND: Fact((REGISTRY_SATELLITES_FILE, REGISTRY_SIGHTINGS_FILE, REGISTRY_DESIGN_LIFE_FILE,
                                     REGISTRY_BUS_BUDGETS_FILE, REGISTRY_DASHBOARD_SATELLITES_FILE), design_lives,
                                    ("REGISTRY_DESIGN_LIFE_FILE", "REGISTRY_BUS_BUDGETS_FILE")),
    settings.HELD_LONGITUDE_KIND: Fact((REGISTRY_HELD_LONGITUDES_FILE,), held_longitudes, ("REGISTRY_HELD_LONGITUDES_FILE",)),
}


def assertions(observed_at, kinds=tuple(FACTS)):
    """What the registry says now; observed_at is {kind: when its tables last changed}."""
    return [{"ref": f"{svn}/{kind}/{source}", "entity": svn, "kind": kind, "value": value, "valid_from": since,
             "valid_to": None, "observed_at": observed_at.get(kind), "basis": "reported", "method": None, "source": source,
             "evidence": json.dumps(evidence, sort_keys=True, ensure_ascii=False), "evidence_sha256": None}
            for kind in kinds
            for svn, source, value, since, evidence in FACTS[kind].rows(*map(read_table, FACTS[kind].files))]


def approved(kind):
    """{entity: the registry's row the kind's rules choose}: what the Almanac decides once it is told."""
    rank = {source: i for i, (_, source, _) in enumerate(settings.FACT_RULES[kind])}
    return {row["entity"]: row for row in sorted(assertions({}, (kind,)), key=lambda row: rank[row["source"]], reverse=True)}


def held(kind, snapshot):
    """{entity: the evidence behind the value the Almanac holds}. An entity it has never decided (no snapshot, a kind not
    yet written, a satellite approved since the last write) reads from the checkout: a page never loses a fact because
    the Almanac is down or a few hours behind. A fact it decided unknown stays unknown."""
    decided = almanac_snapshot.current(snapshot, kind)
    try:
        read = {entity: json.loads(row["evidence"]) for entity, row in decided.items() if row["value"] != "unknown"}
    except (KeyError, TypeError, ValueError) as error:
        LOG.warning("almanac fact %s: evidence not readable, the registry's rows stand in: %s", kind, error)
        decided, read = {}, {}
    try:
        own = approved(kind)
    except (OSError, KeyError, ValueError) as error:   # a table that cannot be read costs only what the Almanac does not hold
        if not decided:
            raise
        LOG.warning("almanac fact %s: the registry's rows not readable: %s", kind, error)
        own = {}
    return {**{entity: json.loads(row["evidence"]) for entity, row in own.items() if entity not in decided}, **read}


def card_notice(evidence):
    """The card's operator notice when ISRO's list decided a satellite's status, else None: ISRO's own words, with the
    list's date and address. "face" is the whole sentence for the card."""
    try:
        row = json.loads(evidence or "")
        if row["file"] != f"registry/{REGISTRY_DECLARED_USE_FILE}":
            return None
        said = re.sub(r"\bdecommission$", "decommissioned", row["what"].replace(" / ", ", ").lower())   # as ISRO wrote it: "to be decommission"
        return {"number": row["source_name"], "detail": said[:1].upper() + said[1:], "address": row["source_link"],
                "face": f"ISRO, {row['when']}: {said}"}
    except (KeyError, TypeError, ValueError):
        return None
