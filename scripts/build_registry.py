"""Build the satellite registry tables from the IGS satellite metadata file.

    python scripts/build_registry.py                      # download the IGS file
    python scripts/build_registry.py --metadata FILE.snx  # use a local copy
    python scripts/build_registry.py --archive FOLDER     # use the newest archived copy
    python scripts/build_registry.py --report CHANGES.md  # also describe what changed

Writes registry/satellites.csv (one row per physical satellite),
registry/signal_ids.csv (one row per satellite per signal-ID period) and
registry/sightings.csv (satellites CelesTrak's GNSS group lists before the IGS file does).
The output has a fixed order and no build date, so `git diff registry/`
is the change report: no difference means nothing changed at the source.
"""
import argparse
import csv
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data import celestrak
from evidence.confidence import read_source_grades
from evidence.archive import latest_version, object_path
from evidence.igs_metadata import OPEN_END, block_rows, read_metadata, sinex_time
from evidence import news, recent_launches
from evidence.registry_changes import (change_report, describe_satellite_changes, describe_signal_id_changes,
                                      registry_findings, BRACKETED, signal_row_tuple)
from evidence.registry_tables import (CORRECTED_LAUNCH_FORMAT, LAUNCHED_WORDS_FORMAT, LAUNCH_DATE_NOT_READ, LAUNCH_NOTE_FORMAT,
                                      constellation_names, read_table, tracked_list_in_step, write_table)
from evidence.sources import IGS_SATELLITE_METADATA_URL, SPACE_TRACK_RECENT_LAUNCHES_URL
from evidence.settings import SOURCE_CANDIDATES_FILE
from evidence.registry_settings import (
    REGISTRY_CONSTELLATIONS_FILE,
    REGISTRY_DIR,
    REGISTRY_SATELLITE_COLUMNS,
    REGISTRY_DASHBOARD_SATELLITE_COLUMNS,
    REGISTRY_DASHBOARD_SATELLITES_FILE,
    REGISTRY_DASHBOARD_TRACKED_SYSTEMS,
    REGISTRY_LAUNCH_CORRECTIONS_FILE,
    REGISTRY_SATELLITES_FILE,
    REGISTRY_SIGHTINGS_FILE,
    REGISTRY_SIGNAL_ID_COLUMNS,
    REGISTRY_SIGNAL_IDS_FILE,
    REGISTRY_UNIDENTIFIED_COLUMNS,
    REGISTRY_UNIDENTIFIED_FILE,
    SIGHTING_NAMES
)


def build_tables(text):
    """Return (satellites, signal_ids): lists of rows, sorted, without headers."""
    signal_ids = []
    for line in block_rows(text, "PRN"):
        svn, start, end, signal_id, *note = line.split(None, 4)
        signal_ids.append([svn, signal_id, sinex_time(start), sinex_time(end), note[0].strip() if note else ""])
    signal_ids.sort(key=lambda row: (row[0], row[2]))
    signal_id_now = {row[0]: row[1] for row in signal_ids if not row[3]}

    # PLANE is read by column position: the slot column can be blank.
    place_now = {line[1:5]: (line[36:37].strip(), line[38:44].strip())
                 for line in block_rows(text, "PLANE") if line[21:35] == OPEN_END}

    constellations = constellation_names()
    corrections = {row["svn"]: row for row in read_table(REGISTRY_LAUNCH_CORRECTIONS_FILE)}
    satellites = []
    for line in block_rows(text, "IDENTIFIER"):
        svn, cospar, catalogue_no, block, *note = line.split(None, 4)
        if svn[0] not in constellations:
            # A system we have not seen before is for a person to look at, not to guess.
            raise ValueError(f"{svn}: system letter {svn[0]!r} is not in registry/{REGISTRY_CONSTELLATIONS_FILE}")
        plane, slot = place_now.get(svn, ("", ""))
        words = note[0].strip() if note else ""
        if fix := corrections.get(svn):   # replaces only the date it corrects, so it lapses once the IGS file changes
            words = words.replace(f"Launched {fix['igs_date']};", CORRECTED_LAUNCH_FORMAT.format_map(fix) + ";")
        satellites.append([svn, constellations[svn[0]], block, cospar, catalogue_no,
                           signal_id_now.get(svn, ""), plane, slot, words])
    satellites.sort()
    return satellites, signal_ids


def dashboard_name_for_new_satellite(satellite, catalogue_row):
    """(name, source words) for a satellite newly added to dashboard_satellites.csv."""
    if catalogue_row and catalogue_row.get("OBJECT_NAME"):
        named = BRACKETED.sub("", str(catalogue_row["OBJECT_NAME"])).strip()
        if named:
            return named, "CelesTrak's catalogue"
    if ";" in satellite["note"]:
        named = satellite["note"].split(";", 1)[1].strip()
        if named:
            return named, "the registry note"
    return satellite["svn"], "its SVN"


def dashboard_updates(before, satellites, today, celestrak_reads=None):
    """(updated rows, report lines, detail-by-svn, reads): keep dashboard tracking in step; new rows are added `today`."""
    by_svn = {row["svn"]: row for row in satellites}
    had = {row["svn"] for row in before}
    wanted = {row["svn"] for row in satellites
              if row["constellation"] in REGISTRY_DASHBOARD_TRACKED_SYSTEMS and row["signal_id_now"]}
    new_svns = [row["svn"] for row in satellites if row["svn"] in wanted - had]
    reads = dict(celestrak_reads or {})
    names, source_words = {}, {}
    for svn in new_svns:
        satellite = by_svn[svn]
        read = reads.get(svn)
        if read is None:
            read = celestrak_read(satellite.get("catalogue_no", ""))
            reads[svn] = read
        entry = read.get("catalogue_entry")
        failed = read.get("checked") and read.get("catalogue_status") == "error"
        name, source = dashboard_name_for_new_satellite(satellite, entry)
        if failed and source == "the registry note":
            source = "the registry note (CelesTrak could not be read)"
        elif failed and source == "its SVN":
            source = "its SVN (CelesTrak could not be read)"
        names[svn], source_words[svn] = name, source
    updated = tracked_list_in_step(satellites, before, names, today)
    now = {row["svn"] for row in updated}
    lines = [f"The dashboard will track {svn} as {names.get(svn, svn)} (name from {source_words.get(svn, 'its SVN')})."
             for svn in [row["svn"] for row in updated if row["svn"] in now - had]]
    lines += [f"The dashboard will stop tracking {svn}: it has no signal ID today."
              for svn in [row["svn"] for row in before if row["svn"] in had - now]]
    details = {svn: f"Approving also adds it to the dashboard as {names.get(svn, svn)}."
               for svn in [row["svn"] for row in updated if row["svn"] in now - had]}
    details.update({svn: "Approving also stops the dashboard tracking it: it has no signal ID today."
                    for svn in [row["svn"] for row in before if row["svn"] in had - now]})
    return updated, lines, details, reads


def sightings_update(before, satellites, group):
    """(rows, {new stand-in SVN: CelesTrak read}, {stand-in SVN: IGS SVN}) for sightings.csv.

    `group` is CelesTrak's GNSS group (GP rows), or None when it could not be read: then nothing new is
    looked for. A sighting leaves once the IGS file (`satellites`) lists its catalogue number.
    """
    in_igs = {row["catalogue_no"]: row["svn"] for row in satellites}
    listed = {row["svn"]: in_igs[row["catalogue_no"]] for row in before if row["catalogue_no"] in in_igs}
    rows = [[row[column] for column in REGISTRY_SATELLITE_COLUMNS] for row in before if row["svn"] not in listed]
    known = {row[4] for row in rows} | in_igs.keys()
    letters = {name: letter for letter, name in constellation_names().items()}
    reads = {}
    for entry in group or []:
        catalogue_no, name = str(entry.get("NORAD_CAT_ID", "")), str(entry.get("OBJECT_NAME", "")).strip()
        system = next((system for system, names in SIGHTING_NAMES.items() if re.match(names, name)), None)
        if not system or not catalogue_no.isdigit() or catalogue_no in known:
            continue
        svn = f"{letters[system]}-{catalogue_no}"
        reads[svn] = read = celestrak_read(catalogue_no)
        launched = str((read.get("catalogue_entry") or {}).get("LAUNCH_DATE", "")).strip()
        launch_words = LAUNCHED_WORDS_FORMAT.format(day=launched) if launched else LAUNCH_DATE_NOT_READ
        note = LAUNCH_NOTE_FORMAT.format(launch_words=launch_words, name=name)
        rows.append([svn, system, "", str(entry.get("OBJECT_ID", "")), catalogue_no, "", "", "", note])
        known.add(catalogue_no)
    return sorted(rows), reads, listed


def dashboard_with_sightings(tracked, new_sightings, listed, today):
    """dashboard_satellites.csv rows with new sightings tracked and listed ones moved to their IGS SVN.

    `new_sightings` are sightings.csv rows; each goes after the last tracked row of its system, named
    from CelesTrak ("NVS-03 (IRNSS-1L)" is shown as NVS-03).
    """
    held = {row["svn"] for row in tracked}
    # A stand-in moves to its IGS SVN, unless that SVN is already tracked: then the stand-in's row goes.
    rows = [{**row, "svn": listed.get(row["svn"], row["svn"])} for row in tracked
            if row["svn"] not in listed or listed[row["svn"]] not in held]
    for sighting in new_sightings:
        name = BRACKETED.sub("", sighting["note"].split("; ", 1)[-1]).split(" (")[0].strip() or sighting["svn"]
        at = max((i + 1 for i, row in enumerate(rows) if row["svn"][:1] == sighting["svn"][:1]), default=len(rows))
        rows.insert(at, {"svn": sighting["svn"], "dashboard_name": name, "added": today})
    return rows


def metadata_lines(text):
    """({svn: raw IDENTIFIER line}, {(svn, signal row): raw PRN line}) from the IGS text."""
    identifiers, prn_lines = {}, {}
    for line in block_rows(text, "IDENTIFIER"):
        identifiers[line.split(None, 1)[0]] = line.strip()
    for line in block_rows(text, "PRN"):
        svn, start, end, signal_id, *note = line.split(None, 4)
        row = signal_row_tuple({"svn": svn, "signal_id": signal_id, "valid_from": sinex_time(start),
                                "valid_to": sinex_time(end), "note": note[0].strip() if note else ""})
        prn_lines[row] = line.strip()
    return identifiers, prn_lines


def new_prn_lines(before_signal_ids, after_signal_ids, prn_lines):
    """{svn: [raw PRN line, ...]} for signal-ID rows that are new in after_signal_ids."""
    old, new = ({signal_row_tuple(row) for row in rows} for rows in (before_signal_ids, after_signal_ids))
    by_svn = {}
    for row in sorted(new - old):
        if row in prn_lines:
            by_svn.setdefault(row[0], []).append(prn_lines[row])
    return by_svn


def orbit_copy():
    """({catalogue number: GP row}, the GNSS group's rows) from the archive job's copy on orbit-data, read once per run,
    or None when it cannot be read. CelesTrak is not asked for these: the archive's orbital group is the one job that
    downloads GP data from it (once per 2 hours)."""
    if "copy" not in _COPY:
        try:
            group, outside, _ = celestrak.copy_rows()
            _COPY["copy"] = ({int(row["NORAD_CAT_ID"]): row for row in [*outside, *group]}, group)
        except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
            _COPY["copy"] = None
    return _COPY["copy"]


_COPY = {}


def celestrak_read(catalogue_no):
    """One satellite's CelesTrak catalogue (asked of CelesTrak: SATCAT is a different file from the GP data, and our
    copy does not hold it) and orbit read (from our copy; CelesTrak is asked directly only for a satellite the copy
    lacks, and the log says so), with non-fatal read status."""
    read = {"checked": False, "catalogue_status": "none", "catalogue_entry": None,
            "orbit_status": "none", "orbit_row": None}
    if not str(catalogue_no).isdigit():
        return read
    read["checked"] = True
    catnr = int(catalogue_no)
    try:
        read["catalogue_entry"] = celestrak.catalogue_entry(catnr)
    except (requests.RequestException, ValueError, KeyError, TypeError):
        read["catalogue_status"] = "error"
    else:
        read["catalogue_status"] = "ok" if read["catalogue_entry"] else "none"
    copy = orbit_copy()
    if copy is None:   # no copy to read: say so, and do not ask CelesTrak for GP data instead
        read["orbit_status"] = "error"
        return read
    row = copy[0].get(catnr)
    if row is None:
        # Not asked of CelesTrak here: only the archive's orbital runs ask it, once per 2 hours at most.
        # The copy holds CelesTrak's whole GNSS group and every tracked satellite outside it, so one missing from it has no
        # orbit record we can use.
        print(f"Catalogue number {catnr} is not in our orbit copy: no orbit record this run.", file=sys.stderr)
        read["orbit_status"] = "none"
        return read
    read["orbit_status"] = "ok"
    read["orbit_row"] = row
    return read


def read_source_candidates():
    """Candidate-source rows from evidence/source_candidates.csv."""
    with open(SOURCE_CANDIDATES_FILE, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def findings_news(archive):
    """(news items, error words) for findings; reading errors are reported, never fatal."""
    if not archive:
        return [], ""
    try:
        items, unreadable = news.collected_items(archive)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return [], f"News could not be read from the archive: {error}"
    if unreadable:
        return items, f"News: {len(unreadable)} archived feed copies could not be read, so their items are left out."
    return items, ""


def unidentified_update(archive, satellites, sightings):
    """(rows, the day Space-Track's list was read) for unidentified.csv; (None, "") when the archive holds no copy yet.

    A row is a payload launched lately, in an orbit shaped like a navigation satellite's, that the IGS file and
    sightings.csv do not list. It stays until one of them does, or it is old enough to leave Space-Track's list.
    """
    kept = latest_version(archive, SPACE_TRACK_RECENT_LAUNCHES_URL) if archive else None
    if not kept or not kept["sha256"]:
        return None, ""
    listed = {row["catalogue_no"] for row in satellites + sightings}
    rows = recent_launches.candidates(object_path(archive, kept["sha256"]).read_bytes())
    return [row for row in rows if row[0] not in listed], kept["fetched_at"][:10]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--metadata", help="local copy of the IGS file (default: download it)")
    source.add_argument("--archive", help="archive folder: build from its newest copy of the IGS file")
    parser.add_argument("--report", help="write a plain-language description of what changed to this file")
    args = parser.parse_args()

    copy_used = ""
    if args.archive:
        kept = latest_version(args.archive, IGS_SATELLITE_METADATA_URL)
        if not kept or not kept["sha256"]:
            sys.exit("The archive holds no current copy of the IGS file (never fetched, or gone). Nothing written.")
        args.metadata = object_path(args.archive, kept["sha256"])
        copy_used = (f"The copy used is in the private archive: fetched {kept['fetched_at']}, "
                     f"SHA-256 `{kept['sha256']}`.")
    text = read_metadata(args.metadata)
    satellites, signal_ids = build_tables(text)
    if not satellites or not signal_ids:
        sys.exit("No satellites or no signal IDs found: the file layout may have changed. Nothing written.")
    before = (read_table(REGISTRY_SATELLITES_FILE), read_table(REGISTRY_SIGNAL_IDS_FILE),
              read_table(REGISTRY_DASHBOARD_SATELLITES_FILE))
    write_table(REGISTRY_SATELLITES_FILE, REGISTRY_SATELLITE_COLUMNS, satellites)
    write_table(REGISTRY_SIGNAL_IDS_FILE, REGISTRY_SIGNAL_ID_COLUMNS, signal_ids)
    after_satellites, after_signal_ids = read_table(REGISTRY_SATELLITES_FILE), read_table(REGISTRY_SIGNAL_IDS_FILE)
    today = datetime.now(timezone.utc).date()
    dashboard_rows, dashboard_lines, dashboard_details, celestrak_reads = dashboard_updates(before[2], after_satellites,
                                                                                            today.isoformat())
    before_sightings = read_table(REGISTRY_SIGHTINGS_FILE)
    group = (orbit_copy() or (None, None))[1]   # the GNSS group from our copy, not a CelesTrak download
    sightings, sighting_reads, listed = sightings_update(before_sightings, after_satellites, group)
    write_table(REGISTRY_SIGHTINGS_FILE, REGISTRY_SATELLITE_COLUMNS, sightings)
    after_sightings = read_table(REGISTRY_SIGHTINGS_FILE)
    unidentified, launches_read = unidentified_update(args.archive, after_satellites, after_sightings)
    if unidentified is not None:
        write_table(REGISTRY_UNIDENTIFIED_FILE, REGISTRY_UNIDENTIFIED_COLUMNS, unidentified)
    new_sightings = [row for row in after_sightings if row["svn"] in sighting_reads]
    dashboard_rows = dashboard_with_sightings(dashboard_rows, new_sightings, listed, today.isoformat())
    celestrak_reads.update(sighting_reads)
    names = {row["svn"]: row["dashboard_name"] for row in dashboard_rows}
    for row in new_sightings:
        dashboard_lines.append(f"The dashboard will track {row['svn']} as {names[row['svn']]}: CelesTrak lists it, "
                               "the IGS file does not yet.")
        dashboard_details[row["svn"]] = (f"Not yet in the IGS file: CelesTrak's GNSS group lists it. Approving adds it "
                                         f"to the dashboard as {names[row['svn']]} under the stand-in SVN {row['svn']}, "
                                         "until the IGS file lists it.")
    for stand_in, svn in listed.items():
        dashboard_lines.append(f"The IGS file now lists {stand_in} as {svn}: the dashboard keeps tracking it under {svn}.")
        dashboard_details[svn] = f"First seen by CelesTrak as {stand_in}; approving moves it to the IGS file's SVN."
    write_table(REGISTRY_DASHBOARD_SATELLITES_FILE, REGISTRY_DASHBOARD_SATELLITE_COLUMNS,
                [[row["svn"], row["dashboard_name"], row.get("added", "")] for row in dashboard_rows])
    print(f"{len(satellites)} satellites, {len(signal_ids)} signal-ID periods written to {REGISTRY_DIR}")
    if args.report:
        identifier_lines, prn_lines = metadata_lines(text)
        news_items, news_error = findings_news(args.archive)
        # Sightings count as registry rows here, each under the SVN it ends up with, so a new one is a new satellite.
        findings = registry_findings(before[0] + [{**row, "svn": listed.get(row["svn"], row["svn"])}
                                                  for row in before_sightings],
                                     after_satellites + after_sightings, before[1], after_signal_ids, dashboard_details,
                                     identifier_lines, new_prn_lines(before[1], after_signal_ids, prn_lines),
                                     celestrak_reads, today, news_items, read_source_grades(), read_source_candidates())
        sighting_note = ("CelesTrak's GNSS group could not be read, so no new sightings were looked for." if group is None
                         else f"Satellites the IGS file does not list yet come from CelesTrak's GNSS group, read "
                              f"{today.isoformat()}." if new_sightings else "")
        unidentified_note = (f"Space-Track lists {len(unidentified)} payload{'s' if len(unidentified) != 1 else ''} launched "
                             f"lately in a navigation orbit that neither the IGS file nor the sightings list has "
                             f"(read {launches_read}): see registry/{REGISTRY_UNIDENTIFIED_FILE}. They are not tracked until "
                             "a person says what they are." if unidentified else "")
        copy_used = "\n\n".join(note for note in (copy_used, news_error, sighting_note, unidentified_note) if note)
        Path(args.report).write_text(change_report(text.splitlines()[0].strip(),
                                                   describe_satellite_changes(before[0], after_satellites),
                                                   describe_signal_id_changes(before[1], after_signal_ids),
                                                   copy_used, dashboard_lines, findings=findings))


if __name__ == "__main__":
    main()
