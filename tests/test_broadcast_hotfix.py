"""Hotfix checks for real-time broadcast health and Home's constellation wording."""
import gzip
import importlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

from data import broadcast_live, last_good
from ui import palette
from ui import system_summary


FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _home():
    """views/home.py, imported here, inside a test: importing it draws Home (see the last test)."""
    from views import home
    return home


class _Reply:
    def __init__(self, status_code=200, content=b""):
        self.headers = {}
        self.status_code = status_code
        self.content = content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def _fresh_data_module():
    from ui import data as dashboard_data

    dashboard_data = importlib.reload(dashboard_data)
    last_good.clear()
    return dashboard_data


def _almanac(monkeypatch, daily_payload, get):
    """The Almanac's two files: the daily check, and the broadcast health a job reads from BKG, for which `get` answers."""
    monkeypatch.setattr(requests, "get", get)
    now = datetime.now(timezone.utc)
    live = broadcast_live.read(now, (broadcast_live.NOTHING, now))
    monkeypatch.setattr(last_good, "read", lambda name, every: {"orbit_gap": daily_payload}[name])
    monkeypatch.setattr(last_good, "current", lambda name: {"broadcast_live": broadcast_live.as_saved(live)}[name])


def _orbit_gap_from_fixtures(monkeypatch, daily_json, realtime_rinex=None):
    dashboard_data = _fresh_data_module()
    daily_payload = json.loads((FIXTURES / daily_json).read_text(encoding="utf-8"))
    monkeypatch.setattr(dashboard_data, "_today", lambda: date.fromisoformat(daily_payload["day"]) + timedelta(days=1))
    compressed = None if realtime_rinex is None else gzip.compress(
        (FIXTURES / realtime_rinex).read_text(encoding="utf-8").encode("ascii")
    )

    def get(url, timeout, headers=None):
        if "BRDC00WRD_" in url:
            return _Reply(404) if compressed is None else _Reply(200, content=compressed)
        raise AssertionError(url)

    _almanac(monkeypatch, daily_payload, get)
    return dashboard_data, dashboard_data.orbit_gap()


def _summary(monkeypatch, name, gap):
    names = [row["satellite"] for row in gap["satellites"] if (row.get("signal_id") or "").startswith(
        {"GPS": "G", "QZSS": "J", "NavIC": "I", "Galileo": "E"}[name]
    )]
    sats = [{"name": sat, "group": "A", "score": 100.0, "state": palette.SLOT_IN, "ok": True, "parts": {},
             "orbit": True, "station": True, "clock_steady": None, "care": None} for sat in names]
    monkeypatch.setattr(system_summary, "_burn_record", lambda *_: None)
    monkeypatch.setattr(system_summary, "plane_drift", lambda *_: {})
    monkeypatch.setattr(system_summary, "listed_slots", lambda *_: [])
    if name in ("GPS", "Galileo"):
        monkeypatch.setattr(system_summary, "_plane_satellites", lambda result: list(sats))
    else:
        monkeypatch.setattr(system_summary, "_slot_satellites", lambda result: list(sats))
    return system_summary.summary(name, {"rows": [], "history": None, "moving": {}}, gap)


def test_realtime_copy_replaces_broadcast_health_and_marks_source(monkeypatch):
    home = _home()   # first: drawing Home must not meet this test's stubbed network
    dashboard_data, payload = _orbit_gap_from_fixtures(
        monkeypatch, "orbit_gap_14dec_partial.json", "realtime_349.rnx"
    )
    by_signal = {row["signal_id"]: row for row in payload["satellites"] if row.get("signal_id")}
    gps = [row for signal_id, row in by_signal.items() if signal_id.startswith("G")]

    assert len(gps) == 32 and all(row["health"] == 0 and row["health_from"] == "real-time" for row in gps)
    assert by_signal["J08"]["health"] == 55 and by_signal["J08"]["health_from"] == "real-time"
    assert by_signal["E09"]["health"] == 130 and by_signal["E14"]["health"] == 130 and by_signal["E18"]["health"] == 130
    glonass = {signal_id: row for signal_id, row in by_signal.items() if signal_id.startswith("R")}
    # R26's 1 is the bit that means "do not use" (analysis/broadcast_orbit.py _glonass_word). R06, R22 and R23 send a 1
    # that this file alone does not explain: the daily file's word stands for them, and they are never called silent.
    assert (glonass["R26"]["health"], glonass["R26"]["health_from"]) == (1, "real-time")
    assert all(glonass[signal_id]["health_from"] == "daily" and not glonass[signal_id].get("note")
               for signal_id in ("R06", "R22", "R23"))
    assert payload["broadcast_newest"]["G"] and payload["broadcast_source"]["G"] == "BKG real-time copy"
    assert payload["broadcast_newest"]["J"] == "2026-12-15T12:59:42"   # 13:00:00 QZSS time = GPS time, 18 s ahead of UTC

    qzss = _summary(monkeypatch, "QZSS", payload)
    assert "broadcast clock reference time 15 Dec 12:59 UTC" in home._broadcast_line(qzss)


def test_partial_daily_without_realtime_has_no_broadcast_verdict_for_missing_constellations(monkeypatch):
    home = _home()   # first: drawing Home must not meet this test's stubbed network
    dashboard_data, payload = _orbit_gap_from_fixtures(monkeypatch, "orbit_gap_14dec_partial.json")

    assert not {"G", "J", "I"} & set(payload["broadcast_newest"])   # none of them in the early copy

    summaries = {name: _summary(monkeypatch, name, payload) for name in ("GPS", "QZSS", "NavIC")}
    gps = summaries["GPS"]
    assert gps["healthy"] == sum(sat["placed"] for sat in gps["sats"]) and gps["healthy"] > 0
    for name, summary in summaries.items():
        counted = [sat for sat in summary["sats"] if sat["group"] != "set aside"]
        assert counted and all(sat["broadcast"] is None for sat in counted), name
        assert home._broadcast_line(summary) == ""


def test_a_day_with_no_message_from_a_whole_constellation_is_no_data_not_every_satellite_silent(monkeypatch):
    gap = {"day": "2026-12-14", "broadcast_newest": {}, "satellites": [
        {"satellite": name, "signal_id": signal_id, "health": None, "note": "not in the broadcast file"}
        for name, signal_id in (("IRNSS-1B", "I02"), ("IRNSS-1I", "I09"))]}
    counted = _summary(monkeypatch, "NavIC", gap)
    assert [sat["broadcast"] for sat in counted["sats"]] == [None, None]
    assert counted["checked"] == 0 and counted["in_file"] is None


def test_complete_daily_without_realtime_keeps_galileo_count(monkeypatch):
    home = _home()   # first: drawing Home must not meet this test's stubbed network
    dashboard_data, payload = _orbit_gap_from_fixtures(monkeypatch, "orbit_gap_12dec_bkg.json")
    galileo = _summary(monkeypatch, "Galileo", payload)

    assert (galileo["healthy"], galileo["total"]) == (27, 32)
    assert "broadcast clock reference time 12 Dec" in home._broadcast_line(galileo)


def test_just_after_midnight_yesterdays_copy_keeps_satellites_from_reading_silent(monkeypatch):
    """At 00:05 UTC today's real-time copy holds minutes of messages; yesterday's fills the rest, newest record wins."""
    dashboard_data = _fresh_data_module()
    daily_payload = json.loads((FIXTURES / "orbit_gap_14dec_partial.json").read_text(encoding="utf-8"))
    full = (FIXTURES / "realtime_349.rnx").read_text(encoding="utf-8")
    header, body = full.split("END OF HEADER", 1)
    first_gps = body[body.index("\nG"):].split("\n")
    one_record = header + "END OF HEADER" + body[:body.index("\n") + 1] + "\n".join(first_gps[1:9]) + "\n"
    today = datetime.now(timezone.utc).date()
    today_tag = f"{today.year}{today.timetuple().tm_yday:03d}0000"

    def get(url, timeout, headers=None):
        text = one_record if today_tag in url else full
        return _Reply(200, content=gzip.compress(text.encode("ascii")))

    _almanac(monkeypatch, daily_payload, get)
    gps = [row for row in dashboard_data.orbit_gap()["satellites"] if (row.get("signal_id") or "").startswith("G")]
    assert len(gps) == 32 and all(row["health"] == 0 for row in gps)


def test_no_test_module_builds_a_page_when_it_is_imported():
    """A page module (views/*.py) draws its page when imported. Imported at the top of a test module, that happens
    while pytest collects, before conftest's patches: Home then read this machine's Almanac copy and started a live
    read whose answer landed in a later test's memory (17 Dec: one failure in about six full runs). Import pages
    inside the test that needs them."""
    import re

    top_level = [path.name for path in Path(__file__).resolve().parent.glob("test_*.py")
                 if re.search(r"^(from views\b|import views\b)", path.read_text(), re.MULTILINE)]
    assert top_level == []
