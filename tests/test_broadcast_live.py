"""BKG's real-time copy is held between visits (data/broadcast_live.py): a visitor gets the copy held at once and the
download runs behind the page. On 24 Dec 2026 one of its two files took 40 s to arrive, with a visitor waiting."""
import gzip
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests
import time_machine

from data import broadcast_live as live

FULL = (Path(__file__).parent / "fixtures" / "realtime_349.rnx").read_text(encoding="utf-8")   # 15 Dec 2026
START = datetime(2026, 12, 15, 14, 0, tzinfo=timezone.utc)
TODAY, YESTERDAY = "20263490000", "20263480000"


class _Reply:
    def __init__(self, text, status=200):
        self.content, self.status = gzip.compress(text.encode("ascii")), status

    def raise_for_status(self):
        if self.status != 200:
            raise requests.HTTPError(str(self.status))


@pytest.fixture
def bkg(monkeypatch):
    """A stand-in for BKG: `texts` answers per day (None: not found), `asked` the days asked, `gate` holds answers back."""
    class Bkg:
        texts, asked, gate = {TODAY: FULL, YESTERDAY: FULL}, [], threading.Event()

        def get(self, url, timeout):
            self.asked.append(url)
            assert self.gate.wait(10)
            text = next((text for day, text in self.texts.items() if day in url), None)
            return _Reply(text or "", 200 if text else 404)

    stand_in = Bkg()
    stand_in.texts, stand_in.asked = dict(Bkg.texts), []
    stand_in.gate.set()
    monkeypatch.setattr(live.requests, "get", stand_in.get)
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


def test_a_copy_past_its_20_minutes_is_served_at_once_and_refreshed_behind(bkg):
    first = live.statuses()
    assert len(bkg.asked) == 2 and first["G01"]["newest"]
    bkg.clock.shift(timedelta(minutes=19))
    assert live.statuses() == first and len(bkg.asked) == 2   # still fresh: nothing asked

    bkg.clock.shift(timedelta(minutes=2))
    bkg.texts[TODAY] = bkg.texts[YESTERDAY] = _only("G01")
    bkg.gate.clear()   # BKG does not answer yet
    assert live.statuses() == first   # the visitor is not waiting for it
    bkg.gate.set()
    _settled()
    assert set(live.statuses()) == {"G01"} and len(bkg.asked) == 4


def test_only_one_refresh_runs_however_many_visitors_come(bkg):
    live.statuses()
    bkg.clock.shift(timedelta(minutes=21))
    bkg.gate.clear()
    for _ in range(5):
        live.statuses()
    bkg.gate.set()
    _settled()
    for _ in range(5):
        live.statuses()
    _settled()
    assert len(bkg.asked) == 4   # the first read's two files and one refresh's two


def test_first_visitors_together_share_one_download(bkg):
    bkg.gate.clear()
    got = []
    visitors = [threading.Thread(target=lambda: got.append(live.statuses())) for _ in range(4)]
    for visitor in visitors:
        visitor.start()
    bkg.gate.set()
    for visitor in visitors:
        visitor.join(10)
    assert len(got) == 4 and all(found == got[0] and found for found in got) and len(bkg.asked) == 2


def test_a_copy_older_than_a_navigation_message_lasts_is_not_served(bkg):
    live.statuses()
    bkg.clock.shift(live.OLDEST + timedelta(minutes=1))
    bkg.texts[TODAY] = bkg.texts[YESTERDAY] = _only("G01")
    assert set(live.statuses()) == {"G01"}   # read while the visitor waits, as before a copy was held
    bkg.clock.shift(live.OLDEST + timedelta(minutes=1))
    bkg.texts.clear()
    assert live.statuses() == {}   # nor is the old copy used when BKG does not answer


def test_a_failed_refresh_keeps_the_copy_and_its_age_and_is_tried_again_later(bkg):
    first = live.statuses()
    bkg.texts.clear()
    for tries in (1, 2):
        bkg.clock.shift(timedelta(minutes=21))
        for _ in range(3):   # clicks between two tries ask nothing
            assert live.statuses() == first
            _settled()
        assert len(bkg.asked) == 2 + 2 * tries
    bkg.clock.shift(live.OLDEST - timedelta(minutes=41))   # its age counts from the read that worked, not the last try
    assert live.statuses() == {}


def test_with_one_file_unread_the_other_is_added_to_the_copy_held(bkg):
    first = live.statuses()
    bkg.clock.shift(timedelta(minutes=21))
    bkg.texts = {TODAY: _only("G01")}   # yesterday's fails: its satellites must not read as silent
    live.statuses()
    _settled()
    assert live.statuses() == first
    bkg.clock.shift(timedelta(days=2) - timedelta(minutes=21))   # those records are now from before yesterday
    live._held = (live._held[0], datetime.now(timezone.utc) - timedelta(minutes=30))
    live.statuses()
    _settled()
    assert live.statuses() == {}


def test_an_error_nobody_foresaw_frees_the_next_refresh(bkg, monkeypatch):
    first = live.statuses()
    bkg.clock.shift(timedelta(minutes=21))
    monkeypatch.setattr(live, "_day", lambda day: 1 / 0)
    assert live.statuses() == first
    _settled()
    assert live.statuses() == first


def test_a_restarted_dashboard_starts_from_the_saved_copy(bkg, monkeypatch):
    first = live.statuses()
    monkeypatch.setattr(live, "_held", None)   # a new process
    monkeypatch.setattr(live, "_tried", None)
    bkg.clock.shift(timedelta(minutes=30))
    bkg.gate.clear()
    assert live.statuses() == first   # at once, with BKG still to answer
    bkg.gate.set()
    _settled()
    assert len(bkg.asked) == 4
    monkeypatch.setattr(live, "_held", None)
    bkg.clock.shift(live.OLDEST + timedelta(minutes=1))
    live.statuses()
    assert len(bkg.asked) == 6   # a saved copy that old is read again first


@pytest.mark.parametrize("saved", ["", "[]", "{}", '{"read": "2026-12-15T13:59:00+00:00", "statuses": {"G01": 5}}',
                                   '{"read": "2026-12-15T13:59:00", "statuses": {}}'])
def test_an_unreadable_saved_copy_is_as_good_as_none(bkg, saved):
    live.SAVED.write_text(saved)
    assert len(live.statuses()) > 30 and len(bkg.asked) == 2


def test_a_clock_set_back_keeps_the_copy_but_a_time_far_ahead_is_not_believed(bkg):
    first = live.statuses()
    bkg.clock.shift(timedelta(seconds=-1))
    bkg.texts.clear()
    assert live.statuses() == first and len(bkg.asked) == 2
    bkg.clock.shift(timedelta(hours=-5))   # the copy then says it was read 5 hours from now
    assert live.statuses() == {} and len(bkg.asked) == 4
