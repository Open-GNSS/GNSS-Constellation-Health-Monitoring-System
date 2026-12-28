"""The coverage map's tiles cut along the coast (ui/figures/coast_tiles.py), on the two grids the maps use."""
import json

import numpy as np
import pytest

from ui import nutshell_geometry as ng
from ui import nutshell_settings as ns
from ui.figures import coast_tiles as ct

WORLD = (-180, 180, -90, 90, 440 / 360, 10.0)
ASIA = (40, 120, -10, 55, 440 / 80, 5.0)


def _cut(grid):
    west, east, south, north, k, step = grid
    centres = tuple((float(lat), float(lon)) for lat in np.arange(south + step / 2, north, step)
                    for lon in np.arange(west + step / 2, east, step))
    return centres, ct.coast(*grid, centres)


def _square(grid, lat, lon):
    west, _, _, north, k, step = grid
    return (lon - step / 2 - west) * k, (lon + step / 2 - west) * k, (north - lat - step / 2) * k, (north - lat + step / 2) * k


def _area(part):
    return abs(ct.area(part[0])) - sum(abs(ct.area(hole)) for hole in part[1:])


@pytest.mark.parametrize("grid", [WORLD, ASIA])
def test_a_tile_s_parts_fill_it_stay_inside_it_and_never_overlap(grid):
    centres, land = _cut(grid)
    spot = np.random.default_rng(1).random((60, 2))
    assert len(land["tiles"]) == len(centres)
    for (lat, lon), parts in zip(centres, land["tiles"]):
        x0, x1, y0, y1 = _square(grid, lat, lon)
        corners = np.array([p for part in parts for ring in part for p in ring])
        assert (corners >= (x0 - 1e-6, y0 - 1e-6)).all() and (corners <= (x1 + 1e-6, y1 + 1e-6)).all()
        assert sum(map(_area, parts)) == pytest.approx((x1 - x0) * (y1 - y0))
        x, y = x0 + spot[:, 0] * (x1 - x0), y0 + spot[:, 1] * (y1 - y0)
        assert (sum(ct.inside(x, y, ct._edges(part)).astype(int) for part in parts) == 1).all()   # each point in one part
        assert len(parts) == 1 or min(map(ct.width, parts)) >= ns.GEO_PART_MIN


def test_a_tile_with_no_coast_is_one_square_and_an_island_inside_a_tile_is_a_part_of_its_own():
    centres, land = _cut(WORLD)
    at = dict(zip(centres, land["tiles"]))
    for inland_or_ocean in ((25.0, 15.0), (-5.0, -145.0)):
        (outline,), = at[inland_or_ocean]
        assert len(outline) == 4
    around, island = at[(-45.0, 145.0)]   # Tasmania
    assert len(around) == 2 and around[1] == island[0]   # the hole in the sea is the island's own outline


def test_with_the_coast_too_fine_to_cut_the_world_s_coast_runs_on_unbroken():
    """Where a tile is too small for a cut its coast is kept apart ("uncut"); the cuts and it together leave no loose end
    inside the map, so the maps draw a coast with no breaks."""
    from collections import Counter
    _, land = _cut(WORLD)
    assert all(line[0] != line[-1] for line in land["uncut"])   # only coast from edge to edge, no islands
    inner = lambda p: 1e-6 < p[0] < 440 - 1e-6 and 1e-6 < p[1] < 220 - 1e-6   # the date line and the pole are no coast
    loose = lambda lines: [p for p, n in Counter(p for line in lines if line[0] != line[-1]
                                                 for p in (line[0], line[-1])).items() if n % 2 and inner(p)]
    assert loose(land["cuts"])   # the cuts alone break off where the coast is too fine
    assert loose(land["cuts"] + land["uncut"]) == []


def test_the_gap_runs_only_between_neighbouring_tiles():
    _, land = _cut(WORLD)
    assert len(land["edges"]) == 35 + 17   # every line of the grid but the map's own four edges
    k, step = ASIA[4], ASIA[5]
    three = ct.coast(*ASIA, ((22.5, 72.5), (22.5, 77.5), (2.5, 72.5)))   # two side by side, one on its own
    (a, b), = three["edges"]
    assert a == ((75 - 40) * k, (55 - 25) * k) and b == ((75 - 40) * k, (55 - 20) * k) and b[1] - a[1] == step * k


def test_the_gap_shows_on_the_darkest_steps_in_both_themes():
    from tests.test_ui_palette import contrast
    from ui import geometry_settings as gs
    from ui import palette
    blend = lambda c, over: "#" + "".join(f"{round((1 - ns.GEO_SEA_FADE) * int(c[i:i + 2], 16) + ns.GEO_SEA_FADE * int(over[i:i + 2], 16)):02x}"
                                          for i in (1, 3, 5))
    dark_steps = [colour for _, colour in gs.METRE_SCALE[-3:]] + [gs.METRE_NONE]   # red, purple, maroon, no position
    for theme in (palette.THEMED_DARK, palette.THEMED_LIGHT):
        for colour in dark_steps:
            assert contrast(theme["tile-gap"], colour) >= 3 and contrast(theme["tile-gap"], blend(colour, theme["well"])) >= 3


def test_the_date_line_and_the_pole_are_not_coast():
    _, land = _cut(WORLD)
    points = np.array([p for line in land["cuts"] for p in line])
    on_map = (points[:, 0] > -1e-6) & (points[:, 0] < 440 + 1e-6) & (points[:, 1] < 220 + 1e-6)
    assert on_map.all()
    for line in land["cuts"]:   # no cut runs along the map's edge
        for (xa, ya), (xb, yb) in zip(line, line[1:]):
            assert not (xa == xb and min(xa, 440 - xa) < 1) and not (ya == yb and 220 - ya < 1)


def test_land_and_sea_are_told_apart_and_the_caspian_is_water():
    centres, land = _cut(ASIA)
    sea = {tuple(part[0]) for part in land["sea"]}
    wet = {centre: [tuple(part[0]) in sea for part in parts] for centre, parts in zip(centres, land["tiles"])}
    assert wet[(22.5, 77.5)] == [False] and wet[(2.5, 72.5)] == [True]   # central India, the Indian Ocean
    assert True in wet[(42.5, 52.5)]


def test_the_coast_is_a_line_only_where_the_map_has_no_tile():
    _, land = _cut(WORLD)
    assert land["outside"] == []
    land = ct.coast(*ASIA, ((22.5, 72.5),))   # one tile on Gujarat's coast
    x0, x1, y0, y1 = _square(ASIA, 22.5, 72.5)
    assert land["cuts"] and land["outside"]
    ends = {p for line in land["outside"] for p in (line[0], line[-1])}
    for line in land["cuts"]:   # each cut starts and ends where the line outside does, on the tile's edge
        assert {line[0], line[-1]} <= ends
    middles = np.array([((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for line in land["outside"] for a, b in zip(line, line[1:])])
    assert not ((middles > (x0, y0)) & (middles < (x1, y1))).all(axis=1).any()


def test_the_world_s_coast_kept_ready_is_the_one_worked_out_now():
    """After a change to the land, the cutting or the grid: `python -m ui.nutshell_geometry` makes the file again."""
    kept = json.loads(ng.WORLD_COAST.read_text(encoding="utf-8"))
    assert kept.pop("grid") == ng._grid_id(*ng.world_grid())
    assert kept == ng._worked_out(*ng.world_grid())


def test_a_published_world_map_uses_the_coast_kept_ready_and_another_grid_is_worked_out(monkeypatch):
    from real_day import FILES, saved
    name = next(f.name.removesuffix(".gz") for f in sorted(FILES.glob("*GPS-fine-*.gz")))
    fine, detail = (json.loads(saved(n)) for n in (name, name.replace("-fine", "")))
    points, asked = detail["points"], []
    monkeypatch.setattr(ct, "coast", lambda *grid: asked.append(grid) or {
        "sea": [], "edges": [], "cuts": [], "uncut": [], "outside": []})
    n = ng._tile_count(points)
    centres = ng.drawn_centres(points["lat"][:n], points["lon"][:n], detail["grid_deg"], fine["draw_deg"])
    grid = -180, 180, -90, 90, ng.WIDTH / 360, fine["draw_deg"], tuple(zip(*centres))
    assert ng._coast_paths(*grid)["coast"] and not asked
    fewer = *grid[:6], grid[6][1:]
    assert not ng._coast_paths(*fewer)["coast"] and asked == [fewer]
