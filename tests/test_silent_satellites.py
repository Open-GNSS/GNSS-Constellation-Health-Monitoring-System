"""A silent satellite (no navigation message in the broadcast files) is shown as silent and lowers its constellation's
score. A file that is late, unreadable or only a few hours long is no data, never silence.

The founder, 25 Dec 2026: "if any satellite is silent then we should show that clearly". That morning the IGS daily
files of 23 and 24 Dec were missing, and BKG's real-time copy, read without yesterday's file, held two NavIC satellites:
IRNSS-1B, NVS-01 and NVS-03, all working, read as silent.
"""
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from ui import almanac_status, calm, data, nutshell_health, orbit_age, satellite_score, surfaces, system_summary, three_measures

ORBIT_GAP = data.orbit_gap   # the real one: conftest gives every test an empty payload
FIXTURES = Path(__file__).resolve().parent / "fixtures"
SILENT_ON_12_DEC = {"I03", "I04", "I05", "I06", "I07", "C56", "C57", "C58", "R28", "R25", "R29", "E01", "E22"}


def _gap(monkeypatch, live, today=date(2026, 12, 14), daily="orbit_gap_12dec_bkg.json", change=None, judged=""):
    """orbit_gap() on the real daily check of 12 Dec, with these signal IDs in BKG's live copies (all healthy), which cover
    the constellations in `judged` for the whole day."""
    payload = json.loads((FIXTURES / daily).read_text(encoding="utf-8"))
    if change:
        change(payload)
    at = datetime(2026, 12, 14, 6, tzinfo=timezone.utc)
    monkeypatch.setattr(data, "_published_gap", lambda: payload)
    monkeypatch.setattr(data, "_today", lambda: today)
    monkeypatch.setattr(data.broadcast_live, "statuses",
                        lambda: {
        "judged": list(judged), "statuses": {signal: {"health": 0, "accuracy_m": 2.0, "newest": at} for signal in live}})
    return {row["signal_id"]: row for row in ORBIT_GAP()["satellites"]}


def _silent(rows):
    return {signal for signal, row in rows.items() if row["silent"]}


def test_a_satellite_in_neither_file_is_silent(monkeypatch):
    everyone = {row["signal_id"] for row in json.loads((FIXTURES / "orbit_gap_12dec_bkg.json").read_text())["satellites"]}
    for judged in ("", "GRECJI"):   # by the daily file, and by live copies of the whole day
        assert _silent(_gap(monkeypatch, everyone - SILENT_ON_12_DEC, judged=judged)) == SILENT_ON_12_DEC


def test_one_that_stops_after_the_last_daily_file_is_silent_once_the_live_copies_missed_it_for_a_day(monkeypatch):
    assert not _gap(monkeypatch, {"I09", "I10"})["I02"]["silent"]
    row = _gap(monkeypatch, {"I09", "I10"}, judged="I")["I02"]
    assert row["silent"] and row["health"] is None
    assert orbit_age.unheard_words(row, "2026-12-12") == "in no daily broadcast file since 12 Dec"   # that file still has it


def test_a_real_time_copy_of_a_few_hours_makes_nobody_silent_that_the_daily_file_heard(monkeypatch):
    """25 Dec 06:26 UTC: yesterday's real-time file could not be read, and today's held I09 and I11 alone."""
    rows = _gap(monkeypatch, {"I09", "I11"})
    assert _silent(rows) >= {"I03", "I05", "I06"} and not _silent(rows) & {"I02", "I09", "I10", "I12"}
    assert rows["I02"]["health"] == 0 and rows["I02"]["health_from"] == "daily" and rows["I02"]["note"] == ""


def test_the_daily_files_being_late_makes_nobody_silent(monkeypatch):
    """The IGS daily files of days 357 and 358 were missing on 25 Dec, and the live copies do not cover NavIC for a whole
    day. One the last daily file heard is not silent; one silent in it stays so until it is heard, or NavIC would jump
    from 48 back to 83 only because a file is late."""
    rows = _gap(monkeypatch, {"I09"}, today=date(2026, 12, 16))
    assert _silent(rows) == {"I03", "I04", "I05", "I06", "I07"}
    assert not _gap(monkeypatch, {"I09", "I03"}, today=date(2026, 12, 16))["I03"]["silent"]   # heard again


def test_no_file_to_read_makes_nobody_silent(monkeypatch):
    assert "I03" in _silent(_gap(monkeypatch, set()))   # the daily file alone, two days old
    assert not _silent(_gap(monkeypatch, set(), today=date(2026, 12, 16)))   # four days old, no real-time copy: no data


def test_a_constellation_with_no_records_in_the_daily_file_has_no_silent_satellite(monkeypatch):
    def without_navic(payload):
        for row in payload["satellites"]:
            if row["signal_id"][0] == "I":
                row.update(health=None, note="not in the day's broadcast file")
    for live in (set(), {"I09"}):
        assert not {signal for signal in _silent(_gap(monkeypatch, live, change=without_navic)) if signal[0] == "I"}


def test_glonass_heard_in_the_real_time_copy_is_not_silent(monkeypatch):
    rows = _gap(monkeypatch, {"R01", "R25"})
    assert rows["R28"]["silent"] and not rows["R25"]["silent"] and rows["R25"]["health"] == 0


def _sat(status="in service", broadcast="ok", **more):
    return {"orbit": True, "station": True, "clock_steady": True, "care": None, "group": "IGSO", "broadcast": broadcast,
            "operating_status": status, **more}


@pytest.mark.parametrize("sat, counts", [
    (_sat(), True), (_sat("not usable", "bad"), False),
    (_sat("unknown", "silent"), False), (_sat("in service", "silent"), False),
    (_sat("not usable", "silent"), False),                       # once, not twice: Galileo's E01 and E22
    (_sat("unknown", "bad"), False),                             # heard only to say it is unhealthy: IRNSS-1F, 10 Dec
    (_sat("unknown", None), None), (_sat("unknown", "ok"), None),   # no data is in neither
    (_sat("unknown", "silent", group="set aside"), None),        # a graveyard orbit: IRNSS-1D, IRNSS-1G
    (_sat("unknown", "silent", test=True), None), (_sat("not usable", "bad", test=True), None),   # BeiDou-3S
    (_sat("testing", "silent"), None), (_sat("spare", "silent"), None), (_sat("retired", "silent"), None),
    (_sat(None, "silent"), None),                                # operating status not read: the score is not scaled
])
def test_who_counts_as_in_service_in_the_score(sat, counts):
    assert almanac_status.counts_in_service(sat) is counts


def test_navic_by_hand():
    """25 Dec: clock 4 of 4, station 6 of 7, orbit 2 of 7, burn record 6 of 6 make 83; 4 of 7 in service with a
    navigation message make it 48. Counting the graveyard pair too would make it 37."""
    parts = [("clock", 100.0, .45), ("station", 600 / 7, .27), ("orbit", 200 / 7, .18), ("care", 100.0, .1)]
    assert [system_summary.score_from(parts, usable)[0] for usable in ((4, 4), (4, 7), (4, 9))] == [83, 48, 37]
    sats = [_sat()] * 4 + [_sat("unknown", "silent")] * 3 + [_sat("unknown", "silent", group="set aside")] * 2
    assert system_summary._measures(sats, "NavIC")["usable"] == (4, 7)


def test_no_status_for_a_whole_constellation_is_no_data_not_0():
    """The early copy of 14 Dec held no NavIC: every status is then unknown. The score was then not multiplied; since
    25 Dec there is none, as the share in service is not known."""
    sats = [_sat("unknown", "ok")] * 4 + [_sat("unknown", "silent")] * 3
    measured = system_summary._measures(sats, "NavIC")
    assert measured["usable"] is None and measured["score"] is None and measured["kept_score"] == 100


def test_a_flagged_day_and_a_silent_day_score_the_same():
    """IRNSS-1F was heard on 10 Dec flagged unhealthy, then fell silent: the score used to rise from 67 to 83."""
    flagged = [_sat()] * 4 + [_sat("not usable", "bad")]
    silent = [_sat()] * 4 + [_sat("unknown", "silent")]
    assert system_summary._measures(flagged, "NavIC")["score"] == system_summary._measures(silent, "NavIC")["score"] == 80


def test_beidou_test_satellites_are_known_by_their_block():
    assert {name for page in ("BeiDou-3", "BeiDou-3 MEO") for name in system_summary.test_satellites(page)} == {
        "BeiDou-3S IGSO-2S"}
    assert not system_summary.test_satellites("GLONASS")


def test_a_silent_satellite_keeps_its_score_and_says_that_it_is_silent():
    why = {"BeiDou-3S M1S": ("silent", "Silent: no navigation message", [("IGS daily file of 22 Dec", None)])}
    read = satellite_score.readings("BeiDou-3 MEO", {"BeiDou-3S M1S": 100.0, "BeiDou-3 M1": 100.0}, {"snapshot": None},
                                    None, why)
    assert (read["BeiDou-3S M1S"]["score"], read["BeiDou-3S M1S"]["status"]) == (100.0, "silent")
    assert read["BeiDou-3S M1S"]["says"] == "Silent: no navigation message"
    assert (read["BeiDou-3 M1"]["score"], read["BeiDou-3 M1"]["status"]) == (100.0, "")
    card = surfaces.calm_tile("BeiDou-3S M1S", "", 100.0, "in step", "ok", scored=read["BeiDou-3S M1S"], style="bezel")
    assert "Silent: no navigation message." in card and '<span class="sat-bezel-score idle">' in card and ">100.0<" in card
    # our record can still hold it in service (COSMOS 2433's case): that is said, with its source, and never in green
    held = {"value": "in service", "why": "the operator lists it"}
    in_service = calm.value("in service", "ok", filled=True)
    drawn = [surfaces.calm_tile(name, "", 100.0, "in step", "ok", scored=read[name], style="bezel", operating=held)
             for name in ("BeiDou-3 M1", "BeiDou-3S M1S")]
    assert [in_service in card for card in drawn] == [True, False] and "in service" in drawn[1]


@pytest.mark.parametrize("row, words", [
    ({}, "not in the daily broadcast file of 22 Dec"),
    ({"last_heard": "2026-12-10"}, "in no daily broadcast file since 10 Dec"),
    ({"last_heard": None, "watched_from": "2026-10-24"}, "in no daily broadcast file since 24 Oct or earlier"),
])
def test_since_when_says_only_what_the_files_support(row, words):
    assert orbit_age.unheard_words({"silent": True, **row}, "2026-12-22") == words


def test_the_finding_names_the_silent_and_the_not_usable_apart():
    def title(sats, name):
        return nutshell_health.title({"name": name, "sats": sats, **system_summary._measures(sats, name)})
    assert title([_sat()] * 4 + [_sat("unknown", "silent")] * 3, "NavIC").endswith(
        "but 3 of 7 satellites are silent: no navigation message")
    assert title([_sat()] * 21 + [_sat("not usable", "bad")] * 6 + [_sat("unknown", "silent")] * 3, "GLONASS").endswith(
        "but its operator marks 6 of 30 not usable and 3 are silent: no navigation message")


def test_the_score_sum_says_the_share_it_multiplies_by():
    sats = [_sat()] * 4 + [_sat("unknown", "silent")] * 3
    html = three_measures.score_sum({"name": "NavIC", "burn_record": None, **system_summary._measures(sats, "NavIC")})
    assert "4 of 7 satellites" in html and "× 0.57" in html


def test_home_counts_the_silent_apart_from_no_data():
    from views import home
    sats = [{**_sat(), "name": f"A{n}", "ok": True, "score": 90.0, "state": "", "parts": {}} for n in range(2)]
    sats += [{**sats[0], "name": "S", "ok": False, "operating_status": "unknown", "broadcast": "silent"},
             {**sats[0], "name": "W", "ok": False, "broadcast": "silent"},
             {**sats[0], "name": "N", "ok": False, "operating_status": "not usable", "broadcast": "silent"},
             {**sats[0], "name": "G", "ok": False, "operating_status": "unknown", "broadcast": "silent", "group": "set aside"}]
    buckets, _ = home._bar_buckets({"NavIC": {"sats": sats, "almanac_line": "", "unknown": 1}})
    assert {kind: [sat["name"] for sat in held] for kind, held in buckets.items()} == {
        "ok": ["A0", "A1"], "warn": [], "silent": ["S", "W"], "no": ["N"], "none": ["G"]}


def test_the_daily_job_says_when_a_satellite_was_last_heard(tmp_path):
    """From the archived daily checks: the last day that held it, or the first day we looked. A day whose file held none
    of its constellation says nothing about it."""
    from scripts import orbit_record_gap as job
    absent, heard = {"health": None, "note": job.NOT_IN_FILE}, {"health": 1, "note": ""}
    days = {"2026-10-24": {"IRNSS-1F": absent, "IRNSS-1C": absent}, "2026-10-26": {"IRNSS-1B": heard, "IRNSS-1F": heard, "IRNSS-1C": absent},
            "2026-12-10": {"IRNSS-1B": heard, "IRNSS-1F": heard, "IRNSS-1C": absent},
            "2026-12-21": {"IRNSS-1B": heard, "IRNSS-1F": absent, "IRNSS-1C": absent}, "2026-12-23": {"IRNSS-1F": heard}}
    for day, sats in days.items():
        (tmp_path / f"{day}.json").write_text(json.dumps({"day": day, "satellites": [
            {"satellite": name, "signal_id": "I00", **row} for name, row in sats.items()]}))
    (tmp_path / "2026-12-20.json").write_text("not json")
    rows = [{"satellite": name, "signal_id": "I00", "note": job.NOT_IN_FILE} for name in ("IRNSS-1F", "IRNSS-1C")]
    rows.append({"satellite": "IRNSS-1B", "signal_id": "I02", "note": ""})
    job.add_last_heard(rows, tmp_path, date(2026, 12, 22))
    assert (rows[0]["last_heard"], rows[0]["watched_from"]) == ("2026-12-10", "2026-10-26")
    assert (rows[1]["last_heard"], rows[1]["watched_from"]) == (None, "2026-10-26")
    assert "last_heard" not in rows[2]
    assert job._row_payload(rows[0])["last_heard"] == "2026-12-10"


def test_a_message_whose_health_cannot_be_read_is_no_data_not_silence(monkeypatch):
    """Whether a file held a satellite is its row's note, not its health flag (gpt-6-astra's review, 25 Dec)."""
    def unread_health(payload):
        next(row for row in payload["satellites"] if row["signal_id"] == "I02")["health"] = None
    rows = _gap(monkeypatch, {"I09"}, change=unread_health)
    assert not rows["I02"]["silent"] and rows["I02"]["health"] is None and rows["I03"]["silent"]


def test_homes_in_service_squares_are_the_ones_the_score_counts():
    from views import home
    sats = [_sat(), _sat("not usable", "bad"), _sat("unknown", "silent"), _sat("unknown", "bad"), _sat("unknown", None),
            _sat("unknown", "silent", group="set aside"), _sat("unknown", "silent", test=True)]
    sats = [{**sat, "name": f"S{at}", "score": 90.0, "state": "", "ok": False, "placed": False, "parts": {}} for at, sat in enumerate(sats)]
    whole = {"name": "NavIC", "sats": sats, "burn_record": None, "checked": 7, "in_file": 3, "flagged_healthy": 1,
             **system_summary._measures(sats, "NavIC")}
    row = home._heat(whole, 0).split(">in service<", 1)[1].split("says healthy", 1)[0]
    assert whole["usable"] == (1, 4) and "1 of 4" in row
    assert row.count("sg-sq ok") == 1 and row.count("sg-sq drop") == 3


def test_the_finding_counts_the_satellites_in_either_file_without_naming_one():
    from ui import findings
    sats = [{**_sat(), "name": "A"}, {**_sat("unknown", "silent"), "name": "B"}]
    found, = findings.silent({"name": "NavIC", "sats": sats, "broadcast_source": "BKG real-time copy", "broadcast_day": "2026-12-22"})
    assert "1 of 2 tracked are in the daily broadcast file of 22 Dec or BKG's live copies" in found["numbers"]


def test_the_score_rule_in_the_library_says_what_silent_does_and_does_not_do():
    from ui import risk_rules_settings
    said = dict(risk_rules_settings.SCORE_ROWS)["Silent"]
    assert "never changes it" in said and "never counts as healthy or in use" in said


# The founder, 25 Dec: "if no sources confirm they are still operational or are being used then that should be displayed
# as no data. No assumptions". Silent is said only of a satellite a named source says is in use.

def _summary(monkeypatch, name, sats, statuses, read=True):
    """system_summary.summary() of satellites the daily file holds no message from, with these operating statuses."""
    rows = [{"satellite": sat, "signal_id": signal, "health": 0 if heard else None, "silent": not heard,
             "last_heard": None if heard else "2026-11-21"} for sat, signal, heard in sats if heard is not None]   # None: no row
    monkeypatch.setattr(system_summary, "judged_by_plane", lambda _: False)
    monkeypatch.setattr(system_summary, "_slot_satellites", lambda result: [
        {"name": sat, "group": "GEO", "score": 95.0, "state": "", "ok": True, "parts": {}, "orbit": True, "station": True}
        for sat, _, _ in sats])
    monkeypatch.setattr(system_summary, "_burn_record", lambda *_: None)
    monkeypatch.setattr(system_summary, "listed_slots", lambda *_: [])
    identities = almanac_status.svns(name, None)
    snapshot = {"satellites": [], "current": [], "as_of": {}}
    monkeypatch.setattr(system_summary.almanac_snapshot, "read_for_page",
                        lambda: {"snapshot": snapshot if read else None, "live": read, "error": None})
    current = {identities[sat]: {"value": value} for sat, value in statuses.items()}
    monkeypatch.setattr(system_summary.almanac_snapshot, "current",
                        lambda _, kind: current if kind == "operating_status" else {})
    gap = {"day": "2026-12-22", "satellites": rows, "broadcast_newest": {rows[0]["signal_id"][0]: "2026-12-22"}}
    return system_summary.summary(name, {"rows": []}, gap)


def test_one_no_source_says_is_in_use_is_no_data_and_costs_nothing(monkeypatch):
    whole = _summary(monkeypatch, "GLONASS", [("COSMOS 2514", "R17", True), ("COSMOS 2433", "R25", False)],
                     {"COSMOS 2514": "in service"})
    heard, unheard = whole["sats"]
    assert unheard["broadcast"] is None and unheard["score"] is None and not unheard["ok"]
    assert (whole["silent"], whole["unknown"], whole["usable"]) == (0, 1, (1, 1))
    assert unheard["no_data_says"] == "No data: no source says it is in use. In no daily broadcast file since 21 Nov"
    read = whole["readings"]["COSMOS 2433"]
    assert read["status"] == "no data" and read["score"] is None and read["health"] == 95.0 and heard["score"] == 95.0


def test_one_followed_since_the_last_daily_check_has_no_score_until_it_is_checked(monkeypatch):
    """IRNSS-1A would have shown its orbit's 35 for some hours, then a silent satellite."""
    whole = _summary(monkeypatch, "NavIC", [("IRNSS-1B", "I02", True), ("IRNSS-1A", "I01", None)], {"IRNSS-1B": "in service"})
    read = whole["readings"]["IRNSS-1A"]
    assert read["score"] is None and read["status"] == "no data" and read["says"] == "No data: added since the last daily check"
    assert (whole["silent"], whole["unknown"], whole["usable"]) == (0, 1, (1, 1))
    assert whole["sats"][1]["no_data_says"] == read["says"]   # Home's heat map and the funnel say it from here
    flag = next(check for check in three_measures.tile_checks(whole)["IRNSS-1A"] if check["key"] == "flag")
    assert flag["now"] == "not read"   # nobody has looked: not "no navigation message"


def test_one_a_source_says_is_in_use_is_silent_and_lowers_the_score(monkeypatch):
    whole = _summary(monkeypatch, "NavIC", [("IRNSS-1B", "I02", True), ("IRNSS-1C", "I03", False), ("IRNSS-1D", "I04", False)],
                     {"IRNSS-1B": "in service"})
    _, messaging, retired = whole["sats"]
    assert messaging["broadcast"] == "silent" and messaging["score"] == 95.0 and not messaging["ok"] and whole["usable"] == (1, 2)
    assert retired["broadcast"] is None and retired["score"] is None   # ISRO: not operational
    assert any("isro.gov.in" in (link or "") for _, link in whole["readings"]["IRNSS-1C"]["status_sources"])


def test_one_our_own_status_holds_in_service_is_silent_when_it_stops(monkeypatch):
    whole = _summary(monkeypatch, "GLONASS", [("COSMOS 2514", "R17", True), ("COSMOS 2433", "R25", False)],
                     {"COSMOS 2514": "in service", "COSMOS 2433": "in service"})
    assert whole["silent"] == 1 and whole["usable"] == (1, 2)


def test_home_says_why_a_satellite_is_no_data():
    from views import home
    sats = [{**_sat(), "name": "A", "score": 90.0, "state": "", "ok": True, "placed": True, "parts": {}},
            {**_sat("unknown", None), "name": "B", "score": None, "state": "", "ok": False, "placed": False, "parts": {}, "no_data_says": "No data: why"}]
    whole = {"name": "GLONASS", "sats": sats, "burn_record": None, "checked": 1, "in_file": 1, "flagged_healthy": 1,
             **system_summary._measures(sats, "GLONASS")}
    assert home._heat(whole, 0).count("No data: why") >= 2   # in service, and says healthy


def test_a_no_data_card_shows_its_reason_whole_and_no_score():
    why = "No data: no source says it is in use. In no daily broadcast file since 27 Oct or earlier"
    read = satellite_score.readings("GLONASS", {"COSMOS 2460": 100.0}, {"snapshot": None}, None,
                                    {"COSMOS 2460": ("no data", why, [])})["COSMOS 2460"]
    card = surfaces.calm_tile("COSMOS 2460", "", None, "in step", "idle", scored=read, style="bezel")
    assert "or earlier" in card and 'sat-sentence"' in card and "calm-clamp-2" not in card
    assert "Set aside" not in card and card.count("no source says it is in use") >= 2   # the face, and the opened card's summary


def test_with_the_operating_status_not_read_no_page_says_that_no_source_names_it(monkeypatch):
    whole = _summary(monkeypatch, "GLONASS", [("COSMOS 2514", "R17", True), ("COSMOS 2433", "R25", False)], {}, read=False)
    assert whole["sats"][1]["no_data_says"] == "No data: operating status not read. In no daily broadcast file since 21 Nov"


def test_a_no_data_satellites_health_flag_is_not_called_unread(monkeypatch):
    whole = _summary(monkeypatch, "GLONASS", [("COSMOS 2514", "R17", True), ("COSMOS 2433", "R25", False)],
                     {"COSMOS 2514": "in service"})
    flag = next(check for check in three_measures.tile_checks(whole)["COSMOS 2433"] if check["key"] == "flag")
    assert flag["now"] == "not in the broadcast file" and flag["status"] == "idle"


def test_the_help_says_a_silent_satellite_is_not_healthy_where_it_says_what_healthy_is():
    """It keeps its number, so "in service, 80 or more and in place" alone would call a silent one healthy."""
    from ui import home_settings
    entries = [item for section in home_settings.HOW for item in section[2] if isinstance(item, tuple)]
    means = next(dict(entry[1])["Means"] for entry in entries if entry[0] == "In service, healthy and in place")
    assert "neither silent nor flagged unhealthy" in means


def test_the_opened_card_of_one_with_no_data_gives_no_score_line():
    """It has a health of its own, and its card said "Health alone, 94.3" under a face with no number."""
    read = satellite_score.readings("GPS", {"G1": 94.3}, {"snapshot": None}, None,
                                    {"G1": ("no data", "No data: no source says it is in use", [])})["G1"]
    card = surfaces.calm_tile("G1", "", 94.3, "in step", "ok", scored=read, style="bezel")
    assert read["score"] is None and "Health alone" not in card and "No data: no source says it is in use" in card


@pytest.mark.parametrize("status, green", [("", True), ("silent", False), ("not usable", False)])
def test_the_drift_on_the_card_of_one_that_does_not_work_is_not_green(status, green):
    read = {**satellite_score.readings("NavIC", {"IRNSS-1A": 95.0}, {"snapshot": None}, None)["IRNSS-1A"], "status": status}
    card = surfaces.calm_tile("IRNSS-1A", "", 95.0, "in slot", "ok", scored=read, style="deadband",
                              forecast={"status": "ok", "box": 0.1, "pos": 0.02, "v0": 0.001, "edge_days": 60})
    assert ("sat-db-trail west ok" in card) is green and "sat-db-trail west" in card


def test_a_satellite_judged_by_plane_is_healthy_on_the_number_its_card_prints():
    """79.96 is printed 80.0, in green, and the heat map called it "score 80.0: below 80"."""
    from ui import meo_overview, palette
    row = {"score": 79.96, "slot": "A1", "plane_agrees": True, "slot_at": 10.0, "plane": "A",
           "parts": {"plane": 100, "spacing": 100}, "checks": [("plane", 0.0, 0.2, 0.2, 100), ("spacing", 60.0, 61.0, 1.0, 100)]}
    assert meo_overview.state_of(row)[0] == palette.SLOT_IN
    assert meo_overview.healthy(row) and not meo_overview.healthy({**row, "score": 79.94})
    counts = lambda score: system_summary.in_slot_and_healthy(score, palette.SLOT_IN)   # by longitude slot, the same
    assert counts(79.96) and not counts(79.94) and not counts(None)


def test_every_status_under_homes_bar_opens_the_same_table_a_row_per_constellation():
    """29 Dec: "There is no organization and its hard to say how many satellites across constellations are in each status"."""
    from views import home

    def sat(name, **kw):
        return {"name": name, "state": "in slot", "score": 90.0, "orbit_score": 90.0, "ok": True, "operating_status": "in service", **kw}
    off = {"ok": False, "orbit_score": 50.0}
    wholes = {"NavIC": {"sats": [sat("NVS-01"), sat("IRNSS-1D", operating_status="not usable", ok=False)], "total": 2},
              "GPS": {"sats": [sat("NAVSTAR 51", **off), sat("NAVSTAR 48", **off), sat("NAVSTAR 9", ok=False, broadcast="bad")], "total": 3},
              "Galileo": {"sats": [sat("GSAT0101")], "total": 1}}
    wholes = {name: {**whole, "almanac_line": "", "unknown": 0} for name, whole in wholes.items()}
    def rows(kind):
        html = home._bar_legend(kind, "words", home._bar_buckets(wholes)[0][kind], 0, wholes)
        return [re.sub(r"<[^>]+>", "", row.replace("<small>", " | ")).strip() for row in re.split(r'<span class="tt-item(?: none)?">', html)[1:]]
    said = {kind: rows(kind) for kind in ("ok", "warn", "no")}
    assert all([row.split()[0] for row in each] == ["NavIC", "GPS", "Galileo"] for each in said.values())   # none left out, one order
    assert said["ok"] == ["NavIC 1 of 2", "GPS 0 of 3", "Galileo 1 of 1"]
    assert said["no"] == ["NavIC 1 of 2 | IRNSS-1D", "GPS 0 of 3", "Galileo 0 of 1"]
    assert said["warn"][1] == "GPS 3 of 3 | 2 health under 80: NAVSTAR 48, 51 | 1 flagged unhealthy: NAVSTAR 9"
