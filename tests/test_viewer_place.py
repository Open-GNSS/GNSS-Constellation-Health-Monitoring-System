"""Where "your place" starts on the Geometry page: the browser's position, the time zone's city, or a default."""
from pathlib import Path

import pytest

from ui import geometry_settings as gs
from ui import viewer_place as vp
from ui.components import browser_position

FALLBACK = "Hyderabad, India"


def test_zone_tab_coordinates_are_read_in_degrees():
    assert vp.degrees("+2232+08822") == (22 + 32 / 60, 88 + 22 / 60)
    lat, lon = vp.degrees("-3336+15113")   # south and east
    assert lat == pytest.approx(-33.6) and lon == pytest.approx(151.2167, abs=1e-4)
    lat, lon = vp.degrees("+404251-0740023")   # with seconds, west
    assert lat == pytest.approx(40.7142, abs=1e-4) and lon == pytest.approx(-74.0064, abs=1e-4)


def test_every_zone_has_its_city_and_an_older_name_has_the_same_one():
    places = vp.zone_places()

    assert places["Asia/Kolkata"] == (22.53, 88.37) and places["Asia/Tokyo"] == (35.65, 139.74)
    assert places["Asia/Calcutta"] == places["Asia/Kolkata"]   # the name Chrome still reports
    assert "UTC" not in places and all(abs(lat) <= 90 and abs(lon) <= 180 for lat, lon in places.values())


def test_a_time_zone_gives_the_listed_city_when_one_is_near_and_its_own_city_when_none_is():
    assert vp.zone_place("Asia/Calcutta", gs.CITIES) == ("Kolkata, India", gs.CITIES["Kolkata, India"])
    assert vp.zone_place("Europe/London", gs.CITIES)[0] == "London, United Kingdom"
    name, at = vp.zone_place("America/Denver", gs.CITIES)   # no listed city within NEAR_KM: never a neighbour's name
    assert name == "Denver" and at == (39.74, -104.98) and name not in gs.CITIES
    assert vp.zone_place("America/Argentina/Buenos_Aires", gs.CITIES)[0] == "Buenos Aires, Argentina"
    assert vp.zone_place("UTC", gs.CITIES) is None and vp.zone_place(None, gs.CITIES) is None
    assert vp.zone_place("Not/A_Zone", gs.CITIES) is None
    assert vp.km_apart((0, 0), (0, 1)) == pytest.approx(111.19, abs=0.01)


def test_your_place_is_the_browsers_position_then_the_time_zone_then_the_default():
    # a position given: it wins over the time zone
    assert vp.choose((12.3, 77.6), "Asia/Tokyo", gs.CITIES, FALLBACK) == (vp.BROWSER, (12.3, 77.6))
    # only a time zone
    assert vp.choose(None, "Asia/Tokyo", gs.CITIES, FALLBACK) == (vp.ZONE, gs.CITIES["Tokyo, Japan"])
    assert vp.choose(None, "America/Denver", gs.CITIES, FALLBACK) == (vp.ZONE, (39.74, -104.98))
    # neither: no browser at all, or a zone with no place
    assert vp.choose(None, None, gs.CITIES, FALLBACK) == (vp.DEFAULT, gs.CITIES[FALLBACK])
    assert vp.choose(None, "UTC", gs.CITIES, FALLBACK) == (vp.DEFAULT, gs.CITIES[FALLBACK])


def test_the_browsers_answer_is_checked_and_kept_to_a_tenth_of_a_degree():
    read = browser_position.read

    assert read({"ok": True, "lat": 17.4, "lon": 78.5}) == (17.4, 78.5)
    assert read({"ok": True, "lat": 17.38504, "lon": 78.48667}) == (17.4, 78.5)   # rounded again here, whatever was sent
    assert read({"ok": False}) is None and read({"ok": False, "lat": 17.4, "lon": 78.5}) is None   # refused
    for wrong in (None, "17.4, 78.5", {"ok": True}, {"ok": True, "lat": "north", "lon": 78.5},
                  {"ok": True, "lat": 91, "lon": 78.5}, {"ok": True, "lat": 17.4, "lon": 181},
                  {"ok": True, "lat": float("nan"), "lon": 78.5}, {"ok": "yes", "lat": 17.4, "lon": 78.5}):
        assert read(wrong) is None


def test_the_frame_rounds_before_it_sends_asks_once_and_speaks_to_nothing_but_the_page():
    page = Path(browser_position.__file__).with_name("browser_position").joinpath("index.html").read_text(encoding="utf-8")

    assert "Math.round(degrees * 10) / 10" in page and "tenth(at.coords.latitude)" in page and "tenth(at.coords.longitude)" in page
    assert "WAIT_MS = 8000" in page and "streamlit:componentReady" in page and "streamlit:setComponentValue" in page
    assert page.count("getCurrentPosition") == 1 and "watchPosition" not in page
    for outside in ("fetch(", "XMLHttpRequest", "http://", "https://", "localStorage", "sessionStorage", "cookie", "console."):
        assert outside not in page
