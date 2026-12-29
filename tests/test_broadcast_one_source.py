"""One fact, one source: the World map, each orbit table and Home date broadcast health from the same merged payload
(ui/data.py orbit_gap: BKG's two live copies, else the IGS daily file). Live, 18 Dec: the World map said "from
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
    assert page["health_from"] == ("broadcast health from BKG's live copies, newest clock reference time 15 Dec 11:59 UTC to "
                                   "15 Dec 13:59 UTC by constellation")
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
    assert "broadcast health from BKG's live copies, newest clock reference time 15 Dec 12:59 UTC" in summary
    assert "broadcast clock reference time 15 Dec 12:59 UTC" in home._broadcast_line(_summary(monkeypatch, "QZSS", gap))
    assert "broadcast ephemeris of 14 Dec" in summary   # the orbit check itself still names its daily file


def test_the_orbit_check_runs_again_after_a_late_daily_file_is_published():
    """The IGS daily file for a day usually lands at about 01:30 UTC the next day, but on 17 and 18 Dec it came late:
    BKG had 15 Dec only at 08:52 on 17 Dec, 16 Dec at 09:04 on 17 Dec (ESA at 18:02), and 17 Dec was still missing at
    08:19 on 18 Dec. One run at 06:00 fell back a day and held that for 24 hours."""
    jobs = json.loads((ROOT / "evidence/schedule.json").read_text(encoding="utf-8"))["jobs"]
    cron = next(job["cron"] for job in jobs if job.get("workflow") == "rinex-check.yml")
    minute, hours = cron.split()[:2]
    assert {int(hour) for hour in hours.split(",")} == {6, 14, 22}, cron


def test_the_readme_and_console_words_say_both_runs():
    """Review (DeepSeek): the README's job table and the console's pipeline words still said once a day at 06:00."""
    readme = next(line for line in (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
                  if line.startswith("| `rinex-check.yml`"))
    assert "06:00, 14:00 and 22:00" in readme, readme
    from evidence.pipeline_words import STAGES
    words = " ".join(STAGES["rinex_check"]["what_happens"] + STAGES["rinex_check"]["technical"]["limits"])
    assert "Once a day" not in words and "complete by 06:00 UTC" not in words
    assert "06:00, 14:00 and 22:00 UTC" in words and "same day" not in words


def test_home_and_the_tables_word_the_month_the_same_in_any_locale():
    """Reviews (Grok): %b follows the process locale, so Home, the map and the orbit tables could print "Dez" beside
    "Dec". A locale test is skipped where the locale is not installed (CI), so the source is checked instead."""
    import inspect
    from ui import orbit_age
    from ui.components import world_view
    home = _home()
    for source in (inspect.getsource(orbit_age), inspect.getsource(world_view), inspect.getsource(home._broadcast_line)):
        assert "%b" not in source
    assert orbit_age._day_words("2026-12-14") == "14 Dec" and orbit_age.broadcast_when("2026-12-15T12:59:42") == "15 Dec 12:59 UTC"


def test_the_design_doc_says_three_runs_and_the_real_time_copy():
    """Review (Grok): docs/system-design.md still called the RINEX check a daily job and said health came from the
    daily IGS file."""
    doc = (ROOT / "docs/system-design.md").read_text(encoding="utf-8")
    row = next(line for line in doc.splitlines() if line.startswith("| RINEX check |"))
    assert "Daily job" not in row and "06:00, 14:00 and 22:00 UTC" in row
    assert "broadcast health and accuracy from the daily IGS file" not in doc


def test_the_assistant_eval_asks_for_every_run_time():
    from tests.assistant_eval import QUESTIONS
    case = next(c for c in QUESTIONS if c["question"] == "At what time does the RINEX check run?")
    assert {fact[0] for fact in case["facts"]} >= {"06:00", "14:00", "22:00"}


def test_a_file_that_gives_only_its_day_is_not_given_a_clock_reference_time():
    """ui/data.py falls back to the file's day when no message time was kept: that is a day, not a time of 00:00."""
    from ui import orbit_age
    gap = {"broadcast_newest": {"G": "2026-12-15"}, "broadcast_source": {}}
    assert orbit_age.broadcast_from_words(gap).endswith(", newest 15 Dec")
    assert orbit_age.broadcast_time("2026-12-15") == "15 Dec"
    assert orbit_age.broadcast_time("2026-12-15T12:59:00") == "clock reference time 15 Dec 12:59 UTC"


def test_homes_findings_name_the_time_as_the_card_does():
    from ui import findings
    said = findings._broadcast_source({"broadcast_source": "BKG", "broadcast_newest": "2026-12-15T12:59:00"})
    assert said == "BKG (clock reference time 15 Dec 12:59 UTC)"
    assert findings._broadcast_source({"broadcast_newest": None, "broadcast_day": "2026-12-14"}) == "the daily broadcast file for 14 Dec"


def test_a_day_read_from_the_hourly_copy_is_not_called_the_igs_file():
    from ui import orbit_age
    gap = {"broadcast_newest": {"R": "2026-12-28T23:45:00"}, "broadcast_source": {"R": "BKG hourly copy"}}
    said = orbit_age.broadcast_from_words(gap)
    assert said.startswith("broadcast health from BKG's hourly copy, newest ") and "IGS" not in said
    assert orbit_age.unheard_sources({**gap, "day": "2026-12-28", "broadcast_from": "BKG hourly copy"}, "R")[0][0] == "BKG hourly copy of 28 Dec"
    gap["broadcast_source"]["R"] = "ESA GSSC"
    assert "from the IGS daily file (via ESA GSSC)" in orbit_age.broadcast_from_words(gap)
