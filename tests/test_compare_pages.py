"""Compare with satellites of every constellation at once, on one saved real day (tests/real_day.py): each page draws
the same parts once per constellation, so a key that does not name its constellation stops the page at the second one."""
import re
from html import unescape

import pytest

from test_dashboard_shell import segmented_controls_rerun  # noqa: F401 (fixture)
from test_every_page import check
from test_real_day import opened, words
from ui import data, geometry_settings as gs, shell, systems

PAGES = [title for title, _ in shell.PAGES if title not in shell.OWN_FILTERS and title not in shell.SCOPE_ONLY]
PICKS = {part: [name for name, norad in data.SATELLITES[part].items() if norad is not None][:2] for part in data.SATELLITES}


@pytest.mark.parametrize("page, section", [(page, None) for page in PAGES if page != "Geometry"]
                         + [("Geometry", section) for section in gs.SECTIONS])
def test_every_constellation_is_drawn_under_compare(real_day, page, section):
    """26 Dec: Geometry stopped at the second constellation, for its map's key."""
    with real_day.at():
        at = opened(page, compare=True, compare_picks=PICKS, compare_constellations=list(PICKS),
                    **({"geo_section": section} if section else {}))
    check(at)
    if section:
        heads = [text for text in map(unescape, words(at)) if text in {systems.full_name(part) for part in PICKS}]
        assert heads == [systems.full_name(part) for part in PICKS]


@pytest.mark.parametrize("part", ["GPS", "GLONASS", "Galileo", "BeiDou-3 MEO"])
def test_plane_spacing_says_how_many_satellites_it_takes_where_the_sky_counts_fewer(real_day, part):
    """26 Dec: GLONASS read "24 in view" above plane cards that add up to 27, and nothing said why."""
    with real_day.at():
        said = words(opened("Geometry", scope=part, geo_section="Sky and ground"))
    planes = sum(int(found[1]) for text in said if (found := re.match(r"Plane \w+ · (\d+) satellites", text)))
    lines = [re.findall(r"\d+", text) for text in said if "with a place in a plane, in service or not" in text]
    assert planes and all(line == [str(planes), line[1]] and line[1] != line[0] for line in lines)
    # on this day every GPS satellite is in service, and every BeiDou-3 MEO one since its two test satellites were dropped
    assert len(lines) == (part not in ("GPS", "BeiDou-3 MEO"))


@pytest.mark.parametrize("place", ["New York, United States", "Buenos Aires, Argentina", "Sao Paulo, Brazil"])
@pytest.mark.parametrize("section", gs.SECTIONS[:2])
def test_constellations_without_a_position_at_the_same_place_are_each_drawn(real_day, section, place):
    """Two charts that come out the same (no DOP all day) stop the page as two equal keys do."""
    assert place in gs.CITIES
    with real_day.at():
        at = opened("Geometry", compare=True, compare_picks=PICKS, geo_section=section, geo_you_picked=place)
    check(at)
    if section == "Position quality":   # its limits are drawn with or without a GDOP, so they are always named
        assert sum("fair below 20" in text for text in words(at)) == len(PICKS)
