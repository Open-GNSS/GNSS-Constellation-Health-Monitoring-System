"""Daily UERE map for every constellation (per place, per window).

    python scripts/uere_map.py --out-dir DIR [--day YYYY-MM-DD] [--inputs-dir DIR]

--inputs-dir: one more file, uere-inputs-<day>.json, with what the maps were made from (made_from), so the day can be worked
out again. It is kept privately (docs/almanac.md › Files) and never published: some of it is not ours to hand out.
"""
import argparse
import functools
import gzip
import json
import logging
import os
import sys
import time
import warnings
import zlib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
from sgp4.exporter import export_tle

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)

from almanac import snapshot as almanac_snapshot  # noqa: E402
from analysis import uere_model as um  # noqa: E402
from data import last_good  # noqa: E402
from evidence.settings import BROADCAST_DLR_SOURCES, BROADCAST_SOURCES  # noqa: E402
from scripts import orbit_record_gap as org  # noqa: E402
from ui import data, geometry_data as gd, geometry_settings as gs  # noqa: E402
from ui import coverage_data as cd, uere_data, uere_settings as us  # noqa: E402

GPS_EPOCH = date(1980, 1, 6)


def _gps_week(day):
    return (day - GPS_EPOCH).days // 7


def _download_ionex(map_day):
    """Return (gim, source_name, file_name) or (None, None, None). gim holds the file's own text too, for made_from."""
    year, doy = map_day.year, map_day.timetuple().tm_yday
    week = _gps_week(map_day)
    for name, template in us.IONEX_SOURCES:
        url = template.format(year=year, doy=doy, week=week)
        try:
            reply = requests.get(url, timeout=(10, 120))
            if reply.status_code == 404:
                continue
            reply.raise_for_status()
            text = gzip.decompress(reply.content).decode("ascii", "replace")
            return {**um.read_ionex(text), "text": text}, name, Path(url).name
        except (requests.RequestException, OSError, EOFError, zlib.error, ValueError):   # cut short or corrupt: the next
            continue
    return None, None, None


def file_day(now):
    """The UTC day a run makes the file for: tomorrow from 20:00 UTC (the 23:30 run, so the page has one from midnight),
    else today (the 07:15 run remakes it with yesterday's ionosphere map, out by then; a late start still does)."""
    return (now + timedelta(hours=4)).date()


def _write(out, payload):
    """Write the JSON beside `out`, then rename it into place: a failed write never leaves a half file to publish."""
    part = out.with_suffix(".part")
    try:
        part.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    part.replace(out)


def _accuracy_dict(gap_payload):
    """{satellite: (signal ID, broadcast accuracy in metres)} from the orbit-gap rows. Stops the job when there are
    none: every satellite would otherwise take the assumed figure in place of its broadcast one, unsaid."""
    rows = gap_payload.get("satellites") if isinstance(gap_payload, dict) else None
    out = {row["satellite"]: (row.get("signal_id"), row.get("accuracy_m"))
           for row in rows or [] if isinstance(row, dict) and row.get("satellite")}
    if not out:
        sys.exit("The orbit-gap file (broadcast URA/SISA) could not be read; nothing written.")
    return out


def _coefficients(text):
    """read_iono_coefficients of a navigation file, or a RuntimeError naming the lines the maps need and it lacks."""
    coeffs = um.read_iono_coefficients(text)
    missing = [label for label in ("GPSA", "GPSB", "leap_seconds") if label not in coeffs]
    if missing:
        raise RuntimeError(f"no {', '.join(missing)} in its header")
    return coeffs


def broadcast_model(day):
    """(read_iono_coefficients of the day's navigation file, {"file", "day", "source"} naming the one read): DLR's
    merged file, else IGS's. A copy without the header lines the maps need is passed over, as DLR's for 11 and 15 Dec
    2026 were (no GPSA/GPSB). DLR's is never saved: the saved copies are IGS's, read by other jobs. Stops the job, naming
    both files, when neither can be used."""
    fields = {"year": day.year, "doy": day.timetuple().tm_yday}
    dlr, igs = (Path(sources[0][1].format(**fields)).stem for sources in (BROADCAST_DLR_SOURCES, BROADCAST_SOURCES))
    said = []
    for source in BROADCAST_DLR_SOURCES:
        try:
            name, content = org.fetch_first((source,), **fields)
            finished, why = org._finished_copy(day, content)
            if not finished:
                raise RuntimeError(why)
            coeffs = _coefficients(gzip.decompress(content).decode("ascii", "replace"))
        except (RuntimeError, ValueError) as error:   # ValueError: a number in the header that is not one
            said.append(f"{dlr} from {source[0]}: {error}")
            continue
        return coeffs, {"file": dlr, "day": day.isoformat(), "source": name}
    try:
        coeffs = _coefficients(org.navigation_text(day))
    except (RuntimeError, ValueError) as error:
        said.append(f"{igs}, or BKG's hourly copy: {error}")   # the hourly copy has none of these header lines
    else:
        print(f"Broadcast model from {igs}. Not usable: {' | '.join(said)}")
        return coeffs, {"file": igs, "day": day.isoformat(), "source": org.broadcast_source(day)}
    sys.exit(f"No usable broadcast navigation file for {day.isoformat()}; nothing written. {' | '.join(said)}")


def published():
    """(the orbit-gap file, the signals file), each asked for up to three times, as scripts/almanac_scores.py asks. Stops
    the job, saying why the last try failed, when either cannot be read or names no satellite: without the signals file
    every dual-frequency figure of the day would be written as unreadable."""
    said, hear = [], logging.Handler()
    hear.emit = lambda record: said.append(record.getMessage())
    last_good.LOG.addHandler(hear)
    logging.disable(logging.NOTSET)   # last_good logs why a read failed, as a warning
    try:
        for wait in (0, 20, 60):
            if wait:
                print(f"Not read: {why}. Asking again in {wait} s.", flush=True)
                time.sleep(wait)
                said.clear()
                last_good.ask_again()
            files = {"orbit-gap file": data.orbit_gap(), "signals file": data.signals_heard()}
            missing = [name for name, payload in files.items() if not payload.get("satellites")]
            if not missing:
                return tuple(files.values())
            why = f"{' and '.join(missing)} ({' | '.join(said) or 'no satellite in it'})"
    finally:
        logging.disable(logging.WARNING)
        last_good.LOG.removeHandler(hear)
    sys.exit(f"Not read: {why}. Asked three times; nothing written.")


def inputs(today):
    """What day_cases needs besides the satellites, for a file of `today`: {"gim", "coeffs", "map_day", "accuracy",
    "dual", "factors", "sources"}. The coverage map's job (scripts/coverage_map.py) asks the same. Stops the job when
    the ionosphere map, the broadcast coefficients, the broadcast accuracies or the signals heard cannot be read."""
    gim = source_name = ionex_file = map_day = None
    for back in range(1, us.IONEX_DAYS_BACK + 1):
        map_day = today - timedelta(days=back)
        gim, source_name, ionex_file = _download_ionex(map_day)
        if gim is not None:
            break
    if gim is None:
        sys.exit("No ionosphere map for the last few days; nothing written.")

    coeffs, model_file = broadcast_model(map_day)

    gap, signals = published()
    accuracy = _accuracy_dict(gap)
    sources = {
        "ionosphere": {"file": ionex_file, "day": map_day.isoformat(), "kind": "measured", "name": source_name},
        "broadcast_model": model_file,
        # which broadcast copy gave each constellation's URA/SISA (ui/data.py orbit_gap): {letter: source}
        "accuracy": gap.get("broadcast_source") or {},
        "signals_day": signals.get("day") if isinstance(signals, dict) else None,
    }
    return {"gim": gim, "coeffs": coeffs, "map_day": map_day, "accuracy": accuracy,
            "dual": gd.dual_frequency(signals), "factors": uere_data.dual_factors(signals), "sources": sources}


def made_from(day, got, counted, missing, snapshot):
    """What a day's maps were made from, whole: `got` is inputs(), `counted` {constellation: {name: EarthSatellite}},
    `missing` {constellation: what its map lists as left out}. A satellite is told by its catalogue number, never by a name, which can change; the Almanac's snapshot says which it is."""
    satellites = {}
    for constellation in filter(counted.get, data.SATELLITES):   # in the order the job sums them: another differs in the last digit
        for name, satellite in counted[constellation].items():
            signal_id, accuracy_m = got["accuracy"].get(name, (None, None))
            satellites[str(satellite.model.satnum)] = {
                "constellation": constellation, "orbit": export_tle(satellite.model), "signal_id": signal_id, "accuracy_m": accuracy_m,
                "dual_frequency": name in got["dual"], "dual_factor": got["factors"].get(name)}
    return {"schema": "uere-inputs/1", "private": True, "day": day.isoformat(), "made": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "code": os.getenv("GITHUB_SHA"), "run": os.getenv("GITHUB_RUN_ID"), "almanac_snapshot": snapshot["version"],
            "sources": got["sources"], "ionosphere_map": got["gim"]["text"], "broadcast_coefficients": got["coeffs"], "satellites": satellites,
            "missing": missing}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--day", type=lambda s: datetime.strptime(s, "%Y-%m-%d").date())
    parser.add_argument("--inputs-dir", type=Path)
    args = parser.parse_args()

    data.refresh()
    reading = almanac_snapshot.read(timeout=(10, 60))
    if reading["snapshot"] is None:
        sys.exit("Almanac not read: counted satellites would differ from the page; nothing written.")

    today = args.day or file_day(datetime.now(timezone.utc))
    got = inputs(today)
    gim, coeffs, map_day, accuracy, dual, factors = (got[k] for k in ("gim", "coeffs", "map_day", "accuracy", "dual",
                                                                       "factors"))
    sources_base = got["sources"]

    args.out_dir.mkdir(parents=True, exist_ok=True)
    load = functools.cache(data.load)   # once for the run: a later load can answer another orbit, and what is kept must be what every map counted
    written, counted, left_out = 0, {}, {}
    for name in gs.PLACES:
        t0 = time.perf_counter()
        try:
            result = load(name)
            own_names = cd.counted(result, name, reading)
            own = gd.satellites_from_history(result["history"], own_names)
            if not own:
                raise ValueError("no in-service satellites with orbit data")
            counted[name] = own
            others, missing = cd.others_in_service(name, reading, load)
            left_out[name] = missing
            counted = {**others, **counted}   # one whose own load failed can still be read for this map
            payload = uere_data.build(
                name, own, others, missing, dual, accuracy, gim, coeffs, today, map_day, sources_base, factors=factors,
            )
            out = args.out_dir / f"{us.file_name(name, today)}.json"
            _write(out, payload)
            written += 1
            print(f"{out.name}: {out.stat().st_size // 1024} KiB, {time.perf_counter() - t0:.1f} s")
        except Exception as error:
            print(f"{name}: skipped ({error})", file=sys.stderr)
    if written == 0:
        sys.exit(1)
    if args.inputs_dir:
        try:
            args.inputs_dir.mkdir(parents=True, exist_ok=True)
            _write(args.inputs_dir / f"uere-inputs-{today}.json", made_from(today, got, counted, left_out, reading["snapshot"]))
        except Exception as error:   # the maps are made and go out; the step that keeps this file then finds none and fails
            print(f"::error::What the maps were made from was not written: {type(error).__name__}: {error}")


if __name__ == "__main__":
    main()