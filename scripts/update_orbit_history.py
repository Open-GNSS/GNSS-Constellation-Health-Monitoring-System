#!/usr/bin/env python3
"""
Update orbit history data from Space-Track.

Usage:
    python scripts/update_orbit_history.py --username YOUR_USERNAME --password YOUR_PASSWORD
    
Or set environment variables:
    SPACETRACK_USERNAME=your_username
    SPACETRACK_PASSWORD=your_password
    python scripts/update_orbit_history.py

Or keep them in the git-ignored .env (see .env.example) and load it first:
    set -a; . ./.env; set +a

Each satellite is one query: from the newest day already in history or, for one with no history yet, from its
launch day (never further back than the window).
If ORBIT_HISTORY_DIR has no seeded history files, it stops and asks for a one-time bootstrap copy.

Or the script will automatically read from .streamlit/secrets.toml if available.
"""

import argparse
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent.parent))

import tomllib

from almanac import facts, snapshot as almanac_snapshot
from almanac.settings import LAUNCH_KIND
from config.config import BEIDOU3_SATS, MEO_SATS, NAVIK_SATS, QZSS_SATS
from data import celestrak, spacetrack
from data.orbit_history import (
    history_key,
    get_data_file_path,
    load_orbit_history,
    save_orbit_history,
    HISTORY_DIR,
)
from evidence.registry_settings import REGISTRY_SATELLITES_FILE, REGISTRY_SIGHTINGS_FILE
from evidence.registry_tables import read_table

SPACETRACK_LOGIN_URL = spacetrack.LOGIN
SPACETRACK_LOGOUT_URL = spacetrack.LOGOUT
# Pause between Space-Track queries to stay below the service limits.
SPACETRACK_QUERY_DELAY_SECONDS = 3

# The archive job's copy of CelesTrak's GNSS group on branch orbit-data: GitHub, never CelesTrak itself.
GNSS_GROUP_COPY_URL = celestrak.COPY_URL


def print_actions_annotation(level: str, message: str) -> None:
    """Print a GitHub Actions annotation when running in Actions."""
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::{level}::{message}")


def load_credentials_from_secrets():
    """
    Load Space-Track credentials from .streamlit/secrets.toml file.
    
    Returns:
        tuple: (username, password) or (None, None) if not found
    """
    secrets_path = Path(__file__).parent.parent / ".streamlit" / "secrets.toml"
    
    if not secrets_path.exists():
        return None, None
    
    try:
        with open(secrets_path, 'rb') as f:
            secrets = tomllib.load(f)

        if 'spacetrack' in secrets:
            username = secrets['spacetrack'].get('username')
            password = secrets['spacetrack'].get('password')
            if username and password:
                return username, password
        
        username = secrets.get('SPACETRACK_USERNAME') or secrets.get('spacetrack_username')
        password = secrets.get('SPACETRACK_PASSWORD') or secrets.get('spacetrack_password')
        
        return username, password
    except Exception as e:
        print(f"⚠️  Could not read secrets.toml: {e}")
        return None, None


def fetch_gp_history_for_satellite(
    session: requests.Session, norad_id: int, start_date: str, end_date: str
) -> list:
    """
    Fetch GP history for a single satellite from Space-Track.
    
    Returns:
        List of GP records as dicts
    """
    gp_url = (
        f"https://www.space-track.org/basicspacedata/query/class/gp_history/"
        f"EPOCH/{start_date}--{end_date}/NORAD_CAT_ID/{norad_id}/orderby/EPOCH asc/format/json"
    )

    resp = session.get(gp_url, timeout=120)
    if resp.status_code != 200:
        error = requests.HTTPError(f"Failed to fetch GP data for {norad_id}: HTTP {resp.status_code}")
        error.response = resp
        raise error

    return resp.json()


def parse_epoch(epoch: str):
    """Parse an EPOCH string into an aware UTC datetime."""
    if not epoch:
        return None
    try:
        at = datetime.fromisoformat(epoch.replace("Z", "+00:00"))
    except ValueError:
        return None
    # Space-Track's EPOCH carries no offset and is UTC; read as local time it would shift by hours.
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def newest_epoch_date(rows: list) -> str | None:
    """Return YYYY-MM-DD for the newest EPOCH in rows."""
    newest = None
    for row in rows:
        parsed = parse_epoch(row.get("EPOCH"))
        if parsed and (newest is None or parsed > newest):
            newest = parsed
    if newest is None:
        return None
    return newest.strftime("%Y-%m-%d")


def merge_rows_by_epoch(existing_rows: list, new_rows: list, cutoff: datetime) -> list:
    """Merge GP rows by EPOCH, keep the newest value per EPOCH, oldest first."""
    deduped = {}
    epochs = {}
    for row in existing_rows:
        epoch = row.get("EPOCH")
        parsed = parse_epoch(epoch)
        if epoch and parsed and parsed >= cutoff:
            deduped[epoch] = row
            epochs[epoch] = parsed
    for row in new_rows:
        epoch = row.get("EPOCH")
        parsed = parse_epoch(epoch)
        if epoch and parsed and parsed >= cutoff:
            deduped[epoch] = row
            epochs[epoch] = parsed
    ordered_epochs = sorted(epochs.keys(), key=lambda epoch: epochs[epoch])
    return [deduped[epoch] for epoch in ordered_epochs]


def is_busy_error(error: Exception) -> bool:
    """True when Space-Track asked us to back off for this run."""
    if isinstance(error, (requests.Timeout, requests.ConnectionError)):
        return True
    if isinstance(error, requests.HTTPError):
        response = getattr(error, "response", None)
        status_code = getattr(response, "status_code", None)
        if status_code == 429:
            return True
        if isinstance(status_code, int) and 500 <= status_code <= 599:
            return True
    return False


def launch_days() -> dict:
    """{catalogue number: launch day, or None when none is held} for every satellite in the registry."""
    # The registry's own first: a satellite just added back is still unknown in the Almanac when this job starts with it.
    held = {**facts.held(LAUNCH_KIND, None), **facts.held(LAUNCH_KIND, almanac_snapshot.read()["snapshot"])}
    return {int(row["catalogue_no"]): date.fromisoformat(held[row["svn"]]["date"]) if row["svn"] in held else None
            for name in (REGISTRY_SIGHTINGS_FILE, REGISTRY_SATELLITES_FILE)
            for row in read_table(name) if row["catalogue_no"]}


def update_constellation_gp_history(
    constellation_name: str,
    sat_dict: dict,
    session: requests.Session,
    days: int = 365,
    verbose: bool = True,
    query_state: dict | None = None,
):
    """
    Update orbit history data for a constellation using Space-Track.
    
    Args:
        constellation_name: 'navic', 'qzss', or 'beidou3'
        sat_dict: Dictionary of satellite_name -> norad_id
        session: Authenticated Space-Track session
        days: Number of days to keep in the orbit history window
        verbose: Print progress messages
    """
    if query_state is None:
        query_state = {"queries_made": 0}

    if verbose:
        print(f"\n{'='*60}")
        print(f"Updating GP History for {constellation_name.upper()}")
        print(f"{'='*60}")

    end_date = datetime.now(timezone.utc)
    # From midnight, as the whole-window download did, so no row of the first day is dropped.
    cutoff_date = (end_date - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff_str = cutoff_date.strftime("%Y-%m-%d")
    end_str = end_date.strftime("%Y-%m-%d")

    if verbose:
        print(f"Date range: {cutoff_str} to {end_str}")

    history = load_orbit_history(constellation_name)
    existing_data = history.get("satellites", {}) if isinstance(history, dict) else {}
    # Satellites not asked about this run keep their rows.
    satellite_data = {name: list(rows) for name, rows in existing_data.items()}

    sat_items = [(sat_name, norad_id) for sat_name, norad_id in sat_dict.items() if norad_id is not None]
    total_satellites = len(sat_items)
    processed_satellites = 0
    busy_stop = False
    no_records = []   # asked about, and no orbit record came back
    launched = launch_days()

    for index, (sat_name, norad_id) in enumerate(sat_items):
        existing_rows = list(existing_data.get(sat_name, []))
        newest = newest_epoch_date(existing_rows)
        if not newest:
            # Newly added: its whole history, once. ensure_seeded_history() keeps an empty folder from doing this for all.
            launch_day = launched.get(int(norad_id))
            newest = launch_day.isoformat() if launch_day else cutoff_str
        start_str = max(newest, cutoff_str)

        if query_state["queries_made"] > 0:
            time.sleep(SPACETRACK_QUERY_DELAY_SECONDS)
        query_state["queries_made"] += 1

        try:
            records = fetch_gp_history_for_satellite(
                session, norad_id, start_str, end_str
            )
            satellite_data[sat_name] = merge_rows_by_epoch(existing_rows, records, cutoff_date)
            processed_satellites += 1
            if newest_epoch_date(records) is None:
                no_records.append(sat_name)
        except Exception as e:
            satellite_data[sat_name] = existing_rows
            if verbose:
                print(f"     ⚠️  Error for {sat_name}: {e}")
            if is_busy_error(e):
                busy_stop = True
                for remaining_name, _ in sat_items[index + 1 :]:
                    satellite_data[remaining_name] = list(existing_data.get(remaining_name, []))
                break
            no_records.append(sat_name)

    for sat_name, _ in sat_items:
        satellite_data.setdefault(sat_name, list(existing_data.get(sat_name, [])))

    success = save_orbit_history(
        constellation_name, satellite_data, cutoff_str, end_str
    )

    if success and verbose and not busy_stop:
        total_records = sum(len(r) for r in satellite_data.values())
        print(f"✅ Saved GP history for {constellation_name} ({total_records} total records)")

    return {
        "saved": success,
        "busy_stop": busy_stop,
        "processed_satellites": processed_satellites,
        "total_satellites": total_satellites,
        "no_records": no_records,
    }


def outside_gnss_group(systems: dict) -> dict:
    """{key: {name: norad}} of each system's tracked satellites CelesTrak's GNSS group leaves out, read from the
    archive job's copy of the group. CelesTrak publishes no orbit for some of these (COSMOS 2460 and 2619 in
    Nov 2026), so Space-Track is their only history. Empty when the copy cannot be read."""
    try:
        reply = requests.get(GNSS_GROUP_COPY_URL, timeout=30)
        reply.raise_for_status()
        listed = {int(row["NORAD_CAT_ID"]) for row in reply.json()["rows"]}
    except (requests.RequestException, ValueError, KeyError, TypeError) as problem:
        words = f"No copy of CelesTrak's GNSS group ({problem}); MEO satellites outside it not fetched"
        print(f"⚠️  {words}")
        print_actions_annotation("warning", words)   # on the run's summary too: their histories miss this week
        return {}
    outside = {key: {name: norad for name, norad in sats.items() if norad is not None and int(norad) not in listed}
               for key, sats in systems.items()}
    return {key: sats for key, sats in outside.items() if sats}


def resolve_targets(constellation_arg: str) -> dict:
    """Resolve the selected constellation argument into target satellite groups. "all" is the three regional
    systems in full plus, of the MEO systems, only the tracked satellites outside CelesTrak's GNSS group: a few
    satellites, where the full systems would be about 30 each."""
    constellations = {
        "navic": NAVIK_SATS,
        "qzss": QZSS_SATS,
        "beidou3": BEIDOU3_SATS,
    }
    meo = {history_key(system): sats for system, sats in MEO_SATS.items()}
    all_constellations = {**constellations, **meo}
    if constellation_arg == "all":
        return {**constellations, **(outside_gnss_group(meo) if meo else {})}
    return {constellation_arg: all_constellations[constellation_arg]}


def ensure_seeded_history(targets: dict) -> None:
    """Require an existing history folder and seeded gp_history files before updating."""
    if HISTORY_DIR is None:
        raise RuntimeError("ORBIT_HISTORY_DIR is not set; point it at the seeded history folder.")
    if not HISTORY_DIR.exists():
        raise RuntimeError(f"ORBIT_HISTORY_DIR does not exist: {HISTORY_DIR}")
    if not HISTORY_DIR.is_dir():
        raise RuntimeError(f"ORBIT_HISTORY_DIR is not a folder: {HISTORY_DIR}")

    # Space-Track asks for history to be downloaded once: an empty or wrong folder must never start a full year for
    # every satellite. A system with no file yet (a newly tracked satellite's first year) is still fetched.
    if not any(HISTORY_DIR.glob("*_gp_history.json")):
        raise RuntimeError(
            f"{HISTORY_DIR} has no *_gp_history.json files. Seed history once, then rerun this updater."
        )


def main():
    parser = argparse.ArgumentParser(
        description="Update orbit history data for offline dashboard."
    )
    parser.add_argument('--username', '-u', 
                        default=os.environ.get('SPACETRACK_USERNAME'),
                        help='Space-Track username (or set SPACETRACK_USERNAME env var)')
    parser.add_argument('--password', '-p',
                        default=os.environ.get('SPACETRACK_PASSWORD'),
                        help='Space-Track password (or set SPACETRACK_PASSWORD env var)')
    parser.add_argument('--days', '-d', type=int, default=365,
                        help='Days of GP history to keep (default: 365)')
    parser.add_argument('--constellation', '-c', 
                        choices=['navic', 'qzss', 'beidou3', 'beidou3_meo', 'gps', 'glonass', 'galileo', 'all'],
                        default='all',
                        help='Constellation to update (default: all)')
    args = parser.parse_args()

    username = args.username
    password = args.password

    if not username or not password:
        secrets_username, secrets_password = load_credentials_from_secrets()
        if secrets_username and secrets_password:
            print("📂 Using credentials from .streamlit/secrets.toml")
            username = secrets_username
            password = secrets_password

    print(f"\n🛰️  GNSS Health Monitor - Data Update Script")
    print(f"   Timestamp: {datetime.now(timezone.utc).isoformat()}")

    targets = resolve_targets(args.constellation)
    try:
        ensure_seeded_history(targets)
    except RuntimeError as error:
        message = f"History seed check failed: {error}"
        print(message)
        print_actions_annotation("error", message)
        return 2

    exit_code = 0
    if not (username and password):
        message = "Space-Track: no login set; orbit history not updated"
        print(message)
        print_actions_annotation("error", message)
        return 2

    print("\n" + "="*60)
    print("UPDATING GP HISTORY DATA (Space-Track)")
    print("="*60)

    total_satellites = sum(
        1 for sat_dict in targets.values() for norad_id in sat_dict.values() if norad_id is not None
    )
    processed_satellites = 0
    no_records = []
    busy_stop = False
    login_refused = False
    save_failed = False

    session = requests.Session()
    try:
        try:
            response = session.post(
                SPACETRACK_LOGIN_URL,
                data={"identity": username, "password": password},
                timeout=30,
            )
        except requests.RequestException:
            response = None   # Space-Track did not answer: busy, never retried
        if response is None or response.status_code == 429 or response.status_code >= 500:
            busy_stop = True
        elif response.status_code != 200 or "Login Failed" in response.text:
            login_refused = True
        else:
            query_state = {"queries_made": 0}
            for name, sat_dict in targets.items():
                result = update_constellation_gp_history(
                    name,
                    sat_dict,
                    session,
                    days=args.days,
                    query_state=query_state,
                )
                processed_satellites += result["processed_satellites"]
                no_records += result["no_records"]
                if not result["saved"]:
                    save_failed = True
                if result["busy_stop"]:
                    busy_stop = True
                    break
    finally:
        try:
            session.get(SPACETRACK_LOGOUT_URL, timeout=30)
        except Exception:
            pass

    if login_refused:
        message = "Space-Track: login refused; orbit history not updated"
        print(message)
        print_actions_annotation("error", message)
        exit_code = 2
    if save_failed:
        message = "Orbit history could not be saved; see the errors above"
        print(message)
        print_actions_annotation("error", message)
        exit_code = 2
    if no_records:
        message = f"Space-Track: no orbit records received for {', '.join(no_records)}"
        print(message)
        print_actions_annotation("warning", message)
    if busy_stop:
        message = (
            f"Space-Track: busy; stopped after {processed_satellites} of {total_satellites} satellites"
        )
        print(message)
        print_actions_annotation("warning", message)

    print("\n" + "="*60)
    print("✅ DATA UPDATE COMPLETE" if exit_code == 0 else "⚠️ DATA UPDATE FINISHED WITH PROBLEMS (see above)")
    print("="*60)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
