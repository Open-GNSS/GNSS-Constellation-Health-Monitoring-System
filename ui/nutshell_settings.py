"""The words of Overview's cards (ui/nutshell.py) and the tooltips they open, named once.

Tooltips follow one rule: a reader opens one to make the term easier, so it gives the term's real numbers and, where
one helps, a picture; a definition alone is not enough. Example values in a tooltip are said to be examples.
"""
from evidence.news_reader_settings import READER_ON
from evidence.news_settings import GRADE_FALL_MIN_WRONG
from evidence.settings import ORBIT_DATA_URL, RELIABILITY_GRADES
from ui import palette
from ui.glossary_settings import said
from ui.overview_settings import SCORE_WHY

METHOD_BUTTON = "Show the method"
METHOD_HINT = "· how we get this number"
METHOD_BACK = "Back"
OPEN = "Explore more →"
# What the constellation means for users: the section cards side by side under the satellites, in this order, as
# (key, the page each opens).
ORDER = [("geometry", "Geometry"), ("station", "Station-keeping"), ("news", "News")]
# What the score takes for granted or leaves out, said under its method. Our choices, for the team to confirm.
LIMITS = ["The weights are our choice, by mission, for the team to confirm.",
          "The clock check judges only the satellites in service today; clocks lost in orbit are counted beside the score.",
          "A new satellite is scored once it is parked in its slot; its manoeuvre pattern (upkeep and regularity) waits until "
          "it has been parked {settling} days. One set aside is not scored.",
          "Every measure reads the latest orbit records; when they are old, the score is as old as they are."]

# ---- Health (ui/nutshell_health.py) ----
# What a measure says when every scored satellite passes it, and when some do not ({n} of {of}). "slot": a satellite
# held over one longitude; "plane": one in a medium orbit, held in step in its plane.
PASS = {"clock": "its clocks are within limits", "station": "every satellite is at its assigned position",
        "orbit": "every orbit is as designed", "care": "no irregular manoeuvres",
        "usable": "every counted satellite is in service and not silent"}
CLOCKS_HEARD = "the clocks of the {n} we can hear are within limits"   # fewer clocks judged than satellites counted
FAIL = {"slot": {"clock": "{n} of {of} clocks are outside limits",
                 "station": "{n} of {of} satellites are outside their longitude deadband",
                 "orbit": "{n} of {of} satellites score below 80 of 100 for inclination",
                 "care": "{n} of {of} satellites made irregular manoeuvres"},
        "plane": {"clock": "{n} of {of} clocks are outside limits",
                  "station": "{n} of {of} satellites are out of position: {why}",
                  "orbit": "{n} of {of} satellites are off their designed orbit",
                  "care": "{n} of {of} satellites made irregular manoeuvres"}}
# A satellite kept steadily off the slot in our table (ui/next_step.py "confirm") does not pass the station check, but is
# not said to be outside its deadband: beside those that are, on its own, and under the finding.
CONFIRM_AND = "{failing}, and {n} more {has} a slot to confirm"
CONFIRM_ONLY = "{n} of {of} satellites {has} a slot to confirm"
CONFIRM_JUDGES = "It does not pass {names}: slot to confirm (kept steadily off the slot in our table)."
# Who is not in service, on every kind of page: marked not usable, silent, or some of each.
FAIL_MARKED = "its operator marks {marked} of {of} not usable"
FAIL_SILENT = "{silent} of {of} satellites are silent: no navigation message"
FAIL_BOTH = FAIL_MARKED + " and {silent} are silent: no navigation message"
FAIL_DEPENDS = "{n} of its {of} satellites in use may leave service within 12 months, and others cannot fully cover for them"
# Under the finding, by plane: the station check judges fewer satellites than are out of position, so it says which.
STATION_JUDGES = "It judges only the {of} whose spacing is measured: {n} do not pass."
MEASURE_NAMES = {"clock": "Clock", "station": "Station", "orbit": "Orbit", "care": "Manoeuvres",
                 "usable": "In service", "dependability": "Dependability"}
# How the two parts make the one number, first under the method.
SCORE_MEANS = (SCORE_WHY + " Health is the checks below, times the share of its satellites in use. Dependability is that "
               "of every satellite in use, multiplied together; one whose dependability has no data is left out and counted.")
# What each check asks of a satellite, said exactly ("slot" and "plane" as above). ui/limits.py holds the numbers.
ASKS = {"slot": {"clock": "each clock message lands within {clock_ns:.0f} ns, {clock_m:.0f} m of range, of what the one before predicted",
                 "station": "it is at its assigned longitude: within ±{geo:g}° for a geostationary satellite, ±{tilted:g}° for the "
                            "centre of an inclined one's figure of eight",
                 "orbit": "its tilt to the equator, the inclination, scores 80 or more of 100 against its design value: "
                          "stricter than the limit in the table, so a satellite inside that limit can fail here",
                 "care": "no irregular manoeuvre in the last {care_days} days, and no more than {care_share:.0%} of the "
                         "year's manoeuvres irregular"},
        "plane": {"clock": "each clock message lands within {clock_ns:.0f} ns, {clock_m:.0f} m of range, of what the one before predicted",
                  "station": "it keeps its spacing from its neighbours in its orbital plane",
                  "orbit": "its plane, inclination, height and eccentricity each score in the top band",
                  "care": "no irregular manoeuvre in the last {care_days} days, and no more than {care_share:.0%} of the "
                          "year's manoeuvres irregular"}}
# Why the weights are what they are, by mission (ui/limits.py MISSION). {design} is the constellation's design line.
WHY_WEIGHTS = {"regional": "{design} There are no spares, and every satellite is meant to be in every user's sky, so one "
                           "failure reaches every user in the region. That is why the clock counts most.",
               "global": "{design} A receiver sees 8 to 12 at once and can leave out one bad clock, so the orbit and the "
                         "spacing, which set the coverage everywhere, count for more than in a regional constellation."}
# The design of each constellation, from its operator's published description; said as it is, without a count where
# none is published. Our wording, for the team to confirm.
DESIGN = {"NavIC": "NavIC is designed for 7 satellites: 3 geostationary, fixed over one longitude, and 4 on inclined "
                   "geosynchronous orbits, each tracing a figure of eight over one longitude.",
          "QZSS": "QZSS is designed for 7 satellites: quasi-zenith orbits high over Japan, with geostationary ones beside them.",
          "GPS": "GPS is designed for 24 satellites in 6 orbital planes, with spares flying beside them.",
          "Galileo": "Galileo is designed for 24 satellites in 3 orbital planes, with spares.",
          "GLONASS": "GLONASS is designed for 24 satellites in 3 orbital planes.",
          "BeiDou": "BeiDou-3 is designed for 24 satellites in medium orbit, with 3 geostationary and 3 inclined "
                    "geosynchronous satellites over Asia."}
RANGE_M_PER_NS = 0.2998   # light travels 0.3 m in a nanosecond: a clock off by 1 ns puts a distance off by 30 cm
HEALTHY_FROM = 80          # a satellite's health today from which it counts as healthy (ui/system_summary.py)
MADE = "How {score} is made"   # the folded sum under the finding
MADE_AND_ONE_MORE = MADE + ", and what one more satellite would add"
# The funnel (ui/nutshell_health.py funnel): a row per step, a square per satellite; the words open on each square.
FUNNEL_STEPS = {"tracked": "Tracked", "scored": "Scored", "slot": "In position", "plane": "In step in its plane",
                "healthy": f"Health ≥ {HEALTHY_FROM}, in position"}
FUNNEL_SAYS = {"tracked": "tracked", "scored": "scored", "no_score": "no score", "set_aside": "set aside: not scored",
               "new": "new since {date}: scored once settled in its slot",
               "in": {"slot": "inside its longitude deadband", "plane": "in step in its plane"},
               "confirm": "kept steadily off the slot in our table: slot to confirm",
             "off": "outside its longitude deadband",   # by plane: ui/meo_overview.py off_place
               "not_in_service": "{placed}, but its operating status is {status}",
               "silent": "{placed}, but silent: no navigation message", "unjudged": "position not judged", "healthy": "health {health}: healthy",
               "low": "health {health}: below {low}",
               "unflagged": "not flagged healthy in its broadcast", "earlier": "out at an earlier step"}
FUNNEL_KEY = [("ok", "passes"), ("drop", "drops out here"), ("idle", "not judged"), ("out", "out at an earlier step")]

# ---- Geometry (ui/nutshell_geometry.py) ----
# Served: a GNSS receiver using this constellation alone gets a position. It needs GEO_MIN_SATS above the elevation
# mask (3 for its place, a 4th for its own clock) and PDOP at most GEO_MAX_PDOP, the GPS Standard Positioning Service
# line (the "pdop" tooltip). The mask is the Geometry page's (ui/geometry_settings.py ELEVATION_MASK_DEG).
GEO_MIN_SATS = 4
GEO_MAX_PDOP = 6.0
# The coverage map is worked out on GitHub (scripts/coverage_map.py, .github/workflows/coverage-map.yml, started by
# the clock at the times in evidence/schedule.json) written to branch coverage-data and sent to the Almanac, where the page reads it.
# Each tile gets one PDOP every COVERAGE_WINDOW_MINUTES over the UTC day, from 00:00: 15, as the team suggested at the
# last call, and the Geometry page's own trend step (ui/geometry_settings.py TREND_STEP_MINUTES), so a tile's day line
# and Geometry's 24-hour graph share their moments. Change it here (10 also divides the hour); the next run uses it.
COVERAGE_WINDOW_MINUTES = 15
COVERAGE_URL = ORBIT_DATA_URL.replace("/orbit-data/", "/coverage-data/") + "{file}.json"   # {file}: the card's constellation, BeiDou's two parts as one
COVERAGE_READ_EVERY_SECONDS = 600   # the page asks GitHub for the file at most this often
COVERAGE_KEPT_DAYS = 2     # how far back coverage-data keeps its files (.github/workflows/coverage-map.yml KEEP_FROM)
COVERAGE_OLDEST_DAYS = 1   # a file for yesterday is still drawn, dated; an older one is not, and the card says so
# The coverage maps' two grids, in degrees, each square's figures worked out at its centre (never filled in between).
# Detail: the squares a hover or a click reads, each with every moment of its day for the day chart; the Geometry page's
# position-error files (uere-data) use it too. A regional area has about 100, the world 648.
GEO_DETAIL_DEG = {"regional": 5, "global": 10}
# Drawing: the squares the maps are coloured in, each its own best and worst of the day, kept in a small file of their
# own (coverage_data.build_fine). Finer squares read as a map; a reader who wants one place's figures has the Geometry
# page, so only the colours are kept at this step (the founder, 21 Dec). A detail square holds whole drawing squares:
# hovering any of them reads, and outlines, the detail square that holds it.
GEO_DRAW_DEG = 2.5
# A regional constellation's service area: {name: (country, km around it)}, the cells whose centre lies within that
# distance of one of the dashboard's places in the country (ui/geometry_settings.py PLACES and CITIES). NavIC's is
# ISRO's primary service area, India and 1,500 km around; QZSS's is our choice, the same reach around Japan (its
# operator names Asia-Oceania, with no edge). Every other constellation, BeiDou too, is counted over the world.
GEO_AREAS = {"NavIC": ("India", 1500), "QZSS": ("Japan", 1500)}
GEO_AREA_WORDS = {"regional": "{country} and {km:,} km around", "global": "the world"}
# Cities outside a regional area drawn as rings, each with its own share, so the reach shows (ui/geometry_settings.py
# CITIES). Only those that fall outside the area are drawn. Our choice.
GEO_OUTSIDE = {"NavIC": ["Tehran, Iran", "Riyadh, Saudi Arabia", "Ulaanbaatar, Mongolia", "Hong Kong, China",
                         "Jakarta, Indonesia"],
               "QZSS": ["Ulaanbaatar, Mongolia", "Chongqing, China", "Hanoi, Vietnam", "Bangkok, Thailand",
                        "Singapore, Singapore"]}
# Under such a city's name in its day's detail: why its metres step up from the squares beside it.
GEO_BEYOND = "satellite orbit and clock error: {errors}"
# Tile fill: the Geometry page's colour for the PDOP's band (ui/geometry_settings.py QUALITY_STATUS: ok up to 5, warn
# to 10, bad above), its opacity running along that colour's PDOP span from the first number to the second: deep green
# at 1, pale at 5; amber 5 to 10; red deepening from 10 to the measure's top and beyond, and for no position. Our choice.
GEO_SHADE = {"ok": (1.0, 0.3), "warn": (0.55, 0.9), "bad": (0.5, 1.0)}
GEO_KEY_LABEL = "Key: the {measure} scale the tiles are shaded on"
GEO_KEY_SCALE = "{measure}, lower is better"
GEO_KEY_NONE = "no position"
# What the maps show, and for which case. The daily file holds each case's measures per tile and moment
# (ui/coverage_data.py), so moving to position error in metres (founder, 18 Dec, once uere-model's per-place UERE
# lands) is GEO_MEASURE and that measure's bands (ui/nutshell_geometry.py bands). A case is "alone" or "multi" (this
# constellation, or with every other's in-service satellites) and "single" or "dual" frequency, as Geometry's place
# cards name them; the job works out "alone/single" today. Per measure: its name, unit, decimals shown, the step a day
# line is packed in for the page (255 steps), the span its key and shading run over, and the tile chart's lowest top and
# how many band edges it draws (the Geometry page's DOP graph: 3).
COVERAGE_CASE = "alone/single"
GEO_MEASURE = "metres"
# metres: position error, 3D, one standard deviation, from uere-model's day_cases (ui/uere_data.py); its bands are the
# position-error steps Geometry's numbers use, gs.METRE_SCALE (ui/nutshell_geometry.py bands).
GEO_MEASURES = {"pdop": {"name": "PDOP", "unit": "", "places": 2, "step": 0.1, "bottom": 1, "top": 25,
                         "chart_floor": 6, "chart_edges": 3},
                "metres": {"name": "position error", "unit": " m", "places": 1, "step": 0.4, "bottom": 0.5, "top": 100,
                           "chart_floor": 5, "chart_edges": 6}}
# Under a tile's metres, quieter: the same tile's PDOP of the day, from the same file (any measure but PDOP).
GEO_PDOP_LINE = "PDOP: best {best} · average {mean} · worst {worst}"
# How far the coverage maps fade the sea toward the page, so the land under the tiles keeps the fuller colour and its
# outline shows. 0.15 leaves every faded step at least ΔE 12 nearer its own key colour than any other step on both themes
# (0.3 already does not on the dark one: green and yellow both read as yellow-green).
GEO_SEA_FADE = 0.15
# The coverage maps' gaps, in the map's units (440 across). Along the coast, where it cuts a square in parts
# (ui/figures/coast_tiles.py), and the most a line between two squares may take:
GEO_COAST_GAP = 1.2
# The line between two neighbouring squares, as a share of a square's side (at most GEO_COAST_GAP): a tenth, as the
# world's 10° squares had (1.2 of 12.2). The world's 2.5° squares get 0.3 (0.4 already turns their colours pale); a
# regional map's, and any 10° or 5° squares drawn when the fine file is missing, keep 1.2. Squares that touch (tried
# 21 Dec) looked pixelated to the founder.
GEO_GAP_SHARE = 0.1
# How closely a cut follows the coast: it stays within this share of a tile's side, so fjords do not become slivers.
GEO_COAST_DETAIL = 0.04
# The thinnest part a cut may leave, as its mean width (twice its area over the length of its edges) in the map's units.
# The gap takes half its own width from each side, so a strip one gap wide would vanish: this leaves a little to see.
# A coast that would leave less does not cut the tile there. Much more and the world's 12-unit tiles lose most of their
# coast; much less and the Arctic islands become crumbs.
GEO_PART_MIN = 1.5
# Each tile's best and worst PDOP of the day as two maps side by side on one colour scale (small multiples; the
# founder's pick of 18 Dec over a time strip and a range bar). A click on a tile turns the card to that tile's day.
GEO_PAIR_CAPTIONS = {"best": "Best {measure} of the day", "worst": "Worst {measure} of the day"}
# The day's average (founder, 18 Dec): over the moments with a position, stored by the daily job beside best and worst.
GEO_MEAN_CAPTION = "Average {measure} of the day"
GEO_HOVER_WORDS = {"best": "best", "mean": "average", "worst": "worst"}   # the small label over a hovered tile
GEO_MAP_LABEL = "Map of {area}, each tile coloured by its {which} {measure} from {name} alone on {day}"
GEO_NEAREST = "nearest named place: {place}, {km:,.0f} km away"
GEO_NO_DATA = "no data"
GEO_BACK = "Back to the maps"
# A tile's day graph: the button a click on it brings up, for the sky at that moment (ui/components/sky_pick.py).
GEO_SKY_BUTTON = "See the sky at {time} UTC"
GEO_CHART_LINE = "Satellites in view under the line; under 4, no position. Click or tap the graph for the sky at that time."
# BeiDou's two parts are one constellation to a receiver; both cards read the same coverage file.
GEO_BEIDOU = ("BeiDou-3 MEO", "BeiDou-3")
GEO_BEIDOU_NAME = "BeiDou"
GEO_IN_SERVICE = "In service: {names}"
GEO_STATUS_NOT_READ = "Operating status not read; counted: {names}"
GEO_TITLE_RANGE = "{name} alone keeps {measure} between {best} and {worst} over {area} {when}"
GEO_TITLE_SOME = "{name} alone gives no position over {pct} of {area} at some moment {when}"
GEO_TITLE_NONE = "{name} alone gives no position anywhere in {area} {when}"
GEO_WHEN_TODAY = "today"
GEO_WHEN_DAY = "on {date}"
GEO_UNIT_WORST = "worst {measure} over {area} {when}, {where} at {time} UTC"
GEO_UNIT_BEST = "best {value} · {where} at {time} UTC"
GEO_UNIT_SOME = "of {area} has no position at some moment {when}"
GEO_NONE_NUM = "no position"
GEO_UNIT_NONE = "anywhere in {area} at any moment {when}"
GEO_STALE_LINE = "Today's map has not been worked out yet; this is {date}'s."
# When the drawing grid's file (GEO_DRAW_DEG) is missing or not the detail file's day, the detail squares are drawn.
GEO_DRAWN_COARSE = "Drawn in {grid}° squares: the {draw}° colours for this day are not ready."
# Drawn finer, a hover or click names the drawn square but reads the detail square that holds it (the founder, 21 Dec):
# this one muted line at the foot of the label and the card says so.
GEO_FINE_FOOT = "Figures for the {deg}° square around it"
GEO_NO_MAP_TITLE = "{name}: no coverage map for today"
GEO_NEWEST_FILE = "The newest coverage file is for {date}"
GEO_UNREADABLE = "The coverage file could not be read"
GEO_MAP_HINT = "Click or tap a tile for its {measure} over the day"
GEO_DAY_NOW = "{day_label} · now {now} UTC"
GEO_FOUR = ("A phone's blue dot comes from its GNSS receiver timing radio signals. Each satellite tracked gives one "
            "distance: <mark>3</mark> pin down the place, a <mark>4th</mark> corrects the receiver's own cheap clock.")
GEO_FOUR_LABELS = ("4 in view: a position", "3 in view: none")
GEO_PDOP = ("Where the satellites sit matters too: bunched in one patch of sky they blur the fix. That blur is "
            "<b>PDOP</b>{q}, and the error is about <span class=\"nut-mono\">PDOP × each satellite's range error"
            "</span>, which the Geometry page works out per satellite every day.")
GEO_METRES = ("Each tile's number is its <b>position error</b>{q}: the 3D error, one standard deviation, of a fix that "
              "weights every satellite in view by its own range error (UERE). Each satellite's UERE is the root-sum-"
              "square of four terms: <b>signal in space</b> ({sis}); <b>ionosphere</b>, measured, the {iono} map of "
              "{iono_day} less the {iono_model}; <b>troposphere</b>, modelled (RTCA DO-229); "
              "<b>receiver noise and multipath</b>, assumed (EU-US ARAIM report). The colours are the "
              "position-error steps Geometry's numbers use.")
# The method's paragraph that explains the measure, and its tooltip's key (TIPS), by measure.
GEO_MEASURE_METHOD = {"pdop": (GEO_PDOP, "pdop"), "metres": (GEO_METRES, "metres")}
GEO_HOW = {"Where": "a {grid}° tile over {area}, its centre's {measure} every {window} min of the UTC day",
           "Drawn": ("in {draw}° squares, each coloured by its own best or worst, worked out at its centre the same "
                     "way; a hover or a click reads the {grid}° tile that holds it"),
           "Position": "{need} or more satellites above the elevation mask{q} of {mask:g}°",
           "Best, average, worst": ("the day's lowest and highest {measure}, and its average over the moments with "
                                    "a position; no position is the worst"),
           "Worked out": "twice a day; this file {made} UTC",
           "Counted": "{counted}"}

# ---- Station-keeping (ui/nutshell_station.py) ----
# The numbers are ui/next_step.py's look ahead (its settings in ui/next_step_settings.py); these are only its words.
# Slot-keeping: the finding names the satellite that reaches its longitude deadband edge first ({date}: "15 December").
SK_DUE = "{name} leaves its longitude deadband about {date} unless it manoeuvres by {last}"
SK_PASSED = "{name}'s latest date to manoeuvre passed on {last}; it leaves its longitude deadband about {date}"
SK_EDGE = "{name} reaches its longitude deadband edge about {date}"
SK_LATER = ("No {constellation} satellite needs an east-west manoeuvre within {window} days to stay inside its longitude deadband; "
            "{name} is first, by {last}")
SK_NONE = "Every {constellation} satellite stays inside its longitude deadband on its present drift"
SK_OUT = {1: "{names} is outside its longitude deadband", 2: "{names} are outside their longitude deadbands"}
# Medium orbit: when the first plane reaches its RAAN limit at today's drift.
SK_PLANE_YEARS = "At today's drift, no {constellation} plane reaches its RAAN limit for about {years:.0f} years"
SK_PLANE_MONTHS = "At today's drift, {constellation} plane {plane} reaches its RAAN limit in about {months:.0f} months"
SK_PLANE_NONE = "At today's drift, no {constellation} plane reaches its RAAN limit within {cap} years"
SK_PLANE_PAST = "{constellation} plane {plane} is past its ±{limit:g}° RAAN limit"
# A satellite kept steadily off the slot in our table (next_step's "confirm"): drawn grey, measured from its station
SK_CONFIRM = "kept steadily off the slot in our table, so measured from where it is kept: slot to confirm"
SK_PICTURE_MAX_DAYS = 180   # the slot picture spans its farthest edge, at least 2 × NEAR_DAYS and at most this
# RAAN, for the medium-orbit card ({constellation}, {spacing} and {limit} from config/meo_nominal.py). Our wording.
SK_RAAN_TIP = ("<b>RAAN</b>, right ascension of the ascending node: where an orbit crosses the equator going north, "
               "measured from a fixed direction in space. {constellation} spaces its orbital planes <b>{spacing:g}°</b> "
               "apart in RAAN. Earth's flattening turns every plane slowly westward, so we compare each plane with the "
               "fitted pattern of equally spaced planes: a plane counts as in place within <b>±{limit:g}°</b> of it, "
               "the dashboard's own tolerance (no document sets one).")

# ---- News (ui/nutshell_news.py) ----
NEWS_DAYS = 90   # the card's span, up to today, when the file reaches that far; the News page's "90 days" filter
# What the method calls each impact (evidence/news_settings.py NEWS_IMPACTS). The first is the one the card counts.
NEWS_ROWS = [("affects service now", "signals and service"), ("changes the constellation", "changes the constellation"),
             ("plans and policy", "plans and policy"), ("background", "background")]
# A story is about jamming or spoofing when a headline says so: "jammed", "jamming", "spoofed", "fake GPS signals", "GPS
# hack", and the same in Polish, French and Spanish. A headline that only says "disrupted" does not count: that can be the Sun.
NEWS_JAMMING = (r"\bjam(?:s|med|ming|mers?)?\b|\bspoof|\b(?:fake|false) (?:GPS|GNSS|signals?)\b|\b(?:GPS|GNSS) (?:hack|interference)|"
                r"\binterference with (?:GPS|GNSS)|fałszow|zagłusz|brouill|leurr|interferencia")
NEWS_NUMBER_WORDS = ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine")
NEWS_TITLE_MOST = "Most news about {name}'s signals is about jamming and spoofing"   # more than half of the stories
NEWS_TITLE = {1: "{n} story{period} is about {name}'s signals or service",
              "other": "{n} stories{period} are about {name}'s signals or service"}
NEWS_TITLE_NONE = ", none about jamming or spoofing"   # after it, when there are stories and none is
# The period, in the title and beside the count: the whole span, or as far back as the file reaches when it keeps too few
# of a constellation's items for that (ui/news.py cut_at), in the News page's words.
NEWS_PERIOD = " in {days} days"
NEWS_PERIOD_CUT = ", back to {date},"
NEWS_COUNT = {"jamming": "stories about its signals or service{period} are about jamming or spoofing",
              "service": "about its signals or service{period}", "none": "about its signals or service{period}, of {n} in all"}
NEWS_COUNT_CUT = "From the newest {n} news items."
NEWS_KEY = {"jamming": "jamming or spoofing", "other": "something else about its signals or service", "none": "about something else"}
NEWS_LINES, NEWS_LINES_LEAD = 3, "Most reported"   # the headlines beside the squares
NEWS_ALIKE = 3   # a headline sharing this many longer words with one already listed tells the same news
NEWS_PLACED = "Placed by the words: {words}"
NEWS_UNPLACED = "It quotes no words for this."
NEWS_UNGRADED = "no source graded yet"
NEWS_TOO_LITTLE = "no source with enough evidence to grade yet"   # its best source is F
NEWS_METHOD_JAMMING = ("A story counts as jamming or spoofing when one of its headlines says so (jammed, spoofed, fake GPS signals). One "
                       "that says only “disrupted” does not count, so the number can be a little low.")
# What evidence/news_stories.py impact() does; {first}, {second}, {third}: the rows in the order it checks them.
NEWS_METHOD = (("News articles are read and sorted by AI. When a reading does not pass our checks, our keyword rules decide: they look" if READER_ON else "Our keyword rules look") +
               " for certain words in a story's headline and, only when the headline has none of them, in its "
               "summary. When words of more than one row match, “{first}” comes first, then “{second}”, then “{third}”. A "
               "story with none of these words goes to “{of_an_id}” when its headline names a satellite, and otherwise to "
               "“{rest}”.")

# One degree of longitude along the geostationary belt, in km (radius 42,164 km × π / 180).
BELT_KM_PER_DEGREE = 735.9

METHOD_KEY, LOST_CLOCKS_ID = "overview_method", "ovh-lost-clocks"   # Overview's help (views/overview.py), and its lost-clocks entry

# ---- Tooltips, by key (ui/nutshell.py q) ----
# Each: (the term, [(what the line is about, the words)], a muted note or "", the picture's key in ui/nutshell.py
# PICTURES or "", its term in the glossary). Read at a glance: one short line each, the numbers in them. {geo}, {tilted}: the longitude deadband
# half-widths in degrees (ui/limits.py); {geo_km}: the geostationary one in km along the belt.
TIPS = {
    "deadband": ("Longitude deadband",
                 [("What", said("deadband")),
                  ("Geostationary", "±{geo:g}°, about {geo_km:.0f} km either way"),
                  ("Inclined geosynchronous", "±{tilted:g}°, measured at the centre of its figure of eight"),
                  ("At the edge", "an east-west manoeuvre must bring it back, or its coverage slides off the region")],
                 "", "deadband", "deadband"),
    "inclination": ("Inclination",
                    [("What", said("inclination")),
                     ("Geostationary", "designed near 0°"),
                     ("Inclined geosynchronous", "NavIC's are designed near 29°"),
                     ("Passes", "scoring 80 or more of 100: for NavIC, within about 0.2° of the design value")],
                    "Further off, the figure of eight grows and the ground track moves.", "inclination", "inclination"),
    "pdop": ("PDOP, position dilution of precision",
             [("What", said("pdop")),
              ("Spread out", "PDOP about 1.5"),
              ("Bunched", "PDOP 6"),
              ("Limit", "6: above it the GPS standard stops counting a place as served")],
             "Position error ≈ PDOP × each satellite's range error (the Geometry page).", "pdop", "pdop"),
    "metres": ("Position error, 3D, one standard deviation",
               [("What", "how far a fix from this constellation alone lands from the true place, at this moment"),
                ("Signal in space", "measured, published, per constellation"),
                ("Ionosphere", "measured map less the broadcast model, single frequency"),
                ("Troposphere", "modelled, RTCA DO-229"),
                ("Receiver", "noise and multipath, assumed, EU-US ARAIM report")],
               "Each satellite is weighted by its own range error; the same geometry as PDOP.", "pdop", "position-error"),
    "mask": ("Elevation mask",
             [("What", said("elevation-mask")),
              ("This map", "{mask:g}°")],
             "", "", "elevation-mask"),
    "dv": ("Δv, delta-v",
           [("What", f"{said('delta-v')}, in m/s"),
            ("Stands for", "propellant spent: the tank is filled once, before launch"),
            ("So", "the more Δv spent a year, the sooner the tank is empty")],
           "", "dv", "delta-v"),
    "grade": ("Source grade (Admiralty code)",
              list(RELIABILITY_GRADES.items()),
              "Grades the outlet's record, not the story. An outlet drops a grade only after a person confirms it "
              f"got {GRADE_FALL_MIN_WRONG} different events wrong.", "", "source-grade"),
}
TIP_COLOURS = {"ok": palette.OK, "warn": palette.WARN, "bad": palette.BAD}
