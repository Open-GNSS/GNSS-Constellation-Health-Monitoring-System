"""Hosting diagram (ui/components/hosting.*): the picture and its words agree, and nothing from them is markup."""
import json
import re

from ui.components import hosting as host, system_design

PAGE = host.PAGE_FILE.read_text()


def test_every_box_in_the_picture_has_its_words_and_every_part_has_a_box():
    assert set(re.findall(r'data-n="([a-z]+)"', PAGE)) == set(host.PARTS)


def test_each_part_says_what_it_is_its_details_its_limits_and_where_it_lives():
    for key, (name, kind, simple, tech, limits, where) in host.PARTS.items():
        assert kind in ("built", "planned", "key") and name and simple and tech and limits and where, key


def test_text_cannot_break_out_of_the_page_and_is_put_in_as_text():
    page = host.hosting_html(":root{}", "sans-serif")
    data = page[page.index("const DATA = ") + len("const DATA = "):page.index(";\nconst $")]
    assert "</script>" not in data and json.loads(data)["parts"]["dns"]["name"]
    assert "innerHTML" not in page and "textContent" in page


def _points(path):
    """The corners of a path of M, H and V steps."""
    x, y, out = 0, 0, []
    for step, numbers in re.findall(r"([MHV])([\d. ]+)", path):
        to = [float(number) for number in numbers.split()]
        x, y = to if step == "M" else (to[0], y) if step == "H" else (x, to[0])
        out.append((x, y))
    return out


def test_every_arrow_joins_the_two_boxes_it_names_and_runs_under_no_box():
    """A line under a box is hidden there: until 28 Dec 2026 the jobs' arrow to the data branches looked like the archive's."""
    boxes = {key: tuple(map(float, at)) for key, *at in re.findall(
        r'data-n="([a-z]+)".*?<rect x="(\d+)" y="(\d+)" width="(\d+)" height="(\d+)"', PAGE)}
    arrows = re.findall(r'data-e="([a-z]+)-([a-z]+)"[^>]* d="([^"]+)"', PAGE)
    assert boxes and len(arrows) == PAGE.count("data-e=")
    for start, end, path in arrows:
        points = _points(path)
        for key, (px, py) in ((start, points[0]), (end, points[-1])):
            x, y, wide, high = boxes[key]
            assert (px in (x, x + wide) and y <= py <= y + high) or (py in (y, y + high) and x <= px <= x + wide), (start, end, key)
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            for key, (x, y, wide, high) in boxes.items():
                hidden = max(min(ax, bx), x) < min(max(ax, bx), x + wide) if ay == by and y < ay < y + high else (
                    ax == bx and x < ax < x + wide and max(min(ay, by), y) < min(max(ay, by), y + high))
                assert not hidden, (start, end, "runs under", key)


def test_the_dashboard_reads_the_almanac_and_the_archive_and_no_data_branch():
    arrows = set(re.findall(r'data-e="([a-z]+-[a-z]+)"', PAGE))
    assert {"alm-sdash", "arc-sdash", "jobs-alm", "jobs-arc", "jobs-data"} <= arrows and "data-sdash" not in arrows


def test_the_almanac_the_archive_and_the_branches_have_the_system_design_pictures_words():
    for key in ("alm", "arc", "data"):
        assert host.PARTS[key] == system_design.PARTS[key]
