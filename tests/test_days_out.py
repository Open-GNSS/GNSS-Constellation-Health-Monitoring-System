"""Days out: a day in the last 30 on which a satellite was silent or flagged itself unhealthy. A satellite in service
counts for the share of its judged days that were not (the founder, 25 Dec 2026).

The records are the real ones of Dec 2026: COSMOS 2569 (R08) sent the word 4, "do not use", all of 22 Dec, while one
receiver's plain 1 had called it unhealthy on days it was not; R13 passed from COSMOS 2434 to COSMOS 2621 on 10 Dec.
"""
import json
from datetime import date, datetime, timedelta

import pytest

from analysis.broadcast_orbit import day_health, read_messages
from scripts import orbit_record_gap as job
from test_broadcast_newest import navigation, record
from ui import almanac_status, system_summary, three_measures

DAY = date(2026, 12, 22)


def sent(signal_id, *healths, flags=0, start=0):
    at = datetime(2026, 12, 22, start)
    return [record(signal_id, at + timedelta(hours=n), health, flags) for n, health in enumerate(healths)]


def said(*files):
    return day_health([read_messages(navigation(*file)) for file in files], DAY)


# ---- what one day's files say

def test_a_day_is_unhealthy_when_two_messages_in_a_row_say_so_even_if_it_ends_healthy():
    """QZS-6 was unhealthy from 06:00 to 22:00 on 24 Nov and healthy by midnight: the day's last message hid it."""
    found = said([*sent("C03", 0, 1, 1, 1, 0, 0), *sent("C04", 0, 1, 0, 0), *sent("C05", 0, 0)])
    assert found["unhealthy"] == {"C03": ["01:00", "03:00"]}   # C04 sent one odd message: it changes nothing
    assert found["heard"] == ["C03", "C04", "C05"] and found["unclear"] == []


def test_a_plain_1_from_glonass_is_unclear_and_its_whole_word_is_not():
    found = said([*sent("R08", 4, 4, 4), *sent("R02", 1, 1, 1), *sent("R06", 0, 0, 1), *sent("R26", 1, 1, flags=7)])
    assert found["unhealthy"] == {"R08": ["00:00", "02:00"], "R26": ["00:00", "01:00"]} and found["unclear"] == ["R02"]


def test_a_clear_word_in_one_file_beats_an_unclear_one_in_the_other():
    assert said(sent("R08", 1, 1), sent("R08", 5, 5))["unhealthy"] == {"R08": ["00:00", "01:00"]}


def test_a_qzss_satellite_with_some_signals_off_is_not_unhealthy():
    assert said([*sent("J03", 1, 63, 63), *sent("J04", 2, 2), *sent("J05", 16, 1)])["unhealthy"] == {"J03": ["01:00", "02:00"]}


def test_a_constellation_not_heard_for_hours_makes_no_satellite_silent(days):
    """A file that stops at 05:00 does not say that the satellites missing from it were silent all day."""
    whole = [record("C05", datetime(2026, 12, 22, hour), 0) for hour in range(0, 24, 2)]
    assert said(sent("C04", 0, 0, 0))["gaps"] == ["C"] and said(whole)["gaps"] == []
    out = days({"2026-12-22": FINE, "2026-12-21": {**FINE, "heard": ["C01"], "gaps": ["C"]}}, [("G2", "C02", *ALWAYS)])
    assert out["G2"] == {"judged": 1, "days": []}


def test_a_message_of_another_day_says_nothing_about_this_one():
    early = [record("C03", datetime(2026, 12, 21, hour), 1) for hour in (22, 23)]
    assert said([*early, *sent("C04", 0, 0)])["heard"] == ["C04"]


# ---- the days of each satellite

FINE = {"heard": ["C01", "C02", "R13", "R30"], "unhealthy": {}, "unclear": []}


@pytest.fixture
def days(monkeypatch, tmp_path):
    """days({day: record}, ids=…): days_out() up to 22 Dec with these archived records and signal IDs."""
    def run(records, ids, added=None, in_use=(), rows=None):
        monkeypatch.setattr(job, "signal_holders", lambda: [
            {"name": name, "signal_id": signal, "from": start, "to": end, "added": (added or {}).get(name),
             "in_use": name in in_use}
            for name, signal, start, end in ids])
        monkeypatch.setattr(job, "DAY_HEALTH_BACKFILL", tmp_path / "none.json")
        for old in tmp_path.glob("*.json"):   # of the test's last call
            old.unlink()
        for day, held in records.items():
            (tmp_path / f"{day}.json").write_text(json.dumps({"satellites": [], "day_health": held}))
        for day, row in (rows or {}).items():
            (tmp_path / f"{day}.json").write_text(json.dumps({"satellites": [row]}))
        return job.days_out(DAY, records[DAY.isoformat()], tmp_path)
    return run


ALWAYS = ("2020-01-01T00:00:00Z", "")


def test_silent_and_unhealthy_days_are_named_and_a_day_with_no_record_is_not_judged(days):
    out = days({"2026-12-22": FINE, "2026-12-21": {**FINE, "heard": ["C01"]},
                "2026-12-20": {**FINE, "unhealthy": {"C02": ["07:00", "10:00"]}}}, [("G1", "C01", *ALWAYS), ("G2", "C02", *ALWAYS)])
    assert out["G1"] == {"judged": 3, "days": []}
    assert out["G2"] == {"judged": 3, "days": [["2026-12-20", "unhealthy", "07:00", "10:00"], ["2026-12-21", "silent"]]}


def test_a_file_without_the_constellation_and_an_unclear_day_judge_nobody(days):
    out = days({"2026-12-22": FINE, "2026-12-21": {**FINE, "heard": ["R13"]}, "2026-12-20": {**FINE, "unclear": ["C01"]}},
               [("G1", "C01", *ALWAYS)])
    assert out["G1"] == {"judged": 1, "days": []}


def test_only_the_last_30_days_count(days):
    bad = {**FINE, "unhealthy": {"C01": ["00:00", "23:00"]}}
    assert days({"2026-12-22": FINE, "2026-11-23": bad, "2026-11-22": bad}, [("G1", "C01", *ALWAYS)])["G1"] == {
        "judged": 2, "days": [["2026-11-23", "unhealthy", "00:00", "23:00"]]}


def test_a_day_follows_the_satellite_and_the_day_its_signal_id_changed_hands_is_not_judged(days):
    """R13 was unhealthy on 10 Dec, the day it passed from COSMOS 2434 to COSMOS 2621: whose messages were they?"""
    bad = {**FINE, "unhealthy": {"R13": ["01:15", "15:15"]}}
    change = "2026-12-10T01:15:00Z"
    out = days({"2026-12-22": FINE, "2026-12-10": bad, "2026-12-09": bad},
               [("COSMOS 2434", "R13", "2007-12-25T00:00:00Z", change), ("COSMOS 2434", "R30", change, ""),
                ("COSMOS 2621", "R30", "2026-12-08T00:00:00Z", change), ("COSMOS 2621", "R13", change, "")])
    assert out["COSMOS 2434"] == {"judged": 2, "days": [["2026-12-09", "unhealthy", "01:15", "15:15"]]}
    assert out["COSMOS 2621"] == {"judged": 2, "days": []}


def test_a_new_satellite_is_judged_from_the_first_day_it_says_healthy(days):
    bad = {**FINE, "unhealthy": {"C01": ["00:00", "23:00"]}}
    records = {"2026-12-18": bad, "2026-12-19": bad, "2026-12-20": FINE, "2026-12-21": bad, "2026-12-22": FINE}
    assert days(records, [("New", "C01", *ALWAYS)], {"New": "2026-12-01"})["New"] == {
        "judged": 3, "days": [["2026-12-21", "unhealthy", "00:00", "23:00"]]}
    assert days(records, [("New", "C01", *ALWAYS)], {"New": "2026-12-22"})["New"] == {"judged": 1, "days": []}
    assert days(records, [("Old", "C01", *ALWAYS)])["Old"]["judged"] == 5


def test_a_new_satellite_that_said_healthy_before_the_window_is_judged_for_all_of_it(days):
    """Else each bad day would drop out of the count as soon as the window opened on it, not 30 days after."""
    bad = {**FINE, "unhealthy": {"C01": ["00:00", "23:00"]}}
    records = {"2026-11-23": bad, "2026-11-24": FINE, "2026-12-22": FINE}
    row = {"satellite": "New", "signal_id": "C01", "note": "", "health": 0}
    out = days(records, [("New", "C01", *ALWAYS)], {"New": "2026-11-08"}, rows={"2026-11-20": row})
    assert out["New"] == {"judged": 3, "days": [["2026-11-23", "unhealthy", "00:00", "23:00"]]}
    assert days(records, [("New", "C01", *ALWAYS)], {"New": "2026-11-08"},
                rows={"2026-11-20": {**row, "health": 1}})["New"] == {"judged": 2, "days": []}


def test_silence_before_a_satellite_is_first_heard_counts_only_when_a_source_says_it_is_in_use(days):
    """IRNSS-1D sends nothing and no source says it is in use: were it back tomorrow, the days before are no data."""
    quiet = {**FINE, "heard": ["C01"]}
    records = {"2026-12-19": quiet, "2026-12-20": FINE, "2026-12-21": quiet, "2026-12-22": FINE}
    ids = [("Back", "C02", *ALWAYS)]
    assert days(records, ids)["Back"] == {"judged": 3, "days": [["2026-12-21", "silent"]]}
    assert days(records, ids, in_use=("Back",))["Back"] == {"judged": 4, "days": [["2026-12-19", "silent"], ["2026-12-21", "silent"]]}
    assert days({"2026-12-22": quiet}, ids)["Back"] == {"judged": 0, "days": []}


def test_a_broken_file_or_record_leaves_its_day_unjudged_and_the_job_running(days, monkeypatch):
    out = days({"2026-12-22": FINE, "2026-12-21": {}, "2026-12-20": None}, [("G1", "C01", *ALWAYS)])
    assert out["G1"] == {"judged": 1, "days": []}
    for broken in ("<html>not a navigation file</html>", ""):
        monkeypatch.setattr(job, "all_station_text", lambda day: broken)
        assert job.health_of_day(DAY, navigation(*sent("C01", 0, 0), *sent("R08", 0, 0)))["heard"] == ["C01"]


def test_an_error_in_judging_the_days_never_stops_the_daily_file(monkeypatch, tmp_path, capsys):
    """int() of a NaN health word, or a backfill that is no JSON: the rows go out as before, without days out."""
    def broken(*_):
        raise ValueError("cannot convert float NaN to integer")
    monkeypatch.setattr(job, "health_of_day", broken)
    rows = [{"satellite": "GSAT0101", "signal_id": "E11"}]
    assert job.add_days_out(rows, DAY, "", tmp_path) is None
    assert rows == [{"satellite": "GSAT0101", "signal_id": "E11"}]
    assert "NaN" in capsys.readouterr().err


def test_without_the_all_station_file_glonass_is_not_judged(monkeypatch):
    """The IGS daily file gives the GLONASS word without the bit that settles a plain 1, and writes 0 beside a real 4."""
    text = navigation(*sent("C01", 0, 0), *sent("R08", 0, 0))
    monkeypatch.setattr(job, "all_station_text", lambda day: None)
    assert job.health_of_day(DAY, text)["heard"] == ["C01"]
    monkeypatch.setattr(job, "all_station_text", lambda day: navigation(*sent("R08", 4, 4)))
    assert job.health_of_day(DAY, text)["unhealthy"] == {"R08": ["00:00", "01:00"]}


# ---- the score

def _sat(name, status="in service", days=(), judged=30):
    return {"name": name, "group": "IGSO", "orbit": True, "station": True, "clock_steady": True, "care": None, "broadcast": "ok",
            "operating_status": status, "days_out": {"judged": judged, "days": [list(day) for day in days]} if judged else None}


THREE = [("2026-12-14", "unhealthy", "18:00", "23:00"), ("2026-12-15", "unhealthy", "00:00", "23:00"), ("2026-12-16", "silent")]


def test_a_satellite_in_service_counts_for_its_share_of_good_days_and_one_out_today_only_once():
    sats = [_sat("A", days=THREE), _sat("B"), _sat("C", judged=0), _sat("D", "not usable", THREE)]
    measured = system_summary._measures(sats, "QZSS")
    assert measured["usable"] == (3, 4)
    assert measured["regular"] == pytest.approx((0.9 + 1 + 1) / 3)
    assert measured["score"] in (72, 73)   # 100 × 2.9 of 4: D is out today, and its past days take nothing more
    assert [(name, round(lost, 4)) for name, lost, *_ in measured["days_out"]] == [("A", 0.025)]   # of the score


def test_with_no_history_the_score_is_as_before():
    sats = [{**_sat("A"), "days_out": None}, _sat("B", "not usable")]
    measured = system_summary._measures(sats, "QZSS")
    assert measured["score"] == 50 and measured["regular"] is None and measured["days_out"] == []


def test_the_score_sum_names_the_satellite_its_days_and_what_they_took():
    summary = {"name": "QZSS", "burn_record": None, **system_summary._measures([_sat("QZS-6", days=THREE), _sat("QZS-2")], "QZSS")}
    html = three_measures.score_sum(summary)
    assert summary["score"] == 95 and "× 0.95" in html
    assert "QZS-6" in html and "14 Dec to 16 Dec" in html and "3 of 30 days" in html and "−5.0" in html and "QZS-2" not in html


def test_days_in_words():
    assert three_measures.day_runs(["2026-11-24", "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-21", "2026-12-22"]) \
        == "24 Nov, 14 Dec to 16 Dec, 21 Dec and 22 Dec"
    assert three_measures.day_runs(["2026-11-30", "2026-12-01"]) == "30 Nov and 1 Dec"


def test_a_run_that_reaches_the_first_of_a_month_names_both():
    assert three_measures.day_runs(["2026-11-29", "2026-11-30", "2026-12-01"]) == "29 Nov to 1 Dec"


def test_how_this_is_scored_says_the_days_out_only_when_there_are_some():
    from views import home
    measured = lambda *sats: {"name": "QZSS", "burn_record": None, **system_summary._measures(list(sats), "QZSS")}
    assert "then by 0.95 for their days out" in home._how_scored(measured(_sat("A", days=THREE), _sat("B")), 0)
    assert "days out" not in home._how_scored(measured(_sat("A"), _sat("B")), 0)


def test_a_satellite_heard_with_unclear_health_is_not_said_to_be_missing():
    """Heard, but no two messages in a row agree: "not in the broadcast file" and "not read" were both untrue of it."""
    sat = {**_sat("COSMOS 2434", "unknown"), "broadcast": None, "unclear": True, "clock": None, "clock_steady": None}
    assert three_measures._clock(sat)["now"] == "too few messages"
    assert three_measures._clock({**sat, "unclear": False})["now"] == "not in the broadcast file"
    assert almanac_status.counts_in_service(sat) is None


# ---- the job, end to end

def test_the_backfill_holds_every_day_the_archive_does_not():
    held = json.loads(job.DAY_HEALTH_BACKFILL.read_text())
    assert list(held) == [(DAY - timedelta(days=back)).isoformat() for back in reversed(range(30))]
    out = job.days_out(DAY, held[DAY.isoformat()], "no archive here")
    assert [day for day, *_ in out["QZS-6 (Michibiki-6)"]["days"]] == ["2026-11-24", "2026-12-14", "2026-12-15", "2026-12-16"]
    assert out["COSMOS 2485"] == {"judged": 30, "days": []}   # the plain 1 in the IGS file called it unhealthy on 7 of these
    assert [day for day, *_ in out["COSMOS 2514"]["days"]] == [f"2026-12-{day}" for day in range(16, 22)]


def test_the_published_row_and_payload_carry_them():
    row = {"satellite": "QZS-2", "signal_id": "J02", "note": "", "days_out": {"judged": 30, "days": []}}
    payload = job.json_payload(DAY, "2026-12-23T18:00:00Z", [row], health=FINE)
    assert payload["satellites"][0]["days_out"] == row["days_out"] and payload["day_health"] == FINE
