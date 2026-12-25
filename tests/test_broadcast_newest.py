"""Each satellite's health comes from its own newest message, whichever file carries it, on the page and in the status
engine alike. On 25 Dec 2026 the record still rested on the IGS daily file of 22 Dec, and called R02 (COSMOS 2485) not
usable because one receiver writes a 1 where another writes a 0 for the same message."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from almanac import decider, settings, status
from analysis.broadcast_orbit import newest_health, read_messages
from data import broadcast_live as live
from scripts import almanac_status as script
from ui import data, orbit_age

NOW = datetime(2026, 12, 24, 22, 4, tzinfo=timezone.utc)
SATELLITES = {"R747": ("COSMOS 2485", "R02"), "C019": ("BeiDou-2 IGSO-7", "C10"), "I011": ("NVS-02", "I11"),
              "G063": ("NAVSTAR 66", "G01")}
HOURLY, REALTIME, TODAY, YESTERDAY = "WRD_R", "WRD_S", "20263580000", "20263570000"


def record(signal_id, at, health, flags=0):
    """One navigation message as the files write it (RINEX 3.05, tables A5 to A18)."""
    number, zero = lambda value: f"{value:19.12E}", f"{0:19.12E}"
    head = f"{signal_id} {at:%Y %m %d %H %M %S}"
    if signal_id[0] == "R":
        rows = [[zero] * 3 + [number(health)], [zero] * 4, [zero] * 4, [zero] * 3 + [number(flags)]]
    else:
        rows = [[zero] * 4 for _ in range(5)] + [[number(2), number(health), zero, zero], [zero] * 2]
    return "\n".join([head + zero * 3, *("    " + "".join(row) for row in rows)])


def navigation(*records):
    return "     3.05           N\n" + " " * 60 + "END OF HEADER\n" + "\n".join(records) + "\n"


def hourly(signal_id, start, hours, health=0, step=1):
    """A satellite's messages every `step` hours from `start`."""
    return [record(signal_id, start + timedelta(hours=n), health) for n in range(0, hours, step)]


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute)


def healths(files, whole=(), now=NOW):
    found, judged = newest_health({name: read_messages(text) for name, text in files.items()}, now.replace(tzinfo=None), whole)
    return {signal_id: row["health"] for signal_id, row in found.items()}, judged


# ---- which message decides

def test_an_old_record_inside_a_new_file_stays_old():
    """Today's file may still carry a satellite's message from two days ago: that is not news of today."""
    found, _ = healths({"today": navigation(*hourly("C10", at(24, 0), 22), *hourly("C11", at(22, 8), 3))})
    assert found == {"C10": 0}


def test_the_newest_message_decides_whichever_file_carries_it():
    old, new = navigation(*hourly("C10", at(24, 0), 6, health=1)), navigation(*hourly("C10", at(24, 6), 6))
    assert healths({"a": old, "b": new})[0] == healths({"b": new, "a": old})[0] == {"C10": 0}


def test_one_odd_message_changes_nothing_and_the_second_does():
    """BeiDou C56 and NavIC I11 each sent a single "unhealthy" message a week in December, and were called not usable
    for a day each time."""
    before = hourly("C10", at(24, 0), 6)
    assert healths({"f": navigation(*before, record("C10", at(24, 6), 1))})[0] == {"C10": 0}
    assert healths({"f": navigation(*before, *hourly("C10", at(24, 6), 2, health=1))})[0] == {"C10": 1}
    assert healths({"f": navigation(*before, record("C56", at(24, 5), 1))})[0] == {"C10": 0, "C56": None}   # heard once


def test_two_qzss_words_agree_when_they_say_the_same_not_when_both_are_set():
    """1 and 16 are healthy words, 63 is not. QZS-4 sent 1, then 63, on 21 Dec."""
    before = [*hourly("J03", at(24, 0), 3, health=1), record("J03", at(24, 3), 16)]
    assert healths({"f": navigation(*before)})[0] == {"J03": 16}
    assert healths({"f": navigation(*before, record("J03", at(24, 4), 63))})[0] == {"J03": 16}
    assert healths({"f": navigation(*before, *hourly("J03", at(24, 4), 2, health=63))})[0] == {"J03": 63}


def test_a_message_dated_in_the_future_does_not_make_the_others_old():
    wrong = [record("C11", at(30, 0), 0), record("C11", at(30, 1), 0)]
    assert healths({"f": navigation(*hourly("C10", at(24, 0), 6), *wrong)})[0] == {"C10": 0}


# ---- GLONASS: three ways to write one health word

def test_only_the_top_bit_of_a_glonass_health_word_means_do_not_use():
    """R02 at 21:15 on 24 Dec: 0 in the hourly file, 1 in the real-time one. R08 that morning: 4, with l(3) set."""
    times = [at(24, 20, 45), at(24, 21, 15)]
    of = lambda health, flags: navigation(*(record("R02", when, health, flags) for when in times))
    assert healths({"hourly": of(0, 0), "realtime": of(1, 3)})[0] == {"R02": 0}
    assert healths({"f": of(2, 3)})[0] == healths({"f": of(3, 3)})[0] == {"R02": 0}
    assert healths({"f": of(4, 6)})[0] == healths({"f": of(1, 4)})[0] == {"R02": 1}


def test_the_daily_files_glonass_word_is_read_by_the_same_bit(engine):
    """It comes without its second bit, so a 1 says nothing: the R02 fault of 22 Dec."""
    said = {}
    for engine.daily["R747"] in (0, 1, 2, 3, 4):
        said[engine.daily["R747"]] = engine.page()["R02"]["health"]
    assert said == {0: 0, 1: None, 2: 0, 3: 0, 4: 1}


def test_a_glonass_1_that_no_other_word_explains_states_nothing(engine):
    """With no hourly file over the whole day, the daily file then decides, as for a satellite the live files miss."""
    engine.files[REALTIME, TODAY] = navigation(*(record("R02", at(24, hour), 1, 3) for hour in range(0, 21)))
    row = engine.page()["R02"]
    assert (row["health"], row["health_from"]) == (0, "daily")


def test_a_satellite_heard_in_unclear_words_is_never_called_silent(engine):
    """R23 on 15 Dec: 1, 0, 1 in the real-time file. One clear word is no pair, but the satellite was heard."""
    engine.mirror = True
    words = lambda day, hours: [record("R02", at(day, hour), 1, 3) for hour in range(hours)]
    others = lambda day, hours: hourly("R01", at(day, 0), hours)
    engine.files = {(HOURLY, YESTERDAY): navigation(*words(23, 24), *others(23, 24)),
                    (HOURLY, TODAY): navigation(*words(24, 20), record("R02", at(24, 20), 0), record("R02", at(24, 21), 1, 3),
                                                *others(24, 22))}
    row = engine.page()["R02"]
    assert row["health"] is None and "note" not in row and orbit_age.health_words(row)[0] == "-"


# ---- the page and the status engine, over four files

@pytest.fixture
def engine(monkeypatch, tmp_path):
    """BKG's four files (none unless a test gives them), the daily file, and what each reader says."""
    class Reply:
        def __init__(self, text):
            import gzip
            self.content, self.status_code, self.headers = gzip.compress(text.encode()), 200, {"ETag": str(hash(text))}

        def raise_for_status(self):
            pass

    class Engine:
        files, asked, now = {}, [], NOW
        mirror = False   # True: a real-time file not given here answers with the hourly file's messages
        daily = {name: 0 for name in SATELLITES}
        daily_at = "2026-12-22T23:30:00"

        def get(self, url, timeout, headers=None):
            self.asked.append(url)
            text = next((text for (kind, day), text in self.files.items() if kind in url and day in url), None)
            if text is None and self.mirror and REALTIME in url:
                text = next((text for (kind, day), text in self.files.items() if kind == HOURLY and day in url), None)
            if text is None:
                raise live.requests.ConnectionError("no answer")
            if (headers or {}).get("If-None-Match") == str(hash(text)):
                reply = Reply("")
                reply.status_code = 304
                return reply
            return Reply(text)

        def payload(self):
            return {"day": "2026-12-22", "leap_seconds": 18, "broadcast_from": "BKG", "satellites": [
                {"satellite": name, "signal_id": signal_id, "health": self.daily[svn],
                 "broadcast_newest": self.daily_at if self.daily[svn] is not None else None}
                for svn, (name, signal_id) in SATELLITES.items()]}

        def gap(self):
            answer, _ = live.read(self.now, (live.NOTHING, self.now))
            return data.with_broadcast(self.payload(), answer)

        def page(self):
            return {row["signal_id"]: row for row in self.gap()["satellites"]}

        def assertions(self, last=None):
            stamp = self.now.strftime("%Y-%m-%dT%H:%M:%SZ")
            return status.assertions({
                "dashboard_rows": [{"svn": svn, "dashboard_name": name} for svn, (name, _) in SATELLITES.items()],
                "left_out_rows": [], "satellites_rows": [], "catalogue_rows": [], "commissioning": {},
                "registry_commit_time": "2026-12-20T00:00:00Z", "orbit_gap_bytes": json.dumps(self.payload()).encode(),
                "gap": self.gap(), "observed_at": stamp, "last_broadcast": last or ({}, None)})

        def status(self, last=None):
            return {row["entity"]: row for row in self.assertions(last) if row["kind"] == settings.STATUS_KIND}

    engine = Engine()
    engine.files, engine.asked, engine.daily = {}, [], dict(Engine.daily)
    monkeypatch.setattr(live.requests, "get", engine.get)
    return engine


def full_day(day, **health):
    """Every test satellite heard hourly all day."""
    return navigation(*(line for _, signal_id in SATELLITES.values()
                        for line in hourly(signal_id, at(day, 0), 24 if day < 24 else 21, health.get(signal_id, 0))))


def test_the_record_rests_on_the_message_and_names_it(engine):
    engine.files = {(HOURLY, YESTERDAY): full_day(23), (HOURLY, TODAY): full_day(24)}
    row = engine.status()["C019"]
    assert (row["value"], row["source"], row["observed_at"]) == ("in service", settings.BROADCAST_LIVE_SOURCE, "2026-12-24T19:59:56Z")
    assert row["evidence"] == ("BRDC00WRD_R_20263580000_01D_MN.rnx.gz: signal_id=C10; clock_reference_time=2026-12-24T19:59:56Z; "
                               "health_word=0; satellite=BeiDou-2 IGSO-7; svn=C019; health=healthy")
    assert len(row["evidence_sha256"]) == 64
    # GPS dates its message two hours ahead: 20:00 GPS time was first sent at 18:00
    assert engine.status()["G063"]["observed_at"] == "2026-12-24T17:59:42Z"


def test_a_satellite_missing_from_one_file_is_taken_from_the_other(engine):
    engine.files = {(HOURLY, YESTERDAY): full_day(23), (HOURLY, TODAY): full_day(24),
                    (REALTIME, TODAY): navigation(*hourly("C10", at(24, 0), 22))}
    assert {signal_id: row["health_from"] for signal_id, row in engine.page().items()} == dict.fromkeys(
        ("R02", "C10", "I11", "G01"), "real-time")
    assert engine.page()["C10"]["broadcast_file"].startswith("BRDC00WRD_S")
    assert engine.page()["I11"]["broadcast_file"].startswith("BRDC00WRD_R")


def test_a_partial_file_makes_no_satellite_silent(engine):
    """25 Dec: the real-time file carried two of NavIC's satellites, and the page called the others silent."""
    engine.files = {(REALTIME, YESTERDAY): navigation(*hourly("I09", at(23, 0), 24)),
                    (REALTIME, TODAY): navigation(*hourly("I09", at(24, 0), 21))}
    row = engine.page()["I11"]
    assert (row["health"], row["health_from"]) == (0, "daily") and "note" not in row
    assert engine.status()["I011"]["source"] == settings.BROADCAST_SOURCE


def test_a_satellite_the_whole_file_did_not_hear_for_a_day_is_silent(engine):
    engine.mirror = True
    quiet = lambda day, hours: navigation(*(line for signal_id in ("C10", "R02", "G01", "I09")
                                            for line in hourly(signal_id, at(day, 0), hours)))
    engine.files = {(HOURLY, YESTERDAY): quiet(23, 24), (HOURLY, TODAY): quiet(24, 21)}
    assert orbit_age.health_words(engine.page()["I11"]) == ("no navigation message", "idle")
    assert "I011" not in engine.status()   # no data, never "not usable", and not the daily file's older word


def test_an_empty_file_counts_as_one_that_could_not_be_read(engine):
    engine.files = {(HOURLY, YESTERDAY): navigation(*hourly("I09", at(23, 0), 24)), (HOURLY, TODAY): navigation()}
    assert engine.page()["I11"]["health_from"] == "daily"


def test_an_hourly_file_that_stopped_calls_nobody_silent(engine):
    """All four files are read. The hourly one stopped at 02:00; the real-time one goes on, and may miss satellites."""
    engine.mirror = True
    engine.files = {(HOURLY, YESTERDAY): navigation(*hourly("I09", at(23, 0), 24)),
                    (HOURLY, TODAY): navigation(*hourly("I09", at(24, 0), 3)),
                    (REALTIME, TODAY): navigation(*hourly("I09", at(24, 0), 21))}
    assert engine.page()["I11"]["health_from"] == "daily"


@pytest.mark.parametrize("missing", [HOURLY, REALTIME])
def test_with_one_file_unread_nobody_is_called_silent(engine, missing):
    """The unread file may be the one that heard the satellite; today's file alone covers 22 of the 24 hours."""
    engine.files = {(HOURLY, YESTERDAY): navigation(*hourly("I09", at(23, 0), 24)),
                    (REALTIME, YESTERDAY): navigation(*hourly("I09", at(23, 0), 24)),
                    (HOURLY, TODAY): navigation(*hourly("I09", at(24, 0), 21)),
                    (REALTIME, TODAY): navigation(*hourly("I09", at(24, 0), 21))}
    assert engine.page()["I11"]["health_from"] == "real-time"   # all four read: it was not heard
    del engine.files[missing, YESTERDAY]
    live._files.clear()
    assert engine.page()["I11"]["health_from"] == "daily"


def test_with_no_file_of_today_nobody_is_called_silent(engine):
    engine.files = {(HOURLY, YESTERDAY): navigation(*hourly("I09", at(23, 0), 24), *hourly("C10", at(23, 0), 24))}
    assert engine.page()["I11"]["health_from"] == "daily"


def decide(engine, last=None, current=None):
    rows = [{**row, "id": n} for n, row in enumerate(engine.assertions(last), 1)]
    context = {**settings.RULE_TABLES, "sources": settings.SOURCES, "rule_version": settings.RULE_VERSION,
               "max_age_hours": settings.MAX_AGE_HOURS, "tracked": sorted(SATELLITES),
               "observed_at": engine.now.strftime("%Y-%m-%dT%H:%M:%SZ")}
    made = {row["entity"]: row for row in decider.decide(rows, current or {}, context) if row["kind"] == settings.STATUS_KIND}
    return rows, made


def sent(engine, last=None):
    """What script.last_broadcast gives after this run."""
    held = {}
    for row in engine.assertions(last):
        held.setdefault(row["entity"], []).append(row)
    return held, engine.now.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_a_silent_satellite_is_not_brought_back_by_an_older_daily_word(engine):
    engine.mirror = True
    quiet = lambda day, hours: navigation(*(line for signal_id in ("C10", "R02", "G01", "I09")
                                            for line in hourly(signal_id, at(day, 0), hours)))
    engine.files = {(HOURLY, YESTERDAY): quiet(23, 24), (HOURLY, TODAY): quiet(24, 21)}
    last = sent(engine)
    assert "I011" not in last[0]
    engine.files, engine.now = {}, NOW + timedelta(hours=1)
    assert "I011" not in engine.status(last)   # the daily word is from 22 Dec, before the day it was not heard
    engine.daily_at = "2026-12-24T01:30:00"
    assert engine.status(last)["I011"]["value"] == "in service"   # this one is news


def test_a_silent_satellite_is_not_brought_back_by_yesterdays_file_alone(engine):
    """R17 on 15 Dec: with today's hourly file unread, a message 44 hours old counted as within a day of the newest."""
    engine.mirror = True
    others = lambda day, hours: hourly("I09", at(day, 0), hours)
    engine.files = {(HOURLY, YESTERDAY): navigation(*others(23, 24), *hourly("I11", at(23, 0), 2)),
                    (HOURLY, TODAY): navigation(*others(24, 21))}
    last = sent(engine)   # I11 was last heard at 01:00 on the 23rd, 45 hours ago
    assert "I011" not in last[0]
    del engine.files[HOURLY, TODAY]
    engine.files[REALTIME, TODAY] = navigation(*hourly("C10", at(24, 0), 21))
    live._files.clear()
    assert "I011" not in engine.status(last)


@pytest.mark.parametrize("refused", [[(HOURLY, TODAY)], [(REALTIME, TODAY)], [(HOURLY, YESTERDAY)], [(REALTIME, YESTERDAY)],
                                     [(HOURLY, TODAY), (REALTIME, TODAY)]])
@pytest.mark.parametrize("stalled", [False, True])
@pytest.mark.parametrize("held", ["the last good reading", "a reading that still held it", "none"])
def test_a_refused_file_does_not_bring_a_silent_satellite_back(engine, refused, held, stalled):
    """25 Dec: IRNSS-1F's one message of 24 Dec 01:05 was 32 hours old. With today's hourly file refused, its age was
    taken from the end of yesterday's: it counted as heard, and NavIC's score went from 48 to 56."""
    others = lambda day, hours: hourly("I09", at(day, 0), hours)
    engine.files = {(HOURLY, YESTERDAY): navigation(*others(23, 24), record("I06", at(23, 1, 5), 0)),
                    (REALTIME, YESTERDAY): navigation(*others(23, 24)),
                    (HOURLY, TODAY): navigation(*others(24, 9)), (REALTIME, TODAY): navigation(*others(24, 1 if stalled else 9))}
    now = datetime(2026, 12, 24, 9, 6, tzinfo=timezone.utc)
    payload = {"day": "2026-12-22", "leap_seconds": 18, "satellites": [
        {"satellite": "IRNSS-1F", "signal_id": "I06", "health": None, "note": data.NOT_IN_FILE},
        {"satellite": "IRNSS-1I", "signal_id": "I09", "health": 0, "broadcast_newest": "2026-12-22T23:30:00"}]}
    silent = lambda answer: {row["satellite"]: row["silent"] for row in data.with_broadcast(payload, answer)["satellites"]}
    before = live.read(now, (live.NOTHING, now)) if held != "none" else (live.NOTHING, now)
    if held == "a reading that still held it":
        old = {"health": None, "word": None, "accuracy_m": None, "iod": None, "file": None, "sha256": None}
        before = {**before[0], "statuses": {**before[0]["statuses"], "I06": {**old, "newest": at(23, 1, 5)}}}, before[1]
    for file in refused:
        del engine.files[file]
    live._files.clear()
    assert silent(live.read(now, before)[0]) == {"IRNSS-1F": True, "IRNSS-1I": False}


@pytest.mark.parametrize("refused", [None, (HOURLY, YESTERDAY), (REALTIME, YESTERDAY), (HOURLY, TODAY), (REALTIME, TODAY)])
def test_a_satellite_only_the_hourly_file_heard_keeps_its_health_when_the_real_time_file_is_ahead(engine, refused):
    """Its age runs to the hourly file's own end (21:00), not to the real-time file's (22:00)."""
    others = lambda day, hours: hourly("I09", at(day, 0), hours)
    engine.files = {(HOURLY, YESTERDAY): navigation(*others(23, 24), record("I11", at(23, 21, 20), 0),
                                                record("I11", at(23, 21, 40), 0)),
                    (REALTIME, YESTERDAY): navigation(*others(23, 24)),
                    (HOURLY, TODAY): navigation(*others(24, 22)), (REALTIME, TODAY): navigation(*others(24, 23))}
    now = datetime(2026, 12, 24, 22, 4, tzinfo=timezone.utc)
    before = live.read(now, (live.NOTHING, now))
    if refused:
        del engine.files[refused]
        live._files.clear()
    assert live.read(now, before)[0]["statuses"]["I11"]["health"] == 0


def test_the_last_readings_health_holds_when_the_files_left_hear_the_satellite_but_not_its_health(engine):
    """With today's hourly file refused, only one of the two messages that agreed is still inside the 24 hours."""
    others = lambda day, hours: hourly("I09", at(day, 0), hours)
    engine.files = {(HOURLY, YESTERDAY): navigation(*others(23, 24), *hourly("I11", at(23, 22), 2)),
                    (REALTIME, YESTERDAY): navigation(*others(23, 24)),
                    (HOURLY, TODAY): navigation(*others(24, 22)), (REALTIME, TODAY): navigation(*others(24, 23))}
    now = datetime(2026, 12, 24, 22, 4, tzinfo=timezone.utc)
    before = live.read(now, (live.NOTHING, now))
    del engine.files[HOURLY, TODAY]
    live._files.clear()
    assert (before[0]["statuses"]["I11"]["health"], live.read(now, before)[0]["statuses"]["I11"]["health"]) == (0, 0)


@pytest.mark.parametrize("refused", [None, (HOURLY, TODAY)])
def test_a_gps_message_dated_ahead_of_the_clock_still_ends_the_day_when_the_hourly_file_is_refused(engine, refused):
    """GPS sends the message of 00:00 from 22:00 on: G02, last heard with one of 23:30 the day before, is silent."""
    others = lambda day, hours: hourly("G01", at(day, 0), hours)
    engine.files = {(HOURLY, YESTERDAY): navigation(*others(23, 24), record("G02", at(23, 23), 0), record("G02", at(23, 23, 30), 0)),
                    (REALTIME, YESTERDAY): navigation(*others(23, 24)),
                    (HOURLY, TODAY): navigation(*others(24, 25)), (REALTIME, TODAY): navigation(*others(24, 25))}
    engine.files.pop(refused, None)
    now = datetime(2026, 12, 24, 22, 4, tzinfo=timezone.utc)
    assert "G02" not in live.read(now, (live.NOTHING, now))[0]["statuses"]


def test_a_satellite_heard_again_is_not_silent_though_a_file_is_refused(engine):
    others = lambda day, hours: hourly("I09", at(day, 0), hours)
    engine.files = {(HOURLY, YESTERDAY): navigation(*others(23, 24)),
                    (REALTIME, TODAY): navigation(*others(24, 9), record("I06", at(24, 8), 0))}
    now = datetime(2026, 12, 24, 9, 6, tzinfo=timezone.utc)
    assert "I06" in live.read(now, (live.NOTHING, now))[0]["statuses"]


def test_a_satellite_heard_only_in_unclear_words_keeps_its_last_reading(engine):
    """R30 on 11 and 19 Dec: heard up to the hour, each time as a 1 that the file does not explain."""
    engine.mirror = True
    engine.daily["R747"] = 1
    engine.files = {(HOURLY, YESTERDAY): navigation(*hourly("R02", at(23, 0), 24, health=4)),
                    (HOURLY, TODAY): navigation(record("R02", at(24, 0), 4))}
    engine.now = NOW - timedelta(hours=20)
    last = sent(engine)
    engine.now = NOW + timedelta(minutes=110)   # just over 24 hours after that reading
    engine.files = {(HOURLY, YESTERDAY): navigation(*hourly("R02", at(23, 0), 24, health=1)),
                    (HOURLY, TODAY): navigation(*hourly("R02", at(24, 0), 24, health=1))}
    live._files.clear()
    assert engine.status(last)["R747"]["value"] == "not usable"


@pytest.mark.parametrize("health", [0, 1])
def test_a_satellite_heard_since_the_daily_file_loses_only_the_note_that_it_was_missing(health):
    """Clear or unclear words alike: it was heard. That it has no orbit record is still true."""
    heard = {"statuses": {"R02": {"health": health or None, "word": health, "accuracy_m": None, "file": "f", "sha256": "s",
                                  "newest": at(24, 20)}}, "judged": ["R"]}
    notes = [data.with_broadcast({"satellites": [{"signal_id": "R02", "note": note}]}, heard)["satellites"][0].get("note")
             for note in (data.NOT_IN_FILE, "no orbit record")]
    assert notes == [None, "no orbit record"]


def test_a_reading_of_the_last_day_stands_when_the_hourly_file_misses_the_satellite(engine):
    """BKG's hourly file had no message of NavIC's I10 from 23 Dec 22:00 to 25 Dec 02:00; the real-time file had."""
    engine.mirror = True
    engine.files = {(HOURLY, YESTERDAY): full_day(23), (HOURLY, TODAY): full_day(24)}
    last = sent(engine)
    quiet = lambda day, hours: navigation(*hourly("I09", at(day, 0), hours))
    engine.files = {(HOURLY, YESTERDAY): quiet(23, 24), (HOURLY, TODAY): quiet(24, 22)}
    live._files.clear()
    assert "I011" not in engine.status()   # by itself the file says it was not heard
    assert engine.status(last)["I011"] == next(row for row in last[0]["I011"] if row["kind"] == settings.STATUS_KIND)
    engine.now = NOW + timedelta(hours=25)
    engine.files = {(HOURLY, TODAY): quiet(24, 24), (HOURLY, "20263590000"): quiet(25, 23)}
    assert "I011" not in engine.status(last)


def test_a_daily_message_from_the_future_says_nothing(engine):
    engine.daily_at = "2026-12-30T12:15:00"   # the server would refuse the whole batch
    assert engine.status() == {}


def test_an_infinite_number_makes_a_file_unreadable_not_the_run(engine):
    engine.files = {(HOURLY, TODAY): full_day(24, C10=1).replace(" 1.000000000000E+00", "1.000000000000E+309"),
                    (REALTIME, TODAY): navigation(*hourly("C10", at(24, 0), 22))}
    assert engine.page()["C10"]["broadcast_file"].startswith("BRDC00WRD_S")


def test_the_status_build_reads_the_live_files(engine, monkeypatch, tmp_path):
    """The daily file says healthy, the live files say not: the batch the engine builds must carry the live word."""
    engine.files = {(HOURLY, YESTERDAY): full_day(23), (HOURLY, TODAY): full_day(24, C10=1)}
    path = tmp_path / "orbit_gap.json"
    path.write_text(json.dumps(engine.payload()))
    monkeypatch.setattr(script, "_git", lambda *args: "2026-12-20T00:00:00Z")
    here = {"observed_at": "2026-12-24T22:00:00Z", "read_at": "2026-12-24T22:00:00Z"}
    monkeypatch.setattr(script, "read_gsc", lambda **kw: here)
    monkeypatch.setattr(script, "read_nanu", lambda **kw: here)
    monkeypatch.setattr(script, "_commissioning", lambda dashboard, satellites: ({}, []))
    real = live.read
    monkeypatch.setattr(script.broadcast_live, "read", lambda now, before: real(NOW, (live.NOTHING, NOW)))
    gap = script.read_inputs(path)["gap"]
    row = next(row for row in gap["satellites"] if row["signal_id"] == "C10")
    assert (row["health"], row["health_from"]) == (1, "real-time")


def test_when_every_live_file_is_late_the_last_reading_stands_until_it_is_too_old(engine):
    engine.files = {(HOURLY, YESTERDAY): full_day(23), (HOURLY, TODAY): full_day(24, C10=1)}
    engine.daily_at = "2026-12-22T23:30:00"
    rows, made = decide(engine)
    assert made["C019"]["value"] == "not usable"
    last = sent(engine)
    current = {settings.STATUS_KIND: {svn: {**row, "id": n} for n, (svn, row) in enumerate(made.items(), 1)}}

    engine.files, engine.now = {}, NOW + timedelta(hours=8)   # only the daily file of 22 Dec, which says healthy
    assert engine.status(last)["C019"]["observed_at"] == "2026-12-24T19:59:56Z"
    assert decide(engine, last, current)[1] == {}   # an older word never undoes a newer one

    engine.now = NOW + timedelta(hours=80)
    rows, made = decide(engine, last, current)
    assert (made["C019"]["value"], made["C019"]["rule"]) == ("unknown", "rule_6_unknown")
    used = next(row for row in rows if row["entity"] == "C019" and row["kind"] == settings.STATUS_KIND)
    assert made["C019"]["inputs"] == [{"assertion": used["id"], "role": "beat", "why":
                                       "Observed 2026-12-24T19:59:56Z, more than 72 hours before this run: too old to decide."}]


def test_a_daily_file_newer_than_the_last_reading_is_used(engine):
    held = {"C019": [{"entity": "C019", "kind": settings.STATUS_KIND, "ref": "x", "value": "not usable",
                      "observed_at": "2026-12-21T00:00:00Z", "source": settings.BROADCAST_LIVE_SOURCE}]}
    assert engine.status((held, "2026-12-21T06:00:00Z"))["C019"]["value"] == "in service"


def test_a_file_that_has_not_changed_is_not_downloaded_again(engine):
    engine.files = {(HOURLY, YESTERDAY): full_day(23), (HOURLY, TODAY): full_day(24)}
    first = engine.page()
    held = dict(live._files)
    assert engine.page() == first and live._files == held   # 304: the copy read before answers
    live.read(NOW + timedelta(days=3), (live.NOTHING, NOW))
    assert live._files == {}   # and no file is kept past its two days


def test_the_last_batch_the_almanac_accepted_gives_the_last_readings(monkeypatch, tmp_path):
    row = {"entity": "C019", "source": settings.BROADCAST_LIVE_SOURCE}
    other = {"entity": "C019", "source": settings.GSC_SOURCE}
    monkeypatch.setattr(script.client, "sent", lambda outbox: [
        ({"assertions": [other, row], "run": {"started_at": "T12"}}, {"run_id": 12}),
        ({"assertions": [], "run": {"started_at": "T9"}}, {"run_id": 9})])
    assert script.last_broadcast(tmp_path) == ({"C019": [row]}, "T12")
    monkeypatch.setattr(script.client, "sent", lambda outbox: [])
    assert script.last_broadcast(tmp_path) == ({}, None)
