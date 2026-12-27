"""The Geometry page's settings and words, in one place: where position quality is worked out, how finely
time is stepped, and what each measure means and should be.

The places and the quality bands are the team's, from config/config.py (as app.py used them).
"""
from config.config import (CHINA_KEY_POINTS, DEFAULT_PARAMS, DOP_QUALITY_THRESHOLDS, EU_KEY_POINTS,
                           INDIA_EXTREME_POINTS, JAPAN_KEY_POINTS, RUSSIA_KEY_POINTS, US_KEY_POINTS)
from analysis.score_rules import DRIFT_TOLERANCE_TILTED
from ui import palette
from ui.glossary_settings import said
from ui.nutshell_settings import GEO_AREA_WORDS, GEO_AREAS
from ui.uere_settings import LETTER_NAMES, SIS_AREA_WORDS, SIS_IN_AREA_M, SIS_PUBLISHED_M, SIS_SOURCE, SIS_SOURCE_WORDS

# The page's sections, in the order offered.
SECTIONS = ["Position quality", "Sky and ground", "Orbit trends"]

# The places each constellation's position quality is worked out for, and marked on its maps: {name: (latitude,
# longitude)}, the places its operating country cares about (config/config.py: capital, extreme points, control centre;
# the founder's pick of 21 Dec). Both BeiDou-3 parts take China's. Any other place can be typed or clicked.
PLACES = {"NavIC": INDIA_EXTREME_POINTS, "QZSS": JAPAN_KEY_POINTS, "BeiDou-3": CHINA_KEY_POINTS,
          "BeiDou-3 MEO": CHINA_KEY_POINTS, "GPS": US_KEY_POINTS, "Galileo": EU_KEY_POINTS,
          "GLONASS": RUSSIA_KEY_POINTS}

# World cities a reader can choose as "your place" and to compare with: {"city, country": (latitude, longitude)}.
# Capitals and large cities on every continent, so a reader from anywhere finds somewhere they know. Our choice, in
# degrees to two places; any other place can still be typed or clicked in Sky and ground.
CITIES = {
    "Hyderabad, India": (17.39, 78.49), "Delhi, India": (28.61, 77.21), "Mumbai, India": (19.08, 72.88),
    "Chennai, India": (13.08, 80.27), "Kolkata, India": (22.57, 88.36), "Bengaluru, India": (12.97, 77.59),
    "Port Blair, India": (11.62, 92.73), "Srinagar, India": (34.08, 74.80),
    "Chongqing, China": (29.56, 106.55), "Beijing, China": (39.90, 116.41), "Shanghai, China": (31.23, 121.47),
    "Guangzhou, China": (23.13, 113.26), "Urumqi, China": (43.83, 87.62), "Harbin, China": (45.80, 126.54),
    "Lhasa, China": (29.65, 91.17), "Hong Kong, China": (22.32, 114.17),
    "Tokyo, Japan": (35.69, 139.69), "Osaka, Japan": (34.69, 135.50), "Sapporo, Japan": (43.06, 141.35),
    "Naha, Japan": (26.21, 127.68), "Seoul, South Korea": (37.57, 126.98), "Ulaanbaatar, Mongolia": (47.89, 106.91),
    "Bangkok, Thailand": (13.76, 100.50), "Hanoi, Vietnam": (21.03, 105.85), "Singapore, Singapore": (1.35, 103.82),
    "Jakarta, Indonesia": (-6.21, 106.85), "Manila, Philippines": (14.60, 120.98), "Dhaka, Bangladesh": (23.81, 90.41),
    "Karachi, Pakistan": (24.86, 67.01), "Kathmandu, Nepal": (27.72, 85.32), "Colombo, Sri Lanka": (6.93, 79.86),
    "Tashkent, Uzbekistan": (41.30, 69.24), "Dubai, United Arab Emirates": (25.20, 55.27),
    "Tehran, Iran": (35.69, 51.39), "Riyadh, Saudi Arabia": (24.71, 46.68), "Istanbul, Turkey": (41.01, 28.98),
    "Sydney, Australia": (-33.87, 151.21), "Perth, Australia": (-31.95, 115.86), "Auckland, New Zealand": (-36.85, 174.76),
    "Cairo, Egypt": (30.04, 31.24), "Lagos, Nigeria": (6.52, 3.38), "Nairobi, Kenya": (-1.29, 36.82),
    "Addis Ababa, Ethiopia": (9.03, 38.74), "Johannesburg, South Africa": (-26.20, 28.05),
    "Casablanca, Morocco": (33.57, -7.59), "Kinshasa, DR Congo": (-4.44, 15.27),
    "London, United Kingdom": (51.51, -0.13), "Paris, France": (48.86, 2.35), "Berlin, Germany": (52.52, 13.41),
    "Madrid, Spain": (40.42, -3.70), "Rome, Italy": (41.90, 12.50), "Moscow, Russia": (55.76, 37.62),
    "Stockholm, Sweden": (59.33, 18.07), "Reykjavik, Iceland": (64.15, -21.94),
    "New York, United States": (40.71, -74.01), "Los Angeles, United States": (34.05, -118.24),
    "Chicago, United States": (41.88, -87.63), "Anchorage, United States": (61.22, -149.90),
    "Honolulu, United States": (21.31, -157.86), "Toronto, Canada": (43.65, -79.38),
    "Vancouver, Canada": (49.28, -123.12), "Mexico City, Mexico": (19.43, -99.13), "Bogota, Colombia": (4.71, -74.07),
    "Lima, Peru": (-12.05, -77.04), "Sao Paulo, Brazil": (-23.55, -46.63), "Buenos Aires, Argentina": (-34.60, -58.38),
    "Santiago, Chile": (-33.45, -70.67), "McMurdo Station, Antarctica": (-77.85, 166.67),
}
# "Your place" and the place to compare it with, until the reader chooses: a city in each constellation's service area
# (and one far from it, to compare against). The global constellations start at the same pair.
DEFAULT_PLACES = {"NavIC": ("Hyderabad, India", "Chongqing, China"), "QZSS": ("Tokyo, Japan", "Hyderabad, India"),
                  "BeiDou-3": ("Beijing, China", "Hyderabad, India")}
GLOBAL_DEFAULT_PLACES = ("Hyderabad, India", "London, United Kingdom")
CITY_STEP_MINUTES = 5     # the cities' position quality is worked out on the clock's five-minute steps, so it can be kept
MAP_REGION_PAD_DEG = 14   # a regional constellation's map shows its key places and this much around them
MAP_MIN_SPAN_DEG = 70     # ...and is never narrower than this, so a small region still shows its surroundings
YOU_LABEL, COMPARE_LABEL = "Your place", "Compare with"
# Each place card names the test Overview's coverage card counts a place "served" by (ui/nutshell_settings.py
# GEO_MAX_PDOP), so "no position anywhere" there and "about 45 m" here read as the same facts (18 Dec).
SERVED_TEST = "PDOP {pdop:.1f} now, {side} the {limit:g} a place needs to count as served"
SAME_RATIO = 1.15   # two errors closer than this read as about equal, never "1.0 times more tightly"
DOP_SUMMARY_OVER = "PDOP over {limit:g} at {n}"
YOUR_LOCATION = "Your location"   # the reader's own position among the places, written with its latitude and longitude
ZONE_CITY = "your time zone's city"   # written after a time zone's city that is not a listed one: "Denver (...)"
# The line under each of the two pickers: why it stands at that place (ui/viewer_place.py for your place's three sources).
PLACE_SOURCES = {"browser": "from your browser's location", "zone": "from your time zone: {zone}", "default": "default",
                 "picked": "chosen by you"}
COMPARE_SOURCES = {"best": "lowest position error from {constellation} alone now",
                   "no_error": "default: no listed place has a position error from {constellation} alone now",
                   "none": "default: no listed place has a position from {constellation} alone now",
                   "picked": "chosen by you"}


def default_places(constellation):
    return DEFAULT_PLACES.get(constellation, GLOBAL_DEFAULT_PLACES)


def city_short(name):
    """'Chongqing' for 'Chongqing, China', 'Your location' for the reader's own position: the word drawn beside a
    mark on a map."""
    return name.split(" (")[0].split(",")[0]


SATELLITE_CHOICES = ["In service", "All"]
MIN_FOR_FIX = 4   # satellites a position needs
CHOOSE_ALL = "Choose All to include satellites the page sets aside."

ELEVATION_MASK_DEG = DEFAULT_PARAMS["elevation_mask_deg"]   # a satellite lower in the sky than this is not counted
ELEVATION_MASK_RANGE = (0, 30)

TREND_HOURS = 24          # position quality over the last day, as app.py's DOP trends
TREND_STEP_MINUTES = 15
MOMENT_DAYS = 3           # how far from now a moment asked for on Overview's graph may be: the daily files kept
SKY_HOURS = 24            # the sky view runs over the next day...
SKY_STEP_MINUTES = 10     # ...ten minutes a step, so playing it moves smoothly...
SKY_FRAME_MS = 100        # ...and a day plays in about 15 seconds
NEXT_HOURS = 24           # when each satellite next comes into view or leaves it: the next day...
NEXT_STEP_MINUTES = 1     # ...to the minute
TRACK_HOURS = 24          # ground tracks: the next or the past day
TRACK_STEP_MINUTES = 15
TRACK_WINDOWS = ["Next 24 hours", "Past 24 hours"]
CLICK_GRID_DEG = 2        # a click on the map picks the nearest point of a grid this fine
# A place of the reader's own: typed as latitude, longitude, or clicked on the map.
PLACE_EXAMPLE = "28.61, 77.21"
# Streamlit's own tooltip (markdown): a bold lead line, then short lines, as the page's other tooltip cards.
PLACE_HELP = ("**Latitude, then longitude, in degrees**\n\nFor example 28.61, 77.21\n\nSouth and west are negative, "
              "or write N, S, E or W after the number (28.61 N, 77.21 E)")
CENTRAL_LON_HALF_HOURS = 12        # central longitude: a day of track around each element set...
CENTRAL_LON_STEP_MINUTES = 15      # ...as app.py's historical central longitude, one element set a week

# Dilution of precision. (key, name, what it means in one plain line). TDOP has no band in config, so no "should be".
DOP_MEASURES = [
    ("GDOP", "Geometric", "your 3D position and the receiver's clock"),
    ("PDOP", "Position", "where you are in 3D"),
    ("HDOP", "Horizontal", "where you are north-south and east-west"),
    ("VDOP", "Vertical", "where you are up and down"),
    ("TDOP", "Time", "the receiver's own clock"),
]
# Position error's colour scale: one table for Geometry's numbers and Overview's coverage maps (ui/figures/geometry.py
# metre_step). The good-to-bad order readers know from air-quality maps: the US EPA Air Quality Index colours, green,
# yellow, orange, red, purple, maroon (EPA, Technical Assistance Document for the Reporting of Daily Air Quality - the
# Air Quality Index, EPA-454/B-24-002, May 2024, the AQI colour table: RGB 0,228,0 / 255,255,0 / 255,126,0 /
# 255,0,0 / 143,63,151 / 126,0,35), with yellow-green (CSS "yellowgreen", 154,205,50) between green and yellow for a
# seventh step. Neighbouring steps differ by ΔE*ab 38 to 107 (a just-noticeable difference is about 2.3); every step is
# ΔE 56 or more from the dark theme's background and 80 or more from a light one. Red and green are hard to tell apart
# for some readers, so colour is never the only cue: the key names each step's range and every number is written
# beside its square. The edges split the 19 Dec 2026 coverage files (one constellation alone, single frequency, every
# tile and moment): GPS, Galileo and BeiDou run from about 0.8 m at their best to 5-6 m at their worst, so 1, 2, 3 and
# 5 m split them; GLONASS 4-10 m and QZSS 4-17 m fall in 5-10 and 10-25; NavIC alone starts at about 13 m in its
# service area, so it falls in the last two.
# [(upper edge in metres, colour)], the last open-ended. No position and no data are grey (METRE_NONE).
METRE_SCALE = [(1, "#00e400"), (2, "#9acd32"), (3, "#ffff00"), (5, "#ff7e00"), (10, "#ff0000"), (25, "#8f3f97"),
               (float("inf"), "#7e0023")]
METRE_NONE = "#6b7280"
# The four position-error cases under each place card (label templates; {constellation} is the page's constellation, a part by its own name).
# (kind, the satellites used, the frequency): the row's heading in two parts, the first the stronger.
CASE_ROW_LABELS = (
    ("own_single", "{constellation} alone", "single frequency"),
    ("multi_single", "Multi-constellation", "single frequency"),
    ("own_dual", "{constellation} alone", "dual frequency"),
    ("multi_dual", "Multi-constellation", "dual frequency"),
)
# Each case row's card, read at a glance (the founder, 19 Dec: prioritise, organise, highlight what matters): a large
# top line, the metres and the term that weighs most now; a four-row table of each term's share of the position error
# with its kind; three short facts; definitions only in the page's help.
CASE_TOP = "mostly {what} ({share}{shared})"   # under the metres, which stand alone and large
CASE_TOP_SHARED = ", shared across the sky"
# ". NavIC: 2 m inside the service area, 5 m outside it; the area is India and 1,500 km around"
_SIS_AREAS = "".join(
    f". {name}: {SIS_AREA_WORDS.format(inside=metres, outside=SIS_PUBLISHED_M[letter])}; the area is "
    + GEO_AREA_WORDS["regional"].format(country=GEO_AREAS[name][0], km=GEO_AREAS[name][1])
    for letter, metres in SIS_IN_AREA_M.items() for name in [LETTER_NAMES[letter]]) if SIS_SOURCE == "published" else ""
CASE_TERM_ROWS = (   # (term, the error's name, what it means, in the help; what it is in the top line)
    ("iono", "Ionospheric delay error",
     "the delay crossing the charged upper atmosphere: the newest global map (CODE's, else ESA's) at the same time of day, "
     "less the broadcast correction: Galileo's own NeQuick-G for Galileo, GPS's Klobuchar model for every other "
     "constellation. Assumed where the map has no value, and on dual frequency",
     "the ionospheric delay error"),
    ("sis", "Satellite orbit and clock error",
     "how far the satellite's broadcast orbit and clock are from the truth: "
     f"{SIS_SOURCE_WORDS[SIS_SOURCE]}, per constellation{_SIS_AREAS}",
     "the satellites' orbit and clock error"),
    ("tropo", "Tropospheric delay error",
     "the delay in the lower atmosphere's air and water vapour, left after a receiver's standard correction",
     "the tropospheric delay error"),
    ("noise", "Receiver noise and multipath",
     "the receiver's own noise, and signals reflected off nearby surfaces: an aviation-grade receiver's; a phone's are larger. "
     "On dual frequency, times the two signals' factor",
     "receiver noise and multipath"))
# Each term's kind on the table, by frequency (False single, True dual), the source it links to and that source's name
# (read out to a screen reader; on the page, the help names each source). The ionosphere map's own link is the day's
# file (uere_settings.ionex_url).
CASE_KIND = {
    "sis": {"published": ("measured", None, "published measured orbit and clock error per constellation"),
            "broadcast": ("broadcast", "https://igs.bkg.bund.de/root_ftp/IGS/BRDC/",
                          "each satellite's own URA/SISA, BKG's copy of the broadcast messages")},
    "iono": {False: ("measured", None, "the global ionosphere map less the broadcast correction"),
             True: ("assumed", "https://www.gsc-europa.eu/sites/default/files/sites/all/files/Galileo-OS-SDD_v1.3.pdf",
                    "Galileo OS Service Definition Document 1.3, Table 34")},
    "tropo": {False: ("modelled", "https://gssc.esa.int/navipedia/GNSS_Book/ESA_GNSS-Book_TM-23_Vol_I.pdf",
                      "RTCA DO-229, as given in ESA's GNSS Data Processing Vol. I, Eq. 5.61"),
              True: ("modelled", "https://gssc.esa.int/navipedia/GNSS_Book/ESA_GNSS-Book_TM-23_Vol_I.pdf",
                     "RTCA DO-229, as given in ESA's GNSS Data Processing Vol. I, Eq. 5.61")},
    "noise": {False: ("assumed", "https://ec.europa.eu/docsroom/documents/15641/attachments/1/translations/en/"
                                 "renditions/pdf", "EU-US ARAIM Milestone 3 Report, Eq. 37 (an aviation-grade receiver)"),
              True: ("assumed", "https://ec.europa.eu/docsroom/documents/15641/attachments/1/translations/en/"
                                "renditions/pdf", "EU-US ARAIM Milestone 3 Report, Eq. 37, times the two signals' factor")},
}
# The published measured orbit and clock error per constellation letter: (where, name).
CASE_SIS_PAPERS = {
    "G": ("https://doi.org/10.1007/s10291-024-01793-6", "Montenbruck and Steigenberger 2025"),
    "E": ("https://doi.org/10.1007/s10291-024-01793-6", "Montenbruck and Steigenberger 2025"),
    "C": ("https://doi.org/10.1007/s10291-024-01793-6", "Montenbruck and Steigenberger 2025"),
    "J": ("https://doi.org/10.1007/s10291-024-01793-6", "Montenbruck and Steigenberger 2025 (GPS's, for QZSS)"),
    "R": ("https://doi.org/10.1002/navi.416", "Hauschild and Montenbruck 2021"),
    "I": ("https://ilrs.gsfc.nasa.gov/docs/2015/IONITM_15_IRNSS_Montenbruck.pdf", "Montenbruck, Steigenberger and Riley 2015"),
}
CASE_CHECK_LINK = ("https://network.igs.org/IISC00IND", "IISC")
CASE_SHARE_HEAD = ("Adds to the error", "m", "")
CASE_FACT_SATELLITES = "{seen} in view, of {used} counted: {constellations}"
CASE_FACT_MAP = "Ionosphere map: {map_name}, {map_day}"   # map_name: a link to the day's file
CASE_FACT_GALILEO = "Galileo's satellites corrected with GPS's Klobuchar model, not with Galileo's NeQuick-G"   # only then
CASE_FACT_CHECK = "Checked at {station} on 17 Dec, {what}: worked out about 25 % under the error measured there"
CASE_CHECKED = ("GPS alone", "every constellation together")   # what was checked: a card for one constellation, for all
CASE_FACT_NEAREST = "Read at the nearest point worked out, {km:,.0f} km away"
CASE_FACT_FLAGGED = "Left out, each broadcasting an accuracy over 6,144 m: {names}"
CASE_FACT_BANDS = "{qualified} of {counted} counted were tracked on two civil bands on {day}"
CASE_FACT_NO_MAP = "{n} had no ionosphere map value: half the broadcast correction, assumed"
CASE_FACT_SIS_ASSUMED = "{n} broadcast no accuracy and take the published figure, assumed"
CASE_MISSING = "No orbit data, so not counted: {parts}"
CASE_NEAREST = "at the nearest point worked out, {km:,.0f} km away"
# Where a case has no number: (the word in the number's place, the reason on the small line under it).
CASE_NO_POSITION_FEW = ("no position", "{seen} in view, {needed} needed")
CASE_NO_POSITION_LAYOUT = ("no position", "layout too poor")
# Several constellations: one receiver clock each, so a position needs 3 + one per constellation in view.
CASE_NO_POSITION_MULTI = ("no position", "{seen} in view: 3 plus one per constellation needed, or the layout too poor")
CASE_NO_DATA_NO_DUAL = ("no data", "no satellite tracked on two civil bands on {day}")
CASE_NO_DATA_UNREADABLE = ("no data", "the IGS tracking file could not be read")
CASE_NO_DATA_NONE_LEFT = ("no data", "every satellite flags itself unfit")
# Where the page gives a position now but the quarter hour the errors are worked out for did not (a satellite rose since, or
# one was left out).
CASE_WINDOW_NO_POSITION = "at {at}: {why}"
# A multi-constellation error where this constellation's satellites changed after the day's file was made.
CASE_COUNTED_THEN = "for {at}, worked out {made} with the satellites counted then"
NO_STATUS = ("No data: the satellites' operating status is not read yet, so which ones to count is not known. "
             "Reload the page in a minute or two.")
# Where the daily position-error file (ui/uere_data.py) gives no number for now: (word, reason).
CASE_NO_FILE = {"missing": ("no data", "the position-error file could not be read"),
                "stale": ("no data", "the position-error file is for {day}"),
                "settings": ("no data", "worked out daily at {mask:g}° for in-service satellites"),
                "satellites": ("no data", "worked out for other satellites than the page counts now: {differ}")}
# What every metre figure on the page is, said once: behind "position error" wherever it is written, and in the help.
# (label, words). Facts: civil GPS is not degraded (Selective Availability ended 2 May 2000); GPS.gov's SPS
# Performance Standard gives about 9 m horizontal, 95 %, worldwide.
POSITION_ERROR_LEAD = "Position error: worked out, not measured"
# What its tooltip says; every word of POSITION_ERROR, the whole of it, is in the page's help.
POSITION_ERROR_CHECK = [("worked out", 1.7, ""), ("measured", 2.2, "measured")]   # (words, metres, the bar's class): its picture
POSITION_ERROR_TIP = [
    ("Worked out", "each satellite's range error × how the satellites are spread"),
    ("Big number", "this constellation alone, single frequency"),
    ("Checked", "GPS alone, at IGS station IISC, Bengaluru, on 17 Dec 2026"),
    ("For scale", "GPS.gov's standard for civil GPS: about 9 m (95 %)"),
]
POSITION_ERROR = [
    ("Worked out", "each satellite above the elevation mask has its own range error, one standard deviation: signal "
                   "in space, ionosphere, troposphere and receiver together; the satellites are then counted by those "
                   "errors (weighted least squares), one receiver clock per constellation. One troposphere zenith error "
                   "and, on single frequency, the ionosphere's measured error are shared by the satellites, so adding "
                   "satellites does not average them away. Once a day, for every 15 minutes of the UTC day"),
    ("Checked", "at IGS station IISC, Bengaluru, on 17 Dec 2026: GPS alone 1.7 m worked out against about 2.2 m "
                "measured from its observations; every constellation together 1.4 m against about 1.8 m"),
    ("Signal in space", f"{SIS_SOURCE_WORDS[SIS_SOURCE]}, per constellation"),
    ("Ionosphere", "measured: the newest global ionosphere map (CODE's, else ESA's) at the same time of day, less "
                   "the broadcast correction (NeQuick-G for Galileo, GPS's Klobuchar model for every other "
                   "constellation); a card that used a map names it and its day"),
    ("NeQuick-G", "the correction Galileo broadcasts, used for its satellites since 27 Dec 2026 in place of GPS's model. "
                  "Galileo alone that day: the median error fell from 2.0 to 1.4 m, and the day's worst rose from 8.4 to "
                  "8.8 m, near the equator at local noon, where the model gives less than half the delay measured"),
    ("Troposphere", "modelled: what is left after a receiver's standard correction (RTCA DO-229)"),
    ("Receiver", "assumed: noise and multipath of an aviation-grade receiver (EU-US ARAIM Milestone 3); a phone's "
                 "are larger"),
    ("Single or dual frequency", "one civil band leaves the ionosphere's delay to a model, the largest error left; "
                                 "two bands remove almost all of it"),
    ("Multi-constellation", "every constellation's in-service satellites together, as a receiver that mixes them, "
                            "one receiver clock per constellation"),
    ("Counts", "the big number is this constellation alone, single frequency; the four rows under it compare "
               "multi-constellation and dual frequency (open civil signals only, not authorized or precise signals)"),
    ("For scale", "GPS.gov's SPS Performance Standard gives about 9 m horizontal (95 %) worldwide for civil GPS, "
                  "which has not been degraded since Selective Availability ended on 2 May 2000"),
]
# The help's two entries on what a case row's card shows, where the card's foot leads: nothing in the card opens a hover
# box of its own (the founder, 20 Dec). Each error under its name in the card, with its sources as links; the help's
# "Position error" leaves out the four lines of POSITION_ERROR that say the same.
CASE_HELP_ID = "geo-how-errors"
CASE_HELP_TITLE = "The errors in it"
_SAID_THERE = ("Signal in space", "Ionosphere", "Troposphere", "Receiver")
_SOURCES = {
    "iono": [("https://www.aiub.unibe.ch/research/code___analysis_center/index_eng.html", "CODE"),
             ("http://navigation-office.esa.int/GNSS_based_products.html", "ESA"),
             ("https://www.gsc-europa.eu/sites/default/files/sites/all/files/Galileo_Ionospheric_Model.pdf",
              "NeQuick-G, © EU 2011-2026"),
             (CASE_KIND["iono"][True][1], CASE_KIND["iono"][True][2] + ", for dual frequency")],
    "sis": [(CASE_SIS_PAPERS["G"][0], CASE_SIS_PAPERS["G"][1] + " for GPS, Galileo and BeiDou, and GPS's figure for QZSS"),
            (CASE_SIS_PAPERS["R"][0], CASE_SIS_PAPERS["R"][1] + " for GLONASS"),
            (CASE_SIS_PAPERS["I"][0], CASE_SIS_PAPERS["I"][1] + " for NavIC")]
    if SIS_SOURCE == "published" else [CASE_KIND["sis"]["broadcast"][1:]],
    "tropo": [CASE_KIND["tropo"][False][1:]],
    "noise": [CASE_KIND["noise"][False][1:]],
}
CASE_ERRORS = [(name, meaning, _SOURCES[term]) for term, name, meaning, _ in CASE_TERM_ROWS]
CASE_TAGS = [
    ("Measured", "from observations: the day's ionosphere map, the published orbit and clock errors"),
    ("Modelled", "from a standard formula, not observed at this place"),
    ("Broadcast", "what each satellite says of its own accuracy (URA or SISA)"),
    ("Assumed", "a typical figure, not measured for this place or day"),
]
# From first principles, one step at a time: (term, words), in the help.
DOP_STEPS = [
    ("Range", "a receiver times a radio signal from each satellite; time × the speed of light is its range to that "
              "satellite"),
    ("Four satellites", "one range puts you on a sphere round that satellite; three spheres cross at two points, one "
                        "out in space; a fourth satellite also settles the receiver's clock"),
    ("Crossing angles", "every range is a little off: spheres crossing at wide angles pin the position tightly; "
                        "satellites bunched in one part of the sky leave it smeared along the crossing"),
    ("DOP", "dilution of precision: that smearing as one number; position error ≈ DOP × the range error, and 1 is "
            "the best layout there can be"),
]
SPREAD_ANGLES = (45, 135)      # the sketch: two satellites this many degrees above the horizon, left and right...
BUNCHED_ANGLES = (80, 100)     # ...and two bunched together overhead
SPREAD_TITLES = ("Spread across the sky", "Bunched together")
SPREAD_WORDS = [("Rings", "each satellite's range, as wide as its error: the same error for all four"),
                ("Lit patch", "where the receiver could be: small when spread, a long smear when bunched")]
DOP_BANDS = DOP_QUALITY_THRESHOLDS
SEEN_WORDS = "above the elevation mask; a position needs at least 4"
SEEN_POINTS = [("Counted", "above the elevation mask"), ("Needed", f"at least {MIN_FOR_FIX} for a position")]   # the same, in a tooltip
DOP_SOURCE = "Isik and others (2020), Robotics 9(3) 66"
ELEVATION_MASK_WORDS = said("elevation-mask")
ELEVATION_MASK_HELP = (f"**Elevation mask, {ELEVATION_MASK_DEG:g}° by default**\n\n{ELEVATION_MASK_WORDS.capitalize()}\n\n"
                       f"Can be set from {ELEVATION_MASK_RANGE[0]}° to {ELEVATION_MASK_RANGE[1]}°")
# A quality band's status colour. The band's own word is always shown with it.
ELEVATION_MASK_OUTSIDE = "The elevation mask can be set from {low}° to {high}°: {typed}° was entered, {used}° is used."
# Plane spacing takes every satellite of a plane; the sky and the map above it only those counted.
PLANES_COUNT_ALL = "The {every} satellites with a place in a plane, in service or not. Counted above: the {counted} in service."
QUALITY_STATUS = {"Ideal": "ok", "Excellent": "ok", "Good": "ok", "Moderate": "warn", "Fair": "bad", "Poor": "bad"}

# Sky and ground: how its pictures read, in the help. (icon in ui/icons.py, term, words). Plane spacing is from
# analysis/raan_analysis.py and analysis/meo_geometry.py.
SKY_GROUND_KEY = [
    ("map", "Ground map", "each satellite over the ground now: a regional constellation's whole 24-hour track, a "
                          "medium-orbit one's last 2 hours; colour is the orbit type or the orbital plane"),
    ("click", "Pick a place", "click the map, choose a city or key place, or type a latitude and longitude"),
    ("radar", "Sky", "overhead in the middle, the horizon at the edge, north up; the dotted ring is the elevation mask"),
    ("player-play", "Next 24 hours", "play or drag the sky through them"),
    ("planet", "Plane spacing", "N satellites sharing one ground track, or N planes, should have nodes (right "
                                "ascension of the ascending node) 360 ÷ N degrees apart; uneven spacing leaves gaps"),
]
TAIL_HOURS = 2      # a medium-orbit satellite's track on the ground map: the last two hours, so the map stays readable
LABEL_MAX = 10      # with more satellites than this, names show on hover only, so labels do not overlap
# The sky at a moment asked for on Overview's coverage graph: the way back, which point of
# the square it is (the graph's figures are worked out there), and what BeiDou's sky then counts.
BACK_TO_NOW = "Back to now"
GRAPH_PLACE = "This is the middle of the square on the graph."
BOTH_BEIDOU = "Both parts of BeiDou are counted, as on the graph."
ONE_BEIDOU = "Only {part} is counted; the graph counts both parts of BeiDou."
# The ground map's key, after the orbit types or planes: what the other three marks are.
MAP_KEY = {"chosen": "the place whose sky is shown", "marked": "your place and the place compared", "places": "key place"}
SHARE_HOURS = 24    # in view by plane: the day before now and the day after...
SHARE_STEP_MINUTES = 10   # ...ten minutes a step
# When each satellite is in view: what a lane without a bar says, and what the time written on a bar is.
IN_VIEW_THROUGHOUT = "in view throughout"
BELOW_THROUGHOUT = "below the elevation mask throughout"
RISES, SETS = "rises", "sets"
# How a medium-orbit satellite's type is written ("MEO · plane A", analysis/meo_run.py), and the planes in colour order
# (palette.PLANE_COLOURS; GLONASS's planes 1 to 3 take the first three colours, as A to C).
PLANE_PREFIX = "MEO · plane "
PLANE_ORDER = ("A", "B", "C", "D", "E", "F", "1", "2", "3")

# "Need help reading this page?" (ui/geometry_help.py), as on Home: (icon in ui/icons.py MASKED, heading, points). A
# plain string among the points starts a group under that small heading. A point is (term, words, picture): words one
# line, or short bullets, (label, words) for a labelled one, (label, words, [(address, source)]) with its
# sources. picture: an icon name, "spread" (the two sketches) or "bands" (the quality bands in metres), drawn with the
# point; "" for none; after it, the id a link leads to (such a point takes the full width, its bullets side by side).
# "Each DOP" is filled from DOP_MEASURES.
POSITION_HELP_ID = "geo-how-position"   # the entry the position error's tooltip leads to
HELP = [
    ("radar", "Position quality", [
        ("Position error", [(label, words) for label, words in POSITION_ERROR if label not in _SAID_THERE], "satellite",
         POSITION_HELP_ID),
        (CASE_HELP_TITLE, CASE_ERRORS, "broadcast", CASE_HELP_ID),
        ("The tags on them", CASE_TAGS, "info-circle", "geo-how-tags"),
        ("The map", [("Dots", "each city, by its position error now; colour and shape always agree"),
                     ("Rings", "your place and the place you compare with"),
                     ("Cities", "those in the constellation's service area; all of them for a global constellation")],
         "map"),
        ("Satellites in view", SEEN_WORDS, "satellite"),
        ("Elevation mask", ELEVATION_MASK_WORDS, "radar"),
        ("The 24 hours", [("Lines", "GDOP heavy; PDOP, HDOP and VDOP thinner; lower is better"),
                          ("Dotted lines", "the band edges: excellent, good, moderate"),
                          ("Bars", "satellites in view; under 4, no position"),
                          ("Tiles", "best, worst and average GDOP of the day")], "hourglass"),
    ]),
    ("calculator", "What DOP means", [
        "From first principles",
        *[(term, words, "") for term, words in DOP_STEPS],
        ("Spread or bunched", SPREAD_WORDS, "spread"),
        "Each DOP",
        "In metres",
        ("Quality bands", [("Bands", DOP_SOURCE), ("Metres", "no fixed metres per band: each place's come from each "
                                                             "satellite's own range error (Position error)")], "bands"),
    ]),
    ("planet", "Sky and ground", [
        *[(term, words, icon) for icon, term, words in SKY_GROUND_KEY],
        ("In view by plane", [("Band", "one per orbital plane, or per orbit type for a regional constellation"),
                              ("Shade", "the share of its satellites above the elevation mask, from 24 hours ago to "
                                        "24 hours ahead"),
                              ("Under it", "each satellite on the same hours, grouped by plane: a bar from rise to "
                                           "set, the time written on it where it fits"),
                              ("No chart", "when every satellite stays above the elevation mask for all 48 hours, one "
                                           "line says so: nothing rises or sets")],
         "hourglass"),
        ("Scored?", "plane spacing of inclined orbits is shown, not scored; a medium-orbit plane's node is scored on "
                    "the Overview", "info-circle"),
    ]),
]
HELP_KEY = "geo_how"   # the help's section (ui/reveal.py footer), which a card's foot opens
HELP_SUMMARY = "position error, DOP, the sky and ground, the orbit trends"

SPACING_STATUS = {"Ideal": "ok", "Good": "ok", "Moderate": "warn", "Poor": "bad", "N/A": "idle"}

# Orbit trends: one row per satellite, one column per measure. (column in the history, name, unit, what it means).
TRENDS = [
    ("INCLINATION", "Inclination", "degrees", said("inclination")),
    ("altitude_km", "Altitude", "km", "mean altitude above the Earth's surface"),
    ("LonDrift_deg_per_day", "Drift", "degrees a day", "longitude drift rate, east or west"),
    ("central_lon", "Centre", "degrees east", "central longitude: the middle of its ground track over a day"),
]
# Drift and centre are measured against one turn a day over one longitude: they say nothing about a MEO satellite,
# which circles the globe (GPS drifts about 360 degrees a day by that measure). MEO systems get tilt and height only.
GEOSYNCHRONOUS_ONLY = ("LonDrift_deg_per_day", "central_lon")
MEO_TRENDS = [trend for trend in TRENDS if trend[0] not in GEOSYNCHRONOUS_ONLY]
# How a trend is put in a sentence: (column in the history: what it is called, its unit, the span under which it counts
# as steady, decimals). Our choice of "steady": about what the figure moves by from one element set to the next.
TREND_WORDS = {"INCLINATION": ("inclination", "°", 0.05, 2), "altitude_km": ("altitude", " km", 2.0, 1),
               "LonDrift_deg_per_day": ("drift", "° a day", 0.02, 3), "central_lon": ("centre", "°", 0.05, 2)}
# A trend card's tooltip: its lead line and its closing note; each strip's own line is made from TRENDS and the targets.
TREND_KEY_LEAD = "One strip per measure, one reading per element set"
TREND_KEY_NOTE = "Pressed-in band: the target range. Red: a reading outside it. At the right: the latest reading."
DRIFT_TOLERANCE_IGSO = DRIFT_TOLERANCE_TILTED   # degrees a day: analysis.health_assessment's default for inclined orbits

# How each orbit type is drawn. Colour is backed by the shape and the name, never alone.
ORBIT_COLOURS = {"GEO": palette.ACCENT, "IGSO": palette.INK, "QZO": palette.INK}
ORBIT_SYMBOLS = {"GEO": "circle", "IGSO": "diamond", "QZO": "diamond"}
ORBIT_WORDS = {"GEO": "geostationary", "IGSO": "inclined geosynchronous", "QZO": "quasi-zenith"}
OTHER_ORBIT = "IGSO"
HELP.append(("hourglass", "Orbit trends", [
    *[(name, meaning, "") for _, name, _, meaning in TRENDS],
    ("Reading a card", [("Line", "one reading per element set over the window"),
                        ("Pressed-in band", "what it should be, where a target is set; a reading outside it is red"),
                        ("Number at the right", "the latest reading"),
                        ("Medium orbits", "inclination and altitude only: drift and centre assume one turn a day over "
                                          "one longitude")], "info-circle"),
]))


def group_short(orbit):
    """'plane A' for a medium-orbit satellite's 'MEO · plane A'; an orbit type ('GEO') as it is."""
    return orbit.replace(PLANE_PREFIX, "plane ", 1) if orbit.startswith(PLANE_PREFIX) else orbit


def group_words(orbit):
    """'geostationary' for GEO, 'plane A' for a medium-orbit plane: how a satellite's group is written out."""
    return ORBIT_WORDS.get(orbit) or group_short(orbit)
