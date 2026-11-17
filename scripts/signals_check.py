"""Which bands each NavIC satellite was heard on for one UTC day, against the bands ISRO declares.

Reads the day's 30 s observation files of the stations in SIGNALS_STATIONS (evidence/settings.py) from BKG's copy of
the IGS data, decodes them (Hatanaka compression) and compares them with registry/declared_signals.csv. A station
whose file is missing is skipped and named in the output. Files go to a temporary folder, never into the repository.

    python scripts/signals_check.py --day 2026-11-15 --out signals.json

Needs hatanaka (requirements-signals.txt), which only this job uses.
"""
import argparse
import gzip
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from analysis.signals_seen import bands_recorded, bands_seen, compare  # noqa: E402
from evidence.registry_tables import declared_signals, read_table  # noqa: E402
from evidence.registry_settings import REGISTRY_DECLARED_SIGNALS_FILE  # noqa: E402
from evidence.signals_settings import SIGNALS_STATIONS  # noqa: E402

# One station's daily 30 s observation file, as BKG serves it without a login (checked 17 Nov 2026).
BKG_OBS = ("https://igs.bkg.bund.de/root_ftp/IGS/obs/{year}/{doy:03d}/"
           "{station}_R_{year}{doy:03d}0000_01D_30S_MO.crx.gz")
# The RNXCMP release that first reads Compact RINEX 3.1 (RNXCMP CHANGES.txt, 2025-07-30).
CRINEX_31_FROM = (4, 2, 0)


def crinex_as_30(crinex):
    """Compact RINEX 3.1 relabelled as 3.0, for a decoder older than RNXCMP 4.2.0; any other version unchanged.

    RNXCMP 4.2.0 brought CRINEX 3.1 for RINEX 4.02 files. Its one change is an optional picosecond record after each
    epoch's receiver clock offset (RNXCMP CHANGES.txt, 2025-07-30). hatanaka 2.8.1 bundles RNXCMP 4.1.0, which refuses
    the 3.1 label, so a file with no clock offsets decodes the same under the 3.0 label. no_clock_records() checks
    that afterwards, because a file with clock offsets might carry picosecond records too.
    """
    return b"3.0" + crinex[3:] if crinex[:20].split() == [b"3.1"] else crinex


def no_clock_records(text):
    """True when no epoch line carries a receiver clock offset (columns 42 on of a RINEX 3/4 epoch line)."""
    return not any(line.startswith(">") and line[41:].strip() for line in text.splitlines())


def observation_text(raw):
    """A gzipped Compact RINEX observation file, decoded to RINEX text."""
    import hatanaka  # only this job needs it; the tests and the dashboard never decode a file
    crinex = gzip.decompress(raw)
    bundled = tuple(int(part) for part in hatanaka.rnxcmp_version.split("."))
    readable = crinex_as_30(crinex) if bundled < CRINEX_31_FROM else crinex
    text = hatanaka.crx2rnx(readable).decode("ascii", "replace")
    if readable is not crinex and not no_clock_records(text):
        raise ValueError("a Compact RINEX 3.1 file with receiver clock offsets: hatanaka needs RNXCMP 4.2.0 to read it")
    return text


def read_station(station, day, folder):
    """{station, file, read, note, bands, seen} for one station's file for the day."""
    doy = day.timetuple().tm_yday
    url = BKG_OBS.format(year=day.year, doy=doy, station=station)
    row = {"station": station, "file": url.rsplit("/", 1)[1], "read": False, "note": "", "bands": [], "seen": {}}
    try:
        reply = requests.get(url, timeout=120)
    except requests.RequestException as error:
        row["note"] = f"not fetched: {type(error).__name__}"
        return row
    if reply.status_code != 200:
        row["note"] = f"not at BKG (HTTP {reply.status_code})"
        return row
    saved = Path(folder) / row["file"]
    saved.write_bytes(reply.content)
    try:
        text = observation_text(saved.read_bytes())
    except Exception as error:  # a broken file skips that station, as a missing one does; the output says why
        row["note"] = f"not read: {error}"
        return row
    row.update(read=True, bands=bands_recorded(text), seen=bands_seen(text))
    return row


def payload(day, checked, declared, stations, satellites):
    """The JSON the job writes: every declared or heard signal ID, with what each station heard and the verdict."""
    read = [row for row in stations if row["read"]]
    verdicts = compare(declared, [(row["bands"], row["seen"]) for row in read])
    rows = []
    for sid, verdict in verdicts.items():
        seen = {}
        for row in read:
            for band, epochs in row["seen"].get(sid, {}).items():
                seen.setdefault(band, {})[row["station"]] = epochs
        rows.append({"signal_id": sid, "satellite": satellites.get(sid, ""), "declared": declared.get(sid, []),
                     "seen": {band: seen[band] for band in sorted(seen)}, "verdict": verdict})
    return {"day": day.isoformat(), "checked": checked,
            "stations": [{key: row[key] for key in ("station", "file", "read", "note", "bands")} for row in stations],
            "satellites": rows}


def summary(result):
    """One line per satellite, for the job log."""
    lines = [f"Signals as declared, {result['day']}"]
    lines += [f"  {row['station']}: " + (", ".join(row["bands"]) if row["read"] else row["note"])
              for row in result["stations"]]
    for row in result["satellites"]:
        said = "; ".join(f"{band} {word}" for band, word in row["verdict"].items())
        lines.append(f"  {row['signal_id']} {row['satellite']}: {said}")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--day", required=True, type=lambda s: datetime.strptime(s, "%Y-%m-%d").date(),
                        help="the UTC day to check, as YYYY-MM-DD")
    parser.add_argument("--out", required=True, help="where to write the JSON")
    arguments = parser.parse_args()
    checked = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with tempfile.TemporaryDirectory(prefix="signals-") as folder:
        stations = [read_station(station, arguments.day, folder) for station in SIGNALS_STATIONS]
    names = {row["signal_id"]: row["satellite"] for row in read_table(REGISTRY_DECLARED_SIGNALS_FILE)}
    result = payload(arguments.day, checked, declared_signals(), stations, names)
    Path(arguments.out).write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(summary(result))
    if not any(row["read"] for row in stations):
        sys.exit("No station's file could be read for this day.")
