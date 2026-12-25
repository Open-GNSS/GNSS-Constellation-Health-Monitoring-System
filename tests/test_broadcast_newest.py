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
    assert healths({"f": navigation(*before, record("C56", at(24, 5), 1))})[0] == {"C10": 0}   # heard once: says nothing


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


def test_a_glonass_1_that_no_other_word_explains_states_nothing(engine):
    """The next source then decides, as for a satellite the live files do not give."""
    engine.files[HOURLY, TODAY] = navigation(*(record("R02", at(24, hour), 1, 3) for hour in range(0, 21)))
    row = engine.page()["R02"]
    assert (row["health"], row["health_from"]) == (0, "daily")


def test_a_satellite_heard_in_unclear_words_is_never_called_silent(engine):
    """R23 on 15 Dec: 1, 0, 1 in the real-time file. One clear word is no pair, but the satellite was heard."""
    words = lambda day, hours: [record("R02", at(day, hour), 1, 3) for hour in range(hours)]
    others = lambda day, hours: hourly("R01", at(day, 0), hours)
    engine.files = {(HOURLY, YESTERDAY): navigation(*words(23, 24), *others(23, 24)),
                    (HOURLY, TODAY): navigation(*words(24, 20), record("R02", at(24, 20), 0), record("R02", at(24, 21), 1, 3),
                                                *others(24, 22))}
    row = engine.page()["R02"]
    assert (row["health"], row["health_from"]) == (0, "daily") and "note" not in row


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
        daily = {name: 0 for name in SATELLITES}
        daily_at = "2026-12-22T23:30:00"

        def get(self, url, timeout, headers=None):
            self.asked.append(url)
            text = next((text for (kind, day), text in self.files.items() if kind in url and day in url), None)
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
                "gap": self.gap(), "observed_at": stamp, "last_broadcast": last or {}})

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
    quiet = lambda day, hours: navigation(*(line for signal_id in ("C10", "R02", "G01", "I09")
                                            for line in hourly(signal_id, at(day, 0), hours)))
    engine.files = {(HOURLY, YESTERDAY): quiet(23, 24), (HOURLY, TODAY): quiet(24, 21)}
    assert orbit_age.health_words(engine.page()["I11"]) == ("not in the IGS broadcast file", "idle")
    assert "I011" not in engine.status()   # no data, never "not usable", and not the daily file's older word


def test_an_empty_file_counts_as_one_that_could_not_be_read(engine):
    engine.files = {(HOURLY, YESTERDAY): navigation(*hourly("I09", at(23, 0), 24)), (HOURLY, TODAY): navigation()}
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


def test_when_every_live_file_is_late_the_last_reading_stands_until_it_is_too_old(engine):
    engine.files = {(HOURLY, YESTERDAY): full_day(23), (HOURLY, TODAY): full_day(24, C10=1)}
    engine.daily_at = "2026-12-22T23:30:00"
    rows, made = decide(engine)
    assert made["C019"]["value"] == "not usable"
    last = {}
    for row in engine.assertions():
        last.setdefault(row["entity"], []).append(row)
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
    assert engine.status(held)["C019"]["value"] == "in service"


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
    monkeypatch.setattr(script.client, "sent", lambda outbox: [({"assertions": [other, row]}, {"run_id": 12}),
                                                               ({"assertions": []}, {"run_id": 9})])
    assert script.last_broadcast(tmp_path) == {"C019": [row]}
    monkeypatch.setattr(script.client, "sent", lambda outbox: [])
    assert script.last_broadcast(tmp_path) == {}
