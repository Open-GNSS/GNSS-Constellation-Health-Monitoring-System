"""The words of Overview's cards (ui/nutshell.py) and the tooltips they open, named once.

Tooltips follow one rule: a reader opens one to make the term easier, so it gives the term's real numbers and, where
one helps, a picture; a definition alone is not enough. Example values in a tooltip are said to be examples.
"""
from ui import palette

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
          "A new satellite is scored once it is parked in its slot; its burn pattern (upkeep and regularity) waits until "
          "it has been parked {settling} days. One set aside is not scored.",
          "Every measure reads the latest orbit records; when they are old, the score is as old as they are."]

# ---- Health (ui/nutshell_health.py) ----
# What a measure says when every scored satellite passes it, and when some do not ({n} of {of}). "slot": a satellite
# held over one longitude; "plane": one in a medium orbit, held in step in its plane.
PASS = {"clock": "its clocks are within limits", "station": "every satellite is at its assigned position",
        "orbit": "every orbit is as designed", "care": "no irregular burns",
        "usable": "its operator has every counted satellite in service"}
FAIL = {"slot": {"clock": "{n} of {of} clocks are outside limits",
                 "station": "{n} of {of} satellites have drifted from their assigned positions",
                 "orbit": "{n} of {of} satellites are off their designed inclination",
                 "care": "{n} of {of} satellites made irregular burns",
                 "usable": "its operator marks {n} of {of} not usable"},
        "plane": {"clock": "{n} of {of} clocks are outside limits",
                  "station": "{n} of {of} satellites are out of step in their planes",
                  "orbit": "{n} of {of} satellites are off their designed orbit",
                  "care": "{n} of {of} satellites made irregular burns",
                  "usable": "its operator marks {n} of {of} not usable"}}
MEASURE_NAMES = {"clock": "Clock", "station": "Station", "orbit": "Orbit", "care": "Burns",
                 "usable": "In service, by its operator"}
# What each check asks of a satellite, said exactly ("slot" and "plane" as above). ui/limits.py holds the numbers.
ASKS = {"slot": {"clock": "each clock message lands within {clock_ns:.0f} ns, {clock_m:.0f} m of range, of what the one before predicted",
                 "station": "it is at its assigned longitude: within ±{geo:g}° for a geostationary satellite, ±{tilted:g}° for the "
                            "centre of an inclined one's figure of eight, and not drifting away",
                 "orbit": "its tilt to the equator, the inclination, is within {inc:g}° of what its slot is designed for",
                 "care": "no irregular thruster burn in the last {care_days} days, and no more than {care_share:.0%} of the "
                         "year's burns irregular"},
        "plane": {"clock": "each clock message lands within {clock_ns:.0f} ns, {clock_m:.0f} m of range, of what the one before predicted",
                  "station": "it keeps its spacing from its neighbours in its orbital plane",
                  "orbit": "its plane, inclination, height and eccentricity each score in the top band",
                  "care": "no irregular thruster burn in the last {care_days} days, and no more than {care_share:.0%} of the "
                          "year's burns irregular"}}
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
HEALTHY_FROM = 80          # a satellite's own score from which it counts as healthy (ui/system_summary.py)
# The funnel (ui/nutshell_health.py funnel): a row per step, a square per satellite; the words open on each square.
FUNNEL_STEPS = {"tracked": "Tracked", "scored": "Scored", "slot": "In position", "plane": "In step in its plane",
                "healthy": f"Score ≥ {HEALTHY_FROM}, in position"}
FUNNEL_SAYS = {"tracked": "tracked", "scored": "scored", "set_aside": "set aside: not scored",
               "new": "new since {date}: scored once settled in its slot",
               "in": {"slot": "inside its longitude deadband", "plane": "in step in its plane"},
               "off": {"slot": "outside its longitude deadband", "plane": "out of step in its plane"},
               "unjudged": "position not judged", "healthy": "score {score}: healthy",
               "low": "score {score}: below {low}", "earlier": "out at an earlier step"}
FUNNEL_KEY = [("ok", "passes"), ("drop", "drops out here"), ("idle", "not judged"), ("out", "out at an earlier step")]

# ---- Geometry (ui/nutshell_geometry.py) ----
# Served: a GNSS receiver using this constellation alone gets a position. It needs GEO_MIN_SATS above the elevation
# mask (3 for its place, a 4th for its own clock) and PDOP at most GEO_MAX_PDOP, the GPS Standard Positioning Service
# line (the "pdop" tooltip). The mask is the Geometry page's (ui/geometry_settings.py ELEVATION_MASK_DEG).
GEO_MIN_SATS = 4
GEO_MAX_PDOP = 6.0
GEO_HOURS, GEO_STEP_MINUTES = 24, 30   # the last day, every 30 minutes
# The grid, in degrees: a cell is served the share of the day its centre is. Our choice, for one cheap computation an
# hour: a regional area has about 100 cells, the world 648.
GEO_GRID_DEG = {"regional": 5, "global": 10}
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
GEO_BANDS = {"ok": 0.98, "warn": 0.90}   # share of the day served: ok from 98%, warn from 90%, bad under
# BeiDou's two parts are one constellation to a receiver, so its card counts them together, with each part alone as a
# what-if: {part: its button}. Loading the other part is one cached ui/data.py load.
GEO_BEIDOU = {"BeiDou-3 MEO": "Medium orbit only", "BeiDou-3": "Inclined and geostationary only"}
GEO_BEIDOU_ALL, GEO_BEIDOU_NAME = "All", "BeiDou"
GEO_BEIDOU_PARTS = {"BeiDou-3 MEO": "BeiDou's medium orbit satellites",
                    "BeiDou-3": "BeiDou's inclined and geostationary satellites"}
GEO_TITLE = {"none": "{name} alone gives no position anywhere in {area} today",
             "all": "{name} alone gives a position everywhere in {area}, all day",
             "some": "{name} alone gives a position over {pct} of {area} today"}
GEO_AREA_IN_TITLE = {"regional": "its service area", "global": "the world"}
GEO_UNIT = "of {area} could fix a position from {name} alone, over the 24 h to {end}"
GEO_IN_SERVICE = "In service: {names}"
GEO_STATUS_NOT_READ = "Operating status not read; counted: {names}"
GEO_WHAT_IF = "What if {names}, not known to be in service, were counted: {n}"
GEO_SHORT = ("A position needs <mark>{need} satellites</mark>; {name} has <mark class=\"bad\">{n} in service</mark>. "
             "Receivers in its area get a position only by mixing it with GPS and the others.")
GEO_SERVED = ("A place is served when <mark>{need} or more satellites</mark> are above {mask:g}° and PDOP{q} is "
              "<mark>{pdop:g} or less</mark>, a position error of about {metres:g} m.")
GEO_KEY = [("ok", "≥ 98% of the day"), ("warn", "90–98%"), ("bad", "under 90%, or none")]
GEO_RING = "ring: a city outside the area, with its share"
GEO_FOUR = ("A phone's blue dot comes from its GNSS receiver timing radio signals. Each satellite tracked gives one "
            "distance: <mark>3</mark> pin down the place, a <mark>4th</mark> corrects the receiver's own cheap clock.")
GEO_FOUR_LABELS = ("4 in view: a position", "3 in view: none")
GEO_PDOP = ("Where the satellites sit matters too: bunched in one patch of sky they blur the fix. That blur is "
            "<b>PDOP</b>{q}, and the error is about <span class=\"nut-mono\">PDOP × {uere:g} m</span>.")
GEO_HOW = {"Where": "a point every {grid}° over {area}, every {step} minutes over the last {hours} h",
           "Served": "{need} or more satellites above {mask:g}° elevation and PDOP ≤ {pdop:g}, the GPS Standard "
                     "Positioning Service line",
           "Share": "<span class=\"nut-mono\">Σ cos(lat)·served / Σ cos(lat)</span>: each point counts for the area "
                    "it stands for"}

# ---- Station-keeping (ui/nutshell_station.py) ----
# The numbers are ui/next_step.py's look ahead (its settings in ui/next_step_settings.py); these are only its words.
# Slot-keeping: the finding names the satellite that reaches its longitude deadband edge first ({date}: "15 December").
SK_DUE = "{name} leaves its longitude deadband about {date} unless it manoeuvres by {last}"
SK_EDGE = "{name} reaches its longitude deadband edge about {date}"
SK_LATER = "No {constellation} satellite reaches its longitude deadband edge within {window} days; {name} is first, in about {days} days"
SK_NONE = "Every {constellation} satellite stays inside its longitude deadband on its present drift"
SK_OUT = {1: "{names} is outside its longitude deadband", 2: "{names} are outside their longitude deadbands"}
# Medium orbit: the plane whose RAAN offset is the largest share of its limit.
SK_PLANE = "{constellation} plane {plane} sits closest to its RAAN limit: {offset:.1f}° of ±{limit:g}°"
SK_PLANE_PAST = "{constellation} plane {plane} is past its ±{limit:g}° RAAN limit"
# A satellite kept steadily off the slot in our table (next_step's "confirm"): drawn grey, measured from its station
SK_CONFIRM = "kept steadily off the slot in our table, so measured from where it is kept: slot to confirm"
# Why a satellite is left out of the picture, by ui/next_step.py satellite_forecast status
SK_NOT_DRAWN = {"settling": "manoeuvred recently", "stale": "too little recent orbit data",
                "no_data": "too little recent orbit data", "no_slot": "no listed slot"}
SK_PICTURE_MAX_DAYS = 180   # the slot picture spans its farthest edge, at least 2 × NEAR_DAYS and at most this
# RAAN, for the medium-orbit card ({constellation}, {spacing} and {limit} from config/meo_nominal.py). Our wording.
SK_RAAN_TIP = ("<b>RAAN</b>, right ascension of the ascending node: where an orbit crosses the equator going north, "
               "measured from a fixed direction in space. {constellation} spaces its orbital planes <b>{spacing:g}°</b> "
               "apart in RAAN. Earth's flattening turns every plane slowly westward, so we compare each plane with the "
               "fitted pattern of equally spaced planes: a plane counts as in place within <b>±{limit:g}°</b> of it, "
               "the dashboard's own tolerance (no document sets one).")

# ---- News (ui/nutshell_news.py) ----
NEWS_DAYS = 90   # the picture's span, up to today; the News page's "90 days" filter
# The rows, top to bottom: (impact in evidence/news_settings.py NEWS_IMPACTS, label, what it holds, tone: a ui/palette
# colour by its lower-case name). {name} is the constellation.
NEWS_ROWS = [("affects service now", "affects service",
              "the signal users get <b>now</b>: an outage, an operator notice, a restoration", "bad"),
             ("changes the constellation", "changes the constellation",
              "a satellite <b>arrives, moves or leaves</b>: launch, reaching its slot, entering or leaving service", "warn"),
             ("plans and policy", "plans and policy",
              "what is <b>decided for later</b>: orders, contracts, the next generation, spectrum", "accent"),
             ("background", "background", "about {name}, but none of the three", "idle")]
NEWS_NUMBER_WORDS = ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine")
NEWS_TITLE = {1: "{n} story in {days} days says {name}'s service changed",
              "other": "{n} stories in {days} days say {name}'s service changed"}
NEWS_COUNT_UNIT = "about the signal users receive: outages, advisories, restorations"
NEWS_NEWEST = "Newest affecting service:"
NEWS_KEY_LEAD = ("Each dot is <mark>one story</mark>; a bigger dot, more outlets. Hover or tap a dot for the story and "
                 "<mark>the words that placed it</mark>.")
NEWS_PLACED = "Placed by the words: {words}"
NEWS_UNPLACED = "No word of the three rows above matched."
NEWS_UNGRADED = "no source graded yet"
NEWS_AXIS = "fits two rows: the higher wins"
NEWS_TODAY = "Today · {date}"
NEWS_PICTURE = "Stories about {name} over the last {days} days, by what they change, up to today"
NEWS_METHOD = ("The rows are placed by word rules today (evidence/news_settings.py NEWS_IMPACTS). A model replaces them in "
               "a planned pull request: Cloudflare Workers AI, called only when the news job fetches new stories. The "
               "full method is written then.")

# One degree of longitude along the geostationary belt, in km (radius 42,164 km × π / 180).
BELT_KM_PER_DEGREE = 735.9

# ---- Tooltips, by key (ui/nutshell.py q) ----
# Each: (the term, [(what the line is about, the words)], a muted note or "", the picture's key in ui/nutshell.py
# PICTURES or ""). Read at a glance: one short line each, the numbers in them. {geo}, {tilted}: the longitude deadband
# half-widths in degrees (ui/limits.py); {geo_km}: the geostationary one in km along the belt.
TIPS = {
    "deadband": ("Longitude deadband",
                 [("What", "the east-west range around its assigned longitude (its slot) a satellite must stay inside"),
                  ("Geostationary", "±{geo:g}°, about {geo_km:.0f} km either way"),
                  ("Inclined geosynchronous", "±{tilted:g}°, measured at the centre of its figure of eight"),
                  ("At the edge", "an east-west manoeuvre must bring it back, or its coverage slides off the region")],
                 "", "deadband"),
    "inclination": ("Inclination",
                    [("What", "the tilt of the orbit to the equator"),
                     ("Geostationary", "designed near 0°"),
                     ("Inclined geosynchronous", "NavIC's are designed near 29°"),
                     ("Counted right", "within 1° of the design value")],
                    "Further off, the figure of eight grows and the ground track moves.", "inclination"),
    "pdop": ("PDOP, position dilution of precision",
             [("What", "how much the satellites' spread across the sky multiplies each range error into position error"),
              ("Spread out", "PDOP about 1.5: position error near 8 m"),
              ("Bunched", "PDOP 6: near 30 m"),
              ("Limit", "6: above it the GPS standard stops counting a place as served")],
             "Position error ≈ PDOP × 5 m assumed range error.", "pdop"),
    "dv": ("Δv, delta-v",
           [("What", "the change in speed the thrusters give the satellite, in m/s"),
            ("Stands for", "propellant spent: the tank is filled once, before launch"),
            ("So", "the more Δv spent a year, the sooner the tank is empty")],
           "", "dv"),
    "grade": ("Source grade (Admiralty code)",
              [("A", "the operator itself"),
               ("B", "an intergovernmental or scientific body"),
               ("C", "specialist press")],
              "Grades the outlet's record, not the story. An outlet drops a grade only after 3 of its checked claims "
              "are found wrong.", ""),
}
TIP_COLOURS = {"ok": palette.OK, "warn": palette.WARN, "bad": palette.BAD}
