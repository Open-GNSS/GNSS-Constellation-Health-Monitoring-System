"""Orbit record ages: source choice, age bands, the tile tags, and the details section."""
import re
from datetime import datetime, timedelta, timezone

import requests

from ui import orbit_age
from ui import data as dashboard_data
from ui import notices
from ui.data import orbit_age_rows


def _words(html):
    """The text of some markup, without its tags."""
    return re.sub(r"<[^>]+>", "", html)

ORBIT_GAP = dashboard_data.orbit_gap   # the real one: tests/conftest.py puts a stand-in in its place for every test

NOW = datetime(2026, 10, 26, 3, 30, tzinfo=timezone.utc)
GAP = {
    "day": "2026-10-25",
    "checked": "2026-10-26T06:00:00Z",
    "satellites": [
        {"satellite": "IRNSS-1B", "signal_id": "I01", "record_epoch": "2026-10-25T00:00:00Z",
         "typical_km": 3.2, "largest_km": 41.0, "mostly": "ahead on its path", "note": ""},
    ],
}


def epoch(days):
    return (NOW - timedelta(days=days)).isoformat()


def notices_for(monkeypatch, rows, gap):
    """The notices `orbit_age.show` posts for one page run, with drawing side effects stood in."""
    posted = []
    monkeypatch.setattr(notices, "post", lambda text, status: posted.append((text, status)))
    monkeypatch.setattr(orbit_age.surfaces, "show", lambda html: None)
    monkeypatch.setattr(orbit_age.reveal, "section", lambda *args, **kwargs: None)
    monkeypatch.setattr(orbit_age.dashboard_data, "orbit_ages", lambda constellation, result: rows)
    monkeypatch.setattr(orbit_age.dashboard_data, "orbit_gap", lambda: gap)
    monkeypatch.setattr(orbit_age.dashboard_data, "own_note", lambda: "ok")
    orbit_age.show("NavIC", None)
    return posted


def test_newest_row_wins_and_source_is_celestrak_spacetrack_or_history():
    rows = orbit_age_rows(
        [("A", 1), ("B", 2), ("C", 3), ("D", 4)],
        history_rows_by_satellite={
            "A": [{"EPOCH": epoch(2.5), "COMMENT": "GENERATED VIA SPACE-TRACK.ORG API"}],
            "C": [{"EPOCH": epoch(1.5), "COMMENT": "GENERATED VIA SPACE-TRACK.ORG API"}],
        },
        celestrak_rows={1: [{"EPOCH": epoch(1.0)}], 2: [{"EPOCH": epoch(2.5)}]},
        spacetrack_rows={2: [{"EPOCH": epoch(0.5)}]},
        now=NOW,
    )
    named = {row["satellite"]: row for row in rows}

    assert named["A"]["source"] == "CelesTrak"
    assert named["B"]["source"] == "Space-Track"
    assert named["C"]["source"] == "Space-Track history"
    assert named["D"]["source"] == ""
    assert named["D"]["epoch"] is None and named["D"]["age_days"] is None and named["D"]["status"] == "idle"


def test_statuses_are_ok_warn_bad_at_1_9_2_0_3_0_days_and_oldest_first():
    rows = orbit_age_rows(
        [("OK", 11), ("Warn", 12), ("Bad", 13), ("None", 14)],
        history_rows_by_satellite={},
        celestrak_rows={
            11: [{"EPOCH": epoch(1.9)}],
            12: [{"EPOCH": epoch(2.0)}],
            13: [{"EPOCH": epoch(3.0)}],
        },
        spacetrack_rows={},
        now=NOW,
    )
    by_name = {row["satellite"]: row for row in rows}

    assert by_name["OK"]["status"] == "ok"
    assert by_name["Warn"]["status"] == "warn"
    assert by_name["Bad"]["status"] == "bad"
    assert by_name["None"]["status"] == "idle"
    assert [row["satellite"] for row in rows] == ["Bad", "Warn", "OK", "None"]


def test_tag_says_its_age_source_and_limits_and_is_coloured_by_status():
    rows = [
        {"satellite": "IRNSS-1B", "epoch": datetime(2026, 10, 25, 9, 12, tzinfo=timezone.utc),
         "source": "CelesTrak", "age_days": 1.4, "status": "ok"},
        {"satellite": "IRNSS-1C", "epoch": datetime(2026, 10, 23, 9, 12, tzinfo=timezone.utc),
         "source": "Space-Track", "age_days": 3.1, "status": "bad"},
        {"satellite": "IRNSS-1D", "epoch": None, "source": "", "age_days": None, "status": "idle"},
    ]

    ok = orbit_age.tag(rows[0])
    bad = orbit_age.tag(rows[1])
    idle = orbit_age.tag(rows[2])

    assert 'class="chip ok">orbit 1.4 days old' in ok
    assert "Epoch 25 Oct 09:12 UTCRecord source CelesTrak" in _words(ok)   # CelesTrak is a link to it
    assert '<a class="tt-src" href="https://celestrak.org/"' in ok
    assert "alert at 2 days, stale at 3" in ok
    assert "off by" not in ok

    assert 'class="chip bad">orbit 3.1 days old' in bad
    assert "Epoch 23 Oct 09:12 UTCRecord source Space-Track" in _words(bad)
    assert "alert at 2 days, stale at 3" in bad

    assert 'class="chip idle">no orbit record' in idle
    assert "No orbit record" in idle


def test_tag_and_table_add_the_broadcast_gap_when_one_is_published():
    rows = [
        {"satellite": "IRNSS-1B", "epoch": datetime(2026, 10, 25, 9, 12, tzinfo=timezone.utc),
         "source": "CelesTrak", "age_days": 1.4, "status": "ok"},
        {"satellite": "IRNSS-1C", "epoch": datetime(2026, 10, 23, 9, 12, tzinfo=timezone.utc),
         "source": "Space-Track", "age_days": 3.1, "status": "bad"},
    ]

    html = orbit_age.tag(rows[0], gap=(3.2, "25 Oct"))
    summary, body, stale_notice = orbit_age.section_markup(rows, gap=GAP)

    assert ("Epoch 25 Oct 09:12 UTCRecord source CelesTrakFrom its broadcast ephemeris 3.2 km apart on 25 Oct"
            "Limits alert at 2 days, stale at 3") in _words(html)
    assert "broadcast ephemeris of 25 Oct" in summary
    assert "Position difference" in body
    assert 'class="num idle">3.2 km</b><span class="nt">25 Oct</span>' in body
    assert 'class="idle">–</b>' in body
    assert stale_notice == "Stale orbit records: IRNSS-1C since 23 Oct 09:12 UTC."


def test_section_markup_says_counts_space_track_note_and_stale_since_when():
    rows = [
        {"satellite": "IRNSS-1B", "epoch": datetime(2026, 10, 25, 9, 12, tzinfo=timezone.utc),
         "source": "CelesTrak", "age_days": 1.4, "status": "ok"},
        {"satellite": "IRNSS-1C", "epoch": datetime(2026, 10, 23, 9, 12, tzinfo=timezone.utc),
         "source": "Space-Track", "age_days": 3.1, "status": "bad"},
        {"satellite": "IRNSS-1D", "epoch": None, "source": "", "age_days": None, "status": "idle"},
    ]

    summary, body, stale_notice = orbit_age.section_markup(rows, spacetrack_note="busy")

    assert summary == ("3 satellites · broadcast ephemeris not available · 1 orbit record under 2 days old · "
                       "1 orbit record 2 days old or more · 1 satellite with no orbit record · Space-Track: busy")
    # with every record fresh, neither count is said at all
    assert orbit_age.section_markup(rows[:1])[0] == ("1 satellite · broadcast ephemeris not available · "
                                                     "1 orbit record under 2 days old")
    assert "Satellite" in body and "Orbit record epoch (UTC)" in body and "Record age" in body and "Record source" in body
    assert "Position difference" in body
    assert 'class="num bad"' in body and "3.1 days" in body
    assert stale_notice == "Stale orbit records: IRNSS-1C since 23 Oct 09:12 UTC."


def test_orbit_gap_reads_the_published_json_and_falls_back_to_empty(monkeypatch):
    dashboard_data._published_gap.clear()

    class Reply:
        headers, status_code = {}, 200

        status_code = 200

        def json(self):
            return GAP

        @property
        def content(self):
            return b""

        def raise_for_status(self):
            pass

    monkeypatch.setattr(dashboard_data.requests, "get", lambda url, timeout, headers=None: Reply())
    payload = ORBIT_GAP()
    assert payload["day"] == GAP["day"] and payload["checked"] == GAP["checked"]
    assert all(row["health_from"] == "daily" for row in payload["satellites"])
    assert "broadcast_newest" in payload

    dashboard_data._published_gap.clear()
    monkeypatch.setattr(dashboard_data.requests, "get",
                        lambda url, timeout, headers=None: (_ for _ in ()).throw(requests.Timeout("down")))
    assert ORBIT_GAP() == {}


def test_a_gap_that_is_not_a_number_is_left_out_not_a_crash():
    gap = {"day": "2026-10-24", "satellites": [{"satellite": "IRNSS-1B", "typical_km": "9"},
                                               {"satellite": "QZS-2", "typical_km": 3.2}]}
    rows = [{"satellite": "IRNSS-1B", "epoch": None, "source": "", "age_days": None, "status": "idle"},
            {"satellite": "QZS-2", "epoch": None, "source": "", "age_days": None, "status": "idle"}]

    _, body, _ = orbit_age.section_markup(rows, gap=gap)

    assert "3.2 km" in body
    assert "9 km" not in body


def test_a_fitted_record_stands_in_only_when_every_other_record_is_old_enough():
    fitted = {1: ({"EPOCH": epoch(0.5)}, 0.1)}
    rows = orbit_age_rows([("A", 1)], {}, {1: [{"EPOCH": epoch(3.0)}]}, {}, NOW, fitted_rows=fitted)
    assert rows[0]["source"] == "fitted to broadcast" and rows[0]["fit_km"] == 0.1

    rows = orbit_age_rows([("A", 1)], {}, {1: [{"EPOCH": epoch(1.5)}]}, {}, NOW, fitted_rows=fitted)
    assert rows[0]["source"] == "CelesTrak" and rows[0]["fit_km"] is None


def test_a_fitted_record_that_is_older_than_the_newest_other_record_is_not_used():
    rows = orbit_age_rows([("A", 1)], {}, {1: [{"EPOCH": epoch(3.0)}]}, {}, NOW,
                          fitted_rows={1: ({"EPOCH": epoch(4.0)}, 0.1)})
    assert rows[0]["source"] == "CelesTrak"


def test_a_fitted_record_is_used_when_there_is_no_other_record():
    rows = orbit_age_rows([("A", 1)], {}, {}, {}, NOW, fitted_rows={1: ({"EPOCH": epoch(0.5)}, 0.2)})
    assert rows[0]["source"] == "fitted to broadcast" and rows[0]["fit_km"] == 0.2


def test_a_fitted_row_card_and_table_say_fit_and_leave_out_the_published_gap():
    row = {"satellite": "IRNSS-1B", "epoch": datetime(2026, 10, 24, 23, 45, tzinfo=timezone.utc),
           "source": "fitted to broadcast", "age_days": 1.2, "status": "ok", "fit_km": 0.12}

    html = orbit_age.tag(row)
    _, body, _ = orbit_age.section_markup([row], gap=GAP)

    assert "Epoch 24 Oct 23:45 UTCRecord source fitted to the broadcast ephemeris (within 0.1 km)" in _words(html)
    assert "off by" not in html
    assert '<span class="nt">fit</span>' in body
    assert "3.2 km" not in body


def test_a_fitted_row_card_says_how_far_its_records_were_measured_off_once_aged(monkeypatch):
    monkeypatch.setattr(dashboard_data, "fit_accuracy", lambda: {"satellites": [
        {"satellite": "IRNSS-1B", "ages": {"1": {"median_km": 1.23}, "3": {"median_km": 2.96}}},
        {"satellite": "IRNSS-1C", "ages": {"1": {"median_km": 9.9}}}]})
    row = {"satellite": "IRNSS-1B", "epoch": datetime(2026, 12, 20, 23, 45, tzinfo=timezone.utc),
           "source": "fitted to broadcast", "age_days": 1.2, "status": "ok", "fit_km": 1.1}

    html = orbit_age.tag(row)

    assert "Measured once aged typically 1.2 km off a day on, 3.0 km three days on, fit_accuracy.json" in _words(html)
    assert 'class="tt-src"' in html and "orbit-checks/fit_accuracy.json" in html   # the source, a dotted link
    assert "Measured once aged" not in _words(orbit_age.tag({**row, "source": "CelesTrak"}))


BROADCAST_GAP = {
    **GAP,
    "satellites": [
        {**GAP["satellites"][0], "health": 0, "accuracy_m": 2.0},
        {"satellite": "IRNSS-1C", "signal_id": "I03", "record_epoch": None, "typical_km": None, "largest_km": None,
         "mostly": "", "note": "", "health": 130, "accuracy_m": 3.12},
        {"satellite": "IRNSS-1D", "signal_id": "I04", "record_epoch": None, "typical_km": None, "largest_km": None,
         "mostly": "", "note": "not in the day's broadcast file", "health": None, "accuracy_m": None,
         "silent": True},
    ],
    "leap_seconds": 18,
    "time_corrections": {"GPUT": -1.86, "GAGP": -0.32, "IRUT": 5.0},
}
BROADCAST_ROWS = [
    {"satellite": "IRNSS-1B", "epoch": datetime(2026, 10, 25, 9, 12, tzinfo=timezone.utc),
     "source": "CelesTrak", "age_days": 1.4, "status": "ok"},
    {"satellite": "IRNSS-1C", "epoch": None, "source": "", "age_days": None, "status": "idle"},
    {"satellite": "IRNSS-1D", "epoch": None, "source": "", "age_days": None, "status": "idle"},
]


def test_broadcast_health_accuracy_and_system_times_show_and_unhealthy_satellites_are_named(monkeypatch):
    _, body, _ = orbit_age.section_markup(BROADCAST_ROWS, gap=BROADCAST_GAP)
    posted = notices_for(monkeypatch, BROADCAST_ROWS, BROADCAST_GAP)
    irnss_1c = next(row for row in BROADCAST_GAP["satellites"] if row["satellite"] == "IRNSS-1C")

    assert "Broadcast health" in body and "Broadcast accuracy" in body
    assert "healthy</b>" in body and "unhealthy (code 130)" in body and "no navigation message" in body
    assert "2.0 m" in body and "3.1 m" in body
    assert "System times from the IGS daily broadcast file: GPS−UTC -1.86 ns · Galileo−GPS -0.32 ns · 18 leap seconds" in body
    assert (
        "Broadcasting unhealthy: IRNSS-1C (I03). From the IGS broadcast file of 25 Oct; "
        "work in progress, not yet part of the score.", "warn") in posted
    assert ("No navigation message: IRNSS-1D (I04).", "warn") in posted
    assert "Broadcast health unhealthy (code 130)Broadcast accuracy 3.1 m" in _words(orbit_age.tag(
        BROADCAST_ROWS[1], status=irnss_1c))


def test_an_old_payload_without_broadcast_fields_still_renders_without_notices_or_system_times(monkeypatch):
    _, body, _ = orbit_age.section_markup(BROADCAST_ROWS, gap=GAP)
    posted = notices_for(monkeypatch, BROADCAST_ROWS, GAP)

    assert "System times" not in body and "unhealthy" not in body
    assert posted == []


def test_official_status_links_only_where_there_is_one():
    from ui import official_status

    assert 'href="https://www.gsc-europa.eu/system-service-status/constellation-information"' in official_status.line("Galileo")
    assert 'target="_blank"' in official_status.line("NavIC")
    assert official_status.line("GLONASS") == "" and official_status.line("BeiDou-3") == ""


def test_qzss_broadcast_health_is_read_bit_by_bit_per_signal():
    for code, words, colour in [
        (1, "healthy (sends L1C/A)", "ok"),
        (16, "healthy (sends L1C/B)", "ok"),
        (5, "L5 off (code 5)", "warn"),
        (17, "L1C/A, L1C/B off (code 17)", "warn"),
        (55, "unhealthy (code 55): only L2C usable", "bad"),
        (63, "unhealthy (code 63): no signal usable", "bad"),
        (33, "unhealthy (code 33): only L2C, L5, L1C usable", "bad"),   # L1 off: neither L1C/A nor L1C/B usable
        (62, "unhealthy (code 62): no signal usable", "bad"),
    ]:
        status = {"satellite": "QZS-3", "signal_id": "J07", "health": code, "accuracy_m": 2.0, "note": ""}
        assert orbit_age.health_words(status) == (words, colour)

    galileo = {"satellite": "GSAT0202", "signal_id": "E14", "health": 130, "accuracy_m": 3.12, "note": ""}
    assert orbit_age.health_words(galileo) == ("unhealthy (code 130)", "bad")


def test_a_qzss_satellite_with_no_usable_signal_is_in_the_unhealthy_notice(monkeypatch):
    qzss = {"satellite": "QZS-3", "signal_id": "J07", "health": 55, "accuracy_m": 2.0, "note": ""}
    gap = {**GAP, "satellites": [qzss]}
    rows = [{"satellite": "QZS-3", "epoch": None, "source": "", "age_days": None, "status": "idle"}]

    _, body, _ = orbit_age.section_markup(rows, gap=gap)
    assert "unhealthy (code 55): only L2C usable" in body
    assert (
        "Broadcasting unhealthy: QZS-3 (J07). From the IGS broadcast file of 25 Oct; "
        "work in progress, not yet part of the score.", "warn") in notices_for(monkeypatch, rows, gap)
