"""The station check of a satellite held over one longitude asks only where it is. Drift does not decide it: the date it
would leave its longitude deadband is the warning, on its card and on Home (ui/next_step.py). Founder, 25 Dec 2026:
"make it a warning, leave the satellite scores alone"."""
import pytest

from ui import home_settings, next_step_settings, nutshell_settings, overview_settings, palette, system_summary, three_measures


@pytest.mark.parametrize("state, held", [(palette.SLOT_IN, True), (palette.SLOT_OFF, False), (palette.SLOT_UNKNOWN, None)])
@pytest.mark.parametrize("drift", [100.0, 70.0, None])
def test_a_slot_satellite_is_held_when_it_is_in_its_slot_whatever_its_drift(state, held, drift):
    assert system_summary._measured({"Inclination": 90.0, "Drift": drift}, "slot", state) == (True, held)


@pytest.mark.parametrize("spacing, state, held", [(90.0, palette.SLOT_IN, True), (70.0, palette.SLOT_IN, False),
                                                  (90.0, palette.SLOT_OFF, False), (None, palette.SLOT_IN, None)])
def test_a_medium_orbit_satellite_is_still_judged_on_its_spacing(spacing, state, held):
    parts = {"plane": 90.0, "inclination": 90.0, "height": 90.0, "eccentricity": 90.0, "spacing": spacing}
    assert system_summary._measured(parts, "plane", state) == (True, held)


def test_no_page_says_that_drift_decides_the_station_check():
    how = next(items for _, title, items in home_settings.HOW if title == "What is measured")
    station = dict(next(item[1] for item in how if isinstance(item, tuple) and item[0] == "Station held"))
    said = (station["Passes when"], nutshell_settings.FAIL["slot"]["station"], nutshell_settings.ASKS["slot"]["station"],
            three_measures.STATION_LINE["slot"], overview_settings.TILE_CHECKS["station"][2])
    assert not [words for words in said if "drift" in words]
    # Home warns only when a manoeuvre is needed that soon (ui/next_step.py constellation_line); a card says nothing on a weak forecast
    assert f"within {next_step_settings.NEAR_DAYS} days" in station["Drift"]
