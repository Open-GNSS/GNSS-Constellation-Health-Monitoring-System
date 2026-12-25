"""GPS operator status from NAVCEN: the operational advisory and its NANUs, read from saved copies only."""

import hashlib
import json
from pathlib import Path

import pytest

from almanac import decider, nanu, settings, status
from scripts import almanac_status as script

SAVED = Path(__file__).parent / "fixtures" / "navcen"


def _raw(name):
    return (SAVED / name).read_bytes()


def _nanus(*numbers):
    return {number: nanu.parse_nanu(_raw(f"{number}.nnu"), number) for number in numbers}


def _rows(oa, numbers, now, current=None):
    advisory = nanu.parse_advisory(_raw(oa))
    current_notice = nanu.parse_nanu(_raw(f"{current}.nnu")) if current else None
    return {row["svn"]: row for row in nanu.statuses(advisory, _nanus(*numbers), current_notice, now)}


# ------------------------------------------------------------------ reading the files


def test_advisory_of_20_dec_lists_no_nanu_in_force():
    advisory = nanu.parse_advisory(_raw("current_opsadvisory.oa1"))
    assert advisory == {"number": "354", "date": "2026-12-20", "nanus": []}


def test_advisory_lists_forecasts_and_advisories_with_prn_and_type():
    advisory = nanu.parse_advisory(_raw("oa-330.oa1"))
    assert advisory["date"] == "2026-11-26"
    assert advisory["nanus"] == [{"number": "2026105", "prn": "06", "type": "FCSTDV"},
                                 {"number": "2026104", "prn": "21", "type": "UNUSABLE"}]


@pytest.mark.parametrize("change", [
    lambda text: text.replace("GPS OPERATIONAL ADVISORY", "GPS ADVISORY"),
    lambda text: text.replace("SUBJ: GPS STATUS      26 NOV 2026", "SUBJ: GPS STATUS"),
    lambda text: text.replace("FCSTDV       337", "FCSTXX       337"),      # an unknown NANU type
    lambda text: text.replace("2026105       251657Z", "2026105 garbled"),   # a line in A or B we cannot read
])
def test_a_changed_advisory_is_refused(change):
    with pytest.raises(ValueError):
        nanu.parse_advisory(change(_raw("oa-330.oa1").decode()).encode())


def test_nanu_fields_by_label():
    notice = nanu.parse_nanu(_raw("2026105.nnu"), "2026105")
    assert {key: notice[key] for key in ("number", "type", "dtg", "reference", "svn", "prn", "start", "stop")} == {
        "number": "2026105", "type": "FCSTDV", "dtg": "2026-11-25T16:57:00Z", "reference": None, "svn": "G067",
        "prn": "06", "start": "2026-12-03T16:00:00Z", "stop": "2026-12-04T04:00:00Z"}
    assert notice["subject"] == "SVN67 (PRN06) FORECAST OUTAGE JDAY 337/1600 - JDAY 338/0400"
    assert notice["sha256"] == hashlib.sha256(_raw("2026105.nnu")).hexdigest()


def test_open_decom_and_general_nanus():
    open_ = nanu.parse_nanu(_raw("2026103.nnu"), "2026103")
    assert (open_["type"], open_["start"], open_["stop"]) == ("UNUSUFN", "2026-11-22T09:37:00Z", None)
    decom = nanu.parse_nanu(_raw("2026006.nnu"), "2026006")
    assert (decom["svn"], decom["start"], decom["decom"]) == ("G051", "2026-01-08T18:04:00Z", "2026-01-08T22:00:00Z")
    general = nanu.parse_nanu(_raw("2026079.nnu"), "2026079")
    assert (general["type"], general["svn"]) == ("GENERAL", None)


def test_a_file_that_is_not_the_nanu_asked_for_is_refused():
    with pytest.raises(ValueError):
        nanu.parse_nanu(_raw("2026104.nnu"), "2026105")


# ------------------------------------------------------------------ what the NANUs in force say now


def test_21_dec_nothing_in_force_so_nanus_say_nothing():
    # OA 354 of 20 Dec lists no forecast or advisory; the newest NANU (2026106, 4 Dec) is older than the OA.
    assert _rows("current_opsadvisory.oa1", [], "2026-12-21T06:00:00Z", current="2026106") == {}


def test_a_forecast_outage_ahead_marks_nothing_today():
    assert _rows("oa-337.oa1", ["2026105"], "2026-12-03T10:00:00Z") == {}


def test_a_forecast_outage_under_way_is_not_usable_from_its_start():
    row = _rows("oa-337.oa1", ["2026105"], "2026-12-03T18:00:00Z")["G067"]
    assert (row["value"], row["valid_from"], row["number"]) == ("not usable", "2026-12-03T16:00:00Z", "2026105")


def test_a_forecast_window_ended_without_a_summary_says_nothing():
    assert _rows("oa-337.oa1", ["2026105"], "2026-12-04T05:00:00Z") == {}


def test_the_summary_supersedes_the_forecast_and_dates_in_service_from_its_stop():
    # OA 338 lists only the summary; the forecast it references would be dropped even if still listed.
    row = _rows("oa-338.oa1", ["2026106"], "2026-12-04T06:00:00Z")["G067"]
    assert (row["value"], row["valid_from"], row["number"]) == ("in service", "2026-12-04T01:59:00Z", "2026106")
    advisory = nanu.parse_advisory(_raw("oa-337.oa1"))
    advisory["nanus"].append({"number": "2026106", "prn": "06", "type": "FCSTSUMM"})
    rows = nanu.statuses(advisory, _nanus("2026105", "2026106"), None, "2026-12-04T03:00:00Z")
    assert [(row["number"], row["value"]) for row in rows] == [("2026106", "in service")]


def test_the_newest_nanu_fills_the_advisorys_one_day_lag():
    # OA 326 was issued before UNUSUFN 2026103 (22 Nov 09:37Z): only current_nanu.nnu carries it that day.
    row = _rows("oa-326.oa1", [], "2026-11-22T12:00:00Z", current="2026103")["G081"]
    assert (row["value"], row["valid_from"], row["number"]) == ("not usable", "2026-11-22T09:37:00Z", "2026103")


def test_an_outage_closed_by_a_later_nanu_is_in_service_from_its_stop():
    # OA 327 lists UNUSUFN 2026103 and the UNUSABLE 2026104 that references (closes) it.
    row = _rows("oa-327.oa1", ["2026103", "2026104"], "2026-11-23T06:00:00Z")["G081"]
    assert (row["value"], row["valid_from"], row["number"]) == ("in service", "2026-11-22T13:04:00Z", "2026104")


def test_closed_outage_with_a_forecast_ahead_for_another_satellite():
    rows = _rows("oa-330.oa1", ["2026104", "2026105"], "2026-11-26T06:00:00Z")
    assert set(rows) == {"G081"}
    assert (rows["G081"]["value"], rows["G081"]["valid_from"]) == ("in service", "2026-11-22T13:04:00Z")


def _synthetic(numbers, now):
    """An advisory listing these real NANUs (each with its own PRN and type), read at now."""
    notices = _nanus(*numbers)
    advisory = {"number": "000", "date": now[:10],
                "nanus": [{"number": n, "prn": notices[n]["prn"], "type": notices[n]["type"]} for n in numbers]}
    return {row["svn"]: row for row in nanu.statuses(advisory, notices, None, now)}


def test_a_cancelled_forecast_says_nothing():
    # FCSTUUFN 2025004 (SVN45 from 23 Jan 2025 19:00) cancelled by FCSTCANC 2025007.
    assert _synthetic(["2025004"], "2025-01-23T20:00:00Z")["G045"]["value"] == "not usable"
    assert _synthetic(["2025004", "2025007"], "2025-01-23T20:00:00Z") == {}


def test_usable_initially_extended_forecast_and_decommissioning():
    assert _synthetic(["2025005"], "2025-01-23T00:00:00Z")["G080"]["value"] == "in service"
    assert _synthetic(["2025005"], "2025-01-22T17:00:00Z") == {}   # before its start
    extended = _synthetic(["2026053"], "2026-07-12T00:00:00Z")["G069"]
    assert (extended["value"], extended["valid_from"]) == ("not usable", "2026-07-09T18:00:00Z")
    assert _synthetic(["2026006"], "2026-01-08T20:00:00Z")["G051"]["value"] == "not usable"
    retired = _synthetic(["2026006"], "2026-01-09T00:00:00Z")["G051"]
    assert (retired["value"], retired["valid_from"]) == ("retired", "2026-01-08T22:00:00Z")


def test_a_launch_says_nothing():
    assert _synthetic(["2026039"], "2026-05-01T00:00:00Z") == {}


def test_the_svn_comes_from_the_nanu_never_from_the_prn():
    # PRN 21 was SVN45 in Jan 2025 and is SVN81 in Nov 2026: each NANU names its own satellite.
    assert set(_synthetic(["2025004"], "2025-01-23T20:00:00Z")) == {"G045"}
    assert set(_rows("oa-326.oa1", [], "2026-11-22T12:00:00Z", current="2026103")) == {"G081"}


def test_a_nanu_whose_prn_or_type_differs_from_the_advisory_is_refused():
    advisory = nanu.parse_advisory(_raw("oa-337.oa1"))
    advisory["nanus"][0]["prn"] = "07"
    with pytest.raises(ValueError):
        nanu.statuses(advisory, _nanus("2026105"), None, "2026-12-03T18:00:00Z")


@pytest.mark.parametrize("read_at, stale", [("2026-12-22T22:00:00Z", False), ("2026-12-23T06:00:00Z", True)])
def test_an_advisory_more_than_two_days_old_stops_deciding(read_at, stale):
    assert nanu.stale(nanu.parse_advisory(_raw("current_opsadvisory.oa1")), read_at) is stale


# ------------------------------------------------------------------ assertions, decider and the card's notice


AT = "2026-12-03T18:00:00Z"


def _status_inputs(nanu_input, health=0):
    return {"dashboard_rows": [{"svn": "G067", "dashboard_name": "NAVSTAR 70"},
                               {"svn": "G081", "dashboard_name": "NAVSTAR 84"}],
            "left_out_rows": [], "satellites_rows": [], "catalogue_rows": [], "registry_commit_time": AT, "observed_at": AT,
            "commissioning": {},
            "orbit_gap_bytes": json.dumps({"day": "2026-12-02", "satellites": [
                {"satellite": "NAVSTAR 70", "health": health}, {"satellite": "NAVSTAR 84", "health": 0}]}).encode(),
            "nanu": nanu_input}


def _nanu_input(oa="oa-337.oa1", numbers=("2026105",), now=AT):
    advisory = nanu.parse_advisory(_raw(oa))
    return {"read_at": now, "advisory": advisory,
            "rows": nanu.statuses(advisory, _nanus(*numbers), None, now)}


def test_assertion_names_the_nanu_and_hashes_its_file():
    rows = [row for row in status.assertions(_status_inputs(_nanu_input())) if row["source"] == settings.NANU_SOURCE]
    assert len(rows) == 1
    row = rows[0]
    assert (row["entity"], row["kind"], row["value"], row["valid_from"], row["observed_at"], row["basis"]) == (
        "G067", settings.STATUS_KIND, "not usable", "2026-12-03T16:00:00Z", AT, "reported")
    assert row["evidence_sha256"] == hashlib.sha256(_raw("2026105.nnu")).hexdigest()
    for words in ("OA 337 of 2026-12-03", "svn=G067", "prn=06", "nanu=2026105", "nanu_type=FCSTDV",
                  "nanu_start=2026-12-03T16:00:00Z", "nanu_stop=2026-12-04T04:00:00Z",
                  "nanu_page=https://www.navcen.uscg.gov/sites/default/files/gps/nanu/2026/2026105.nnu"):
        assert words in row["evidence"]


def test_untracked_satellites_get_no_assertion():
    data = _status_inputs(_nanu_input(oa="oa-326.oa1", numbers=()))
    data["nanu"]["rows"] = nanu.statuses(nanu.parse_advisory(_raw("oa-326.oa1")), {},
                                         nanu.parse_nanu(_raw("2026103.nnu")), "2026-11-22T12:00:00Z")
    data["dashboard_rows"] = [{"svn": "G067", "dashboard_name": "NAVSTAR 70"}]
    assert not [row for row in status.assertions(data) if row["source"] == settings.NANU_SOURCE]


def _decide(data):
    rows = status.assertions(data)
    context = {**settings.RULE_TABLES, "sources": settings.SOURCES, "rule_version": settings.RULE_VERSION,
               "tracked": [row["svn"] for row in data["dashboard_rows"]], "observed_at": AT}
    indexed = [{**row, "id": index} for index, row in enumerate(rows, 1)]
    return {(row["entity"], row["kind"]): row for row in decider.decide(indexed, {}, context)}, indexed


def test_the_nanu_outranks_the_broadcast_flag_and_the_trace_keeps_what_it_beat():
    decisions, indexed = _decide(_status_inputs(_nanu_input(), health=0))   # broadcast says healthy
    decision = decisions[("G067", settings.STATUS_KIND)]
    assert (decision["value"], decision["rule"], decision["rule_version"]) == (
        "not usable", "rule_2_operator_status", settings.RULE_VERSION)
    by_id = {row["id"]: row for row in indexed}
    roles = {by_id[inp["assertion"]]["source"]: inp for inp in decision["inputs"]}
    assert roles[settings.NANU_SOURCE]["role"] == "won"
    assert "Navigation Center" in roles[settings.NANU_SOURCE]["why"]
    assert roles[settings.BROADCAST_SOURCE]["role"] == "beat"
    assert roles[settings.BROADCAST_SOURCE]["why"].startswith("Outranked by rule_2_operator_status")
    # with no NANU in force the broadcast flag still decides
    assert decisions[("G081", settings.STATUS_KIND)]["rule"] == "rule_3_broadcast_health"


def test_a_stale_or_missing_nanu_input_leaves_the_broadcast_flag_deciding():
    for nanu_input in (None, {"read_at": AT, "advisory": {"number": "330", "date": "2026-11-26"}, "rows": []}):
        decisions, _ = _decide(_status_inputs(nanu_input))
        assert decisions[("G067", settings.STATUS_KIND)]["rule"] == "rule_3_broadcast_health"


def test_the_card_reads_the_notice_back_from_the_decisions_evidence():
    row = [r for r in status.assertions(_status_inputs(_nanu_input())) if r["source"] == settings.NANU_SOURCE][0]
    notice = nanu.card_notice(row["evidence"])
    assert notice == {"number": "NANU 2026105", "type": "FCSTDV", "detail": "FCSTDV · Forecast outage",
                      "start": "2026-12-03T16:00:00Z", "end": "2026-12-04T04:00:00Z",
                      "address": "https://www.navcen.uscg.gov/sites/default/files/gps/nanu/2026/2026105.nnu"}
    assert nanu.card_notice("orbit_gap.json: day=2026-12-16; satellite=NAVSTAR 48") is None
    assert nanu.card_notice(None) is None


# ------------------------------------------------------------------ the job reads the saved copy, never navcen


def test_read_nanu_from_a_saved_folder():
    got = script.read_nanu(directory=SAVED)
    assert got["advisory"]["number"] == "354" and got["rows"] == []


def test_read_nanu_fetches_the_advisory_current_and_each_nanu_in_force():
    calls = []
    files = {settings.NANU_ADVISORY_URL: _raw("oa-337.oa1"), settings.NANU_CURRENT_URL: _raw("2026105.nnu"),
             settings.NANU_TEXT_URL.format(year="2026", number="2026105"): _raw("2026105.nnu")}

    def get(url, timeout=None, headers=None):
        calls.append(url)
        return type("R", (), {"raise_for_status": lambda self: None, "content": files[url]})()

    got = script.read_nanu(get=get, now=lambda: AT)
    assert calls == [settings.NANU_ADVISORY_URL, settings.NANU_CURRENT_URL,
                     settings.NANU_TEXT_URL.format(year="2026", number="2026105")]
    assert [(row["svn"], row["value"]) for row in got["rows"]] == [("G067", "not usable")]


def test_a_stale_advisory_reads_but_states_nothing(capsys):
    files = {settings.NANU_ADVISORY_URL: _raw("oa-337.oa1"), settings.NANU_CURRENT_URL: _raw("2026106.nnu")}
    get = lambda url, timeout=None, headers=None: type("R", (), {"raise_for_status": lambda self: None,
                                                                  "content": files[url]})()
    got = script.read_nanu(get=get, now=lambda: "2026-12-21T06:00:00Z")
    assert got["rows"] == []
    assert "stale" in capsys.readouterr().err


def test_an_unreadable_advisory_stops_the_build():
    def get(url, timeout=None, headers=None):
        return type("R", (), {"raise_for_status": lambda self: None, "content": b"<html>maintenance</html>"})()

    with pytest.raises(script.SourceReadError):
        script.read_nanu(get=get, now=lambda: AT)


def test_a_newer_nanu_with_the_same_word_renews_the_decision_so_the_card_quotes_it():
    """Grok review, round 1: UNUSUFN 2026103 then UNUSABLE 2026104 (still inside its window) both say not usable from
    09:37; the decision must move to 2026104, or the card and trace keep quoting the superseded notice."""
    def run(oa, numbers, current, now, previous):
        advisory = nanu.parse_advisory(_raw(oa))
        rows = nanu.statuses(advisory, _nanus(*numbers), nanu.parse_nanu(_raw(f"{current}.nnu")), now)
        data = _status_inputs({"read_at": now, "advisory": advisory, "rows": rows})
        assertions = [{**row, "id": index} for index, row in enumerate(status.assertions(data), 1)]
        context = {**settings.RULE_TABLES, "sources": settings.SOURCES, "rule_version": settings.RULE_VERSION,
                   "tracked": ["G067", "G081"], "observed_at": now}
        by_id = {row["id"]: row for row in assertions}
        out = {}
        for decision in decider.decide(assertions, {settings.STATUS_KIND: previous}, context):
            if decision["kind"] == settings.STATUS_KIND:
                won = [by_id[i["assertion"]] for i in decision["inputs"] if i["role"] == "won"]
                out[decision["entity"]] = {**decision, "id": 1, "evidence": won[0]["evidence"] if won else None}
        return out

    first = run("oa-326.oa1", [], "2026103", "2026-11-22T12:00:00Z", {})
    assert "nanu=2026103" in first["G081"]["evidence"]
    again = run("oa-326.oa1", [], "2026103", "2026-11-22T20:00:00Z", first)   # the same notice read later
    assert "G081" not in again
    newer = run("oa-327.oa1", ["2026103", "2026104"], "2026104", "2026-11-22T12:30:00Z", first)
    assert newer["G081"]["value"] == "not usable" and "nanu=2026104" in newer["G081"]["evidence"]
    assert newer["G081"]["supersedes"] == 1


def test_an_outage_line_without_a_prn_is_refused_and_a_general_one_skipped():
    """DeepSeek review: a 2A/2B line that names no satellite must not drop an outage silently."""
    text = _raw("oa-337.oa1").decode()
    with pytest.raises(ValueError):
        nanu.parse_advisory(text.replace("251657Z NOV 2026    06   FCSTDV", "251657Z NOV 2026         FCSTDV").encode())
    general = text.replace("B. ADVISORIES:", "B. ADVISORIES:\r\n2026079       291526Z SEP 2026         GENERAL      /-/")
    assert general != text
    assert [line["number"] for line in nanu.parse_advisory(general.encode())["nanus"]] == ["2026105"]
