"""Every satellite's newest broadcast health in BKG's two live copies (real-time and hourly) for today and yesterday
(UTC), held so that a visitor does not wait for the download: BKG took between 3 and 40 s a file on 24 Dec 2026.
The dashboard asks through statuses(); the status engine (scripts/almanac_status.py) reads once, through read(). Both
get their answer from the same rule, analysis/broadcast_orbit.py newest_health.

A copy held is served at once. Once it is EVERY old, the next visit starts one download behind the page; the page
keeps saying the time of the newest record it shows, so an older copy never passes for a newer one. A copy past OLDEST
is not served: that visitor waits for the download, as every visitor did before. A file that has not changed since it
was last read is not downloaded again.
The last copy is also saved to a file outside the repository, as data/celestrak.py's is, so a restarted dashboard
starts from it.
"""
import gzip
import hashlib
import json
import logging
import os
import threading
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from analysis.broadcast_orbit import FIT, HEARD_WITHIN, newest_health, read_messages
from evidence.settings import BROADCAST_HOURLY_SOURCE, BROADCAST_REALTIME_SOURCE

LOG = logging.getLogger(__name__)
EVERY = timedelta(minutes=20)   # between two tries, failed or not
OLDEST = timedelta(seconds=FIT)   # a navigation message is used for 4 hours: a receiver would go by nothing older either
SAVED = Path.home() / ".cache" / "gnss-health-monitor" / "broadcast_live.json"

NOTHING = {"statuses": {}, "judged": []}   # what no file read says

_held = None   # (an answer of read(), when it was read), replaced whole, never changed; None before the first visit
_tried = None   # when the last download was started
_loading = threading.Lock()
_reading = threading.Lock()   # held while downloading: one at a time
_files = {}   # {address: (its ETag, its SHA-256, read_messages() of it)}: what BKG need not send again


def statuses():
    """{"statuses": {signal ID: newest_health row, with its file's "sha256"}, "judged": the constellation letters in
    which a satellite missing from them was not heard for a day}. Just after midnight today's files hold only
    minutes of messages, hence yesterday's too. NOTHING when none can be read. Shared by every visitor: not to be
    changed."""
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
            _refresh(now, (NOTHING, now))
        return _held[0]


def _servable(held, now):
    return abs(now - held[1]) <= OLDEST   # abs: the server's clock may be set back a little after a copy is read


def _due(held, now):
    return abs(now - max(held[1], _tried or held[1])) >= EVERY


def _behind(now):
    """A refresh behind the page. The caller took _reading for it."""
    try:
        if _due(_held, now):   # not when another refresh ended between the caller's look and its taking the lock
            _refresh(now, _held)
    except Exception as error:   # it must never take the page down; the next one retries
        LOG.warning("BKG real-time copy not refreshed: %s", error)
    finally:
        _reading.release()


def _refresh(now, before):
    """Read both days and hold the answer."""
    global _held, _tried
    _tried = now
    _held = read(now, before)
    if _held[0]["statuses"]:
        _save(_held)


def read(now, before):
    """(the answer statuses() describes, when it was read) from the four files. For a file that cannot be read now, the
    messages it gave last time count, or, where this process has none, what `before` says of those two days."""
    today, yesterday = now.date(), now.date() - timedelta(days=1)
    addresses = [(day, source, source[1].format(year=day.year, doy=day.timetuple().tm_yday))
                 for day in (yesterday, today) for source in (BROADCAST_HOURLY_SOURCE, BROADCAST_REALTIME_SOURCE)]
    for old in set(_files) - {address for _, _, address in addresses}:
        del _files[old]
    with ThreadPoolExecutor(len(addresses)) as pool:   # side by side: a first visitor may be waiting
        answered = list(pool.map(_file, [address for _, _, address in addresses]))
    # with no file of today read, nothing here is news: the copy held keeps its age
    new = any(read_it and day == today for (day, _, _), read_it in zip(addresses, answered))
    copies, whole = {}, []
    for (_, source, address), read_it in zip(addresses, answered):
        if read_it or (new and address in _files):
            name = address.rsplit("/", 1)[1]
            copies[name] = _files[address]
            if source is BROADCAST_HOURLY_SOURCE:
                whole.append(name)
    seen = {}   # {constellation letter: its newest message in the last reading}
    for signal_id, row in before[0]["statuses"].items():
        seen[signal_id[0]] = max(seen.get(signal_id[0], row["newest"]), row["newest"])
    found, judged = newest_health({name: messages for name, (_, _, messages) in copies.items()},
                                  now.astimezone(timezone.utc).replace(tzinfo=None), whole, seen)
    for row in found.values():
        row["sha256"] = copies[row["file"]][1] if row["file"] else None
    if len(copies) < len(addresses):
        ends = dict(seen)
        for signal_id, row in found.items():
            ends[signal_id[0]] = max(ends.get(signal_id[0], row["newest"]), row["newest"])
        for signal_id, row in before[0]["statuses"].items():
            if (row["newest"].date() >= yesterday and row["newest"] > ends[signal_id[0]] - HEARD_WITHIN
                    and (signal_id not in found or row["newest"] > found[signal_id]["newest"])):
                found[signal_id] = row
        # The file not read may be the one that heard a satellite, so none is newly called silent.
        heard = {signal_id[0] for signal_id in found}
        judged = [] if new else [letter for letter in before[0]["judged"] if letter in heard]
    return {"statuses": found, "judged": judged}, now if new else before[1]


def _file(address):
    """Whether this file could be read: its messages are then in _files, downloaded only when BKG has a new one."""
    held = _files.get(address)
    try:
        reply = requests.get(address, timeout=8, headers={"If-None-Match": held[0]} if held and held[0] else {})
        if held and reply.status_code == 304:
            return True
        reply.raise_for_status()
        messages = read_messages(gzip.decompress(reply.content).decode("ascii", "replace"))
        if messages:   # a file with none says nothing, least of all that nobody was heard
            _files[address] = (reply.headers.get("ETag"), hashlib.sha256(reply.content).hexdigest(), messages)
        return bool(messages)
    except (requests.RequestException, OSError, EOFError, zlib.error, ValueError, OverflowError, IndexError, StopIteration):
        return False


def _save(held):
    """Write the copy to SAVED, whole or not at all. An unwritable disk costs only the saved copy."""
    try:
        SAVED.parent.mkdir(parents=True, exist_ok=True)
        spare = SAVED.with_suffix(".tmp")
        spare.write_text(json.dumps({**held[0], "read": held[1].isoformat(), "statuses": {
            signal_id: {**row, "newest": row["newest"].isoformat()}
            for signal_id, row in held[0]["statuses"].items()}}))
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
        rows = {signal_id: {**row, "newest": datetime.fromisoformat(row["newest"])}
                for signal_id, row in saved["statuses"].items()}
        return {"statuses": rows, "judged": saved["judged"]}, read
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return NOTHING, datetime.min.replace(tzinfo=timezone.utc)
