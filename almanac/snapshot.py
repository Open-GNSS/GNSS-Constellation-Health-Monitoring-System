"""Read the Almanac's snapshot, the one read path for the dashboard and the decider (docs/almanac.md › Reads).

The pointer names an immutable file and its sha256. A file is kept as the last good copy on disk only after its
schema and hash check out, so a broken or half-new snapshot never reaches a page. When the Almanac cannot be reached,
the last good copy is used and its age is shown; with neither, the caller says "Almanac not read" and shows no status.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

import requests

from almanac import settings

LOG = logging.getLogger(__name__)
_MEMO = {"at": None, "read": None}


class SnapshotError(RuntimeError):
    """The pointer or the file could not be read, or did not check out."""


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
    for field in ("satellites", "decisions", "as_of", "published_at"):
        if field not in snapshot:
            raise SnapshotError(f"snapshot has no {field}")
    return snapshot


def fetch(session=None, base_url=None):
    """(pointer, bytes, snapshot) read now from the Almanac, checked. Raises SnapshotError."""
    session = session or requests
    base = (base_url or _base_url()).rstrip("/")
    try:
        reply = session.get(f"{base}/v1/snapshot/latest", timeout=settings.READ_TIMEOUT_SECONDS)
        reply.raise_for_status()
        pointer = reply.json()
        key = pointer.get("key") if isinstance(pointer, dict) else None
        if not isinstance(key, str) or not key.startswith("snapshots/"):
            raise SnapshotError("pointer names no snapshot file")
        reply = session.get(f"{base}/v1/snapshot/{key}", timeout=settings.READ_TIMEOUT_SECONDS)
        reply.raise_for_status()
        body = reply.content
    except (requests.RequestException, ValueError) as error:
        raise SnapshotError(f"Almanac not reachable: {error}") from error
    return pointer, body, check(pointer, body)


def _keep(folder, pointer, body):
    """Replace the last good copy: the file first, then the pointer that names it, each atomically."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in (("snapshot.json", body), ("pointer.json", json.dumps(pointer).encode())):
        spare = folder / f".{name}.tmp"
        spare.write_bytes(data)
        os.replace(spare, folder / name)


def _last_good(folder):
    try:
        pointer = json.loads((folder / "pointer.json").read_text(encoding="utf-8"))
        return check(pointer, (folder / "snapshot.json").read_bytes())
    except (OSError, ValueError, SnapshotError):
        return None


def read(session=None, folder=None, now=None):
    """{"snapshot": dict or None, "live": bool, "error": str or None, "age_seconds": float or None}.

    live is True when this copy was just read from the Almanac; False when it is the last good copy on disk. age is
    from the snapshot's published_at. Asks the Almanac at most once every settings.READ_EVERY_SECONDS per process."""
    if folder is None and session is None and _MEMO["at"] is not None \
            and monotonic() - _MEMO["at"] < settings.READ_EVERY_SECONDS:
        return _with_age(_MEMO["read"], now)
    folder = folder or cache_dir()
    try:
        pointer, body, snapshot = fetch(session)
        try:
            _keep(folder, pointer, body)
        except OSError as error:   # a read-only disk must not hide a good snapshot
            LOG.warning("almanac snapshot not kept on disk: %s", error)
        result = {"snapshot": snapshot, "live": True, "error": None}
    except SnapshotError as error:
        LOG.warning("almanac snapshot: %s", error)
        result = {"snapshot": _last_good(folder), "live": False, "error": str(error)}
    if session is None:
        _MEMO.update(at=monotonic(), read=result)
    return _with_age(result, now)


def _with_age(result, now=None):
    snapshot = result["snapshot"]
    age = None
    if snapshot:
        published = datetime.strptime(snapshot["published_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        age = ((now or datetime.now(timezone.utc)) - published).total_seconds()
    return {**result, "age_seconds": age}


def current(snapshot, kind):
    """{entity: decision} for one kind, from a snapshot."""
    return {row["entity"]: row for row in (snapshot or {}).get("decisions", []) if row.get("kind") == kind}
