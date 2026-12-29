"""The job that fetches what changes through the day and sends it to the Almanac (scripts/live_files.py)."""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import live_files  # noqa: E402
from almanac import files  # noqa: E402
from data import broadcast_live, spacetrack  # noqa: E402

NOW = datetime(2026, 12, 28, 10, 10, tzinfo=timezone.utc)   # a Monday
HEARD = {"G01": {"health": 0, "newest": datetime(2026, 12, 28, 10, 0), "file": "f", "sha256": "s"}}
TRACKED = [norad for _, _, norad in live_files._tracked_satellites()]


def record(norad, age, now=NOW):
    return {"NORAD_CAT_ID": norad, "EPOCH": (now - age).replace(tzinfo=None).isoformat()}


@pytest.fixture
def almanac(monkeypatch):
    """The Almanac's files as {name: payload}; `sent` lists what was sent; `refuses` makes a send fail."""
    class Almanac:
        held, sent, refuses = {}, [], False

        def send(self, paths):
            if self.refuses:
                raise files.FilesError("down")
            for path in paths:
                self.held[path.stem] = json.loads(path.read_text())
                if path.stem == "newer_orbits":   # public: no version goes out without its source, before a try or after, rows or none
                    assert self.held[path.stem].get("source") == "Source: Space-Track.org"
                self.sent.append((path.stem, self.held[path.stem]))
    stand_in = Almanac()
    stand_in.held, stand_in.sent = {}, []
    monkeypatch.setattr(files, "send", stand_in.send)
    monkeypatch.setattr(files, "catalogue", lambda: {(name, None): name for name in stand_in.held})
    monkeypatch.setattr(files, "fetch", stand_in.held.__getitem__)
    return stand_in


@pytest.fixture
def space_track(monkeypatch):
    """Space-Track, answering `rows`; `asked` lists each download's satellites. The state starts empty, as on a new runner."""
    class SpaceTrack:
        asked, rows, error = [], {}, None

        def fetch(self, username, password, norads):
            self.asked.append(norads)
            if self.error:
                raise self.error
            return self.rows
    stand_in = SpaceTrack()
    stand_in.asked, stand_in.rows = [], {}
    monkeypatch.setattr(spacetrack, "fetch", stand_in.fetch)
    monkeypatch.setattr(spacetrack, "state", {"rows": {}, "tried": None, "fetched": None, "refused_until": None, "note": "ok"})
    return stand_in


def ask(now=NOW):
    spacetrack.state.update(rows={}, tried=None, fetched=None, refused_until=None, note="ok")   # each run is a new machine
    live_files.newer_orbits(lambda: now, files.catalogue(), ("user", "word"))


def fresh_copy(but=()):
    return {"rows": [record(norad, timedelta(days=3 if norad in but else 1)) for norad in TRACKED]}


def test_a_reading_is_sent_and_the_next_run_starts_from_it(almanac, monkeypatch):
    given = []
    monkeypatch.setattr(broadcast_live, "read", lambda now, before: given.append(before) or ({"statuses": HEARD, "judged": ["G"], "messages": {}}, now))
    for now in (NOW, NOW + timedelta(minutes=15)):
        live_files.broadcast(lambda: now, files.catalogue())
    assert given[0][0] == broadcast_live.NOTHING
    assert given[1] == ({"statuses": HEARD, "judged": ["G"], "messages": {}}, NOW)   # through JSON and back
    assert len(almanac.sent) == 2


def test_a_reading_with_no_file_of_today_is_not_sent(almanac, monkeypatch, capsys):
    almanac.held["broadcast_live"] = broadcast_live.as_saved(({"statuses": HEARD, "judged": [], "messages": {}}, NOW - timedelta(hours=1)))
    monkeypatch.setattr(broadcast_live, "read", lambda now, before: before)
    live_files.broadcast(lambda: NOW, files.catalogue())
    assert not almanac.sent and "stays as read 2026-12-28 09:10 UTC" in capsys.readouterr().out


def test_space_track_is_asked_for_the_old_records_only_and_at_most_once_an_hour(almanac, space_track):
    old = TRACKED[:2]
    almanac.held["latest_gnss"] = fresh_copy(but=old)
    space_track.rows = {old[0]: record(old[0], timedelta(hours=5))}
    ask()
    assert space_track.asked == [sorted(old)]
    assert almanac.held["newer_orbits"]["rows"] == {str(old[0]): [space_track.rows[old[0]]]}
    assert "word" not in json.dumps(almanac.sent)
    ask(NOW + timedelta(minutes=59))
    assert len(space_track.asked) == 1
    ask(NOW + timedelta(minutes=60))
    assert space_track.asked[1:] == [[old[1]]]   # the first one's record is no longer old


def test_nothing_old_asks_nothing(almanac, space_track):
    ask()   # no copy of CelesTrak's to judge by
    almanac.held["latest_gnss"] = fresh_copy()
    ask()
    assert not space_track.asked and not almanac.sent


def test_a_try_is_on_record_before_it_is_made_or_it_is_not_made(almanac, space_track):
    almanac.held["latest_gnss"] = fresh_copy(but=TRACKED[:1])
    almanac.refuses = True
    with pytest.raises(files.FilesError):
        ask()
    assert not space_track.asked

    almanac.refuses = False
    space_track.error = KeyboardInterrupt()   # the run is killed while Space-Track answers
    with pytest.raises(KeyboardInterrupt):
        ask()
    space_track.error = None
    ask(NOW + timedelta(hours=24))   # it may have been a refused login, and one made minutes after it was put on record
    assert len(space_track.asked) == 1
    ask(NOW + timedelta(hours=24) + live_files.LONGEST_RUN)
    assert len(space_track.asked) == 2


def test_the_time_on_record_is_when_space_track_was_asked_not_when_the_run_began(almanac, space_track, monkeypatch):
    almanac.held["latest_gnss"] = fresh_copy(but=TRACKED[:1])
    at, plain = [NOW], almanac.send

    def slow(paths):
        plain(paths)
        at[0] += timedelta(minutes=4)   # the Almanac took the file only at a later try
    monkeypatch.setattr(files, "send", slow)
    live_files.newer_orbits(lambda: at[0], files.catalogue(), ("user", "word"))
    assert datetime.fromisoformat(almanac.held["newer_orbits"]["tried"]) == NOW + timedelta(minutes=4)
    ask(NOW + timedelta(minutes=60))
    assert len(space_track.asked) == 1


def test_no_run_lasts_longer_than_the_record_of_a_try_allows_for():
    workflow = (ROOT / ".github" / "workflows" / "live-files.yml").read_text()
    assert f"timeout-minutes: {live_files.LONGEST_RUN.seconds // 60}\n" in workflow


def test_a_refused_login_waits_a_day(almanac, space_track):
    almanac.held["latest_gnss"] = fresh_copy(but=TRACKED[:1])
    space_track.error = spacetrack.LoginRefused()
    ask()
    ask(NOW + timedelta(hours=23))
    assert len(space_track.asked) == 1 and almanac.held["newer_orbits"]["note"] == "login refused"
    ask(NOW + timedelta(hours=24))
    assert len(space_track.asked) == 2


@pytest.mark.parametrize("error, hours", [(requests.ReadTimeout(), 24), (requests.ConnectionError(), 24), (requests.ConnectTimeout(), 1)])
def test_a_login_sent_and_not_answered_waits_a_day_as_a_refused_one(almanac, monkeypatch, error, hours):
    """Space-Track may have refused it: repeated, it could lock the account. One that never reached Space-Track cannot."""
    logins = []

    def post(*_, **__):
        logins.append(1)
        raise error
    monkeypatch.setattr(requests.Session, "post", post)
    monkeypatch.setattr(requests.Session, "get", lambda *_, **__: None)   # the logout
    monkeypatch.setattr(spacetrack, "state", {})
    almanac.held["latest_gnss"] = fresh_copy(but=TRACKED[:1])
    ask()
    assert almanac.held["newer_orbits"]["note"] == "busy"
    ask(NOW + timedelta(hours=hours, minutes=-1))
    assert len(logins) == 1
    ask(NOW + timedelta(hours=hours))
    assert len(logins) == 2


@pytest.mark.parametrize("login, download, hours", [
    (502, 200, 24), (429, 200, 24), (404, 200, 24), (200, 401, 24), (200, 403, 24), (200, "<html>log in</html>", 24),
    (200, '{"error": "You must be logged in"}', 24), (200, '[{"NORAD_CAT_ID": 1, "EPOCH": null}]', 24), (200, 502, 1)])
def test_only_a_login_that_was_accepted_is_tried_again_within_the_day(almanac, monkeypatch, login, download, hours):
    """An error page in place of the login's answer does not say that it was accepted, nor does a download that is then
    refused or holds no records."""
    logins = []

    def answer(status):
        reply = requests.Response()
        reply.status_code, reply._content = (200, status.encode()) if isinstance(status, str) else (status, b"[]")
        return reply
    monkeypatch.setattr(requests.Session, "post", lambda *_, **__: logins.append(1) or answer(login))
    monkeypatch.setattr(requests.Session, "get", lambda *_, **__: answer(download))
    monkeypatch.setattr(spacetrack, "state", {})
    almanac.held["latest_gnss"] = fresh_copy(but=TRACKED[:1])
    ask()
    assert almanac.held["newer_orbits"]["note"] == "busy"
    ask(NOW + timedelta(hours=hours, minutes=-1))
    assert len(logins) == 1
    ask(NOW + timedelta(hours=hours))
    assert len(logins) == 2


def test_the_hour_starts_when_space_track_has_answered(almanac, space_track, monkeypatch):
    """The login comes before the download and may be slow: counted from before it, two downloads came less than an hour apart."""
    almanac.held["latest_gnss"] = fresh_copy(but=TRACKED[:1])
    at, plain = [NOW], space_track.fetch

    def slow(*asked):
        at[0] += timedelta(seconds=25)
        return plain(*asked)
    monkeypatch.setattr(spacetrack, "fetch", slow)
    live_files.newer_orbits(lambda: at[0], files.catalogue(), ("user", "word"))
    ask(NOW + timedelta(minutes=60))
    assert len(space_track.asked) == 1
    ask(NOW + timedelta(minutes=60, seconds=25))
    assert len(space_track.asked) == 2


def test_an_hour_either_side_of_another_jobs_login_is_left_free():
    def at(hour, minute, day=28):
        return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)
    assert [live_files.another_logs_in(at(*time)) for time in ((1, 10), (1, 25), (2, 20), (3, 10), (3, 25))] == [False, True, True, True, False]
    assert live_files.another_logs_in(at(0, 10, day=27)) and not live_files.another_logs_in(at(0, 10))   # Sunday's history


def test_records_the_weekly_history_holds_are_dropped_but_never_the_newest(almanac, space_track):
    one, other = TRACKED[:2]
    almanac.held["latest_gnss"] = fresh_copy(but=[one])
    almanac.held["newer_orbits"] = {"rows": {str(one): [record(one, timedelta(days=20)), record(one, timedelta(days=13))],
                                             str(other): [record(other, timedelta(days=30))]},
                                    "tried": None, "fetched": None, "refused_until": None, "note": "ok"}
    space_track.rows = {one: record(one, timedelta(hours=1))}
    ask()
    kept = almanac.held["newer_orbits"]["rows"]
    assert len(kept[str(one)]) == 2 and len(kept[str(other)]) == 1


def test_newer_orbits_is_sent_first_or_its_old_files_would_never_be_deleted(almanac, monkeypatch):
    ran = []
    monkeypatch.setattr(live_files, "broadcast", lambda *_: ran.append("broadcast"))
    monkeypatch.setattr(live_files, "newer_orbits", lambda *_: ran.append("orbits"))
    monkeypatch.setattr(sys, "argv", ["live_files.py", "--newer-orbits"])
    monkeypatch.setenv("SPACETRACK_USERNAME", "u")
    monkeypatch.setenv("SPACETRACK_PASSWORD", "p")
    with pytest.raises(SystemExit):
        live_files.main()
    assert ran == ["orbits", "broadcast"]


def test_one_part_that_fails_does_not_stop_the_other_and_the_run_ends_red(almanac, space_track, monkeypatch, capsys):
    def down(now, before):
        raise ValueError("odd file")
    monkeypatch.setattr(broadcast_live, "read", down)
    monkeypatch.setattr(sys, "argv", ["live_files.py", "--newer-orbits"])
    monkeypatch.setenv("SPACETRACK_USERNAME", "u")
    monkeypatch.setenv("SPACETRACK_PASSWORD", "p")
    with pytest.raises(SystemExit) as stopped:
        live_files.main()
    out = capsys.readouterr().out
    assert stopped.value.code == 1 and "::error::ValueError: odd file" in out and "newer_orbits:" in out


def test_a_private_copy_that_failed_does_not_stop_the_download_and_the_run_ends_red(almanac, space_track, monkeypatch):
    # stopping between "about to ask" and the answer would leave Space-Track unasked for a day
    almanac.held["latest_gnss"] = fresh_copy(but=TRACKED[:1])

    def current_and_not_kept(paths, plain=almanac.send):
        plain(paths)
        raise files.NotKept("down")
    monkeypatch.setattr(files, "send", current_and_not_kept)
    monkeypatch.setattr(live_files, "NOT_KEPT", [])
    monkeypatch.setattr(live_files, "another_logs_in", lambda now: False)   # main() reads the real clock: from 01:20 to 03:20 UTC it would not ask
    monkeypatch.setattr(live_files, "broadcast", lambda *_: None)
    monkeypatch.setattr(sys, "argv", ["live_files.py", "--newer-orbits"])
    monkeypatch.setenv("SPACETRACK_USERNAME", "u")
    monkeypatch.setenv("SPACETRACK_PASSWORD", "p")
    with pytest.raises(SystemExit) as stopped:
        live_files.main()
    assert stopped.value.code == 1 and len(space_track.asked) == 1
    assert almanac.held["newer_orbits"]["refused_until"] is None
