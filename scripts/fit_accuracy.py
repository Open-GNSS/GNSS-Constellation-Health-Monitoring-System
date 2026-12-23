"""How far fitted orbit records are from the broadcast orbit one, two and three days on (analysis/fit_accuracy.py).

    # one check day: records fitted 1-3 days before it, against its broadcast positions -> archive/orbits/fit-accuracy/
    python scripts/fit_accuracy.py measure --day 2026-12-20 --fitted-dir archive/orbits/fitted --out 2026-12-20.json
    # every check day in the archive (the newest FIT_ACCURACY_WINDOW_DAYS) -> fit_accuracy.json on branch orbit-checks
    ORBIT_HISTORY_DIR=archive/orbits/space-track-history python scripts/fit_accuracy.py sum --dir archive/orbits/fit-accuracy \
        --fitted-dir archive/orbits/fitted --out fit_accuracy.json

measure reads the day's IGS broadcast file as scripts/orbit_record_gap.py does (its saved copy, else a source).
sum leaves out the satellite-days the burn detector puts a burn in: on the orbit history (NavIC, QZSS, BeiDou-3) and on
the daily fitted records (every constellation).
"""
import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pandas as pd  # noqa: E402

from analysis import fit_accuracy  # noqa: E402
from analysis.broadcast_orbit import read_glonass, read_navigation  # noqa: E402
# the detector and its thresholds as the dashboard runs them on the orbit history
from analysis.history_run import _burn_rows, _detect, assess_constellation  # noqa: E402
from config.config import DEFAULT_PARAMS  # noqa: E402
from evidence.settings import FIT_ACCURACY_AGES, FIT_ACCURACY_WINDOW_DAYS, FIT_BURN_THRESHOLDS  # noqa: E402
from scripts import orbit_record_gap as org  # noqa: E402

BURN_CONSTELLATIONS = ("NavIC", "QZSS", "BeiDou-3")   # the ones analysis/history_run.py finds burns for


def _read(path):
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def positions(day, text):
    """{norad: [(utc, Earth-fixed xyz km)]} for each tracked satellite the day's broadcast file carries. The signal ID
    is the one the registry gives for that day, so a reused ID is matched to the satellite holding it then."""
    leap, broadcast, glonass = org.leap_seconds(text), read_navigation(text), read_glonass(text)
    out = {}
    for _, _, norad, signal_id in org.tracked(day):
        if not signal_id:
            continue
        if signal_id[0] == "R":
            out[norad] = org.glonass_samples(glonass, signal_id, day)
        elif signal_id in broadcast:
            out[norad] = org.broadcast_samples(broadcast[signal_id], signal_id, leap, day)
    return out


def fits_around(day, fitted_dir, today_fitted=None):
    """{date: fitted payload or None} for `day` and the FIT_ACCURACY_AGES days before it."""
    fits = {day - timedelta(days=back): _read(Path(fitted_dir) / f"{(day - timedelta(days=back)).isoformat()}.json")
            for back in range(max(FIT_ACCURACY_AGES) + 1)}
    if today_fitted:
        fits[day] = _read(today_fitted)
    return fits


def signals_then(days):
    """{ISO date: {norad: signal ID}} as the registry gives them now, for each ISO date."""
    return {when: {norad: signal_id for _, _, norad, signal_id in org.tracked(date.fromisoformat(when))}
            for when in days}


def _utc(moment):
    return pd.Timestamp(moment).to_pydatetime().replace(tzinfo=timezone.utc)


def history_burns(now):
    """[(satellite, window start, window end, 'the orbit history')]: every burn the dashboard's detector finds in the
    orbit history (ORBIT_HISTORY_DIR) of NavIC, QZSS and BeiDou-3."""
    out = []
    for name in BURN_CONSTELLATIONS:
        for _, burn in assess_constellation(name, now)["burns"].iterrows():
            out.append((burn["satellite"], _utc(burn["window_start"]), _utc(burn["window_end"]), "the orbit history"))
    return out


def fitted_burns(fitted_dir):
    """[(satellite, window start, window end, 'the daily fitted records')]: the same detector, run on each satellite's
    series of daily fitted records (every constellation) with the finer thresholds those allow (FIT_BURN_THRESHOLDS)."""
    rows = []
    for path in sorted(Path(fitted_dir).glob("*.json")):
        for satellite in (_read(path) or {}).get("satellites", []):
            row = satellite.get("row")
            if isinstance(row, dict) and satellite.get("satellite"):
                rows.append({"satellite": satellite["satellite"], "EPOCH": pd.Timestamp(row["EPOCH"]),
                             "SEMIMAJOR_AXIS": float(row["SEMIMAJOR_AXIS"]), "INCLINATION": float(row["INCLINATION"])})
    out = []
    for name, records in pd.DataFrame(rows, columns=["satellite", "EPOCH", "SEMIMAJOR_AXIS", "INCLINATION"]).groupby("satellite"):
        found = _burn_rows(name, _detect(records.sort_values("EPOCH").reset_index(drop=True),
                                          DEFAULT_PARAMS | FIT_BURN_THRESHOLDS),
                           lambda at: True)
        out += [(name, _utc(burn["window_start"]), _utc(burn["window_end"]), "the daily fitted records")
                for burn in found]
    return out


def days_in(folder, window_days):
    """The per-day payloads in `folder` from the newest window_days check days back."""
    payloads = [payload for path in sorted(Path(folder).glob("*.json")) if (payload := _read(path)) and "day" in payload]
    if not payloads:
        return []
    newest = max(date.fromisoformat(payload["day"]) for payload in payloads)
    return [payload for payload in payloads if (newest - date.fromisoformat(payload["day"])).days < window_days]


def _write(path, payload):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    steps = parser.add_subparsers(dest="step", required=True)
    one = steps.add_parser("measure", help="one check day")
    one.add_argument("--day", required=True, type=date.fromisoformat)
    one.add_argument("--fitted-dir", required=True, help="folder of each day's fitted JSON (archive/orbits/fitted)")
    one.add_argument("--today-fitted", help="this run's fitted JSON for --day, when it is not in --fitted-dir yet")
    one.add_argument("--file", help="a local RINEX 3 navigation file instead of the saved or downloaded one")
    one.add_argument("--out", required=True)
    every = steps.add_parser("sum", help="pool the check days")
    every.add_argument("--dir", required=True, help="folder of per-day files from measure")
    every.add_argument("--fitted-dir", required=True, help="folder of each day's fitted JSON, for burns between fits")
    every.add_argument("--out", required=True)
    arguments = parser.parse_args()
    now = datetime.now(timezone.utc)
    checked = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    if arguments.step == "measure":
        text = org.navigation_text(arguments.day, arguments.file)
        fits = fits_around(arguments.day, arguments.fitted_dir, arguments.today_fitted)
        payload = fit_accuracy.measure(arguments.day, fits, positions(arguments.day, text),
                                       signals_then([arguments.day.isoformat()])[arguments.day.isoformat()],
                                       FIT_ACCURACY_AGES, checked)
        measured = [entry for entry in payload["comparisons"] if "errors_km" in entry]
        print(f"{arguments.day}: {len(measured)} of {len(payload['comparisons'])} fitted records measured")
    else:
        days = days_in(arguments.dir, FIT_ACCURACY_WINDOW_DAYS)
        named_on = {entry["fitted_day"] for payload in days for entry in payload.get("comparisons", [])}
        named_on |= {payload["day"] for payload in days}
        payload = fit_accuracy.summed(days, history_burns(now) + fitted_burns(arguments.fitted_dir),
                                      signals_then(named_on), checked)
        print(f"{len(payload['check_days'])} check days, {len(payload['excluded'])} satellite-days left out")
    _write(arguments.out, payload)
