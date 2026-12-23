"""Every satellite's newest broadcast record in BKG's real-time copies for today and yesterday (UTC), held so that a
visitor does not wait for the download: BKG took between 3 and 40 s a file on 24 Dec 2026.

A copy held is served at once. Once it is EVERY old, the next visit starts one download behind the page; the page
keeps saying the time of the newest record it shows, so an older copy never passes for a newer one. A copy past OLDEST
is not served: that visitor waits for the download, as every visitor did before.
The last copy is also saved to a file outside the repository, as data/celestrak.py's is, so a restarted dashboard
starts from it.
"""
import gzip
import json
import logging
import os
import threading
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from analysis.broadcast_orbit import FIT, read_status
from evidence.settings import BROADCAST_REALTIME_SOURCE

LOG = logging.getLogger(__name__)
EVERY = timedelta(minutes=20)   # between two tries, failed or not
OLDEST = timedelta(seconds=FIT)   # a navigation message is used for 4 hours: a receiver would go by nothing older either
SAVED = Path.home() / ".cache" / "gnss-health-monitor" / "broadcast_live.json"

_held = None   # ({signal ID: read_status row}, when it was read), replaced whole, never changed; None before the first visit
_tried = None   # when the last download was started
_loading = threading.Lock()
_reading = threading.Lock()   # held while downloading: one at a time


def statuses():
    """{signal ID: read_status row}, a satellite's newest record across both days, so one is missing only when it sent
    nothing for a day or more. Just after midnight today's copy holds only minutes of messages, hence yesterday's too.
    {} when neither can be read. Shared by every visitor: not to be changed."""
    global _held
    with _loading:
        if _held is None:
            _held = _load()
    now, held = datetime.now(timezone.utc), _held
    if _servable(held, now):
        if _due(held, now) and _reading.acquire(blocking=False):
            try:
                threading.Thread(target=_behind, args=(now,), daemon=True).start()
            except RuntimeError:   # the server has no thread to spare: the next visit tries again
                _reading.release()
        return held[0]
    with _reading:   # visitors who come together wait for one download
        now = datetime.now(timezone.utc)
        if not _servable(_held, now):
            _read(now, ({}, now))
        return _held[0]


def _servable(held, now):
    return abs(now - held[1]) <= OLDEST   # abs: the server's clock may be set back a little after a copy is read


def _due(held, now):
    return abs(now - max(held[1], _tried or held[1])) >= EVERY


def _behind(now):
    """A refresh behind the page. The caller took _reading for it."""
    try:
        if _due(_held, now):   # not when another refresh ended between the caller's look and its taking the lock
            _read(now, _held)
    except Exception as error:   # it must never take the page down; the next one retries
        LOG.warning("BKG real-time copy not refreshed: %s", error)
    finally:
        _reading.release()


def _read(now, before):
    """Download both days and hold what they say. What a file that cannot be read would have said stays as it was in
    `before`, for records of those two days."""
    global _held, _tried
    _tried = now
    today, yesterday = now.date(), now.date() - timedelta(days=1)
    earlier, latest = _day(yesterday), _day(today)
    copies, read = [earlier or {}, latest or {}], now
    if earlier is None or latest is None:
        copies.insert(0, {signal_id: row for signal_id, row in before[0].items() if row["newest"].date() >= yesterday})
    if latest is None:
        read = before[1]   # nothing newer was read: the copy keeps its age
    found = {}
    for copy in copies:
        for signal_id, row in copy.items():
            if signal_id not in found or row["newest"] >= found[signal_id]["newest"]:
                found[signal_id] = row
    _held = (found, read)
    if found:
        _save(_held)


def _day(day):
    """read_status of one day's file, or None when it cannot be read."""
    try:
        reply = requests.get(BROADCAST_REALTIME_SOURCE[1].format(year=day.year, doy=day.timetuple().tm_yday), timeout=8)
        reply.raise_for_status()
        return read_status(gzip.decompress(reply.content).decode("ascii", "replace"))
    except (requests.RequestException, OSError, EOFError, zlib.error, ValueError, IndexError, StopIteration):
        return None


def _save(held):
    """Write the copy to SAVED, whole or not at all. An unwritable disk costs only the saved copy."""
    try:
        SAVED.parent.mkdir(parents=True, exist_ok=True)
        spare = SAVED.with_suffix(".tmp")
        spare.write_text(json.dumps({"read": held[1].isoformat(), "statuses": {
            signal_id: {**row, "newest": row["newest"].isoformat()} for signal_id, row in held[0].items()}}))
        os.replace(spare, SAVED)
    except OSError as error:
        LOG.warning("BKG real-time copy not saved: %s", error)


def _load():
    """The saved copy, or an empty one too old to serve when there is none to read."""
    try:
        saved = json.loads(SAVED.read_text())
        read = datetime.fromisoformat(saved["read"])
        if read.tzinfo is None or not saved["statuses"]:
            raise ValueError("not a copy this module saved")
        return {signal_id: {**row, "newest": datetime.fromisoformat(row["newest"])}
                for signal_id, row in saved["statuses"].items()}, read
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}, datetime.min.replace(tzinfo=timezone.utc)
