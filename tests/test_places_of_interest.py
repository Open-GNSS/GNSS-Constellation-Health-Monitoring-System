"""Each constellation's places of interest (config/config.py, ui/geometry_settings.py PLACES): every constellation has
its own operating country's list, and no place lies in disputed territory but the team's two Indian ones."""
from config.config import MEO_SYSTEMS
from ui import geometry_settings as gs

# Disputed areas, as (south, north, west, east) boxes drawn generously around each.
DISPUTED = {
    "Kashmir (Siachen, Aksai Chin, Gilgit-Baltistan)": (32.5, 37.1, 73.0, 80.5),
    "Arunachal Pradesh, claimed by China": (26.5, 29.5, 91.5, 97.5),
    "Sir Creek": (23.5, 24.0, 68.0, 68.5),
    "Paracel Islands": (15.5, 17.2, 111.0, 113.0),
    "Spratly Islands": (7.0, 12.0, 111.5, 117.0),
    "Senkaku Islands": (25.6, 26.0, 123.3, 124.7),
    "Liancourt Rocks": (37.1, 37.4, 131.7, 132.0),
    "Kuril Islands": (43.4, 51.0, 145.4, 157.0),
    "Crimea": (44.3, 46.3, 32.4, 36.7),
    "Northern Cyprus": (35.1, 35.8, 32.6, 34.7),
}
# The team's choices for NavIC, kept by the founder (21 Dec): Siachen, which India administers and Pakistan disputes,
# and Kibithu, in Arunachal Pradesh, which India administers and China claims.
KEPT = {"Northernmost (Siachen Glacier)", "Easternmost (Kibithu)"}


def test_every_constellation_marks_its_own_country_s_places():
    for name in ("NavIC", "QZSS", "BeiDou-3", *MEO_SYSTEMS):
        places = gs.PLACES[name]
        assert any(place.startswith("Capital (") for place in places), name
        assert {"North", "South", "East", "West"} <= {place.split("ernmost")[0] for place in places}, name
        for lat, lon in places.values():
            assert -90 <= lat <= 90 and -180 <= lon <= 180
    assert gs.PLACES["BeiDou-3 MEO"] is gs.PLACES["BeiDou-3"]   # both parts take China's
    assert "Capital (Washington, D.C.)" in gs.PLACES["GPS"] and "Capital (Brussels)" in gs.PLACES["Galileo"]
    assert "Capital (Moscow)" in gs.PLACES["GLONASS"]


def test_no_place_lies_in_disputed_territory_but_the_two_the_team_chose():
    inside = [(name, place, area) for name, places in gs.PLACES.items() for place, (lat, lon) in places.items()
              for area, (south, north, west, east) in DISPUTED.items()
              if south <= lat <= north and west <= lon <= east and place not in KEPT]
    assert inside == []
    india = gs.PLACES["NavIC"]
    assert india["Westernmost (Guhar Moti)"] == (23.71, 68.54)   # the village, not Sir Creek's longitude
    assert gs.PLACES["BeiDou-3"]["Southernmost (Hainan, near Sanya)"] == (18.16, 109.57)   # not Sansha, in the Paracels
