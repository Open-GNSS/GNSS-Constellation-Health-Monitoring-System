"""The shared Almanac write client: outbox first, exact bytes kept, retries only what can heal, one bad file never
blocks the rest (docs/almanac.md › The client)."""
import json
import threading

import pytest
import requests

from almanac import client, settings
from almanac.client import AlmanacRefused, AlmanacUnavailable

URL = "https://example.test/v1/write"
NO_WAIT = {"url": URL, "sleep": lambda _: None, "rng": lambda: 0.5}


def receipt(run_id=1, **extra):
    return {"run_id": run_id, "rows_written": 3, "replayed": False, "assertions": {}, "decisions": {},
            "snapshot": {"version": run_id, "sha256": "a" * 64}, **extra}


def batch(key, **extra):
    return {"idempotency_key": key, "run": {"job": "almanac-status", "code_version": "abc123"}, **extra}


class Reply:
    def __init__(self, status, payload=None, text="", headers=None):
        self.status_code, self._payload, self._text, self.headers = status, payload, text, dict(headers or {})

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload

    @property
    def text(self):
        return self._text or (json.dumps(self._payload) if self._payload is not None else "")


class Session:
    def __init__(self, *answers):
        self.answers, self.sent = list(answers), []

    def post(self, url, data, headers, timeout, allow_redirects=True):
        self.sent.append({"data": data, "headers": headers, "allow_redirects": allow_redirects})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def outbox(root):
    return sorted(p.name for p in (root / settings.OUTBOX).glob("*.json"))


# ------------------------------------------------------------------------------------------- queue and replay

def test_replay_sends_oldest_first_the_exact_queued_bytes_and_keeps_them_with_the_receipt(tmp_path):
    first = client.enqueue(tmp_path, batch("k:1"))
    second = client.enqueue(tmp_path, batch("k:2"))
    queued = [first.read_bytes(), second.read_bytes()]
    session = Session(Reply(200, receipt(1)), Reply(200, receipt(2)))

    client.replay(tmp_path, "t", session=session, **NO_WAIT)

    sent = tmp_path / settings.SENT
    assert [call["data"] for call in session.sent] == queued
    assert [(sent / first.name).read_bytes(), (sent / second.name).read_bytes()] == queued
    assert json.loads((sent / (first.stem + ".receipt.json")).read_text())["run_id"] == 1
    assert outbox(tmp_path) == [] and session.sent[0]["headers"]["Authorization"] == "Bearer t"


def test_the_same_key_and_bytes_is_queued_once_and_other_bytes_are_refused(tmp_path):
    client.enqueue(tmp_path, batch("k"))
    client.enqueue(tmp_path, batch("k"))
    assert len(outbox(tmp_path)) == 1
    with pytest.raises(AlmanacRefused):   # even another run: a rerun checks receipt_for() before it builds
        client.enqueue(tmp_path, {**batch("k"), "run": {"job": "almanac-status", "code_version": "def456"}})
    with pytest.raises(AlmanacRefused):   # equal in Python, different on the wire
        client.enqueue(tmp_path, {**batch("k"), "assertions": [{"n": 1.0}]})


def test_a_sent_batch_is_not_sent_again_and_its_receipt_is_found(tmp_path):
    client.send(tmp_path, batch("k"), "t", session=Session(Reply(200, receipt(7))), **NO_WAIT)
    assert client.receipt_for(tmp_path, "k")["run_id"] == 7
    assert client.send(tmp_path, batch("k"), "t", session=Session(), **NO_WAIT)["run_id"] == 7


def test_the_key_is_kept_exactly_as_given(tmp_path):
    client.send(tmp_path, batch(" status:1 "), "t", session=Session(Reply(200, receipt(3))), **NO_WAIT)
    assert client.receipt_for(tmp_path, " status:1 ")["run_id"] == 3
    assert client.receipt_for(tmp_path, "status:1") is None


def test_an_older_unsent_batch_goes_before_the_new_one(tmp_path):
    client.enqueue(tmp_path, batch("old"))
    session = Session(Reply(200, receipt(1)), Reply(200, receipt(2)))
    assert client.send(tmp_path, batch("new"), "t", session=session, **NO_WAIT)["run_id"] == 2
    assert [json.loads(call["data"])["idempotency_key"] for call in session.sent] == ["old", "new"]


# ------------------------------------------------------------------------------------- one bad file, the rest go

def test_a_corrupt_or_refused_file_never_blocks_the_good_ones_and_is_kept_intact(tmp_path):
    (tmp_path / settings.OUTBOX).mkdir(parents=True)
    corrupt = tmp_path / settings.OUTBOX / "20260101T000000000000Z-000000000000.json"
    corrupt.write_bytes(b'{"idempotency_key": "cut off mid-wr\xff')
    client.enqueue(tmp_path, batch("good:1"))
    refused = client.enqueue(tmp_path, batch("bad:422"))
    client.enqueue(tmp_path, batch("good:2"))
    session = Session(Reply(200, receipt(1)), Reply(422, text="no entity"), Reply(200, receipt(2)))

    with pytest.raises(AlmanacRefused) as raised:
        client.replay(tmp_path, "t", session=session, **NO_WAIT)

    assert [json.loads(c["data"])["idempotency_key"] for c in session.sent] == ["good:1", "bad:422", "good:2"]
    assert client.receipt_for(tmp_path, "good:1")["run_id"] == 1 and client.receipt_for(tmp_path, "good:2")["run_id"] == 2
    kept = tmp_path / settings.REFUSED
    assert (kept / corrupt.name).read_bytes() == b'{"idempotency_key": "cut off mid-wr\xff'   # byte for byte
    assert "unreadable" in json.loads((kept / (corrupt.stem + ".reason.json")).read_text())["reason"]
    reason = json.loads((kept / (refused.stem + ".reason.json")).read_text())
    assert reason["status"] == 422 and reason["reason"] == "no entity" and reason["refused_at"].endswith("Z")
    assert outbox(tmp_path) == [] and "no entity" in raised.value.body


def test_a_file_that_cannot_be_read_is_moved_whole_and_the_next_one_still_sends(tmp_path, monkeypatch):
    locked = client.enqueue(tmp_path, batch("locked"))
    original = locked.read_bytes()
    client.enqueue(tmp_path, batch("good"))
    real = type(locked).read_bytes
    monkeypatch.setattr(type(locked), "read_bytes",
                        lambda self: (_ for _ in ()).throw(PermissionError("denied")) if self.name == locked.name else real(self))
    with pytest.raises(AlmanacRefused):
        client.replay(tmp_path, "t", session=Session(Reply(200, receipt(7))), **NO_WAIT)
    monkeypatch.undo()
    assert (tmp_path / settings.REFUSED / locked.name).read_bytes() == original   # never rewritten or deleted
    assert client.receipt_for(tmp_path, "good")["run_id"] == 7


def test_a_deeply_nested_file_is_refused_like_any_unreadable_one(tmp_path):
    (tmp_path / settings.OUTBOX).mkdir(parents=True)
    (tmp_path / settings.OUTBOX / "20260101T000000000000Z-000000000000.json").write_bytes(b"[" * 100_000 + b"]" * 100_000)
    client.enqueue(tmp_path, batch("good"))
    with pytest.raises(AlmanacRefused):
        client.replay(tmp_path, "t", session=Session(Reply(200, receipt(4))), **NO_WAIT)
    assert client.receipt_for(tmp_path, "good")["run_id"] == 4


def test_two_replayers_at_once_send_each_batch_once(tmp_path):
    for n in range(5):
        client.enqueue(tmp_path, batch(f"k:{n}"))
    session = Session(*[Reply(200, receipt(n + 1)) for n in range(5)])
    threads = [threading.Thread(target=client.replay, args=(tmp_path, "t"), kwargs={"session": session, **NO_WAIT})
               for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(json.loads(call["data"])["idempotency_key"] for call in session.sent) == [f"k:{n}" for n in range(5)]
    assert outbox(tmp_path) == []


# ------------------------------------------------------------------------------------------------- the retries

def test_503_then_a_receipt_succeeds_after_one_jittered_wait():
    waits = []
    result = client.post(b"{}", "t", url=URL, session=Session(Reply(503), Reply(200, receipt(1))), sleep=waits.append,
                         rng=lambda: 0.5)
    assert result["run_id"] == 1 and waits == [pytest.approx(settings.BACKOFF_SECONDS[0] * 0.75)]


def test_retry_after_is_a_minimum_never_a_shortcut():
    waits = []
    client.post(b"{}", "t", url=URL, session=Session(Reply(429, headers={"Retry-After": "0"}), Reply(200, receipt(1))),
                sleep=waits.append, rng=lambda: 0.5)
    assert waits == [pytest.approx(settings.BACKOFF_SECONDS[0] * 0.75)]   # 0 does not mean "at once"
    waits.clear()
    client.post(b"{}", "t", url=URL, session=Session(Reply(503, headers={"Retry-After": "120"}), Reply(200, receipt(1))),
                sleep=waits.append, rng=lambda: 0.5)
    assert waits == [120]


def test_a_retry_after_longer_than_the_run_waits_leaves_the_batch_for_the_next_run():
    waits = []
    with pytest.raises(AlmanacUnavailable):
        client.post(b"{}", "t", url=URL, session=Session(Reply(503, headers={"Retry-After": "1200"})), sleep=waits.append)
    assert waits == []


def test_a_connection_error_is_retried_but_a_broken_url_is_not():
    assert client.post(b"{}", "t", url=URL, session=Session(requests.ConnectionError("down"), Reply(200, receipt(1))),
                       sleep=lambda _: None)["run_id"] == 1
    with pytest.raises(AlmanacRefused):
        client.post(b"{}", "t", url=URL, session=Session(requests.exceptions.MissingSchema("no schema")), sleep=lambda _: None)


@pytest.mark.parametrize("status", [302, 307, 400, 401, 403, 409, 422])
def test_redirects_and_refusals_are_never_retried_or_followed(status):
    session = Session(Reply(status, text=f"status {status}"))
    with pytest.raises(AlmanacRefused) as refused:
        client.post(b"{}", "t", url=URL, session=session, sleep=lambda _: pytest.fail("waited"))
    assert refused.value.status == status and session.sent[0]["allow_redirects"] is False


@pytest.mark.parametrize("bad", [{}, {"run_id": False}, {**receipt(5), "run_id": 0},
                                 {**receipt(5), "snapshot": {"version": 4, "sha256": "a" * 64}},
                                 {**receipt(5), "snapshot": None}, {**receipt(5), "assertions": None}])
def test_a_2xx_without_a_valid_receipt_is_not_taken_as_one(bad):
    result = client.post(b"{}", "t", url=URL, session=Session(Reply(200, bad), Reply(200, receipt(5))), sleep=lambda _: None)
    assert result == receipt(5)


def test_six_503s_leave_the_batch_in_the_outbox(tmp_path):
    client.enqueue(tmp_path, batch("k"))
    waits = []
    with pytest.raises(AlmanacUnavailable):
        client.replay(tmp_path, "t", session=Session(*[Reply(503)] * 6), url=URL, sleep=waits.append, rng=lambda: 0.5)
    assert len(waits) == 5 and len(outbox(tmp_path)) == 1


def test_token_names_the_missing_variable(monkeypatch):
    monkeypatch.delenv("ALMANAC_TOKEN_STATUS", raising=False)
    with pytest.raises(RuntimeError, match="ALMANAC_TOKEN_STATUS"):
        client.token("status")


# ---- Round 3 (gpt-6-astra)

def test_an_answer_cut_off_mid_read_is_retried_not_refused():
    result = client.post(b"{}", "t", url=URL, sleep=lambda _: None,
                         session=Session(requests.exceptions.ChunkedEncodingError("cut"), Reply(200, receipt(2))))
    assert result["run_id"] == 2


@pytest.mark.parametrize("section", ["assertions", "decisions"])
def test_a_receipt_must_name_every_ref_of_the_batch_with_a_real_id_and_a_wrong_one_is_retried(tmp_path, section):
    client.enqueue(tmp_path, batch("k", **{section: [{"ref": "a"}]}))
    wrong = [Reply(200, receipt(5, **{section: bad})) for bad in ({"a": None}, {}, {"a": 5, "b": 6})]
    client.replay(tmp_path, "t", session=Session(*wrong, Reply(200, receipt(5, **{section: {"a": 51}}))), **NO_WAIT)
    assert client.receipt_for(tmp_path, "k")[section] == {"a": 51}
    client.enqueue(tmp_path, batch("j", **{section: [{"ref": "a"}]}))
    with pytest.raises(AlmanacUnavailable):   # never a right one: the batch waits for the next run
        client.replay(tmp_path, "t", session=Session(*[Reply(200, receipt(6, **{section: {}}))] * 6), **NO_WAIT)
    assert len(outbox(tmp_path)) == 1


@pytest.mark.parametrize("status", [408, 500, 502, 504])
def test_every_retryable_status_is_retried(status):
    assert client.post(b"{}", "t", url=URL, session=Session(Reply(status), Reply(200, receipt(1))), sleep=lambda _: None)["run_id"] == 1


def test_a_2xx_without_a_receipt_waits_its_retry_after():
    waits = []
    client.post(b"{}", "t", url=URL, session=Session(Reply(200, {}, headers={"Retry-After": "120"}), Reply(200, receipt(1))),
                sleep=waits.append, rng=lambda: 0.5)
    assert waits == [120]


def test_backoff_grows_try_by_try_within_its_jitter():
    waits = []
    with pytest.raises(AlmanacUnavailable):
        client.post(b"{}", "t", url=URL, session=Session(*[Reply(503)] * 6), sleep=waits.append, rng=lambda: 1.0)
    assert waits == list(settings.BACKOFF_SECONDS)


def test_a_new_batch_without_a_key_still_lets_the_queue_go(tmp_path):
    client.enqueue(tmp_path, batch("good"))
    with pytest.raises(ValueError):
        client.send(tmp_path, {}, "t", session=Session(Reply(200, receipt(2))), **NO_WAIT)
    assert client.receipt_for(tmp_path, "good")["run_id"] == 2


def test_a_new_batch_that_cannot_be_queued_still_lets_the_queue_go(tmp_path):
    client.enqueue(tmp_path, batch("k"))
    client.enqueue(tmp_path, batch("good"))
    session = Session(Reply(200, receipt(1)), Reply(200, receipt(2)))
    with pytest.raises(AlmanacRefused):
        client.send(tmp_path, {**batch("k"), "assertions": [{"ref": "other"}]}, "t", session=session, **NO_WAIT)
    assert client.receipt_for(tmp_path, "good")["run_id"] in (1, 2) and outbox(tmp_path) == []


def test_an_unusable_retry_after_on_a_refusal_never_stops_the_queue(tmp_path):
    client.enqueue(tmp_path, batch("bad"))
    client.enqueue(tmp_path, batch("good"))
    huge = {"Retry-After": "Thu, 01 Jan 100000000000000000000 00:00:00 GMT"}
    session = Session(Reply(422, text="no", headers=huge), Reply(200, receipt(3)))
    with pytest.raises(AlmanacRefused):
        client.replay(tmp_path, "t", session=session, **NO_WAIT)
    assert client.receipt_for(tmp_path, "good")["run_id"] == 3


def test_a_new_outbox_folder_is_synced_in_its_parent(tmp_path, monkeypatch):
    synced = []
    monkeypatch.setattr(client, "_sync_folder", lambda folder: synced.append(folder))
    client.enqueue(tmp_path / "fresh" / "spool", batch("k"))
    assert tmp_path / "fresh" in synced and tmp_path / "fresh" / "spool" in synced



def test_a_new_batch_too_deep_to_serialise_still_lets_the_queue_go(tmp_path):
    client.enqueue(tmp_path, batch("good"))
    nested = None
    for _ in range(100_000):
        nested = [nested]
    with pytest.raises(RecursionError):
        client.send(tmp_path, {"idempotency_key": "deep", "run": nested}, "t", session=Session(Reply(200, receipt(2))), **NO_WAIT)
    assert client.receipt_for(tmp_path, "good")["run_id"] == 2



def test_after_the_clock_steps_back_a_new_batch_still_goes_after_the_ones_queued_before(tmp_path, monkeypatch):
    first = client.enqueue(tmp_path, batch("identity"))
    real = client.datetime
    class Earlier(real):
        @classmethod
        def now(cls, tz=None):
            return real.now(tz) - client.timedelta(minutes=1)
    monkeypatch.setattr(client, "datetime", Earlier)
    second = client.enqueue(tmp_path, batch("status"))
    assert sorted([second.name, first.name]) == [first.name, second.name]



def test_a_stray_file_name_never_stops_queueing(tmp_path):
    (tmp_path / settings.SENT).mkdir(parents=True)
    (tmp_path / settings.SENT / "z-000000000000.json").write_text(json.dumps(batch("odd")))
    (tmp_path / settings.SENT / "20269999T000000000000Z-000000000000.json").write_text("{")   # month 99
    (tmp_path / settings.SENT / "99991231T235959999999Z-000000000000.json").write_text("{")   # cannot go one later
    assert client.enqueue(tmp_path, batch("next")).exists()


def test_a_refused_file_never_overwrites_one_kept_before(tmp_path):
    first = client.enqueue(tmp_path, batch("k"))
    with pytest.raises(AlmanacRefused):
        client.replay(tmp_path, "t", session=Session(Reply(422, text="first")), **NO_WAIT)
    (tmp_path / settings.OUTBOX).mkdir(exist_ok=True)
    (tmp_path / settings.OUTBOX / first.name).write_bytes(client.serialise({**batch("k"), "assertions": []}))   # the same name again
    with pytest.raises(AlmanacRefused):
        client.replay(tmp_path, "t", session=Session(Reply(422, text="second")), **NO_WAIT)
    kept = [path for path in (tmp_path / settings.REFUSED).glob("*.json") if not path.name.endswith(".reason.json")]
    reasons = sorted(json.loads(path.read_text())["reason"] for path in (tmp_path / settings.REFUSED).glob("*.reason.json"))
    assert len(kept) == 2 and reasons == ["first", "second"]



@pytest.mark.parametrize("code", sorted(settings.ANSWERS))
def test_every_answer_in_the_shared_table_gets_the_action_it_names(tmp_path, code):
    """One row per answer of answers.json: the Worker's answer, then what the client does with the queued batch."""
    client.enqueue(tmp_path, batch("k"))
    action = settings.ANSWERS[code]["client"]
    reply = Reply(int(code), receipt()) if action == "receipt" else Reply(int(code), text="answer")
    if action == "receipt":
        client.replay(tmp_path, "t", session=Session(reply), **NO_WAIT)
    elif action in ("refuse", "hold"):
        with pytest.raises(AlmanacRefused):
            client.replay(tmp_path, "t", session=Session(reply), **NO_WAIT)
    else:
        with pytest.raises(client.AlmanacUnavailable):
            client.replay(tmp_path, "t", session=Session(*[reply] * 10), **NO_WAIT)
    where = {folder: [p.name for p in (tmp_path / folder).glob("*.json") if "." not in p.stem]
             for folder in (settings.OUTBOX, settings.SENT, settings.REFUSED)}
    expected = {"receipt": settings.SENT, "refuse": settings.REFUSED, "retry": settings.OUTBOX, "hold": settings.OUTBOX}[action]
    assert [folder for folder, names in where.items() if names] == [expected]



def test_the_contract_table_is_the_shared_answer_table():
    import re
    from pathlib import Path
    doc = (Path(__file__).resolve().parent.parent / "docs" / "almanac.md").read_text()
    rows = dict(re.findall(r"^\| (\d{3}) \| .* \| (receipt|refuse|retry|hold) \|$", doc, flags=re.M))
    assert rows == {code: row["client"] for code, row in settings.ANSWERS.items()}



def test_a_broken_url_leaves_the_whole_queue_waiting_and_still_fails(tmp_path):
    client.enqueue(tmp_path, batch("one"))
    client.enqueue(tmp_path, batch("two"))
    broken = requests.exceptions.MissingSchema("no scheme")
    with pytest.raises(AlmanacRefused):
        client.replay(tmp_path, "t", session=Session(broken, broken), **NO_WAIT)
    assert len(outbox(tmp_path)) == 2 and not list((tmp_path / settings.REFUSED).glob("*.json"))



@pytest.mark.parametrize("status", [301, 401, 404])
def test_a_wrong_token_url_or_redirect_holds_the_whole_queue_and_still_fails(tmp_path, status):
    client.enqueue(tmp_path, batch("one"))
    client.enqueue(tmp_path, batch("two"))
    with pytest.raises(AlmanacRefused):
        client.replay(tmp_path, "t", session=Session(Reply(status, text="no"), Reply(status, text="no")), **NO_WAIT)
    assert len(outbox(tmp_path)) == 2 and not list((tmp_path / settings.REFUSED).glob("*.json"))
