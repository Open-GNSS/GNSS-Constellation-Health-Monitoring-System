"""Read the Almanac's snapshot, the one read path for the dashboard and the decider (docs/almanac.md › Reads).

The pointer names an immutable file and its sha256. A file is kept as the last good copy on disk only after its
schema and hash check out, so a broken or half-new snapshot never reaches a page. When the Almanac cannot be reached,
this machine's last good copy is used and its age is shown. A job with none reads the one the last check saved on GitHub; the
dashboard does not. With no copy the caller says the status was not read, and shows no status and no score.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

import requests

from almanac import settings

LOG = logging.getLogger(__name__)
_MEMO = {"at": None, "read": None}
_MEMO_LOCK = threading.Lock()


class SnapshotError(RuntimeError):
    """The pointer or the file could not be read, or did not check out."""


NOTHING_PUBLISHED = "no snapshot has been published yet"   # the Worker's words (cloudflare/almanac/reads.js)


class NothingPublished(SnapshotError):
    """The Almanac answered, and has published no snapshot yet (before its first write)."""


def _base_url():
    return (os.getenv("ALMANAC_URL", "").strip() or settings.ALMANAC_URL).rstrip("/")


def cache_dir():
    """Where the last good copy lives: ALMANAC_CACHE_DIR, else ~/.cache/opengnss/almanac (the service user's home)."""
    configured = os.getenv("ALMANAC_CACHE_DIR", "").strip()
    return Path(configured).expanduser() if configured else Path.home() / ".cache" / "opengnss" / "almanac"


def check(pointer, body):
    """The snapshot in body, if it is the one pointer names: same schema, version and sha256 of these exact bytes."""
    if not isinstance(pointer, dict) or pointer.get("schema") != settings.SNAPSHOT_SCHEMA:
        raise SnapshotError(f"pointer schema is not {settings.SNAPSHOT_SCHEMA}")
    digest = hashlib.sha256(body).hexdigest()
    if digest != pointer.get("sha256"):
        raise SnapshotError(f"snapshot sha256 {digest[:12]} is not the pointer's {str(pointer.get('sha256'))[:12]}")
    try:
        snapshot = json.loads(body)
    except ValueError as error:
        raise SnapshotError(f"snapshot is not JSON: {error}") from error
    if not isinstance(snapshot, dict) or snapshot.get("schema") != settings.SNAPSHOT_SCHEMA:
        raise SnapshotError(f"snapshot schema is not {settings.SNAPSHOT_SCHEMA}")
    if snapshot.get("version") != pointer.get("version"):
        raise SnapshotError("snapshot version is not the pointer's")
    # The shapes every reader relies on, so a copy that would break a page is never kept.
    if not isinstance(snapshot.get("satellites"), list) or not isinstance(snapshot.get("decisions"), list) \
            or not isinstance(snapshot.get("as_of"), dict) or not isinstance(snapshot.get("version"), int):
        raise SnapshotError("snapshot is not the expected shape")
    if not all(isinstance(row, dict) and all(isinstance(row.get(field), str) for field in ("entity", "kind", "value"))
               for row in snapshot["decisions"]):
        raise SnapshotError("a snapshot decision lacks its entity, kind or value")
    if not all(isinstance(row, dict) and isinstance(row.get("svn"), str) for row in snapshot["satellites"]):
        raise SnapshotError("a snapshot satellite lacks its svn")
    try:
        _published(snapshot)
    except (TypeError, ValueError, KeyError) as error:
        raise SnapshotError(f"snapshot published_at is not a UTC time: {error}") from error
    return snapshot


def _published(snapshot):
    return datetime.strptime(snapshot["published_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _says_nothing_published(reply):
    """Only the Worker's own answer for an empty record counts; a wrong route or a lost pointer is an outage."""
    try:
        return reply.json().get("problem") == NOTHING_PUBLISHED
    except (ValueError, AttributeError):
        return False


def fetch_exact(version, sha256, session=None, base_url=None):
    """The snapshot a receipt names, by its immutable file, checked: never the pointer and never a memo, so a
    writer sees at least what it just wrote (the pointer is cached for a minute)."""
    session = session or requests
    base = (base_url or _base_url()).rstrip("/")
    pointer = {"schema": settings.SNAPSHOT_SCHEMA, "version": version, "sha256": sha256,
               "key": f"snapshots/{int(version):010d}-{sha256}.json"}
    try:
        reply = session.get(f"{base}/v1/snapshot/{pointer['key']}", timeout=settings.TIMEOUT_SECONDS)   # a writer waits
        reply.raise_for_status()
    except (requests.RequestException, ValueError) as error:
        raise SnapshotError(f"Almanac not reachable: {error}") from error
    return check(pointer, reply.content)


def fetch(session=None, base_url=None, timeout=None):
    """(pointer, bytes, snapshot) read now from the Almanac, checked. Raises SnapshotError."""
    session = session or requests
    base = (base_url or _base_url()).rstrip("/")
    try:
        reply = session.get(f"{base}/v1/snapshot/latest", timeout=timeout or settings.READ_TIMEOUT_SECONDS)
        if reply.status_code == 404 and _says_nothing_published(reply):
            raise NothingPublished("the Almanac has published no snapshot yet")
        reply.raise_for_status()
        pointer = reply.json()
        key = pointer.get("key") if isinstance(pointer, dict) else None
        if not isinstance(key, str) or not key.startswith("snapshots/"):
            raise SnapshotError("pointer names no snapshot file")
        reply = session.get(f"{base}/v1/snapshot/{key}", timeout=timeout or settings.READ_TIMEOUT_SECONDS)
        reply.raise_for_status()
        body = reply.content
    except (requests.RequestException, ValueError) as error:
        raise SnapshotError(f"Almanac not reachable: {error}") from error
    return pointer, body, check(pointer, body)


def _copy_on_github(session, timeout, folder):
    """The snapshot the job last checked and saved on GitHub, None when it cannot be read, or False when GitHub answers
    that there is none; kept on disk like any other. Asked for only when
    the Almanac is down and this machine holds no copy: without one, scores would move for no satellite's reason."""
    try:
        reply = (session or requests).get(settings.SNAPSHOT_COPY_URL, timeout=timeout or settings.READ_TIMEOUT_SECONDS)
        if reply.status_code == 404:
            return False
        reply.raise_for_status()
        body = reply.content
        pointer = {"schema": settings.SNAPSHOT_SCHEMA, "version": json.loads(body)["version"],
                   "sha256": hashlib.sha256(body).hexdigest()}
        snapshot = check(pointer, body)
    except (requests.RequestException, ValueError, TypeError, KeyError, SnapshotError) as error:
        LOG.warning("almanac snapshot: no copy on GitHub either: %s", error)
        return None
    try:
        _keep(folder, pointer, body)
    except OSError as error:
        LOG.warning("almanac snapshot not kept on disk: %s", error)
    return snapshot


def _write(path, data):
    """A unique temporary name, flushed to disk, then one rename and a synced folder: two writers never share a file,
    and a crash leaves the old one whole."""
    with tempfile.NamedTemporaryFile("wb", dir=path.parent, prefix=f".{path.name}.", delete=False) as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(handle.name, path)
    descriptor = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _keep(folder, pointer, body):
    """Make this the last good copy, unless a newer one is already held. The snapshot goes under its own hash, then
    one pointer is replaced: a crash between the two leaves the old pair whole. Older files are removed after."""
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / ".lock", "a") as lock:   # one keeper at a time, across processes: compare, write, clean up
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            held = _held(folder)
            if held is not None and held["version"] >= pointer["version"]:
                return
            _write(folder / f"{pointer['sha256']}.json", body)
            _write(folder / "pointer.json", json.dumps(pointer).encode())
            for old in folder.glob("*.json"):
                if old.name not in ("pointer.json", f"{pointer['sha256']}.json"):
                    old.unlink(missing_ok=True)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _held(folder):
    """The kept pair, for a keeper already holding the lock."""
    try:
        pointer = json.loads((folder / "pointer.json").read_text(encoding="utf-8"))
        return check(pointer, (folder / f"{pointer['sha256']}.json").read_bytes())
    except (OSError, ValueError, TypeError, KeyError, SnapshotError):
        return None


def _last_good(folder):
    """The kept pair, read under a shared lock, so a keeper cannot remove the file between the pointer and it."""
    try:
        lock = open(folder / ".lock")   # read-only: a cache on a read-only disk is still readable
    except OSError:
        return _held(folder)   # no lock file: no keeper has written here, so nothing can be removed mid-read
    with lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        try:
            return _held(folder)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def read(session=None, folder=None, now=None, force=False, timeout=None, spare=True):
    """{"snapshot": dict or None, "live": bool, "error": str or None, "empty": bool, "age_seconds": float or None}.

    spare: whether the copy on GitHub may stand in, as for a job; never for a page.

    empty is True only when the Almanac answered that it has published nothing yet: an empty record, not an outage.

    live is True when this copy was just read from the Almanac; False when it is the last good copy on disk. age is
    from the snapshot's published_at. Asks the Almanac at most once every settings.READ_EVERY_SECONDS per process."""
    default = folder is None and session is None   # only the default read feeds, and is fed by, the memory copy
    if default and not force and _MEMO["at"] is not None and monotonic() - _MEMO["at"] < settings.READ_EVERY_SECONDS:
        return _with_age(_MEMO["read"], now)
    folder = folder or cache_dir()
    try:
        pointer, body, snapshot = fetch(session, timeout=timeout)
        try:
            _keep(folder, pointer, body)
        except OSError as error:   # a read-only disk must not hide a good snapshot
            LOG.warning("almanac snapshot not kept on disk: %s", error)
        held = _last_good(folder)
        if held is not None and held["version"] > snapshot["version"]:   # a slower read never rolls back
            snapshot = held
        result = {"snapshot": snapshot, "live": True, "error": None, "empty": False}
    except NothingPublished as error:   # a copy kept earlier means the pointer was lost, not that nothing exists
        kept = _last_good(folder) or (spare and _copy_on_github(session, timeout, folder))
        result = ({"snapshot": None, "live": True, "error": str(error), "empty": True} if kept is False
                  else {"snapshot": kept, "live": False, "error": str(error), "empty": False})
    except SnapshotError as error:
        LOG.warning("almanac snapshot: %s", error)
        result = {"snapshot": _last_good(folder) or (spare and _copy_on_github(session, timeout, folder)) or None, "live": False,
                  "error": str(error), "empty": False}
    if default:
        with _MEMO_LOCK:
            memo = _MEMO["read"]
            # Never older than the copy already in memory, and never none when memory holds one (a read that failed
            # while another succeeded must not erase it).
            if memo and memo["snapshot"] and (result["snapshot"] is None
                                              or memo["snapshot"]["version"] > result["snapshot"]["version"]):
                result = {**result, "snapshot": memo["snapshot"]}
            _MEMO.update(at=monotonic(), read=result)
    return _with_age(result, now)


_REFRESHING = threading.Lock()


NOT_READ_YET = "not read yet in this process"   # a copy from disk the background read is about to replace

def read_for_page(now=None):
    """read() for a page render: the first call in a process reads (short timeouts); after that the page always gets
    the copy in memory at once, and a copy older than READ_EVERY_SECONDS is refreshed in a background thread."""
    with _MEMO_LOCK:
        memo, at = _MEMO["read"], _MEMO["at"]
    if memo is None:
        # A fresh process: show the copy kept on disk at once and ask the Almanac in the background; only with no copy
        # on disk at all does the first render wait for one read (short timeouts).
        kept = _last_good(cache_dir())
        if kept is None:
            return read(now=now, spare=False)
        # Not "live": it was not just read from the Almanac (the background read, seconds away, replaces it).
        memo, at = ({"snapshot": kept, "live": False, "error": NOT_READ_YET, "empty": False},
                    monotonic() - settings.READ_EVERY_SECONDS)
        with _MEMO_LOCK:
            if _MEMO["read"] is None:
                _MEMO.update(at=at, read=memo)
    if monotonic() - at >= settings.READ_EVERY_SECONDS and _REFRESHING.acquire(blocking=False):
        def refresh():   # never clears the memory copy's time: a render meanwhile gets the copy it has
            try:
                read(force=True, spare=False)
            except Exception as error:   # a background refresh must never take the page down; the next one retries
                LOG.warning("almanac snapshot refresh failed: %s", error)
            finally:
                _REFRESHING.release()
        threading.Thread(target=refresh, daemon=True).start()
    return _with_age(memo, now)


def _with_age(result, now=None):
    snapshot = result["snapshot"]
    age = None
    if snapshot:
        age = ((now or datetime.now(timezone.utc)) - _published(snapshot)).total_seconds()
    return {**result, "age_seconds": age}


def current(snapshot, kind):
    """{entity: decision} for one kind, from a snapshot."""
    return {row["entity"]: row for row in (snapshot or {}).get("decisions", []) if row.get("kind") == kind}


def besides_scores(snapshot):
    """What changes in a snapshot when anything but a stored score does: a page's kept count depends on this, never on
    the version, which moves each time the scores themselves are stored."""
    snapshot = snapshot or {}
    registry = [snapshot.get(part) for part in ("constellations", "planes", "slots", "satellites")]   # no decision says a PRN moved
    return (json.dumps(registry, sort_keys=True),
            max((row.get("id") or 0 for row in snapshot.get("decisions", []) if row["kind"] != settings.SCORE_KIND), default=0),
            (snapshot.get("as_of") or {}).get("status"))
