"""Shared Almanac writer: queue first, then post with bounded retries."""
from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import logging
import os
from pathlib import Path
import random
import tempfile
import time
from typing import Any

import requests

from almanac import settings

LOG = logging.getLogger(__name__)
USER_AGENT = "opengnss-almanac-client"


class AlmanacRefused(Exception):
    """A non-retryable 4xx means this batch is invalid and should fail loudly."""

    def __init__(self, status: int, body: str):
        self.status = status
        self.body = body
        super().__init__(f"Almanac refused write: HTTP {status}")


class AlmanacUnavailable(Exception):
    """Every attempt failed, so the outbox must stay for the next run."""


def token(engine: str) -> str:
    """Read the engine token from env and fail before any work if it is missing."""
    variable = settings.TOKEN_ENV[engine]
    value = os.getenv(variable, "").strip()
    if not value:
        raise RuntimeError(f"{variable} is not set or empty")
    return value


def enqueue(root: Path | str, batch: dict[str, Any]) -> Path:
    """Write one canonical outbox file unless this idempotency key is already queued or sent."""
    root = Path(root)
    key = _idempotency_key(batch)
    suffix = _key_suffix(key)
    existing = _find_existing(root, key, suffix)
    if existing:
        stored = json.loads(existing.read_text(encoding="utf-8"))
        stored = stored.get("batch") if existing.parent.name == settings.SENT else stored
        # Compared as the bytes that would be sent (1 and 1.0, or true and 1, are different requests).
        if not isinstance(stored, dict) or _batch_bytes(_without_run(stored)) != _batch_bytes(_without_run(batch)):
            raise AlmanacRefused(409, f"idempotency_key {key} is already queued or sent with other content ({existing.name})")
        LOG.info("almanac enqueue duplicate key=%s file=%s", suffix, existing.name)
        return existing

    body = _batch_bytes(batch)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = root / settings.OUTBOX / f"{stamp}-{suffix}.json"
    _atomic_write_bytes(path, body)
    LOG.info("almanac enqueue stored key=%s file=%s", suffix, path.name)
    return path


def post(body: bytes, token: str, *, url: str | None = None, session: Any | None = None,
         sleep=time.sleep, rng=random.random) -> dict[str, Any]:
    """Post already-serialized bytes and retry only the statuses that can heal."""
    endpoint = _write_url(url)
    session = session or requests.Session()
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    }
    retry_after = None

    for attempt in range(1, settings.ATTEMPTS + 1):
        if attempt >= 2:
            wait = retry_after if retry_after is not None else _jittered_wait(attempt, rng)
            LOG.info("almanac post wait attempt=%d seconds=%.3f", attempt, wait)
            sleep(wait)

        LOG.info("almanac post attempt=%d/%d url=%s", attempt, settings.ATTEMPTS, endpoint)
        try:
            reply = session.post(endpoint, data=body, headers=headers, timeout=settings.TIMEOUT_SECONDS)
        except requests.RequestException as error:
            LOG.warning("almanac post outcome=network-error attempt=%d kind=%s", attempt, type(error).__name__)
            retry_after = None
            continue

        status = int(reply.status_code)
        retry_after = _retry_after_seconds(reply.headers.get("Retry-After"))

        if 200 <= status < 300:
            receipt = _receipt(reply)
            if receipt is not None:
                LOG.info("almanac post outcome=success attempt=%d status=%d run_id=%s", attempt, status, receipt.get("run_id"))
                return receipt
            LOG.warning("almanac post outcome=bad-receipt attempt=%d status=%d", attempt, status)
            continue

        if status not in settings.RETRY_STATUSES:
            body_text = reply.text
            LOG.error("almanac post outcome=refused attempt=%d status=%d", attempt, status)
            raise AlmanacRefused(status, body_text)

        LOG.warning("almanac post outcome=retryable-status attempt=%d status=%d", attempt, status)

    LOG.error("almanac post outcome=unavailable attempts=%d", settings.ATTEMPTS)
    raise AlmanacUnavailable("Almanac did not confirm a receipt in the allotted attempts")


def replay(root: Path | str, token: str, **post_kwargs) -> list[dict[str, Any]]:
    """Send every outbox file, oldest name first. One bad file never blocks newer batches: a file that cannot be read
    or parsed, or that the API refuses with a 4xx, moves to refused/ with its reason and time, the rest keep sending,
    and AlmanacRefused is raised at the end so the job fails loudly. An unreachable API stops the replay (the rest
    would fail the same way) and leaves this and later files for the next run."""
    root = Path(root)
    outbox = root / settings.OUTBOX
    sent = root / settings.SENT
    outbox.mkdir(parents=True, exist_ok=True)
    sent.mkdir(parents=True, exist_ok=True)

    receipts, refusals = [], []
    for path in sorted(outbox.glob("*.json")):
        body = b""
        try:
            body = path.read_bytes()
            batch = _batch_from_bytes(body, path)
        except (OSError, ValueError) as error:
            _refuse(root, path, None, None, f"unreadable outbox file: {error}", raw=body)
            refusals.append(AlmanacRefused(0, f"{path.name}: {error}"))
            continue
        try:
            receipt = post(body, token, **post_kwargs)
        except AlmanacRefused as error:
            _refuse(root, path, batch, error.status, error.body)
            refusals.append(error)
            continue
        except AlmanacUnavailable:
            LOG.warning("almanac replay outcome=paused file=%s", path.name)
            raise

        _atomic_write_json(sent / path.name, {"batch": batch, "receipt": receipt})
        path.unlink()
        receipts.append(receipt)
        LOG.info("almanac replay outcome=sent file=%s run_id=%s", path.name, receipt.get("run_id"))
    if refusals:
        raise AlmanacRefused(refusals[0].status, "; ".join(f"HTTP {r.status}: {r.body}"[:500] for r in refusals))
    return receipts


def _refuse(root: Path, path: Path, batch, status, reason, raw: bytes = b"") -> None:
    """Keep a refused or unreadable outbox file, with why and when, out of the way of the ones behind it."""
    record = {"batch": batch, "status": status, "body": reason,
              "refused_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if batch is None:
        record["raw"] = raw.decode("utf-8", errors="replace")
    _atomic_write_json(root / settings.REFUSED / path.name, record)
    try:
        path.unlink(missing_ok=True)
    except OSError as error:   # kept in refused/ all the same; the next run refuses it again rather than stall
        LOG.error("almanac replay could not remove %s: %s", path.name, error)
    LOG.error("almanac replay outcome=refused file=%s status=%s", path.name, status)


def send(root: Path | str, batch: dict[str, Any], token: str, **post_kwargs) -> dict[str, Any]:
    """Enqueue one batch, replay the queue, then return this batch's receipt from sent."""
    root = Path(root)
    key = _idempotency_key(batch)
    suffix = _key_suffix(key)
    queued = enqueue(root, batch)
    LOG.info("almanac send queued file=%s key=%s", queued.name, suffix)
    replay(root, token, **post_kwargs)

    receipt = _find_receipt(root, key, suffix)
    if receipt is None:
        LOG.error("almanac send outcome=missing-receipt key=%s", suffix)
        raise AlmanacUnavailable("Batch was queued but no sent receipt was found")
    LOG.info("almanac send outcome=sent key=%s run_id=%s", suffix, receipt.get("run_id"))
    return receipt


def _without_run(batch):
    """A rerun over the same inputs rebuilds the same batch with new run times: that is the same batch."""
    return {key: value for key, value in batch.items() if key != "run"}


def _write_url(url: str | None) -> str:
    if url:
        return url
    base = os.getenv("ALMANAC_URL", settings.ALMANAC_URL).strip() or settings.ALMANAC_URL
    return f"{base.rstrip('/')}{settings.WRITE_PATH}"


def _idempotency_key(batch: dict[str, Any]) -> str:
    key = str(batch.get("idempotency_key", "")).strip()
    if not key:
        raise RuntimeError("batch.idempotency_key is required")
    return key


def _key_suffix(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def _batch_bytes(batch: dict[str, Any]) -> bytes:
    return json.dumps(batch, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _batch_from_bytes(body: bytes, path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise ValueError(f"not valid JSON: {error}") from error
    if not isinstance(payload, dict) or not isinstance(payload.get("idempotency_key"), str):
        raise ValueError("not a batch: a JSON object with an idempotency_key")
    return payload


def _json_key(payload: Any) -> str | None:
    if isinstance(payload, dict) and isinstance(payload.get("idempotency_key"), str):
        return payload["idempotency_key"]
    if isinstance(payload, dict) and isinstance(payload.get("batch"), dict):
        batch = payload["batch"]
        if isinstance(batch.get("idempotency_key"), str):
            return batch["idempotency_key"]
    return None


def _find_existing(root: Path, key: str, suffix: str) -> Path | None:
    for folder_name in (settings.OUTBOX, settings.SENT):
        folder = root / folder_name
        if not folder.exists():
            continue
        for path in sorted(folder.glob(f"*-{suffix}.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if _json_key(payload) == key:
                return path
    return None


def _find_receipt(root: Path, key: str, suffix: str) -> dict[str, Any] | None:
    folder = root / settings.SENT
    if not folder.exists():
        return None
    for path in sorted(folder.glob(f"*-{suffix}.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if _json_key(payload) != key:
            continue
        receipt = payload.get("receipt") if isinstance(payload, dict) else None
        if isinstance(receipt, dict):
            return receipt
    return None


def _atomic_write_bytes(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("wb", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as handle:
        handle.write(body)
        spare = Path(handle.name)
    os.replace(spare, path)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    _atomic_write_bytes(path, body)


def _receipt(reply: Any) -> dict[str, Any] | None:
    try:
        payload = reply.json()
    except ValueError:
        return None
    if isinstance(payload, dict) and payload.get("run_id") is not None:
        return payload
    return None


def _jittered_wait(attempt: int, rng) -> float:
    base = settings.BACKOFF_SECONDS[attempt - 2]
    return base * (0.5 + float(rng()) / 2.0)


def _retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        seconds = float(text)
    except ValueError:
        try:
            moment = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        seconds = (moment - datetime.now(timezone.utc)).total_seconds()
    seconds = max(0.0, min(seconds, float(settings.RETRY_AFTER_CAP_SECONDS)))
    return seconds
