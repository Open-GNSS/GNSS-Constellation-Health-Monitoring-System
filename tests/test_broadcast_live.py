"""BKG's live copies are held between visits (data/broadcast_live.py): a visitor gets the copy held at once and the
download runs behind the page. On 24 Dec 2026 one of its two files took 40 s to arrive, with a visitor waiting."""
import gzip
import json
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
        self.content, self.status_code, self.headers = gzip.compress(text.encode("ascii")), status, {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


@pytest.fixture
def bkg(monkeypatch):
    """A stand-in for BKG: `texts` answers per day, for both its files (None: not found), `asked` the addresses asked,
    `gate` holds answers back."""
    class Bkg:
        texts, asked, gate = {TODAY: FULL, YESTERDAY: FULL}, [], threading.Event()

        def get(self, url, timeout, headers=None):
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
    assert len(bkg.asked) == 4 and first["statuses"]["G01"]["newest"]
    bkg.clock.shift(timedelta(minutes=19))
    assert live.statuses() == first and len(bkg.asked) == 4   # still fresh: nothing asked

    bkg.clock.shift(timedelta(minutes=2))
    bkg.texts[TODAY] = bkg.texts[YESTERDAY] = _only("G01")
    bkg.gate.clear()   # BKG does not answer yet
    assert live.statuses() == first   # the visitor is not waiting for it
    bkg.gate.set()
    _settled()
    assert set(live.statuses()["statuses"]) == {"G01"} and len(bkg.asked) == 8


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
    assert len(bkg.asked) == 8   # the first read's four files and one refresh's four


def test_first_visitors_together_share_one_download(bkg):
    bkg.gate.clear()
    got = []
    visitors = [threading.Thread(target=lambda: got.append(live.statuses())) for _ in range(4)]
    for visitor in visitors:
        visitor.start()
    bkg.gate.set()
    for visitor in visitors:
        visitor.join(10)
    assert len(got) == 4 and all(found == got[0] and found for found in got) and len(bkg.asked) == 4


def test_a_copy_older_than_a_navigation_message_lasts_is_not_served(bkg):
    live.statuses()
    bkg.clock.shift(live.OLDEST + timedelta(minutes=1))
    bkg.texts[TODAY] = bkg.texts[YESTERDAY] = _only("G01")
    assert set(live.statuses()["statuses"]) == {"G01"}   # read while the visitor waits, as before a copy was held
    bkg.clock.shift(live.OLDEST + timedelta(minutes=1))
    bkg.texts.clear()
    assert live.statuses() == live.NOTHING   # nor is the old copy used when BKG does not answer


def test_a_failed_refresh_keeps_the_copy_and_its_age_and_is_tried_again_later(bkg):
    first = live.statuses()
    bkg.texts.clear()
    for tries in (1, 2):
        bkg.clock.shift(timedelta(minutes=21))
        for _ in range(3):   # clicks between two tries ask nothing
            assert live.statuses() == first
            _settled()
        assert len(bkg.asked) == 4 + 4 * tries
    bkg.clock.shift(live.OLDEST - timedelta(minutes=41))   # its age counts from the read that worked, not the last try
    assert live.statuses() == live.NOTHING


def test_with_one_file_unread_the_other_is_added_to_the_copy_held(bkg):
    first = live.statuses()
    bkg.clock.shift(timedelta(minutes=21))
    bkg.texts = {TODAY: _only("G01")}   # yesterday's fails: its satellites must not read as silent
    live.statuses()
    _settled()
    said = lambda answer: {signal_id: (row["health"], row["newest"]) for signal_id, row in answer["statuses"].items()}
    assert said(live.statuses()) == said(first) and live.statuses()["judged"] == first["judged"]
    bkg.clock.shift(timedelta(days=2) - timedelta(minutes=21))   # those records are now from before yesterday
    live._held = (live._held[0], datetime.now(timezone.utc) - timedelta(minutes=30))
    live.statuses()
    _settled()
    assert live.statuses() == live.NOTHING


def test_an_error_nobody_foresaw_frees_the_next_refresh(bkg, monkeypatch):
    first = live.statuses()
    bkg.clock.shift(timedelta(minutes=21))
    monkeypatch.setattr(live, "_file", lambda address: 1 / 0)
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
    assert len(bkg.asked) == 8
    monkeypatch.setattr(live, "_held", None)
    bkg.clock.shift(live.OLDEST + timedelta(minutes=1))
    live.statuses()
    assert len(bkg.asked) == 12   # a saved copy that old is read again first


@pytest.mark.parametrize("saved", ["", "[]", "{}", '{"read": "2026-12-15T13:59:00+00:00", "statuses": {"G01": 5}}',
                                   '{"read": "2026-12-15T13:59:00+00:00", "statuses": {"G01": {"newest": "2026-12-15T12:00:00"}}}',
                                   '{"read": "2026-12-15T13:59:00", "statuses": {}}'])
def test_an_unreadable_saved_copy_is_as_good_as_none(bkg, saved):
    live.SAVED.write_text(saved)
    assert len(live.statuses()["statuses"]) > 30 and len(bkg.asked) == 4


def test_a_clock_set_back_keeps_the_copy_but_a_time_far_ahead_is_not_believed(bkg):
    first = live.statuses()
    bkg.clock.shift(timedelta(seconds=-1))
    bkg.texts.clear()
    assert live.statuses() == first and len(bkg.asked) == 4
    bkg.clock.shift(timedelta(hours=-5))   # the copy then says it was read 5 hours from now
    assert live.statuses() == live.NOTHING and len(bkg.asked) == 8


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
