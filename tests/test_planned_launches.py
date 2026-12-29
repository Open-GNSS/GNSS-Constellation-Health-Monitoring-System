"""The planned launches: each row one source's statement, the newest date shown, the older ones how it moved."""
from datetime import date

import pytest

from evidence import registry_settings
from evidence.registry_tables import read_table
from scripts import count_rocket_launches
from ui import planned_launches as pl

TODAY = date(2026, 12, 29)
VIEWS = ("GPS", "Galileo", "GLONASS", "BeiDou-3", "BeiDou-3 MEO", "NavIC", "QZSS")


def test_every_row_says_who_when_and_where():
    for row in read_table(registry_settings.REGISTRY_PLANNED_LAUNCHES_FILE):
        assert row["said_by"] and row["link"].startswith("https://") and date.fromisoformat(row["said_on"]) <= date.fromisoformat(row["read_on"])
        assert bool(row["date_from"]) == bool(row["date_to"]) and row["date_from"] <= row["date_to"]
        assert row["date_words"] or not row["date_from"], row          # a date is never ours: the source's words give it
        assert row["state"] in ("planned", "launched", "cancelled")


def test_the_newest_date_shows_and_the_older_one_is_how_it_moved():
    first = pl.plans("GPS")[0]
    assert [row["date_words"] for row in first.dates] == ["2029", "May 2027"]
    assert first.rocket["launch_vehicle"] == "Vulcan" and first.plane == ""
    html = pl.html("GPS", TODAY)
    assert html.index("<b>May 2027</b>") < html.index('class="past"') < html.index("<b>2029</b>")   # a slip reads downwards
    assert "4 of 5 launches succeeded; the last failed, 15 Nov 2026" in html
    assert "no date stated" in html and "plane not stated" in html


def test_a_plan_without_a_calendar_date_draws_no_time_axis():
    html = pl.html("NavIC", TODAY)
    assert "in approximately 10 months" in html and "pl-axis" not in html and "pl-track" not in html
    assert "12 of 14 GSLV Mk II launches succeeded" in html
    assert pl.line(pl.plans("NavIC")) == "Its 3 planned launches have no calendar date"


def test_the_axis_names_its_years_and_a_window_that_runs_past_it_does_not_end():
    html = pl.html("QZSS", TODAY)   # "2030s"
    assert all(f">{year}</span>" in html for year in range(2027, 2032)) and ">today</span>" in html
    assert 'class=" on"' in html and 'class=" on"' not in pl.html("GPS", TODAY)


def test_no_plan_found_says_nothing():
    assert pl.html("GLONASS", TODAY) == "" and pl.line(pl.plans("GLONASS")) == ""


@pytest.mark.parametrize("view", VIEWS)
def test_every_bar_stays_on_its_axis(view):
    import re
    for left, width in re.findall(r"left:([\d.]+)%;width:([\d.]+)%", pl.html(view, TODAY)):
        assert 0 <= float(left) and float(left) + float(width) <= 101.5


@pytest.fixture
def held(monkeypatch):
    rows = read_table(registry_settings.REGISTRY_PLANNED_LAUNCHES_FILE)
    monkeypatch.setattr(pl, "read_table", lambda name: [dict(r) for r in rows] if "planned" in name else read_table(name))
    return rows


def test_a_launch_that_has_flown_leaves_the_list(held):
    held.append({**held[0], "said_on": "2029-03-01", "state": "launched"})
    assert [plan.key for plan in pl.plans("GPS")] == ["gps-iiif-4"]


def test_a_date_that_passed_says_no_launch_was_found(held):
    assert "no launch found" in pl.html("GPS", date(2030, 2, 1)) and "no launch found" not in pl.html("GPS", TODAY)


def test_launch_codes():
    said = {code: count_rocket_launches.result(code) for code in ("OS", "OF", "OS85", "DS", "OU", "O")}
    assert said == {"OS": "S", "OF": "F", "OS85": "P", "DS": "S", "OU": "", "O": ""}


def test_the_count_leaves_out_another_rocket_and_a_suborbital_test():
    lines = ["#LV_Type\tLaunchCode\tLaunch_Date", "Vulcan Centaur VC2S\tDS\t2024 Jan  8 0718", "Vulcan Centaur VC6L\tOF\t2026 Nov 15 1740",
             "Ariane 62\tOS85\t2024 Jul  9", "GSLV Mk II\tOS\t2026 Oct 30", "GSLV Mk III\tOF\t2027 Jan  1", "GSLV Mk II\tSS\t2027 Jan  2"]
    rows = {row[0]: row[1:3] for row in count_rocket_launches.count("\n".join(lines), "2026-12-29")}
    assert rows == {"Vulcan": ["SF", "2026-11-15"], "Ariane 6": ["P", "2024-07-09"], "GSLV Mk II": ["S", ""]}
    with pytest.raises(ValueError, match="Vulcan"):
        count_rocket_launches.count(lines[0], "2026-12-29")
