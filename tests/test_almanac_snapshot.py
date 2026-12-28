"""The snapshot reader keeps only a copy whose schema and hash check out, and falls back to it when the Almanac is down."""
import hashlib
from pathlib import Path
import json
from datetime import datetime, timezone

import pytest
import requests

from almanac import snapshot as reader
from almanac.snapshot import read as real_read   # conftest stubs reader.read for every other test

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
    result = real_read(good(), tmp_path, NOW)
    assert result["live"] and result["error"] is None and result["age_seconds"] == 3600
    assert (tmp_path / f"{POINTER['sha256']}.json").read_bytes() == BODY
    assert reader.current(result["snapshot"], "operating_status")["E210"]["value"] == "not usable"


@pytest.mark.parametrize("body", [BODY.replace(b"not usable", b"in service"), b"{half a fi"])
def test_a_file_that_does_not_match_its_pointer_never_replaces_the_last_good_copy(tmp_path, body):
    real_read(good(), tmp_path, NOW)
    result = real_read(Session(Reply(200, json.dumps(POINTER).encode()), Reply(200, body)), tmp_path, NOW)
    assert not result["live"] and "sha256" in result["error"]
    assert result["snapshot"] == SNAP and (tmp_path / f"{POINTER['sha256']}.json").read_bytes() == BODY


def test_almanac_down_gives_the_last_good_copy_with_its_age(tmp_path):
    real_read(good(), tmp_path, NOW)
    result = real_read(Session(requests.ConnectionError("down")), tmp_path, NOW)
    assert not result["live"] and "not reachable" in result["error"]
    assert result["snapshot"] == SNAP and result["age_seconds"] == 3600


def test_almanac_down_and_nothing_kept_gives_no_snapshot(tmp_path):
    result = real_read(Session(Reply(503), Reply(503)), tmp_path, NOW)   # the Almanac, then the copy on GitHub
    assert result == {"snapshot": None, "live": False, "error": result["error"], "empty": False, "age_seconds": None}


def test_a_machine_with_no_copy_reads_the_one_saved_on_github_and_keeps_it(tmp_path):
    seen = []

    class Asking(Session):
        def get(self, url, timeout):
            seen.append(url)
            return super().get(url, timeout)
    result = real_read(Asking(requests.ConnectionError("down"), Reply(200, BODY)), tmp_path, NOW)
    assert result["snapshot"] == SNAP and not result["live"] and result["age_seconds"] == 3600   # said with its own date
    assert seen[1] == "https://raw.githubusercontent.com/Open-GNSS/GNSS-Constellation-Health-Monitoring-System/almanac/snapshot.json"
    again = real_read(Session(requests.ConnectionError("down")), tmp_path, NOW)   # from this disk: GitHub is not asked
    assert again["snapshot"] == SNAP


@pytest.mark.parametrize("body", [b"{half a fi", b"[]", BODY.replace(b"almanac-snapshot/1", b"almanac-snapshot/9")])
def test_a_broken_copy_on_github_is_no_copy(tmp_path, body):
    result = real_read(Session(Reply(503), Reply(200, body)), tmp_path, NOW)
    assert result["snapshot"] is None and not list(tmp_path.glob("*.json"))


def test_the_dashboard_asks_the_almanac_alone(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(reader.requests, "get", lambda url, timeout: seen.append(url) or Reply(503))
    monkeypatch.setattr(reader, "cache_dir", lambda: tmp_path)
    monkeypatch.setattr(reader, "_MEMO", {"at": None, "read": None})
    monkeypatch.setattr(reader, "read", real_read)
    shown = reader.read_for_page(NOW)
    assert shown["snapshot"] is None and not shown["empty"] and seen == ["https://almanac.opengnss.org/v1/snapshot/latest"]


@pytest.mark.parametrize("change", [{"schema": "almanac-snapshot/2"}, {"version": 43}])
def test_a_file_of_another_schema_or_version_than_its_pointer_is_refused(change):
    with pytest.raises(reader.SnapshotError):
        reader.check({**POINTER, **change}, BODY)


def _pair(version, published="2026-12-17T06:41:21Z", **change):
    snap = {**SNAP, "version": version, "published_at": published, **change}
    body = json.dumps(snap).encode()
    digest = hashlib.sha256(body).hexdigest()
    pointer = {"schema": "almanac-snapshot/1", "version": version, "sha256": digest, "key": f"snapshots/{version:010d}-{digest}.json"}
    return pointer, body


def _session(pointer, body):
    return Session(Reply(200, json.dumps(pointer).encode()), Reply(200, body))


def test_a_crash_between_the_snapshot_and_its_pointer_leaves_the_last_good_pair(tmp_path, monkeypatch):
    real_read(good(), tmp_path, NOW)
    pointer, body = _pair(43)
    real = reader._write
    def crash_on_pointer(path, data):
        if path.name == "pointer.json":
            raise OSError("power cut")
        real(path, data)
    monkeypatch.setattr(reader, "_write", crash_on_pointer)
    real_read(_session(pointer, body), tmp_path, NOW)
    monkeypatch.undo()
    assert real_read(Session(requests.ConnectionError("down")), tmp_path, NOW)["snapshot"]["version"] == 42


def test_a_slower_read_of_an_older_version_never_replaces_a_newer_copy(tmp_path):
    newer, newer_body = _pair(43)
    real_read(_session(newer, newer_body), tmp_path, NOW)
    result = real_read(good(), tmp_path, NOW)   # version 42 arrives late
    assert result["snapshot"]["version"] == 43
    assert real_read(Session(requests.ConnectionError("down")), tmp_path, NOW)["snapshot"]["version"] == 43


@pytest.mark.parametrize("change", [{"published_at": "bad"}, {"decisions": None}, {"satellites": {}}, {"decisions": [7]}])
def test_a_snapshot_that_would_break_a_page_is_refused_and_the_good_copy_kept(tmp_path, change):
    real_read(good(), tmp_path, NOW)
    pointer, body = _pair(43, **change)
    result = real_read(_session(pointer, body), tmp_path, NOW)
    assert not result["live"] and result["snapshot"]["version"] == 42


def test_an_almanac_that_has_published_nothing_yet_is_empty_not_down(tmp_path):
    said = json.dumps({"error": "not_found", "problem": "no snapshot has been published yet"}).encode()
    result = real_read(Session(Reply(404, said), Reply(404)), tmp_path, NOW)
    assert result["empty"] and result["live"] and result["snapshot"] is None
    for unreachable in (Reply(503), requests.ConnectionError("down"), Reply(200, b"not json")):   # nobody says there is none
        assert not real_read(Session(Reply(404, said), unreachable), tmp_path, NOW)["empty"]
    lost = real_read(Session(Reply(404, said), Reply(200, BODY)), tmp_path, NOW)   # a lost pointer: there was a record
    assert lost["snapshot"] == SNAP and not lost["empty"] and not lost["live"]


def test_any_other_404_is_an_outage_and_keeps_the_last_good_copy(tmp_path):
    real_read(good(), tmp_path, NOW)
    result = real_read(Session(Reply(404, b"Not Found")), tmp_path, NOW)
    assert not result["empty"] and not result["live"] and result["snapshot"]["version"] == 42


def test_a_writer_reads_the_exact_snapshot_its_receipt_names():
    session = Session(Reply(200, BODY))
    assert reader.fetch_exact(42, POINTER["sha256"], session=session) == SNAP
    with pytest.raises(reader.SnapshotError):
        reader.fetch_exact(42, "b" * 64, session=Session(Reply(200, BODY)))


@pytest.mark.parametrize("change", [{"decisions": [{"kind": "operating_status", "value": "in service"}]},
                                    {"satellites": [{"name": "GSAT0210"}]}])
def test_rows_a_page_reads_must_have_their_fields(tmp_path, change):
    real_read(good(), tmp_path, NOW)
    pointer, body = _pair(43, **change)
    assert real_read(_session(pointer, body), tmp_path, NOW)["snapshot"]["version"] == 42


def test_a_snapshot_without_published_at_is_refused_not_a_crash(tmp_path):
    real_read(good(), tmp_path, NOW)
    snap = {key: value for key, value in {**SNAP, "version": 43}.items() if key != "published_at"}
    body = json.dumps(snap).encode()
    pointer = {**POINTER, "version": 43, "sha256": hashlib.sha256(body).hexdigest()}
    result = real_read(_session(pointer, body), tmp_path, NOW)
    assert not result["live"] and result["snapshot"]["version"] == 42



def test_a_page_never_waits_on_the_almanac_after_its_first_read(monkeypatch):
    """The first read in a process asks the Almanac; after that the page gets the copy in memory at once, and a copy
    older than READ_EVERY_SECONDS is refreshed in a background thread."""
    calls = []
    monkeypatch.setattr(reader, "read", lambda **kwargs: calls.append(1) or reader._MEMO.update(at=reader.monotonic(),
                        read={"snapshot": SNAP, "live": True, "error": None, "empty": False}) or reader._MEMO["read"])
    monkeypatch.setattr(reader, "_MEMO", {"at": None, "read": None})
    reader.read_for_page(NOW)
    assert calls == [1]
    reader.read_for_page(NOW)
    assert calls == [1]   # fresh: no read at all
    reader._MEMO["at"] -= reader.settings.READ_EVERY_SECONDS + 1
    monkeypatch.setattr(reader, "_REFRESHING", reader.threading.Lock())
    started = []
    monkeypatch.setattr(reader, "_REFRESHING", reader.threading.Lock())   # a fake thread below never releases it
    monkeypatch.setattr(reader.threading, "Thread", lambda target, daemon: started.append(target) or type("T", (), {"start": lambda self: None})())
    assert reader.read_for_page(NOW)["snapshot"] == SNAP   # stale: served at once from memory
    assert len(started) == 1 and calls == [1]


def test_a_custom_cache_folder_never_feeds_the_default_memory_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(reader, "_MEMO", {"at": None, "read": None})
    monkeypatch.setattr(reader, "fetch", lambda session=None, timeout=None: (POINTER, BODY, SNAP))
    real_read(folder=tmp_path, now=NOW)   # a writer's own cache, no session: the identity script's read
    assert reader._MEMO["read"] is None


def test_a_reader_waits_for_a_keeper_and_never_sees_half_a_pair(tmp_path):
    real_read(good(), tmp_path, NOW)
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



def test_a_background_refresh_never_leaves_a_render_without_a_time(monkeypatch):
    monkeypatch.setattr(reader, "_MEMO", {"at": reader.monotonic() - reader.settings.READ_EVERY_SECONDS - 1,
                                         "read": {"snapshot": SNAP, "live": True, "error": None, "empty": False}})
    started = []
    monkeypatch.setattr(reader, "_REFRESHING", reader.threading.Lock())   # a fake thread below never releases it
    monkeypatch.setattr(reader.threading, "Thread", lambda target, daemon: started.append(target) or type("T", (), {"start": lambda self: None})())
    reader.read_for_page(NOW)
    monkeypatch.setattr(reader, "read", lambda **kwargs: reader.read_for_page(NOW) and (_ for _ in ()).throw(OSError("disk")))
    started[0]()   # the refresh: a render during it, and an error in it, both leave the page working
    assert reader._MEMO["at"] is not None and reader.read_for_page(NOW)["snapshot"] == SNAP



def test_a_fresh_process_shows_the_kept_copy_at_once_and_asks_the_almanac_in_the_background(monkeypatch, tmp_path):
    real_read(good(), tmp_path, NOW)   # a copy kept on disk by an earlier process
    monkeypatch.setattr(reader, "_MEMO", {"at": None, "read": None})
    monkeypatch.setattr(reader, "_REFRESHING", reader.threading.Lock())
    monkeypatch.setattr(reader, "cache_dir", lambda: tmp_path)
    monkeypatch.setattr(reader, "read", lambda **kwargs: pytest.fail("the first render waited on the Almanac"))
    started = []
    monkeypatch.setattr(reader.threading, "Thread", lambda target, daemon: started.append(target) or type("T", (), {"start": lambda self: None})())
    shown = reader.read_for_page(NOW)
    assert shown["snapshot"]["version"] == 42 and not shown["live"]   # kept, not just read
    assert len(started) == 1


def test_a_failed_read_never_erases_a_good_copy_in_memory(monkeypatch, tmp_path):
    monkeypatch.setattr(reader, "_MEMO", {"at": 0.0, "read": {"snapshot": SNAP, "live": True, "error": None}})
    monkeypatch.setattr(reader, "cache_dir", lambda: tmp_path)   # nothing on disk
    monkeypatch.setattr(reader, "fetch", lambda session=None, **kwargs: (_ for _ in ()).throw(reader.SnapshotError("down")))
    result = real_read(now=NOW)
    assert result["snapshot"] == SNAP and reader._MEMO["read"]["snapshot"] == SNAP


def test_a_page_never_goes_back_to_an_older_snapshot_than_the_one_in_memory(monkeypatch, tmp_path):
    newer = {**SNAP, "version": 43}
    monkeypatch.setattr(reader, "_MEMO", {"at": None, "read": {"snapshot": newer, "live": True, "error": None}})
    monkeypatch.setattr(reader, "cache_dir", lambda: tmp_path)   # nothing on disk to hold it either
    monkeypatch.setattr(reader, "fetch", lambda session=None, **kwargs: (POINTER, BODY, SNAP))   # 42, from a slow cache
    assert real_read(now=NOW)["snapshot"]["version"] == 43


def test_a_kept_copy_on_a_read_only_disk_is_still_read(tmp_path):
    real_read(good(), tmp_path, NOW)
    for path in tmp_path.iterdir():
        path.chmod(0o444)
    tmp_path.chmod(0o555)
    try:
        assert reader._last_good(tmp_path)["version"] == 42
    finally:
        tmp_path.chmod(0o755)



def test_a_writer_asks_for_the_file_name_the_worker_writes():
    """cloudflare/almanac/snapshot.js: snapshots/<version zero-padded to 10>-<sha256>.json."""
    worker = (Path(__file__).resolve().parent.parent / "cloudflare/almanac/snapshot.js").read_text()
    assert 'snapshots/${String(body.version).padStart(10, "0")}-${sha256}.json' in worker
    seen = []
    class Asking(Session):
        def get(self, url, timeout):
            seen.append(url)
            return super().get(url, timeout)
    reader.fetch_exact(42, POINTER["sha256"], session=Asking(Reply(200, BODY)))
    assert seen[0].endswith(f"/v1/snapshot/snapshots/0000000042-{POINTER['sha256']}.json")


def test_nothing_published_after_a_copy_was_kept_shows_the_copy(tmp_path):
    real_read(good(), tmp_path, NOW)
    said = json.dumps({"error": "not_found", "problem": "no snapshot has been published yet"}).encode()
    result = real_read(Session(Reply(404, said)), tmp_path, NOW)
    assert result["snapshot"]["version"] == 42 and not result["empty"] and not result["live"]
