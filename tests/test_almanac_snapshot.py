"""The snapshot reader keeps only a copy whose schema and hash check out, and falls back to it when the Almanac is down."""
import hashlib
import json
from datetime import datetime, timezone

import pytest
import requests

from almanac import snapshot as reader

SNAP = {"schema": "almanac-snapshot/1", "version": 42, "published_at": "2026-12-17T06:41:21Z",
        "as_of": {"status": "2026-12-17T06:41:20Z"}, "satellites": [{"svn": "E210", "name": "GSAT0210"}],
        "decisions": [{"entity": "E210", "kind": "operating_status", "value": "not usable"}]}
BODY = json.dumps(SNAP).encode()
POINTER = {"schema": "almanac-snapshot/1", "version": 42, "sha256": hashlib.sha256(BODY).hexdigest(),
           "key": "snapshots/0000000042-" + hashlib.sha256(BODY).hexdigest() + ".json"}
NOW = datetime(2026, 12, 17, 7, 41, 21, tzinfo=timezone.utc)


class Reply:
    def __init__(self, status=200, content=b""):
        self.status_code, self.content = status, content

    def json(self):
        return json.loads(self.content)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")


class Session:
    def __init__(self, *replies):
        self.replies = list(replies)

    def get(self, url, timeout):
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def good():
    return Session(Reply(200, json.dumps(POINTER).encode()), Reply(200, BODY))


def test_a_good_snapshot_is_read_kept_and_aged(tmp_path):
    result = reader.read(good(), tmp_path, NOW)
    assert result["live"] and result["error"] is None and result["age_seconds"] == 3600
    assert (tmp_path / f"{POINTER['sha256']}.json").read_bytes() == BODY
    assert reader.current(result["snapshot"], "operating_status")["E210"]["value"] == "not usable"


@pytest.mark.parametrize("body", [BODY.replace(b"not usable", b"in service"), b"{half a fi"])
def test_a_file_that_does_not_match_its_pointer_never_replaces_the_last_good_copy(tmp_path, body):
    reader.read(good(), tmp_path, NOW)
    result = reader.read(Session(Reply(200, json.dumps(POINTER).encode()), Reply(200, body)), tmp_path, NOW)
    assert not result["live"] and "sha256" in result["error"]
    assert result["snapshot"] == SNAP and (tmp_path / f"{POINTER['sha256']}.json").read_bytes() == BODY


def test_almanac_down_gives_the_last_good_copy_with_its_age(tmp_path):
    reader.read(good(), tmp_path, NOW)
    result = reader.read(Session(requests.ConnectionError("down")), tmp_path, NOW)
    assert not result["live"] and "not reachable" in result["error"]
    assert result["snapshot"] == SNAP and result["age_seconds"] == 3600


def test_almanac_down_and_nothing_kept_gives_no_snapshot(tmp_path):
    result = reader.read(Session(Reply(503)), tmp_path, NOW)
    assert result == {"snapshot": None, "live": False, "error": result["error"], "age_seconds": None}


def test_a_wrong_schema_is_refused():
    pointer = {**POINTER, "schema": "almanac-snapshot/2"}
    with pytest.raises(reader.SnapshotError):
        reader.check(pointer, BODY)


def _pair(version, published="2026-12-17T06:41:21Z", **change):
    snap = {**SNAP, "version": version, "published_at": published, **change}
    body = json.dumps(snap).encode()
    digest = hashlib.sha256(body).hexdigest()
    pointer = {"schema": "almanac-snapshot/1", "version": version, "sha256": digest, "key": f"snapshots/{version:010d}-{digest}.json"}
    return pointer, body


def _session(pointer, body):
    return Session(Reply(200, json.dumps(pointer).encode()), Reply(200, body))


def test_a_crash_between_the_snapshot_and_its_pointer_leaves_the_last_good_pair(tmp_path, monkeypatch):
    reader.read(good(), tmp_path, NOW)
    pointer, body = _pair(43)
    real = reader._write
    def crash_on_pointer(path, data):
        if path.name == "pointer.json":
            raise OSError("power cut")
        real(path, data)
    monkeypatch.setattr(reader, "_write", crash_on_pointer)
    reader.read(_session(pointer, body), tmp_path, NOW)
    monkeypatch.undo()
    assert reader.read(Session(requests.ConnectionError("down")), tmp_path, NOW)["snapshot"]["version"] == 42


def test_a_slower_read_of_an_older_version_never_replaces_a_newer_copy(tmp_path):
    newer, newer_body = _pair(43)
    reader.read(_session(newer, newer_body), tmp_path, NOW)
    result = reader.read(good(), tmp_path, NOW)   # version 42 arrives late
    assert result["snapshot"]["version"] == 43
    assert reader.read(Session(requests.ConnectionError("down")), tmp_path, NOW)["snapshot"]["version"] == 43


@pytest.mark.parametrize("change", [{"published_at": "bad"}, {"decisions": None}, {"satellites": {}}, {"decisions": [7]}])
def test_a_snapshot_that_would_break_a_page_is_refused_and_the_good_copy_kept(tmp_path, change):
    reader.read(good(), tmp_path, NOW)
    pointer, body = _pair(43, **change)
    result = reader.read(_session(pointer, body), tmp_path, NOW)
    assert not result["live"] and result["snapshot"]["version"] == 42


@pytest.mark.parametrize("change", [{"decisions": [{"kind": "operating_status", "value": "in service"}]},
                                    {"satellites": [{"name": "GSAT0210"}]}])
def test_rows_a_page_reads_must_have_their_fields(tmp_path, change):
    reader.read(good(), tmp_path, NOW)
    pointer, body = _pair(43, **change)
    assert reader.read(_session(pointer, body), tmp_path, NOW)["snapshot"]["version"] == 42


def test_a_snapshot_without_published_at_is_refused_not_a_crash(tmp_path):
    reader.read(good(), tmp_path, NOW)
    snap = {key: value for key, value in {**SNAP, "version": 43}.items() if key != "published_at"}
    body = json.dumps(snap).encode()
    pointer = {**POINTER, "version": 43, "sha256": hashlib.sha256(body).hexdigest()}
    result = reader.read(_session(pointer, body), tmp_path, NOW)
    assert not result["live"] and result["snapshot"]["version"] == 42



def test_a_custom_cache_folder_never_feeds_the_default_memory_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(reader, "_MEMO", {"at": None, "read": None})
    monkeypatch.setattr(reader, "fetch", lambda session=None: (POINTER, BODY, SNAP))
    reader.read(folder=tmp_path, now=NOW)   # a writer's own cache, no session: the identity script's read
    assert reader._MEMO["read"] is None


def test_a_reader_waits_for_a_keeper_and_never_sees_half_a_pair(tmp_path):
    reader.read(good(), tmp_path, NOW)
    import fcntl
    with open(tmp_path / ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)   # a keeper is mid-write
        got = []
        import threading
        thread = threading.Thread(target=lambda: got.append(reader._last_good(tmp_path)))
        thread.start()
        thread.join(0.2)
        assert thread.is_alive() and not got   # waiting, not reading a pair being replaced
        fcntl.flock(lock, fcntl.LOCK_UN)
    thread.join(2)
    assert got[0]["version"] == 42



def test_a_failed_read_never_erases_a_good_copy_in_memory(monkeypatch, tmp_path):
    monkeypatch.setattr(reader, "_MEMO", {"at": 0.0, "read": {"snapshot": SNAP, "live": True, "error": None}})
    monkeypatch.setattr(reader, "cache_dir", lambda: tmp_path)   # nothing on disk
    monkeypatch.setattr(reader, "fetch", lambda session=None, **kwargs: (_ for _ in ()).throw(reader.SnapshotError("down")))
    result = reader.read(now=NOW)
    assert result["snapshot"] == SNAP and reader._MEMO["read"]["snapshot"] == SNAP


def test_a_kept_copy_on_a_read_only_disk_is_still_read(tmp_path):
    reader.read(good(), tmp_path, NOW)
    for path in tmp_path.iterdir():
        path.chmod(0o444)
    tmp_path.chmod(0o555)
    try:
        assert reader._last_good(tmp_path)["version"] == 42
    finally:
        tmp_path.chmod(0o755)
