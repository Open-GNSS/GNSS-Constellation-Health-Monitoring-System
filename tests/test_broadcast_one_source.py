"""One fact, one source: the World map, each orbit table and Home date broadcast health from the same merged payload
(ui/data.py orbit_gap: BKG's real-time copy, the IGS daily file for GLONASS). Live, 18 Dec: the World map said "from
the IGS file of 16 Dec" while Home said "broadcast 18 Dec 03:59 UTC" for the same colours."""
import json
from datetime import datetime, timezone
from pathlib import Path

from tests.test_broadcast_hotfix import _home, _orbit_gap_from_fixtures, _summary

ROOT = Path(__file__).resolve().parent.parent


def _payload(monkeypatch):
    return _orbit_gap_from_fixtures(monkeypatch, "orbit_gap_14dec_partial.json", "realtime_349.rnx")[1]


def test_the_world_map_names_each_source_and_its_newest_time(monkeypatch):
    from ui.components.world_view import PAGE_FILE, payload
    gap = _payload(monkeypatch)
    page = payload([], gap)
    assert page["health_from"] == ("broadcast health from BKG's real-time copy, newest 15 Dec 13:59 UTC; "
                                   "GLONASS from the IGS daily file (via ESA GSSC), newest 14 Dec 18:15 UTC")
    script = PAGE_FILE.read_text(encoding="utf-8")
    assert "DATA.health_from" in script and "from the IGS file of ${DATA.day}" not in script


def test_the_orbit_table_and_home_give_a_constellation_the_same_broadcast_time(monkeypatch):
    from ui import orbit_age
    home = _home()
    gap = _payload(monkeypatch)
    rows = [{"satellite": row["satellite"], "status": "ok", "age_days": 0.5, "source": "CelesTrak",
             "epoch": datetime(2026, 12, 15, tzinfo=timezone.utc)}
            for row in gap["satellites"] if (row.get("signal_id") or "").startswith("J")]
    summary = orbit_age.section_markup(rows, gap=gap)[0]
    assert "broadcast health from BKG's real-time copy, newest 15 Dec 12:59 UTC" in summary
    assert "broadcast 15 Dec 12:59 UTC" in home._broadcast_line(_summary(monkeypatch, "QZSS", gap))
    assert "broadcast ephemeris of 14 Dec" in summary   # the orbit check itself still names its daily file


def test_the_orbit_check_runs_again_after_a_late_daily_file_is_published():
    """The IGS daily file for a day lands from about 01:30 to 18:00 UTC the next day (BKG: 15 Dec at 08:52 on 17 Dec,
    16 Dec at 09:04; 17 Dec still missing at 07:05 on 18 Dec). One run at 06:00 fell back two days and held that
    all day."""
    jobs = json.loads((ROOT / "evidence/schedule.json").read_text(encoding="utf-8"))["jobs"]
    cron = next(job["cron"] for job in jobs if job.get("workflow") == "rinex-check.yml")
    minute, hours = cron.split()[:2]
    assert {6, 14} <= {int(hour) for hour in hours.split(",")}, cron


def test_the_readme_and_console_words_say_both_runs():
    """Review (DeepSeek): the README's job table and the console's pipeline words still said once a day at 06:00."""
    readme = next(line for line in (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
                  if line.startswith("| `rinex-check.yml`"))
    assert "06:00 and 14:00" in readme, readme
    from evidence.pipeline_words import STAGES
    words = " ".join(STAGES["rinex_check"]["what_happens"] + STAGES["rinex_check"]["technical"]["limits"])
    assert "Once a day" not in words and "complete by 06:00 UTC" not in words
    assert "06:00 and 14:00 UTC" in words
