"""Work a page click used to repeat is done once for as long as what it reads is unchanged."""
import copy
import os
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from analysis import dop_calculations
from data import broadcast_live, celestrak, spacetrack
from evidence import news_stories, registry_tables
from ui import data, news
from ui.figures import coast_tiles

ORBIT_GAP = data.orbit_gap   # tests/conftest.py replaces it in every test
NOW = datetime(2026, 12, 23, 19, tzinfo=timezone.utc)
ITEMS = [{"title": "Galileo satellite launched", "address": "https://a.example/1", "source_id": "a.example",
          "category": "launch", "constellations": ["Galileo"], "published_at": "2026-12-01T00:00:00+00:00", "grade": "B",
          "grade_standing": "confirmed", "_new": False, "_published": NOW, "_impact": "changes the constellation"}]


def _rows(days):
    """Every tracked satellite with one row `days` old."""
    epoch = (NOW - timedelta(days=days)).isoformat()
    return {norad: [{"EPOCH": epoch}] for norads in data.TRACKED.values() for norad in norads}


@pytest.fixture
def parsed(monkeypatch):
    """The record times read from text, in order."""
    seen, real = [], data._epoch
    monkeypatch.setattr(data, "_history_newest", lambda: {})
    monkeypatch.setattr(data, "_epoch", lambda value: seen.append(value) or real(value))
    data._newest_time.cache_clear()
    return seen


def test_the_stale_check_reads_the_shared_rows_once_until_one_changes(parsed):
    rows = _rows(days=1)
    assert data._stale_or_missing_tracked(NOW, rows) == []
    first = len(parsed)
    assert first and data._stale_or_missing_tracked(NOW, rows) == [] and len(parsed) == first
    later = NOW + timedelta(days=data.ORBIT_ALERT_DAYS)   # the same rows, later: the age is still worked out each time
    norad = next(iter(rows))
    rows[norad].append({"EPOCH": later.isoformat()})
    assert data._stale_or_missing_tracked(later, rows) == sorted(set(rows) - {norad})
    assert parsed[first + 1:] == [epochs["EPOCH"] for epochs in rows[norad]]   # that satellite's, after its (absent) history


def test_a_viewers_own_rows_count_for_them_and_stay_out_of_the_shared_memory(parsed, monkeypatch):
    remembered, real = [], data._newest_time
    monkeypatch.setattr(data, "_newest_time", lambda epochs: remembered.append(epochs) or real(epochs))
    rows = _rows(days=data.ORBIT_ALERT_DAYS + 1)
    norad, own_epoch = min(rows), (NOW - timedelta(hours=1)).isoformat()
    own = {norad: [{"EPOCH": own_epoch}]}
    assert norad not in data._stale_or_missing_tracked(NOW, rows, own)
    assert norad in data._stale_or_missing_tracked(NOW, rows)   # the next visitor, without those rows
    assert remembered and not any(own_epoch in epochs for epochs in remembered)


@pytest.mark.parametrize("name, kept", [("stories", news.told), ("agency_ledger", news.ledger)])
def test_the_news_is_grouped_once_until_an_item_changes(monkeypatch, name, kept):
    calls, real = [], getattr(news_stories, name)
    monkeypatch.setattr(news_stories, name, lambda items: calls.append(1) or real(items))
    kept.clear()
    items = copy.deepcopy(ITEMS)
    assert kept(items) == real(items) == kept(copy.deepcopy(items))
    assert len(calls) == 1
    items[0]["title"] = "GPS satellite launched, says Roscosmos"
    assert kept(items) == real(items)
    assert len(calls) == 2
    kept.clear()


def test_a_copy_refreshed_behind_the_page_shows_at_the_next_click(monkeypatch):
    payload = {"day": "2026-12-22", "leap_seconds": 18, "satellites": [{"signal_id": "G05", "health": 1}]}
    monkeypatch.setattr(data, "_published_gap", lambda: payload)
    for health, minute in ((0, 10), (63, 30)):
        at = datetime(2026, 12, 23, 18, minute, 18, tzinfo=timezone.utc)
        monkeypatch.setattr(broadcast_live, "statuses", lambda: {"statuses": {"G05": {
            "health": health, "accuracy_m": 2.0, "newest": at.replace(tzinfo=None), "file": "f", "word": health}}, "judged": []})
        gap = ORBIT_GAP()
        assert gap["satellites"][0]["health"] == health
        assert gap["broadcast_newest"] == {"G": f"2026-12-23T18:{minute}:00"}
    assert payload["satellites"] == [{"signal_id": "G05", "health": 1}]   # the kept file is not changed


def test_a_tile_no_coast_crosses_is_land_or_sea_by_one_point(monkeypatch):
    west, east, south, north, k, step = -180, 180, -90, 90, 440 / 360, 5.0
    centres = tuple((float(lat), float(lon)) for lat in np.arange(south + step / 2, north, step)
                    for lon in np.arange(west + step / 2, east, step))
    asked, real = [], coast_tiles._is_land
    monkeypatch.setattr(coast_tiles, "_is_land", lambda part, edges: asked.append(part) or real(part, edges))
    coast_tiles.coast.cache_clear()
    land = coast_tiles.coast(west, east, south, north, k, step, centres)
    coast_tiles.coast.cache_clear()
    parts = [part for tile in land["tiles"] for part in tile]
    assert 0 < len(asked) < len(parts) / 2   # the full vote only where the coast runs
    edges = coast_tiles._edges([coast_tiles._simple_ring(
        [((lon - west) * k, (north - lat) * k) for lon, lat in ring], coast_tiles.ns.GEO_COAST_DETAIL * step * k)
        for ring in coast_tiles._rings()])
    assert land["sea"] == [part for part in parts if not real(part, edges)]   # and the same answer as the vote everywhere


@pytest.fixture
def registry_file(monkeypatch, tmp_path):
    """A registry with one table of one row, and every read of it from the disk."""
    monkeypatch.setattr(registry_tables, "REGISTRY_DIR", tmp_path)
    reads, real = [], registry_tables.csv.DictReader
    monkeypatch.setattr(registry_tables.csv, "DictReader", lambda handle: reads.append(1) or real(handle))
    registry_tables.write_table("t.csv", ["svn", "slot"], [["G001", "A1"]])
    return tmp_path / "t.csv", reads


def test_a_registry_table_is_read_from_the_disk_once_and_each_caller_gets_its_own_rows(registry_file):
    _, reads = registry_file
    mine = registry_tables.read_table("t.csv")
    mine[0]["slot"] = "changed"
    mine.append({})
    assert registry_tables.read_table("t.csv") == [{"svn": "G001", "slot": "A1"}]
    assert len(reads) == 1


def test_a_registry_table_written_again_is_read_again(registry_file):
    path, _ = registry_file
    for slot in ("B2", "C3", "D4"):   # the same length each time, and too soon for the file's time to tell them apart
        registry_tables.write_table("t.csv", ["svn", "slot"], [["G001", slot]])
        os.utime(path, ns=(1, 1))
        assert registry_tables.read_table("t.csv") == [{"svn": "G001", "slot": slot}]
    path.write_text("svn,slot\nG002,E5\n", encoding="utf-8")   # by hand, or by git
    assert registry_tables.read_table("t.csv") == [{"svn": "G002", "slot": "E5"}]
    path.unlink()
    with pytest.raises(FileNotFoundError):
        registry_tables.read_table("t.csv")


def test_the_time_table_is_not_loaded_again_for_each_place_and_moment(monkeypatch):
    monkeypatch.setattr(dop_calculations.load, "timescale", lambda *a, **k: pytest.fail("loaded again"))
    dop, seen, _ = dop_calculations.calculate_dop_for_location({}, 12.97, 77.59, datetime(2026, 12, 23, tzinfo=timezone.utc))
    assert dop is None and seen == [] and dop_calculations.parse_tle_data("", {}) == {}
