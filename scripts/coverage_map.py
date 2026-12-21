"""Work out each Geometry card constellation's daily coverage once, on GitHub (ui/coverage_data.py).

    python scripts/coverage_map.py --out-dir DIR [--day YYYY-MM-DD]

The UTC day's windows are written as one JSON file per card constellation and day (GPS-2026-12-19.json) on branch
coverage-data (.github/workflows/coverage-map.yml), on the detail grid; beside it the drawing grid's colours
(GPS-fine-2026-12-19.json, ui/nutshell_settings.py GEO_DRAW_DEG). A constellation whose drawing file fails keeps its
detail file: the card then draws the detail squares and says so. Without --day, the day uere_map makes: tomorrow from 20:00 UTC (the
23:35 run), else today (the 07:20 run, with yesterday's ionosphere map), so Overview and Geometry share theirs.
Space-Track is asked when SPACETRACK_USERNAME and SPACETRACK_PASSWORD are set, as on the server.
"""
import argparse
import json
import logging
import sys
import time
import warnings
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)

from almanac import snapshot as almanac_snapshot  # noqa: E402
from scripts import uere_map  # noqa: E402
from ui import coverage_data as cd, data, geometry_settings as gs, nutshell_settings as ns, time_range  # noqa: E402

ALMANAC_TIMEOUT = (10, 60)   # seconds to connect, to read


def _plain(value):
    if hasattr(value, "item"):
        return value.item()
    raise TypeError(f"{type(value).__name__} is not JSON")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--day", type=date.fromisoformat,
                        default=uere_map.file_day(datetime.now(timezone.utc)))
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    data.refresh()
    # Which satellites are in service comes from the Almanac. Without it the map would count every satellite, unlike
    # the Geometry page, so nothing is written: yesterday's files stay, the card says so with their date, and the job
    # fails for Healthchecks to report. A writer's wait, not a page's: the runner has no copy kept on disk.
    reading = almanac_snapshot.read(timeout=ALMANAC_TIMEOUT)
    if reading["snapshot"] is None:
        sys.exit(f"The Almanac's operating status could not be read ({reading.get('error')}); nothing written.")
    # Position error in metres beside PDOP: uere-model's inputs (ionosphere map, broadcast model and accuracies), asked
    # once. Without them the job stops, as uere_map does: the card shows metres, and yesterday's file says so dated.
    uere = uere_map.inputs(args.day)
    written = 0
    beidou_done = False
    for name in gs.PLACES:
        if name in ns.GEO_BEIDOU:
            if beidou_done:
                continue
            beidou_done = True
            other_name = next(p for p in ns.GEO_BEIDOU if p != name)
            try:
                result = data.load(name, time_range.DEFAULT_DAYS)
                other = data.load(other_name, time_range.DEFAULT_DAYS)
            except Exception as error:
                print(f"{ns.GEO_BEIDOU_NAME} not built: {type(error).__name__}: {error}", file=sys.stderr)
                continue
        else:
            try:
                result = data.load(name, time_range.DEFAULT_DAYS)
                other = None
            except Exception as error:
                print(f"{name} not built: {type(error).__name__}: {error}", file=sys.stderr)
                continue
        out = args.out_dir / f"{cd.day_file(name, args.day)}.json"
        started = time.perf_counter()
        try:
            payload = cd.build(name, result, args.day, reading=reading, other=other, uere=uere)
            out.write_text(json.dumps(payload, default=_plain, separators=(",", ":")))
        except Exception as error:
            print(f"{cd.file_name(name)} not built: {type(error).__name__}: {error}", file=sys.stderr)
            continue
        elapsed = time.perf_counter() - started
        print(f"{out.name}: {out.stat().st_size} bytes in {elapsed:.1f} s")
        written += 1
        started = time.perf_counter()
        fine_out = args.out_dir / f"{cd.fine_file(name, args.day)}.json"
        try:
            fine = cd.build_fine(name, result, args.day, payload, reading=reading, other=other, uere=uere)
            fine_out.write_text(json.dumps(fine, default=_plain, separators=(",", ":")))
            print(f"{fine_out.name}: {fine_out.stat().st_size} bytes in {time.perf_counter() - started:.1f} s")
        except Exception as error:
            print(f"{fine_out.name} not built: {type(error).__name__}: {error}", file=sys.stderr)

    if not written:
        sys.exit("No constellation could be built; nothing written.")
    print(f"Wrote {written} file(s) for {args.day.isoformat()}.")


if __name__ == "__main__":
    main()