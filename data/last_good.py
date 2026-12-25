"""One of our published JSON files, read from GitHub, with the last good copy kept in this process.

A failed read never replaces a copy that was read: the page keeps that copy, which carries its own date, and the rules
that judge its age go on judging it. On 25 Dec 2026 one refused download of orbit_gap.json was kept for 20 minutes as
"nothing in it", and moved five of the six scores.

A good copy is asked for again after `every` seconds, while the page waits, as before. After a failure the next try is
RETRY seconds later and behind the page, so nobody waits for a GitHub that does not answer. A copy lives in
memory alone: a process that has just started and cannot read a file has none (None), and its pages say so. A file named
by its day is let go once no page has asked for it for a day, or once GitHub answers that it is not there.
"""
import logging
import pickle
import threading
from time import monotonic

import requests

LOG = logging.getLogger(__name__)
RETRY = 60           # seconds before a failed read is tried again
TIMEOUT = 8
DROPPED_AFTER = 86_400   # a file named by its day is let go when no page has asked for it this long


class _File:
    def __init__(self):
        self.copy = None      # pickled, so every reader gets its own
        self.failed = False   # the last try did
        self.due, self.asked, self.may_be_missing = 0.0, 0.0, False
        self.trying = threading.Lock()


_kept, _guard = {}, threading.Lock()
_NOTHING = pickle.dumps(None)   # the copy of a file that is not made yet


def read(url, every, may_be_missing=False):
    """The JSON object at `url`, at most `every` seconds old while GitHub answers, else the last good copy, else None.
    may_be_missing: a 404 is an answer ("not made yet", None), as for a file named by its day, and not a failure."""
    now = monotonic()
    with _guard:
        for old in [key for key, file in _kept.items() if file.may_be_missing and now - file.asked > DROPPED_AFTER]:
            del _kept[old]
        file = _kept.setdefault(url, _File())
        file.asked, file.may_be_missing = now, may_be_missing
    if now >= file.due:
        if file.failed:
            if not file.trying.locked():
                threading.Thread(target=_try, args=(file, url, every, False), name="last-good", daemon=True).start()
        else:   # every reader waits for the first copy; for a newer one only one does, the others show the copy held
            _try(file, url, every, wait=file.copy is None)
    return None if file.copy is None else pickle.loads(file.copy)


def _try(file, url, every, wait):
    if not file.trying.acquire(blocking=wait):
        return
    try:
        if monotonic() < file.due:   # another reader has just tried
            return
        reply = requests.get(url, timeout=TIMEOUT)
        if file.may_be_missing and reply.status_code == 404:
            payload = None
        else:
            reply.raise_for_status()
            payload = reply.json()
            if not isinstance(payload, dict) or not payload:
                raise ValueError("not a JSON object with anything in it")
        file.copy, file.failed, file.due = pickle.dumps(payload), False, monotonic() + every
    except (requests.RequestException, ValueError) as error:
        file.failed, file.due = True, monotonic() + RETRY
        LOG.warning("%s not read, %s: %s", url, "last good copy kept" if file.copy else "no copy to keep", error)
    finally:
        file.trying.release()


def clear():
    """Forget every copy and every failure: the next read asks GitHub at once."""
    with _guard:
        _kept.clear()


def ask_again():
    """Forget the failures of files with no copy held, and those not made yet: the next read asks GitHub for them at
    once. Every copy held stays."""
    with _guard:
        for url in [url for url, file in _kept.items() if file.copy in (None, _NOTHING)]:
            del _kept[url]
