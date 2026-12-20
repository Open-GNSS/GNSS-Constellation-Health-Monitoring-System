"""scripts/uere_map.py: what the job refuses to write."""
import pytest

from scripts import uere_map


def test_no_broadcast_accuracy_rows_stops_the_job():
    # Grok review: an unreadable orbit-gap file gave {} and every satellite silently took the assumed figure
    with pytest.raises(SystemExit):
        uere_map._accuracy_dict({})
    assert uere_map._accuracy_dict({"satellites": [{"satellite": "NAVSTAR 64", "signal_id": "G05",
                                                    "accuracy_m": 2.0}]}) == {"NAVSTAR 64": ("G05", 2.0)}


def test_a_broken_first_map_falls_back_to_the_next_source(monkeypatch):
    import gzip
    from datetime import date
    from pathlib import Path
    good = gzip.compress((Path(__file__).parent / "fixtures" / "ionex_esa_rapid_2026351_india.inx").read_bytes())
    replies = iter([good[:-4], good])   # CODE cut short, then ESA whole

    class Reply:
        status_code = 200

        def __init__(self, content):
            self.content = content

        def raise_for_status(self):
            pass

    monkeypatch.setattr(uere_map.requests, "get", lambda *a, **k: Reply(next(replies)))
    gim, name, _ = uere_map._download_ionex(date(2026, 12, 17))
    assert gim is not None and name.startswith("ESA")


def test_a_failed_write_leaves_no_half_file(tmp_path):
    out = tmp_path / "GPS.json"
    with pytest.raises(TypeError):
        uere_map._write(out, {"bad": object()})
    assert not out.exists() and not list(tmp_path.iterdir())


def test_the_day_is_tomorrow_only_from_20_utc():
    # Grok: a 07:00 run starting late (12:10 UTC) built tomorrow's file and skipped today's remake
    from datetime import datetime, timezone
    at = lambda h, m=0: datetime(2026, 12, 18, h, m, tzinfo=timezone.utc)
    assert [str(uere_map.file_day(at(h, m))) for h, m in ((7, 0), (12, 10), (19, 59), (20, 0), (23, 30))] == \
        ["2026-12-18", "2026-12-18", "2026-12-18", "2026-12-19", "2026-12-19"]
