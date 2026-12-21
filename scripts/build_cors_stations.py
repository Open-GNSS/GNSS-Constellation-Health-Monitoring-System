"""Fill the CORS check's station list with each station's IGc20 reference coordinates.

evidence/cors_stations.csv holds our choices (code, name, place, area) and, written here, the IGS's published reference:
the IGc20 solution that holds on the given day, its position at epoch 2020.0, velocity and antenna eccentricity. A
station gets coordinates only when IGc20 has that solution and needs no post-seismic model; otherwise the row says why
and the daily check reports the station with no data. To add a station, add a line with its first four columns and run:

    python scripts/build_cors_stations.py            # reads the three IGc20 files from files.igs.org
    python scripts/build_cors_stations.py --day 2026-12-20 --ssc IGc20.ssc --soln soln_IGc20.snx --psd psd_IGc20.snx
"""
import argparse
import csv
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from analysis import cors_check as cc  # noqa: E402
from ui import cors_settings as cs  # noqa: E402

COLUMNS = ("code", "name", "place", "area", "soln", "x", "y", "z", "vx", "vy", "vz", "epoch", "ecc_u", "ecc_n", "ecc_e",
           "source", "problem")
REFERENCE = COLUMNS[4:16]


def reference_fields(code4, coordinates, solutions, post_seismic, when):
    """{column: text} for the reference columns of station `code4` ("IISC") on `when` (UTC datetime), from the parsed
    IGc20 files (analysis/cors_check parse_*). Empty reference and a "problem" when there is no usable reference."""
    blank = {key: "" for key in REFERENCE}
    if code4 not in coordinates:
        return blank | {"problem": "not in IGc20"}
    soln = cc.solution_on(solutions.get(code4, []), when)
    if soln is None:
        return blank | {"problem": f"IGc20's discontinuity list has no solution for {when:%Y-%m-%d}"}
    if soln not in coordinates[code4]["solutions"]:
        start = next(s for n, s, _ in solutions[code4] if n == soln)
        return blank | {"problem": f"IGc20 has no coordinates for solution {soln}, which starts {start:%Y-%m-%d} "
                                   "(a discontinuity after IGc20's input data ended)"}
    if code4 in post_seismic:
        return blank | {"problem": "its IGc20 position needs the post-seismic deformation model, not applied yet"}
    est = coordinates[code4]["solutions"][soln]
    ecc = next(((u, n, e) for start, end, u, n, e in coordinates[code4]["eccentricity"]
                if (start is None or start <= when) and (end is None or when < end)), (0.0, 0.0, 0.0))
    return {"soln": str(soln), **{k: f"{est[k]:.5f}" for k in ("x", "y", "z")},
            **{k: f"{est[k]:.8f}" for k in ("vx", "vy", "vz")}, "epoch": est["epoch"].date().isoformat(),
            "ecc_u": f"{ecc[0]:.4f}", "ecc_n": f"{ecc[1]:.4f}", "ecc_e": f"{ecc[2]:.4f}",
            "source": f"IGc20 solution {soln} ({cs.IGC20_URL}, read {when:%Y-%m-%d})", "problem": ""}


def _read(path_or_name):
    if path_or_name and Path(path_or_name).exists():
        return Path(path_or_name).read_text(encoding="ascii", errors="replace")
    reply = requests.get(cs.IGC20_URL + path_or_name, timeout=120)
    reply.raise_for_status()
    return reply.text


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--day", type=lambda s: datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc),
                        default=datetime.now(timezone.utc), help="the day the solution must hold on (default today)")
    parser.add_argument("--ssc", default=cs.IGC20_FILES["coordinates"])
    parser.add_argument("--soln", default=cs.IGC20_FILES["solutions"])
    parser.add_argument("--psd", default=cs.IGC20_FILES["post_seismic"])
    args = parser.parse_args()
    coordinates = cc.parse_coordinates(_read(args.ssc))
    solutions = cc.parse_solutions(_read(args.soln))
    post_seismic = cc.parse_post_seismic(_read(args.psd))
    with open(cs.STATIONS_CSV, newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        row.update(reference_fields(row["code"][:4], coordinates, solutions, post_seismic, args.day))
    with open(cs.STATIONS_CSV, "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows({key: row.get(key, "") for key in COLUMNS} for row in rows)
    usable = sum(not row["problem"] for row in rows)
    print(f"{usable} of {len(rows)} stations have an IGc20 reference on {args.day:%Y-%m-%d}")
    for row in rows:
        if row["problem"]:
            print(f"  {row['code']}: {row['problem']}")


if __name__ == "__main__":
    main()
