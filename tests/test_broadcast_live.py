"""The broadcast health a job reads from BKG's live copies is held between visits (data/broadcast_live.py): a visitor gets
the copy held at once and the look for a newer one runs behind the page. On 24 Dec 2026 one of BKG's files took 40 s to
arrive, with a visitor waiting: since then only the job waits for BKG."""
import gzip
import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests
import time_machine

from almanac.files import FilesError
from data import broadcast_live as live
from data import last_good

FULL = (Path(__file__).parent / "fixtures" / "realtime_349.rnx").read_text(encoding="utf-8")   # 15 Dec 2026
START = datetime(2026, 12, 15, 14, 0, tzinfo=timezone.utc)
TODAY, YESTERDAY = "20263490000", "20263480000"


class _Reply:
    def __init__(self, text, status=200):
        self.content, self.status_code, self.headers = gzip.compress(text.encode("ascii")), status, {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


@pytest.fixture
def bkg(monkeypatch):
    """A stand-in for BKG: `texts` answers per day, for both its files (None: not found), `asked` the addresses asked."""
    class Bkg:
        def get(self, url, timeout, headers=None):
            self.asked.append(url)
            text = next((text for day, text in self.texts.items() if day in url), None)
            return _Reply(text or "", 200 if text else 404)

    stand_in = Bkg()
    stand_in.texts, stand_in.asked = {TODAY: FULL, YESTERDAY: FULL}, []
    monkeypatch.setattr(live.requests, "get", stand_in.get)
    return stand_in


@pytest.fixture
def almanac(bkg, monkeypatch):
    """The Almanac's file broadcast_live: at each look, what the job reads from BKG at that moment. `asked` counts the
    looks, `down` makes them fail, `gate` holds the answers back. No other thread than the job's may ask BKG."""
    class Almanac:
        asked, down, texts = 0, False, bkg.texts

        def current(self, name, day=None):
            assert (name, day) == ("broadcast_live", None)
            self.asked += 1
            assert self.gate.wait(10)
            if self.down:
                raise FilesError("down")
            return json.loads(json.dumps(live.as_saved(live.read(datetime.now(timezone.utc), (live.NOTHING, START)))))

    stand_in = Almanac()
    stand_in.gate = threading.Event()
    stand_in.gate.set()
    monkeypatch.setattr(last_good, "current", stand_in.current)
    with time_machine.travel(START, tick=False) as clock:
        stand_in.clock = clock
        yield stand_in
        stand_in.gate.set()
        _settled()


def _settled():
    """Wait for a refresh behind the page to end."""
    assert live._reading.acquire(timeout=10)
    live._reading.release()


def _only(signal_id):
    """The day's file with one satellite's records alone."""
    head, body = FULL.split("END OF HEADER\n", 1) if "END OF HEADER\n" in FULL else FULL.split("END OF HEADER", 1)
    kept, on = [], False
    for line in body.splitlines():
        if line[:1].strip():
            on = line.startswith(signal_id)
        if on:
            kept.append(line)
    return head + "END OF HEADER\n" + "\n".join(kept) + "\n"


def test_a_copy_past_its_5_minutes_is_served_at_once_and_refreshed_behind(almanac):
    first = live.statuses()
    assert almanac.asked == 1 and first["statuses"]["G01"]["newest"]
    almanac.clock.shift(timedelta(minutes=4))
    assert live.statuses() == first and almanac.asked == 1   # still fresh: nothing asked

    almanac.clock.shift(timedelta(minutes=2))
    almanac.texts[TODAY] = almanac.texts[YESTERDAY] = _only("G01")
    almanac.gate.clear()   # the Almanac does not answer yet
    assert live.statuses() == first   # the visitor is not waiting for it
    almanac.gate.set()
    _settled()
    assert set(live.statuses()["statuses"]) == {"G01"} and almanac.asked == 2


def test_only_one_refresh_runs_however_many_visitors_come(almanac):
    live.statuses()
    almanac.clock.shift(timedelta(minutes=21))
    almanac.gate.clear()
    for _ in range(5):
        live.statuses()
    almanac.gate.set()
    _settled()
    for _ in range(5):
        live.statuses()
    _settled()
    assert almanac.asked == 2   # the first look and one refresh


def test_first_visitors_together_share_one_download(almanac):
    almanac.gate.clear()
    got = []
    visitors = [threading.Thread(target=lambda: got.append(live.statuses())) for _ in range(4)]
    for visitor in visitors:
        visitor.start()
    almanac.gate.set()
    for visitor in visitors:
        visitor.join(10)
    assert len(got) == 4 and all(found == got[0] and found for found in got) and almanac.asked == 1


def test_a_copy_older_than_a_navigation_message_lasts_is_not_served(almanac):
    live.statuses()
    almanac.clock.shift(live.OLDEST + timedelta(minutes=1))
    almanac.texts[TODAY] = almanac.texts[YESTERDAY] = _only("G01")
    assert set(live.statuses()["statuses"]) == {"G01"}   # read while the visitor waits, as before a copy was held
    almanac.clock.shift(live.OLDEST + timedelta(minutes=1))
    almanac.down = True
    assert live.statuses() == live.NOTHING   # nor is the old copy used when the Almanac does not answer


def test_a_failed_refresh_keeps_the_copy_and_its_age_and_is_tried_again_later(almanac):
    first = live.statuses()
    almanac.down = True
    for tries in (1, 2):
        almanac.clock.shift(timedelta(minutes=21))
        for _ in range(3):   # clicks between two tries ask nothing
            assert live.statuses() == first
            _settled()
        assert almanac.asked == 1 + tries
    almanac.clock.shift(live.OLDEST - timedelta(minutes=41))   # its age counts from the read that worked, not the last try
    assert live.statuses() == live.NOTHING


def test_with_one_file_unread_the_other_is_added_to_the_copy_held(bkg):
    first, read = live.read(START, (live.NOTHING, START))
    bkg.texts = {TODAY: _only("G01")}   # yesterday's fails: its satellites must not read as silent
    said = lambda answer: {signal_id: (row["health"], row["newest"]) for signal_id, row in answer["statuses"].items()}
    second, read = live.read(START + timedelta(minutes=21), (first, read))
    assert said(second) == said(first) and second["judged"] == first["judged"] and read == START + timedelta(minutes=21)
    later = START + timedelta(days=2)   # those records are now from before yesterday
    assert live.read(later, (first, later - timedelta(minutes=30)))[0] == live.NOTHING


def test_with_nothing_read_the_copy_keeps_its_age(bkg):
    held = live.read(START, (live.NOTHING, START))
    bkg.texts = {}
    live._files.clear()   # the job is a new process at each run
    answer, read = live.read(START + timedelta(minutes=15), held)
    assert read == START and answer["statuses"].keys() == held[0]["statuses"].keys()


def test_the_dashboard_never_asks_bkg_and_an_older_file_never_replaces_a_newer_copy(monkeypatch, almanac, bkg):
    newer = live.as_saved(live.read(START, (live.NOTHING, START)))
    older = {**newer, "read": (START - timedelta(minutes=15)).isoformat(), "judged": ["X"]}
    bkg.asked.clear()
    given = [newer, older]
    monkeypatch.setattr(last_good, "current", lambda name: given.pop(0))
    first = live.statuses()
    almanac.clock.shift(timedelta(minutes=5))
    live.statuses()
    _settled()
    assert not given and live.statuses() == first and not bkg.asked


def test_a_job_that_asks_again_gets_the_answer_a_visitor_would_wait_minutes_for(almanac):
    """Nothing read is kept for EVERY, so that a page never waits twice. The scores job tries again after 20 seconds."""
    almanac.down = True
    assert live.statuses() == live.NOTHING
    almanac.down = False
    almanac.clock.shift(20)
    assert live.statuses() == live.NOTHING and almanac.asked == 1
    live.ask_again()
    held = live.statuses()
    assert held["statuses"] and almanac.asked == 2
    live.ask_again()   # a copy held stays
    assert live.statuses() is held and almanac.asked == 2


def test_an_error_nobody_foresaw_frees_the_next_refresh(almanac, monkeypatch):
    first = live.statuses()
    almanac.clock.shift(timedelta(minutes=21))
    monkeypatch.setattr(last_good, "current", lambda name: 1 / 0)
    assert live.statuses() == first
    _settled()
    assert live.statuses() == first


def test_a_restarted_dashboard_starts_from_the_saved_copy(almanac, monkeypatch):
    first = live.statuses()
    monkeypatch.setattr(live, "_held", None)   # a new process
    monkeypatch.setattr(live, "_tried", None)
    almanac.clock.shift(timedelta(minutes=30))
    almanac.gate.clear()
    assert live.statuses() == first   # at once, with the Almanac still to answer
    almanac.gate.set()
    _settled()
    assert almanac.asked == 2
    monkeypatch.setattr(live, "_held", None)
    almanac.clock.shift(live.OLDEST + timedelta(minutes=1))
    live.statuses()
    assert almanac.asked == 3   # a saved copy that old is read again first


@pytest.mark.parametrize("saved", ["", "[]", "{}", '{"read": "2026-12-15T13:59:00+00:00", "statuses": {"G01": 5}}',
                                   '{"read": "2026-12-15T13:59:00+00:00", "statuses": {"G01": {"newest": "2026-12-15T12:00:00"}}}',
                                   '{"read": "2026-12-15T13:59:00", "statuses": {}}'])
def test_an_unreadable_saved_copy_is_as_good_as_none(almanac, saved):
    live.SAVED.write_text(saved)
    assert len(live.statuses()["statuses"]) > 30 and almanac.asked == 1


def test_a_clock_set_back_keeps_the_copy_but_a_time_far_ahead_is_not_believed(almanac):
    first = live.statuses()
    almanac.clock.shift(timedelta(seconds=-1))
    almanac.down = True
    assert live.statuses() == first and almanac.asked == 1
    almanac.clock.shift(timedelta(hours=-5))   # the copy then says it was read 5 hours from now
    assert live.statuses() == live.NOTHING and almanac.asked == 2


@pytest.mark.parametrize("hourly, realtime", [
    ({11: 0, 12: 0}, {10: 1, 13: 1}),   # the two that say "unhealthy" had healthy ones between them
    ({9: 0, 10: 0, 12: 0}, {11: 1, 13: 1}),
])
def test_a_file_that_cannot_be_read_never_changes_a_health(monkeypatch, hourly, realtime):
    """A run of the 15-minute job starts with no file in memory, only what the last reading said (GPT, 27 Dec 2026)."""
    def messages(healths):
        return {"G01": {datetime(2026, 12, 15, hour): {"clear": True, "health": health, "word": health, "accuracy_m": 2.0, "iod": hour}
                        for hour, health in healths.items()}}
    now = START.replace(hour=14, minute=30)

    def reading(before, **said):
        monkeypatch.setattr(live, "_files", {})

        def file(address):
            text = said.get("hourly" if "BRDC00WRD_R" in address else "realtime")
            if text is None or "20263490000" not in address:
                return False
            live._files[address] = (None, "sha of " + address[-9:], messages(text))
            return True
        monkeypatch.setattr(live, "_file", file)
        return live.from_saved(json.loads(json.dumps(live.as_saved(live.read(now, before)))))
    first = reading((live.NOTHING, now), hourly=hourly, realtime=realtime)
    healthy = first[0]["statuses"]["G01"]
    assert healthy["health"] == 0
    second = reading(first, realtime=realtime)
    assert second[0]["statuses"]["G01"] == healthy
    assert reading(second, realtime=realtime)[0]["statuses"]["G01"] == healthy   # a run later the same
    changed = reading(second, realtime={**realtime, 14: 1})[0]["statuses"]["G01"]
    assert changed["health"] == 1 and changed["newest"].hour == 14   # two in a row: that is a change
