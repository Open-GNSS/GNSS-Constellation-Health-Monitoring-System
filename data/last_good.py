"""One of the files the jobs publish, read from the Almanac (docs/almanac.md › Files), with the last good copy kept in
this process and on this machine's disk.

The Almanac's list says which copy of a file is current and its SHA-256. A copy is downloaded only when this machine has
not got it, and is used only when its bytes have that SHA-256. A read that fails never replaces a copy that was read: the page
keeps that copy, which carries its own date, and the rules that judge its age go on judging it. On 25 Dec 2026 one refused
download of orbit_gap.json was kept for 20 minutes as "nothing in it", and moved five of the six scores.

A good copy is asked for again after `every` seconds, while the page waits. After a failure the next try is RETRY seconds
later and behind the page, so nobody waits for an Almanac that does not answer. A process that has just started and cannot
read a file takes the copy on disk; with none there either it has none (None), and its pages say so.
"""
import logging
import os
import pickle
import threading
from contextlib import suppress
from pathlib import Path
from time import monotonic, time

from almanac import files

LOG = logging.getLogger(__name__)
RETRY = 60           # seconds before a failed read is tried again
LISTED_FOR = 30      # seconds the Almanac's list is used for: a page asks for several files
FAILED_FOR = 10      # the same after it could not be read: a page's files then wait for one timeout, not for one each
ON_DISK_FOR = 3600   # a file no longer in the list stays on disk this long: another dashboard may hold an older or newer list
DROPPED_AFTER = 86_400   # a file named by its day is let go when no page has asked for it this long
# One folder per user, as data/celestrak.py's copy is: NAME.DAY-or-current.SHA256.json.gz, as the Almanac handed it out.
FOLDER = Path.home() / ".cache" / "gnss-health-monitor" / "files"


class _File:
    def __init__(self):
        self.copy = None      # pickled, so every reader gets its own
        self.sha256 = None    # of the file the copy was read from
        self.failed = False   # the last try did
        self.due, self.asked = 0.0, 0.0
        self.trying = threading.Lock()


class NotThere(files.FilesError):
    """The Almanac answered, and has no such file."""


_kept, _guard = {}, threading.Lock()
_NOTHING = pickle.dumps(None)   # the copy of a file that is not made yet
_list, _asking = {}, threading.Lock()   # the Almanac's list or why it was not read, and when it was asked for


def read(name, every, day=None):
    """The JSON object in the file `name` (of `day`, "YYYY-MM-DD"), at most `every` seconds old while the Almanac
    answers, else the last good copy, else None. For a file named by its day "no such file" is an answer ("not made yet",
    None), and not a failure."""
    now, key = monotonic(), (name, day)
    with _guard:
        for old in [other for other, file in _kept.items() if other[1] and now - file.asked > DROPPED_AFTER]:
            del _kept[old]
        file = _kept.setdefault(key, _File())
        file.asked = now
    if now >= file.due:
        if file.failed:
            if not file.trying.locked():
                threading.Thread(target=_try, args=(file, *key, every, False), name="last-good", daemon=True).start()
        else:   # every reader waits for the first copy; for a newer one only one does, the others show the copy held
            _try(file, *key, every, wait=file.copy is None)
    return None if file.copy is None else pickle.loads(file.copy)


def unheld(name, day=None):
    """The same file and its SHA-256, for a caller that keeps what it needs of it: too large to hold here. Read at every
    call, from disk while the copy there is the current one. When the current one cannot be read: the newest copy on
    disk, with None for its SHA-256, so it is not taken for the current one."""
    try:
        entry = _entry(name, day)
        return _payload(entry), entry["sha256"]
    except NotThere:
        return None, None
    except files.FilesError as error:
        LOG.warning("%s not read, the copy on disk is used if there is one: %s", _said(name, day), error)
        return _on_disk(name, day), None


def current(name, day=None):
    """The Almanac's current file. Raises FilesError when it cannot be read, NotThere when there is none."""
    return _payload(_entry(name, day))


def version(name, day=None):
    """The SHA-256 of the Almanac's current file, for a caller that keeps what it made of it; None when it cannot say."""
    try:
        return _entry(name, day)["sha256"]
    except files.FilesError:
        return None


def _try(file, name, day, every, wait):
    if not file.trying.acquire(blocking=wait):
        return
    try:
        if monotonic() < file.due:   # another reader has just tried
            return
        try:
            entry = _entry(name, day)
            if entry["sha256"] != file.sha256:
                file.copy, file.sha256 = pickle.dumps(_payload(entry)), entry["sha256"]
        except NotThere:
            if not day:
                raise
            file.copy, file.sha256 = _NOTHING, None
        file.failed, file.due = False, monotonic() + every
    except files.FilesError as error:
        if file.copy is None and (kept := _on_disk(name, day)):
            file.copy = pickle.dumps(kept)
        file.failed, file.due = True, monotonic() + RETRY
        LOG.warning("%s not read, %s: %s", _said(name, day), "last good copy kept" if file.copy else "no copy to keep", error)
    finally:
        file.trying.release()


def _said(name, day):
    return f"{name} of {day}" if day else name


def _entry(name, day):
    """The file's line in the Almanac's list."""
    with _asking:
        if not _list or monotonic() - _list["asked"] >= (FAILED_FOR if _list["error"] else LISTED_FOR):
            found = error = None
            try:
                found = files.catalogue()
            except files.FilesError as said:
                error = str(said)
            _list.update(files=found, error=error, asked=monotonic())
        found, error = _list["files"], _list["error"]
    if error:
        raise files.FilesError(error)
    if (name, day) not in found:
        raise NotThere(f"the Almanac has no file {_said(name, day)}")
    return found[name, day]


def _payload(entry):
    """What the file this line names holds: from disk when these very bytes are there, else from the Almanac."""
    path = FOLDER / f"{entry['name']}.{entry['day'] or 'current'}.{entry['sha256']}.json.gz"
    try:
        payload = files.opened(path.read_bytes(), entry["sha256"])
        with suppress(OSError):
            os.utime(path)   # _on_disk takes the newest: this one, though a file it replaces was written after it
        return payload
    except (OSError, files.FilesError):
        body = files.body(entry)
    payload = files.opened(body, entry["sha256"])
    try:
        FOLDER.mkdir(parents=True, exist_ok=True)
        spare = path.with_suffix(f".{os.getpid()}-{threading.get_ident()}")
        spare.write_bytes(body)
        os.replace(spare, path)
        with _asking:
            named = {(line["name"], line["sha256"]) for line in (_list.get("files") or {}).values()}
        # The disk holds what the Almanac's list does, no more. With no list held just now, none is known to be old.
        for old in FOLDER.glob(f"{entry['name']}.*") if named else ():
            if (entry["name"], old.name.split(".")[2]) not in named and time() - old.stat().st_mtime > ON_DISK_FOR:
                old.unlink(missing_ok=True)
    except OSError as error:   # an unwritable disk costs only the copy on it
        LOG.warning("%s not kept on disk: %s", _said(entry["name"], entry["day"]), error)
    return payload


def _on_disk(name, day):
    """The newest copy on this machine's disk that is whole, or None."""
    try:
        paths = sorted(FOLDER.glob(f"{name}.{day or 'current'}.*.json.gz"), key=lambda path: path.stat().st_mtime, reverse=True)
    except OSError:
        return None
    for path in paths:
        try:
            return files.opened(path.read_bytes(), path.name.split(".")[2])
        except (OSError, files.FilesError):
            continue
    return None


def clear():
    """Forget every copy in memory and every failure: the next read asks the Almanac at once."""
    with _guard:
        _kept.clear()
    with _asking:
        _list.clear()


def ask_again():
    """Forget the failures of files with no copy held, and those not made yet: the next read asks the Almanac for them
    at once. Every copy held stays."""
    with _guard:
        for key in [key for key, file in _kept.items() if file.copy in (None, _NOTHING)]:
            del _kept[key]
    with _asking:
        _list.clear()
