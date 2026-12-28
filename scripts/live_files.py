"""Fetch what changes through the day and send it to the Almanac (docs/almanac.md › Files; .github/workflows/live-files.yml).

    python scripts/live_files.py [--newer-orbits]

broadcast_live   every satellite's newest broadcast health, from BKG's two live copies (data/broadcast_live.py read()).
newer_orbits     with --newer-orbits: Space-Track's record of each tracked satellite whose record from CelesTrak is
                 ORBIT_ALERT_DAYS old (data/spacetrack.py). At most one download in EVERY: no other job asks for current
                 records. The two that log in for records of another kind (OTHER_LOGINS), which has a limit of its own, are
                 left about EVERY either side of the time the clock starts them; when they really log in, or a run started
                 by hand, is not known here. The time of the last try is in the file itself, and is sent before the try is
                 made: a run that cannot read it, or cannot say that it is about to ask, does not ask.

A source that does not answer leaves the last file standing, with its own time. The run fails only when the Almanac cannot
be read, does not take a file or cannot keep its private copy; the clock's watch says when a file has stopped changing (evidence/schedule.json).
"""
import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from almanac import files  # noqa: E402
from data import broadcast_live, spacetrack  # noqa: E402
from evidence.jobs import next_run, schedules  # noqa: E402
from evidence.settings import ORBIT_ALERT_DAYS  # noqa: E402
from orbit_ages import _tracked_satellites  # noqa: E402

BROADCAST, ORBITS = "broadcast_live", "newer_orbits"
LONGEST_RUN = timedelta(minutes=10)   # live-files.yml ends a run then
KEPT = timedelta(days=14)   # the weekly orbit history holds everything older, one missed Sunday included
OTHER_LOGINS = (("archive.yml", "launches"), ("orbit-history.yml", ""))   # (workflow, group) that log in to Space-Track


def current(name, listed):
    """The Almanac's current file of this name, or None when there is none. Raises FilesError when it cannot be read."""
    entry = listed.get((name, None))
    return files.fetch(entry) if entry else None


NOT_KEPT = []   # the files of this run whose private copy failed


def send(name, payload):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"{name}.json"
        path.write_text(json.dumps(payload))
        try:
            files.send([path])
        except files.NotKept as error:   # the pages have the file: the rest goes on, and the run ends red
            NOT_KEPT.append(name)
            print(f"::error::{name}: {error}")


def broadcast(clock, listed):
    """Send a new reading of BKG's live copies, unless no file of today could be read."""
    now = clock()
    saved = current(BROADCAST, listed)
    before = broadcast_live.from_saved(saved) if saved else (broadcast_live.NOTHING, datetime.min.replace(tzinfo=timezone.utc))
    held = broadcast_live.read(now, before)
    if held[1] == before[1] or not held[0]["statuses"]:
        print(f"::warning::BKG gave no file of today: {BROADCAST} stays as read {before[1]:%Y-%m-%d %H:%M} UTC")
        return
    send(BROADCAST, broadcast_live.as_saved(held))
    print(f"{BROADCAST}: {len(held[0]['statuses'])} satellites heard")


def another_logs_in(now):
    """Whether the clock starts another job that logs in within EVERY of now, before or after."""
    starts = (next_run(schedules(workflow).get(group, []), now - spacetrack.EVERY) for workflow, group in OTHER_LOGINS)
    return any(start and start <= now + spacetrack.EVERY for start in starts)


def old_records(now, copy):
    """The tracked catalogue numbers whose newest record, CelesTrak's or Space-Track's, is ORBIT_ALERT_DAYS old or missing."""
    newest = {norad: max(spacetrack._epoch(row["EPOCH"]) for row in rows) for norad, rows in spacetrack.state["rows"].items() if rows}
    for row in [*copy["rows"], *copy.get("outside_group", [])]:
        norad, at = int(row["NORAD_CAT_ID"]), spacetrack._epoch(row["EPOCH"])
        newest[norad] = max(newest.get(norad, at), at)
    return sorted({norad for _, _, norad in _tracked_satellites()
                   if norad not in newest or now - newest[norad] >= timedelta(days=ORBIT_ALERT_DAYS)})


def newer_orbits(clock, listed, login):
    """Ask Space-Track for the old records when that is due, and send what it said."""
    now = clock()
    saved, copy = current(ORBITS, listed), current("latest_gnss", listed)
    if saved:
        spacetrack.state.update(spacetrack.from_saved(saved))
    state = spacetrack.state
    if (state["tried"] and now - state["tried"] < spacetrack.EVERY) or (state["refused_until"] and now < state["refused_until"]):
        return print(f"{ORBITS}: not due, last tried {state['tried']:%H:%M} UTC, {state['note']}")
    if another_logs_in(now):
        return print(f"{ORBITS}: another job logs in to Space-Track within the hour")
    old = old_records(now, copy) if copy else []
    if not old:
        return print(f"{ORBITS}: no old record to ask for")
    # Counted as a refused login until the answer is on record: a run that dies in between never tries a refused one again.
    until = now + LONGEST_RUN + spacetrack.REFUSED_WAIT   # the login itself may come at any moment of this run
    send(ORBITS, {**spacetrack.as_saved(), "tried": now.isoformat(), "refused_until": until.isoformat()})
    now = clock()   # that send may have taken minutes
    spacetrack.refresh(old, now, login)
    state["tried"] = clock()   # the download comes after a login that may be slow: the hour starts here
    for norad, rows in state["rows"].items():
        newest = max(rows, key=lambda row: spacetrack._epoch(row["EPOCH"]))
        state["rows"][norad] = [row for row in rows if row is newest or now - spacetrack._epoch(row["EPOCH"]) < KEPT]
    send(ORBITS, spacetrack.as_saved())
    print(f"{ORBITS}: asked for {len(old)} satellites, {state['note']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--newer-orbits", action="store_true", help="ask Space-Track too, when due")
    args = parser.parse_args()
    failed = False
    parts = [broadcast]
    if args.newer_orbits:   # first: the Worker deletes no old file within two minutes of another send (files.js LIST_HELD_MS)
        parts.insert(0, lambda clock, listed: newer_orbits(clock, listed, (os.environ["SPACETRACK_USERNAME"], os.environ["SPACETRACK_PASSWORD"])))
    for part in parts:   # each on its own: one that fails does not stop the other
        try:
            part(lambda: datetime.now(timezone.utc), files.catalogue())
        except (files.FilesError, OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            failed = True
            print(f"::error::{type(error).__name__}: {error}")
    raise SystemExit(1 if failed or NOT_KEPT else 0)


if __name__ == "__main__":
    main()
