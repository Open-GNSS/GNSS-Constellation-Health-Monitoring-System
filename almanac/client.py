"""The one way to write to the Almanac (docs/almanac.md › The client): outbox first, then send, keep the receipt.

A batch is serialised once and kept as those exact bytes from the outbox to sent/ or refused/, so what was sent is
what is kept, and a resend is byte for byte the first send. Folders under one root (a spool folder on a server, or
outbox/<engine>/ on the engine's data branch in a GitHub job):

    outbox/<name>.json           waiting to be sent, oldest name first
    sent/<name>.json             sent: the same bytes, with <name>.receipt.json beside it
    refused/<name>.json          refused by the API (or unreadable): the original file, moved intact, with
                                 <name>.reason.json beside it (status, the API's answer, when)

Every file is written to a temporary name, flushed to disk, renamed, and its folder synced, so a power cut never
leaves half a batch or loses one. A lock on the root keeps two callers from queueing or sending the same batch twice.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import random
import re
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import requests

from almanac import settings

LOG = logging.getLogger(__name__)
USER_AGENT = "opengnss-almanac-client"
_HEX64 = re.compile(r"[0-9a-f]{64}")
_UNSENDABLE = (requests.exceptions.MissingSchema, requests.exceptions.InvalidSchema, requests.exceptions.InvalidURL,
               requests.exceptions.InvalidHeader, requests.exceptions.URLRequired)


class AlmanacRefused(Exception):
    """The API refused the batch (a 4xx other than 408 and 429, or a 3xx), or the file could not be read.
    Never retried: the batch is wrong and a person must look."""

    def __init__(self, status: int, body: str):
        self.status = status
        self.body = body
        super().__init__(f"Almanac refused the write: {status} {body[:300]}")


class AlmanacUnavailable(Exception):
    """No receipt yet (network errors, timeouts, 408, 429, 5xx, a 2xx without a valid receipt, or a Retry-After
    longer than this run can wait). The batch stays in the outbox for the next run."""


def token(engine: str) -> str:
    """The engine's token from its environment variable; fails before any work when it is unset."""
    variable = settings.TOKEN_ENV[engine]
    value = os.getenv(variable, "").strip()
    if not value:
        raise RuntimeError(f"{variable} is not set or empty")
    return value


def serialise(batch: dict[str, Any]) -> bytes:
    """The one serialisation of a batch: these bytes are queued, sent, hashed by the API and kept."""
    return json.dumps(batch, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def enqueue(root: Path | str, batch: dict[str, Any]) -> Path:
    """Queue a batch unless its key is already queued or sent with the same bytes. The same key with other bytes is
    refused here (it would be refused by the API as 409): an engine checks receipt_for() before building a rerun."""
    root = Path(root)
    key = _key(batch)
    body = serialise(batch)
    with _locked(root):
        for folder in (settings.OUTBOX, settings.SENT):
            for path in _batches(root / folder, key):
                if path.read_bytes() != body:
                    raise AlmanacRefused(409, f"idempotency_key {key!r} is already {folder} with other content ({path.name})")
                LOG.info("almanac enqueue: already %s as %s", folder, path.name)
                return path
        path = root / settings.OUTBOX / f"{_next_stamp(root)}-{_suffix(key)}.json"
        _durable_write(path, body)
        LOG.info("almanac enqueue: queued %s", path.name)
        return path


def _next_stamp(root: Path) -> str:
    """Now, or just after the newest name already queued or sent if the clock has stepped back: names sort in the order
    batches were queued, so replay keeps that order (a batch never goes before one queued earlier)."""
    now = datetime.now(timezone.utc)
    names = [path.name.split("-", 1)[0] for folder in (settings.OUTBOX, settings.SENT, settings.REFUSED)
             for path in (root / folder).glob("*.json")]
    stamps = []
    for name in names:   # a stray or impossible file name (month 99, year 9999) never stops queueing
        try:
            stamps.append(datetime.strptime(name, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc) + timedelta(microseconds=1))
        except (ValueError, OverflowError):
            continue
    stamps = [stamp for stamp in stamps if stamp.year < 9999]
    return max([now, *stamps]).strftime("%Y%m%dT%H%M%S%fZ")


def receipt_for(root: Path | str, key: str) -> dict[str, Any] | None:
    """The receipt of the batch with this key, if it has been sent."""
    root = Path(root)
    for path in _batches(root / settings.SENT, key):
        receipt = path.with_name(path.stem + ".receipt.json")
        if receipt.exists():
            return json.loads(receipt.read_text(encoding="utf-8"))
    return None


def held(root: Path | str, key: str) -> Path | None:
    """The queued or sent file for this key, if there is one. A rerun over the same inputs builds the same key with
    new run times: it asks this first and does not queue the batch again."""
    root = Path(root)
    for folder in (settings.OUTBOX, settings.SENT):
        found = _batches(root / folder, key)
        if found:
            return found[0]
    return None


def sent(root: Path | str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """(batch, receipt) for every sent batch, oldest first."""
    pairs = []
    for path in sorted((Path(root) / settings.SENT).glob("*.json")):
        if path.name.endswith(".receipt.json"):
            continue
        receipt = path.with_name(path.stem + ".receipt.json")
        if receipt.exists():
            pairs.append((_parse(path.read_bytes()), json.loads(receipt.read_text(encoding="utf-8"))))
    return pairs


def post(body: bytes, token: str, *, url: str | None = None, session: Any | None = None,
         sleep=time.sleep, rng=random.random) -> dict[str, Any]:
    """Send these exact bytes until a valid receipt comes back, at most settings.ATTEMPTS times.

    Retried: a connection error or timeout, 408, 429, 5xx, and a 2xx without a valid receipt (safe: the retry carries
    the same key, and the API answers the original receipt). Before each retry the wait is the backoff for that try
    with jitter, or the server's Retry-After if that is longer. Anything else is AlmanacRefused at once: another 4xx,
    a 3xx (redirects are never followed with a token), or a broken URL."""
    endpoint = _write_url(url)
    session = session or requests.Session()
    try:   # the refs this batch's receipt must name
        expected = json.loads(body)
    except (ValueError, RecursionError):
        expected = None
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": USER_AGENT}
    retry_after = None
    for attempt in range(1, settings.ATTEMPTS + 1):
        if attempt > 1:
            wait = max(retry_after or 0.0, settings.BACKOFF_SECONDS[attempt - 2] * (0.5 + float(rng()) / 2))
            if wait > settings.RETRY_AFTER_CAP_SECONDS:
                raise AlmanacUnavailable(f"the Almanac asks to wait {wait:.0f} s, longer than this run waits")
            LOG.info("almanac post: waiting %.1f s before try %d", wait, attempt)
            sleep(wait)
        try:
            reply = session.post(endpoint, data=body, headers=headers, timeout=settings.TIMEOUT_SECONDS,
                                 allow_redirects=False)
        except _UNSENDABLE as error:   # a broken URL or header: retrying cannot help
            raise AlmanacRefused(0, f"request could not be made: {error}") from error
        except requests.RequestException as error:   # no answer, or one cut off mid-read: the API may have committed,
            LOG.warning("almanac post: try %d, no whole answer (%s)", attempt, type(error).__name__)   # so resend
            retry_after = None
            continue
        status = int(reply.status_code)
        retried = status in settings.RETRY_STATUSES or 200 <= status < 300
        retry_after = _retry_after_seconds(reply.headers.get("Retry-After")) if retried else None
        if 200 <= status < 300:
            receipt = _receipt(reply)
            if receipt is not None and expected is not None and not _receipt_matches(receipt, expected):
                receipt = None
            if receipt is not None:
                LOG.info("almanac post: receipt for run %s on try %d", receipt["run_id"], attempt)
                return receipt
            LOG.warning("almanac post: try %d, %d without a valid receipt", attempt, status)
            continue
        if status not in settings.RETRY_STATUSES:
            LOG.error("almanac post: refused, %d", status)
            raise AlmanacRefused(status, reply.text)
        LOG.warning("almanac post: try %d, %d", attempt, status)
    raise AlmanacUnavailable(f"no receipt after {settings.ATTEMPTS} tries")


def replay(root: Path | str, token: str, **post_kwargs) -> list[dict[str, Any]]:
    """Send every outbox file, oldest name first. One bad file never blocks newer batches: a file that cannot be read,
    or that the API refuses, moves intact to refused/ with its reason and time, the rest keep sending, and
    AlmanacRefused is raised at the end so the job fails loudly. An unreachable API stops the replay (the rest would
    fail the same way) and leaves this and later files for the next run."""
    root = Path(root)
    receipts, refusals = [], []
    with _locked(root):
        for path in sorted((root / settings.OUTBOX).glob("*.json")):
            try:
                body = path.read_bytes()
                _parse(body)
            except (OSError, ValueError, RecursionError) as error:
                refusals.append(_refuse(root, path, 0, f"unreadable outbox file: {type(error).__name__}: {error}"))
                continue
            try:
                receipt = post(body, token, **post_kwargs)
            except AlmanacRefused as error:
                if error.status in settings.HOLD_STATUSES:   # the client's own setting, not this batch: all wait
                    raise
                refusals.append(_refuse(root, path, error.status, error.body))
                continue
            except AlmanacUnavailable:
                LOG.warning("almanac replay: paused at %s; it and later files wait for the next run", path.name)
                raise
            sent = root / settings.SENT / path.name
            _durable_write(sent.with_name(path.stem + ".receipt.json"), serialise(receipt))   # the receipt first,
            _durable_move(path, sent)                                                         # then the batch
            receipts.append(receipt)
            LOG.info("almanac replay: sent %s as run %s", path.name, receipt["run_id"])
    if refusals:
        raise AlmanacRefused(refusals[0].status, "; ".join(f"{r.status}: {r.body}"[:500] for r in refusals))
    return receipts


def send(root: Path | str, batch: dict[str, Any], token: str, **post_kwargs) -> dict[str, Any]:
    """Queue one batch, send the whole outbox, and return this batch's receipt."""
    try:
        key = _key(batch)
        enqueue(root, batch)
    except (AlmanacRefused, ValueError, TypeError, RecursionError):
        replay(root, token, **post_kwargs)   # what is already queued still goes; then this batch's refusal is raised
        raise
    replay(root, token, **post_kwargs)   # a refusal of any file in the queue fails the job, even if this one went
    receipt = receipt_for(root, key)
    if receipt is None:
        raise AlmanacUnavailable(f"batch {key!r} was queued but has no receipt")
    return receipt


# --------------------------------------------------------------------------------------------------------- helpers

def _key(batch: dict[str, Any]) -> str:
    key = batch.get("idempotency_key") if isinstance(batch, dict) else None
    if not isinstance(key, str) or not key:
        raise ValueError("a batch needs an idempotency_key: a non-empty string, kept exactly as given")
    return key


def _suffix(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def _parse(body: bytes) -> dict[str, Any]:
    batch = json.loads(body.decode("utf-8"))
    _key(batch)
    return batch


def _batches(folder: Path, key: str) -> list[Path]:
    """Batch files in folder whose key is this key (the name carries a hash of the key; the content decides)."""
    found = []
    for path in sorted(folder.glob(f"*-{_suffix(key)}.json")):
        try:
            if _parse(path.read_bytes())["idempotency_key"] == key:
                found.append(path)
        except (OSError, ValueError, RecursionError):
            continue
    return found


@contextmanager
def _locked(root: Path):
    """One caller at a time per outbox root (a second waits), so a batch is never queued or sent twice."""
    _durable_folder(root)
    with open(root / ".lock", "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _sync_folder(folder: Path) -> None:
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _durable_folder(folder: Path) -> None:
    """Create folder and any missing parents, syncing each parent, so a new folder survives a power cut."""
    missing = []
    while not folder.exists():
        missing.append(folder)
        folder = folder.parent
    for created in reversed(missing):
        created.mkdir(exist_ok=True)
        _sync_folder(created.parent)


def _durable_write(path: Path, body: bytes) -> None:
    _durable_folder(path.parent)
    with tempfile.NamedTemporaryFile("wb", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
        spare = Path(handle.name)
    os.replace(spare, path)
    _sync_folder(path.parent)


def _durable_move(source: Path, target: Path) -> None:
    _durable_folder(target.parent)
    os.replace(source, target)
    _sync_folder(target.parent)
    _sync_folder(source.parent)


def _refuse(root: Path, path: Path, status: int, reason: str) -> AlmanacRefused:
    """Move the original file, untouched, into refused/ and write why beside it. If it cannot be moved it stays where
    it is (never deleted) and is refused again next run; the files behind it still send."""
    refused = root / settings.REFUSED / path.name
    if refused.exists():   # never write over evidence already kept
        refused = refused.with_name(f"{path.stem}.{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}.json")
    record = {"status": status, "reason": reason, "refused_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    try:
        _durable_write(refused.with_name(refused.stem + ".reason.json"), serialise(record))
        _durable_move(path, refused)
    except OSError as error:
        LOG.error("almanac replay: could not move %s to refused/ (%s); left in the outbox", path.name, error)
    LOG.error("almanac replay: refused %s (%s)", path.name, status)
    return AlmanacRefused(status, f"{path.name}: {reason}")


def _write_url(url: str | None) -> str:
    if url:
        return url
    base = os.getenv("ALMANAC_URL", "").strip() or settings.ALMANAC_URL
    return f"{base.rstrip('/')}{settings.WRITE_PATH}"


def _receipt(reply: Any) -> dict[str, Any] | None:
    """The receipt, only if it is one: a positive run id, rows written, the id maps, and a snapshot that covers it."""
    try:
        receipt = reply.json()
    except (ValueError, RecursionError):
        return None
    if not isinstance(receipt, dict):
        return None
    run_id, rows, snapshot = receipt.get("run_id"), receipt.get("rows_written"), receipt.get("snapshot")
    if type(run_id) is not int or run_id < 1 or type(rows) is not int or rows < 0:
        return None
    if not isinstance(receipt.get("assertions"), dict) or not isinstance(receipt.get("decisions"), dict):
        return None
    if not isinstance(snapshot, dict) or type(snapshot.get("version")) is not int or snapshot["version"] < run_id \
            or not isinstance(snapshot.get("sha256"), str) or not _HEX64.fullmatch(snapshot["sha256"]):
        return None
    return receipt


def _receipt_matches(receipt: dict[str, Any], batch: dict[str, Any]) -> bool:
    """Every assertion and decision ref of the batch has a positive integer id in the receipt, and nothing else."""
    for section in ("assertions", "decisions"):
        refs = {row.get("ref") for row in batch.get(section, []) if isinstance(row, dict)}
        ids = receipt.get(section, {})
        if set(ids) != refs or not all(type(value) is int and value > 0 for value in ids.values()):
            return False
    return True


def _retry_after_seconds(value: str | None) -> float | None:
    if not value or not value.strip():
        return None
    text = value.strip()
    try:
        seconds = float(text)
    except ValueError:
        try:
            moment = parsedate_to_datetime(text)
        except (TypeError, ValueError, OverflowError):
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        try:
            seconds = (moment - datetime.now(timezone.utc)).total_seconds()
        except OverflowError:
            return None
    return max(0.0, seconds) if seconds == seconds else None   # NaN is no answer
