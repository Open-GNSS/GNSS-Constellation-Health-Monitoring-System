"""Tests for the shared Almanac write client: durable queue, retries, and idempotency."""
import hashlib
import json

import pytest
import requests

from almanac import settings
from almanac.client import AlmanacRefused, AlmanacUnavailable, enqueue, post, replay, send, token


def _batch(key, job="almanac-status"):
    return {"idempotency_key": key, "run": {"job": job, "code_version": "abc123"}}


def _bytes(batch):
    return json.dumps(batch, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _name(stamp, key):
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
    return f"{stamp}-{digest}.json"


def _write_outbox(root, name, batch):
    folder = root / settings.OUTBOX
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(_bytes(batch))
    return path


def _write_sent(root, name, batch, receipt):
    folder = root / settings.SENT
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(json.dumps({"batch": batch, "receipt": receipt}, ensure_ascii=False), encoding="utf-8")
    return path


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class FakeResponse:
    def __init__(self, status, payload=None, text="", headers=None):
        self.status_code = status
        self._payload = payload
        self._text = text
        self.headers = dict(headers or {})

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        if self._payload is None:
            raise ValueError("no json")
        return self._payload

    @property
    def text(self):
        if self._text:
            return self._text
        if self._payload is None:
            return ""
        return json.dumps(self._payload, ensure_ascii=False)


class FakeSession:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.sent = []

    def post(self, url, data, headers, timeout):
        self.sent.append({"url": url, "data": data, "headers": headers, "timeout": timeout})
        if not self.answers:
            raise AssertionError("No fake answer left")
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_replay_sends_oldest_first_and_uses_exact_outbox_bytes(tmp_path):
    older = _batch("old:1")
    newer = _batch("new:1")
    old_name = _name("20260101T000000000001Z", older["idempotency_key"])
    new_name = _name("20260101T000000000002Z", newer["idempotency_key"])
    old_path = _write_outbox(tmp_path, old_name, older)
    new_path = _write_outbox(tmp_path, new_name, newer)
    old_bytes = old_path.read_bytes()
    new_bytes = new_path.read_bytes()
    sent = FakeSession(FakeResponse(200, {"run_id": 10}), FakeResponse(200, {"run_id": 11}))

    receipts = replay(tmp_path, "token", session=sent, url="https://example.test/v1/write", sleep=lambda _: None, rng=lambda: 0.5)

    assert [call["data"] for call in sent.sent] == [old_bytes, new_bytes]
    assert [receipt["run_id"] for receipt in receipts] == [10, 11]


def test_post_retries_503_then_succeeds_after_one_wait():
    body = _bytes(_batch("retry:503"))
    waits = []
    sent = FakeSession(FakeResponse(503), FakeResponse(200, {"run_id": 42}))

    receipt = post(body, "token", session=sent, url="https://example.test/v1/write", sleep=waits.append, rng=lambda: 0.5)

    assert receipt["run_id"] == 42
    assert waits == [pytest.approx(settings.BACKOFF_SECONDS[0] * 0.75)]


def test_post_honors_retry_after_header_seconds():
    body = _bytes(_batch("retry-after:seconds"))
    waits = []
    sent = FakeSession(FakeResponse(503, headers={"Retry-After": "7"}), FakeResponse(200, {"run_id": 43}))

    receipt = post(body, "token", session=sent, url="https://example.test/v1/write", sleep=waits.append, rng=lambda: 0.5)

    assert receipt["run_id"] == 43
    assert waits == [7]


def test_connection_error_is_retried():
    body = _bytes(_batch("retry:connection"))
    waits = []
    sent = FakeSession(requests.ConnectionError("reset"), FakeResponse(200, {"run_id": 44}))

    receipt = post(body, "token", session=sent, url="https://example.test/v1/write", sleep=waits.append, rng=lambda: 0.5)

    assert receipt["run_id"] == 44
    assert waits == [pytest.approx(settings.BACKOFF_SECONDS[0] * 0.75)]


@pytest.mark.parametrize("status", [400, 401, 403, 409, 422])
def test_refused_status_is_not_retried_moves_file_and_raises(tmp_path, status):
    batch = _batch(f"refused:{status}")
    name = _name("20260101T000000000001Z", batch["idempotency_key"])
    _write_outbox(tmp_path, name, batch)
    waits = []
    sent = FakeSession(FakeResponse(status, text=f"status {status}"))

    with pytest.raises(AlmanacRefused) as refused:
        replay(tmp_path, "token", session=sent, url="https://example.test/v1/write", sleep=waits.append, rng=lambda: 0.5)

    assert refused.value.status == status
    assert f"status {status}" in refused.value.body
    assert len(sent.sent) == 1
    assert waits == []
    assert not list((tmp_path / settings.OUTBOX).glob("*.json"))
    moved = _read_json(tmp_path / settings.REFUSED / name)
    assert moved["batch"] == batch and moved["status"] == status and moved["body"] == f"status {status}"
    assert moved["refused_at"].endswith("Z")


def test_six_503_replies_raise_unavailable_after_five_waits_and_keep_outbox(tmp_path):
    batch = _batch("always:503")
    name = _name("20260101T000000000001Z", batch["idempotency_key"])
    outbox_path = _write_outbox(tmp_path, name, batch)
    waits = []
    sent = FakeSession(*[FakeResponse(503) for _ in range(settings.ATTEMPTS)])

    with pytest.raises(AlmanacUnavailable):
        replay(tmp_path, "token", session=sent, url="https://example.test/v1/write", sleep=waits.append, rng=lambda: 0.5)

    assert len(sent.sent) == settings.ATTEMPTS
    assert len(waits) == settings.ATTEMPTS - 1
    assert waits == [pytest.approx(step * 0.75) for step in settings.BACKOFF_SECONDS]
    assert outbox_path.exists()
    assert not list((tmp_path / settings.SENT).glob("*.json"))


def test_200_without_run_id_is_retried():
    body = _bytes(_batch("missing:run-id"))
    waits = []
    sent = FakeSession(FakeResponse(200, {"rows_written": 12}), FakeResponse(200, {"run_id": 45}))

    receipt = post(body, "token", session=sent, url="https://example.test/v1/write", sleep=waits.append, rng=lambda: 0.5)

    assert receipt["run_id"] == 45
    assert len(sent.sent) == 2
    assert waits == [pytest.approx(settings.BACKOFF_SECONDS[0] * 0.75)]


def test_enqueue_twice_with_same_idempotency_key_writes_once(tmp_path):
    batch = _batch("same:key")

    first = enqueue(tmp_path, batch)
    second = enqueue(tmp_path, batch)

    assert first == second
    files = list((tmp_path / settings.OUTBOX).glob("*.json"))
    assert files == [first]
    assert first.read_bytes() == _bytes(batch)


def test_send_returns_existing_sent_receipt_without_resending(tmp_path):
    batch = _batch("already:sent")
    name = _name("20260101T000000000123Z", batch["idempotency_key"])
    receipt = {"run_id": 77, "rows_written": 1}
    _write_sent(tmp_path, name, batch, receipt)
    sent = FakeSession()

    found = send(tmp_path, batch, "token", session=sent, url="https://example.test/v1/write", sleep=lambda _: None, rng=lambda: 0.5)

    assert found == receipt
    assert sent.sent == []


def test_send_replays_unsent_older_batches_before_new_one(tmp_path):
    older = _batch("older:queued")
    older_name = _name("20260101T000000000001Z", older["idempotency_key"])
    older_path = _write_outbox(tmp_path, older_name, older)
    older_bytes = older_path.read_bytes()
    newer = _batch("new:queued")
    sent = FakeSession(FakeResponse(200, {"run_id": 90}), FakeResponse(200, {"run_id": 91}))

    receipt = send(tmp_path, newer, "token", session=sent, url="https://example.test/v1/write", sleep=lambda _: None, rng=lambda: 0.5)

    assert [call["data"] for call in sent.sent][0] == older_bytes
    assert _bytes(newer) in [call["data"] for call in sent.sent]
    assert receipt["run_id"] == 91


def test_token_raises_with_status_variable_name_when_unset(monkeypatch):
    monkeypatch.delenv("ALMANAC_TOKEN_STATUS", raising=False)

    with pytest.raises(RuntimeError, match="ALMANAC_TOKEN_STATUS"):
        token("status")


def test_a_corrupt_or_refused_file_never_blocks_the_good_ones_behind_it(tmp_path):
    good_one, refused_one, good_two = _batch("good:1"), _batch("bad:422"), _batch("good:2")
    (tmp_path / settings.OUTBOX).mkdir(parents=True)
    corrupt = tmp_path / settings.OUTBOX / "20260101T000000000000Z-000000000000.json"
    corrupt.write_bytes(b'{"idempotency_key": "cut off mid-wr')
    _write_outbox(tmp_path, _name("20260101T000000000001Z", "good:1"), good_one)
    _write_outbox(tmp_path, _name("20260101T000000000002Z", "bad:422"), refused_one)
    _write_outbox(tmp_path, _name("20260101T000000000003Z", "good:2"), good_two)
    session = FakeSession(FakeResponse(200, {"run_id": 1}), FakeResponse(422, text="no entity"),
                          FakeResponse(200, {"run_id": 2}))

    with pytest.raises(AlmanacRefused) as refused:   # the job still fails loudly
        replay(tmp_path, "token", session=session, url="https://example.test/v1/write", sleep=lambda _: None)

    assert [json.loads(call["data"])["idempotency_key"] for call in session.sent] == ["good:1", "bad:422", "good:2"]
    assert not list((tmp_path / settings.OUTBOX).glob("*.json"))
    receipts = {_read_json(path)["batch"]["idempotency_key"]: _read_json(path)["receipt"]["run_id"]
                for path in (tmp_path / settings.SENT).glob("*.json")}
    assert receipts == {"good:1": 1, "good:2": 2}
    kept = {path.name: _read_json(path) for path in (tmp_path / settings.REFUSED).glob("*.json")}
    assert "cut off mid-wr" in kept[corrupt.name]["raw"] and "not valid JSON" in kept[corrupt.name]["body"]
    assert kept[_name("20260101T000000000002Z", "bad:422")]["status"] == 422
    assert all(record["refused_at"].endswith("Z") for record in kept.values())
    assert "no entity" in refused.value.body


def test_a_redirect_is_refused_not_retried():
    waits = []
    with pytest.raises(AlmanacRefused):
        post(b"{}", "token", url="https://example.test/v1/write", session=FakeSession(FakeResponse(302)), sleep=waits.append)
    assert waits == []


def test_the_same_key_with_other_content_is_refused_but_new_run_times_are_the_same_batch(tmp_path):
    batch = {**_batch("status:abc"), "assertions": [{"ref": "a", "value": "in service"}]}
    enqueue(tmp_path, batch)
    assert enqueue(tmp_path, {**batch, "run": {"job": "almanac-status", "code_version": "later"}}).parent.name == "outbox"
    with pytest.raises(AlmanacRefused):
        enqueue(tmp_path, {**batch, "assertions": [{"ref": "a", "value": "not usable"}]})
    with pytest.raises(AlmanacRefused):   # equal in Python, different bytes on the wire
        enqueue(tmp_path, {**batch, "assertions": [{"ref": "a", "value": "in service", "n": 1.0}]})
    assert len(list((tmp_path / settings.OUTBOX).glob("*.json"))) == 1


def test_an_outbox_file_that_cannot_be_read_is_refused_and_the_next_one_still_sends(tmp_path, monkeypatch):
    locked = _write_outbox(tmp_path, _name("20260101T000000000001Z", "locked"), _batch("locked"))
    _write_outbox(tmp_path, _name("20260101T000000000002Z", "good"), _batch("good"))
    real = type(locked).read_bytes
    monkeypatch.setattr(type(locked), "read_bytes", lambda self: (_ for _ in ()).throw(PermissionError("denied"))
                        if self.name == locked.name else real(self))
    with pytest.raises(AlmanacRefused):
        replay(tmp_path, "token", session=FakeSession(FakeResponse(200, {"run_id": 7})), url="https://example.test/v1/write")
    assert "denied" in _read_json(tmp_path / settings.REFUSED / locked.name)["body"]
    assert [_read_json(p)["receipt"]["run_id"] for p in (tmp_path / settings.SENT).glob("*.json")] == [7]
