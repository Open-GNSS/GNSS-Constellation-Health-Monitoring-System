"""Every satellite's newest broadcast health in BKG's two live copies (real-time and hourly) for today and yesterday
(UTC). Two jobs read them, through read(): scripts/live_files.py every 15 minutes, for the Almanac's file broadcast_live, and
the status engine (scripts/almanac_status.py). The dashboard asks through statuses(), which reads that file and never BKG.
All get their answer from the same rule, analysis/broadcast_orbit.py newest_health.

A copy held is served at once. EVERY after the last look, the next visit looks for a newer one behind the page; the page
keeps saying the time of the newest record it shows, so an older copy never passes for a newer one. A copy past OLDEST
is not served: that visitor waits for the look. read() does not download again a file that has not changed since it last
read it.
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

from almanac.files import FilesError
from analysis.broadcast_orbit import FIT, HEARD_WITHIN, newest_health, read_messages
from data import last_good
from evidence.settings import BROADCAST_HOURLY_SOURCE, BROADCAST_REALTIME_SOURCE

LOG = logging.getLogger(__name__)
EVERY = timedelta(minutes=5)   # between two looks at the Almanac's file, which a job makes every 15 minutes
OLDEST = timedelta(seconds=FIT)   # a navigation message is used for 4 hours: a receiver would go by nothing older either
SAVED = Path.home() / ".cache" / "gnss-health-monitor" / "broadcast_live.json"

NOTHING = {"statuses": {}, "judged": [], "messages": {}}   # what no file read says
LAST = "the last reading"   # its messages, among the files' own

_held = None   # (an answer of read(), when it was read), replaced whole, never changed; None before the first visit
_tried = None   # when the last look was started
_loading = threading.Lock()
_reading = threading.Lock()   # held while looking: one at a time
_files = {}   # {address: (its ETag, its SHA-256, read_messages() of it)}: what BKG need not send again


def statuses():
    """{"statuses": {signal ID: newest_health row, with its file's "sha256"}, "judged": the constellation letters in
    which a satellite missing from them was not heard for a day, "messages": for read()}. Just after midnight
    today's files hold only minutes of messages, hence yesterday's too. NOTHING when none can be read. Shared by every visitor: not to be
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
    with _reading:   # visitors who come together wait for one look
        now = datetime.now(timezone.utc)
        if not _servable(_held, now):
            _refresh(now)
            if not _servable(_held, now):
                _held = NOTHING, now   # nothing recent anywhere: asked for again EVERY from now
        return _held[0]


def ask_again():
    """Forget that nothing could be read: the next statuses() asks the Almanac at once. A copy held stays."""
    global _held
    with _loading:
        if _held is not None and not _held[0]["statuses"]:
            _held = None


def _servable(held, now):
    return abs(now - held[1]) <= OLDEST   # abs: the server's clock may be set back a little after a copy is read


def _due(held, now):
    return abs(now - max(held[1], _tried or held[1])) >= EVERY


def _behind(now):
    """A refresh behind the page. The caller took _reading for it."""
    try:
        if _due(_held, now):   # not when another refresh ended between the caller's look and its taking the lock
            _refresh(now)
    except Exception as error:   # it must never take the page down; the next one retries
        LOG.warning("broadcast health not refreshed: %s", error)
    finally:
        _reading.release()


def _refresh(now):
    """Hold the Almanac's current file, unless the copy held is newer or it cannot be read."""
    global _held, _tried
    _tried = now
    try:
        found = from_saved(last_good.current("broadcast_live"))
    except (FilesError, ValueError, KeyError, TypeError, AttributeError) as error:
        LOG.warning("broadcast health not read, the copy held is kept: %s", error)
        return
    if found[1] > _held[1] or not _held[0]["statuses"]:
        _held = found
        _save(found)


def read(now, before):
    """(the answer statuses() describes, when it was read) from the four files. For a file that cannot be read now, the
    messages it gave last time count, or, where this process has none, what `before` says: its "messages" are, for each
    satellite, the one that decided its health and the clear ones since. Without them a message only the unread file
    holds would be forgotten, and two "unhealthy" ones it stood between would look like two in a row."""
    today, yesterday = now.date(), now.date() - timedelta(days=1)
    addresses = [(day, source, source[1].format(year=day.year, doy=day.timetuple().tm_yday))
                 for day in (yesterday, today) for source in (BROADCAST_HOURLY_SOURCE, BROADCAST_REALTIME_SOURCE)]
    for old in set(_files) - {address for _, _, address in addresses}:
        del _files[old]
    with ThreadPoolExecutor(len(addresses)) as pool:   # side by side: a first visitor may be waiting
        answered = list(pool.map(_file, [address for _, _, address in addresses]))
    # with no file of today read, nothing here is news: the copy held keeps its age
    new = any(read_it and day == today for (day, _, _), read_it in zip(addresses, answered))
    clock = now.astimezone(timezone.utc).replace(tzinfo=None)
    copies, whole, end = {}, [], clock   # end: the clock, until today's hourly file gives its own
    for (day, source, address), read_it in zip(addresses, answered):
        if read_it or (new and address in _files):
            name = address.rsplit("/", 1)[1]
            copies[name] = _files[address]
            if source is BROADCAST_HOURLY_SOURCE:
                whole.append(name)
                end = None if day == today else end
    missing = len(copies) < len(addresses)
    heard = {name: satellites for name, (_, _, satellites) in copies.items()}
    if missing:
        heard[LAST] = before[0].get("messages", {})
    found, judged = newest_health(heard, clock, whole, end)
    for signal_id, row in found.items():
        if row["file"] == LAST:
            row["file"], row["sha256"] = (heard[LAST][signal_id][row["newest"]][key] for key in ("file", "sha256"))
        else:
            row["sha256"] = copies[row["file"]][1] if row["file"] else None
    if missing:
        for signal_id, row in before[0]["statuses"].items():
            # What the last reading heard holds, for the hours a reading may be served past the day a message counts.
            ours = found.get(signal_id)
            if row["newest"] > clock - HEARD_WITHIN - OLDEST and (
                    not ours or row["newest"] > ours["newest"] or (ours["health"] is None and row["health"] is not None)):
                found[signal_id] = row
        # The file not read may be the one that heard a satellite, so none is newly called silent.
        letters = {signal_id[0] for signal_id in found}
        judged = [] if new else [letter for letter in before[0]["judged"] if letter in letters]
    since = {signal_id: datetime.min if row["health"] is None else row["newest"] for signal_id, row in found.items()}
    messages = {}
    for name, satellites in heard.items():
        source = {} if name == LAST else {"file": name, "sha256": copies[name][1]}
        for signal_id, said in satellites.items():
            for at, message in said.items():
                if message["clear"] and at >= since.get(signal_id, datetime.max) and at > clock - HEARD_WITHIN - OLDEST:
                    held = messages.setdefault(signal_id, {})
                    if at not in held or message["health"] > held[at]["health"]:   # as newest_health does with two that differ
                        held[at] = {**message, **source}
    return {"statuses": found, "judged": judged, "messages": messages}, now if new else before[1]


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


def as_saved(held):
    """An answer of read() as JSON can hold it: what SAVED and the Almanac's file broadcast_live both are."""
    return {**held[0], "read": held[1].isoformat(), "statuses": {
        signal_id: {**row, "newest": row["newest"].isoformat()} for signal_id, row in held[0]["statuses"].items()},
        "messages": {signal_id: {at.isoformat(): message for at, message in said.items()}
                     for signal_id, said in held[0]["messages"].items()}}


def from_saved(saved):
    """as_saved() undone. Raises ValueError, KeyError, TypeError or AttributeError on anything else."""
    read = datetime.fromisoformat(saved["read"])
    if read.tzinfo is None or not saved["statuses"]:
        raise ValueError("not a copy this module saved")
    rows = {signal_id: {**row, "newest": datetime.fromisoformat(row["newest"])}
            for signal_id, row in saved["statuses"].items()}
    messages = {signal_id: {datetime.fromisoformat(at): message for at, message in said.items()}
                for signal_id, said in saved.get("messages", {}).items()}   # a copy saved before 27 Dec 2026 has none
    return {"statuses": rows, "judged": saved["judged"], "messages": messages}, read


def _save(held):
    """Write the copy to SAVED, whole or not at all. An unwritable disk costs only the saved copy."""
    try:
        SAVED.parent.mkdir(parents=True, exist_ok=True)
        spare = SAVED.with_suffix(".tmp")
        spare.write_text(json.dumps(as_saved(held)))
        os.replace(spare, SAVED)
    except OSError as error:
        LOG.warning("BKG real-time copy not saved: %s", error)


def _load():
    """The saved copy, or an empty one too old to serve when there is none to read."""
    try:
        return from_saved(json.loads(SAVED.read_text()))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return NOTHING, datetime.min.replace(tzinfo=timezone.utc)
