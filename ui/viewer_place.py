"""Where the reader is, for the Geometry page's "Your place": the browser's own position when the reader allows it,
else the principal city of the browser's time zone (the listed city when one is close by), else a default.

Nothing here asks the browser (ui/components/browser_position.py does that) and nothing is kept, logged or sent
anywhere: the caller holds the answer in the session. A time zone's place comes from the time zone database's own
table of zones (zone.tab: each zone's principal city, to the minute of arc), read from the tzdata package or the
system's copy; no outside service is asked.
"""
import math
import zoneinfo
from functools import cache
from importlib import resources
from pathlib import Path

BROWSER, ZONE, DEFAULT = "browser", "zone", "default"   # where a place came from
EARTH_KM = 6371
# A time zone's city counts as a listed city when one lies this near (the two tables give a city slightly different
# coordinates). Our choice: farther than this, the zone's own city is used, never a neighbour (Kyiv is not Moscow).
NEAR_KM = 100


def _tz_text(name):
    """One of the time zone database's tables (zone.tab, tzdata.zi) as text, from the tzdata package, else the
    system's own copy; "" when neither has it."""
    try:
        return (resources.files("tzdata.zoneinfo") / name).read_text(encoding="utf-8")
    except (ModuleNotFoundError, FileNotFoundError):
        for folder in zoneinfo.TZPATH:
            if (Path(folder) / name).is_file():
                return (Path(folder) / name).read_text(encoding="utf-8")
    return ""


def degrees(text):
    """(latitude, longitude) in degrees from zone.tab's ±DDMM±DDDMM or ±DDMMSS±DDDMMSS ('+2232+08822')."""
    cut = max(text.rfind("+"), text.rfind("-"))

    def one(part, whole):   # whole: how many digits the whole degrees take (2 for latitude, 3 for longitude)
        digits = part[1:]
        value = int(digits[:whole]) + int(digits[whole:whole + 2]) / 60 + int(digits[whole + 2:] or 0) / 3600
        return -value if part[0] == "-" else value
    return one(text[:cut], 2), one(text[cut:], 3)


@cache
def zone_places():
    """{IANA zone name: (latitude, longitude) to 0.01°}: every zone in zone.tab at its principal city, and every older name
    that is now a link to one of them (tzdata.zi's "L" lines: Asia/Calcutta, which Chrome still reports, for
    Asia/Kolkata)."""
    places = {}
    for line in _tz_text("zone.tab").splitlines():
        if line and not line.startswith("#"):
            _, at, zone = line.split("\t")[:3]
            places[zone] = tuple(round(value, 2) for value in degrees(at))
    for line in _tz_text("tzdata.zi").splitlines():
        if line.startswith("L "):
            _, target, alias = line.split()[:3]
            if target in places:
                places.setdefault(alias, places[target])
    return places


def km_apart(a, b):
    """The distance along the Earth's surface between two (latitude, longitude) points, in km (haversine)."""
    dlat, dlon = math.radians(b[0] - a[0]), math.radians(b[1] - a[1])
    half = math.sin(dlat / 2) ** 2 + math.cos(math.radians(a[0])) * math.cos(math.radians(b[0])) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(half))


def zone_place(zone, cities):
    """(name, (latitude, longitude)) for a time zone, or None for one the database does not place (UTC, no zone).

    The listed city (a name in cities, {name: (latitude, longitude)}) when one lies within NEAR_KM of the zone's
    principal city; else that city itself, named from the zone: 'Buenos Aires' for America/Argentina/Buenos_Aires."""
    at = zone_places().get(zone)
    if at is None:
        return None
    listed = min(cities, key=lambda name: km_apart(at, cities[name]))
    if km_apart(at, cities[listed]) <= NEAR_KM:
        return listed, cities[listed]
    return zone.split("/")[-1].replace("_", " "), at


def choose(position, zone, cities, fallback):
    """Where "your place" starts: (source, (latitude, longitude)).

    position: (latitude, longitude) the browser gave, or None. zone: the browser's IANA time zone name, or None.
    cities: {name: (latitude, longitude)}, the listed places. fallback: a name in cities.
    BROWSER: the position itself. ZONE: zone_place's. DEFAULT: the fallback, with no position and no place for the zone."""
    if position:
        return BROWSER, tuple(position)
    place = zone_place(zone, cities)
    return (ZONE, place[1]) if place else (DEFAULT, cities[fallback])
