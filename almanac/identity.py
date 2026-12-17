"""Build the append-only identity section from the checked-out registry."""

from itertools import groupby

from almanac import settings
from evidence.registry_settings import (
    REGISTRY_CONSTELLATIONS_FILE,
    REGISTRY_SATELLITES_FILE, REGISTRY_SIGHTINGS_FILE, REGISTRY_SIGNAL_IDS_FILE,
)
from evidence.registry_tables import read_table


def build(commit_sha, commit_time, current_slots, current_numbers=None, current_satellites=None):
    """Identity at commit_sha (already checked out); commit_time dates changed slot assignments.

    The API has no identity-level commit field: the caller records the code SHA in run.
    Missing registry slots close previous assignments with a null slot.
    current_numbers is {svn: {"NORAD": value, "COSPAR": value}} as the Almanac holds them (None or {} before the first
    sync). A satellite the Almanac does not know gets its NORAD and COSPAR rows "held from the start"; a number the
    registry has corrected gets a new row dated commit_time (identity rows are never edited); an unchanged one, nothing.
    """
    current_numbers = current_numbers or {}
    # A satellite the Almanac knows keeps its block and launch as written (identity rows are never edited): a registry
    # correction of either would otherwise be refused and hold up every status write behind it. A corrected COSPAR is
    # still a new dated identifier row; changing the block or launch itself is a migration.
    current_satellites = current_satellites or {}
    satellites = sorted(read_table(REGISTRY_SATELLITES_FILE) + read_table(REGISTRY_SIGHTINGS_FILE),
                        key=lambda row: row["svn"])
    blocks, launches, planes, slots = {}, {}, {}, {}
    out = {"constellations": sorted(
        ({"id": row["svn_letter"], "name": row["constellation"]}
         for row in read_table(REGISTRY_CONSTELLATIONS_FILE)), key=lambda row: row["id"]),
        "satellites": [], "identifiers": [], "slot_periods": [],
        "sources": sorted((dict(row) for row in settings.SOURCES), key=lambda row: row["id"])}
    for row in satellites:
        svn = row["svn"]
        letter, block = svn[0], row["block"]
        launch = row["cospar_id"][:8] or None
        if svn in current_satellites:
            block, launch = current_satellites[svn]["block"], current_satellites[svn]["launch"]
        blocks[block] = {"id": block, "constellation": letter}
        if launch:
            launches[launch] = {"id": launch}
        # No name: identity rows are never edited, and the dashboard's name for a satellite changes (added to or taken
        # off the dashboard). Pages take names from the registry (ui/almanac_status.py).
        out["satellites"].append({"svn": svn, "constellation": letter, "block": block, "launch": launch})
        for scheme, field in (("NORAD", "catalogue_no"), ("COSPAR", "cospar_id")):
            if not row[field]:
                continue
            if current_numbers.get(svn, {}).get(scheme) is None:   # first learned: a number is held from launch
                out["identifiers"].append({"svn": svn, "scheme": scheme, "value": row[field], "valid_from": None})
            elif current_numbers[svn].get(scheme) != row[field]:
                out["identifiers"].append({"svn": svn, "scheme": scheme, "value": row[field], "valid_from": commit_time})
        slot = None
        if row["plane"]:
            plane = f"{letter}/{row['plane']}"
            planes[plane] = {"id": plane, "constellation": letter, "name": row["plane"]}
            if row["slot"]:
                slot = f"{plane}/{row['slot']}"
                slots[slot] = {"id": slot, "plane": plane, "name": row["slot"]}
        if slot != current_slots.get(svn):
            out["slot_periods"].append({"svn": svn, "slot": slot, "valid_from": commit_time})

    periods = sorted(read_table(REGISTRY_SIGNAL_IDS_FILE), key=lambda row: (row["svn"], row["valid_from"]))
    for svn, group in groupby(periods, key=lambda row: row["svn"]):
        rows = list(group)
        for index, row in enumerate(rows):
            out["identifiers"].append({"svn": svn, "scheme": "PRN", "value": row["signal_id"],
                                       "valid_from": row["valid_from"]})
            next_start = rows[index + 1]["valid_from"] if index + 1 < len(rows) else None
            if row["valid_to"] and row["valid_to"] != next_start:
                out["identifiers"].append({"svn": svn, "scheme": "PRN", "value": None,
                                           "valid_from": row["valid_to"]})
    out["identifiers"].sort(key=lambda row: (row["svn"], row["scheme"], row["valid_from"] or ""))
    for name, rows in (("blocks", blocks), ("launches", launches), ("planes", planes), ("slots", slots)):
        out[name] = [rows[key] for key in sorted(rows)]
    return out


def assignments():
    """[(svn, slot id or None)] as the registry states them today, sorted: part of the identity sync's key, so a slot
    swap (no new slot, no new satellite) is still a new batch."""
    out = []
    for row in read_table(REGISTRY_SATELLITES_FILE) + read_table(REGISTRY_SIGHTINGS_FILE):
        letter = row["svn"][0]
        slot = f"{letter}/{row['plane']}/{row['slot']}" if row["plane"] and row["slot"] else None
        out.append([row["svn"], slot])
    return sorted(out)


def numbers():
    """[(svn, NORAD, COSPAR)] as the registry states them, sorted: part of the identity sync's key (the identifier rows
    sent depend on what the Almanac already holds, so they cannot be)."""
    rows = read_table(REGISTRY_SATELLITES_FILE) + read_table(REGISTRY_SIGHTINGS_FILE)
    return sorted([row["svn"], row["catalogue_no"], row["cospar_id"]] for row in rows)
