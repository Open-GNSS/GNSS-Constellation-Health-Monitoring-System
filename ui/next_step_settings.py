"""The numbers behind the "next step" lines (ui/next_step.py), listed in one place for the team to confirm.

Physical constants live in analysis/forecast_settings.py (Soop, Handbook of Geostationary Orbits). Everything here is
OUR CHOICE: a first proposal, each to be confirmed by the team.
"""

# Where the satellite is and how fast it drifts now: a fit to the newest element sets.
FIT_DAYS = 7                    # use the element sets of the last this many days ...
FIT_MIN_RECORDS = 3             # ... at least this many, since its last east-west burn ...
FIT_MIN_SPAN_DAYS = 1.5         # ... spread over at least this long, else the look ahead waits ("settling")
STALE_ORBIT_DAYS = 10           # newest element set older than this: no look ahead
STATION_DAYS = 90               # its station: the median position over this many days while parked (drift under 0.25 deg/day)
STATION_MIN_RECORDS = 5
CONFIRM_SPAN_SLACK_DAYS = 10    # "parked 90 days": the records cover at least STATION_DAYS less this
CONFIRM_SHARE_NEAR = 0.8        # and this share of them lie within a box of its station: steady, not drifting past

# Its own box, from its routine east-west burns (analysis/burn_classes.py)
MIN_ROUTINE_BURNS = 3           # routine east-west burns in the last year needed to infer it
OWN_BOX_FALLBACK_SHARE = 0.8    # fewer than that: assume this share of our box

# What "due" means
NEAR_DAYS = 30                  # "nothing due" looks this far ahead
SOON_DAYS = 7                   # a burn or edge this near is marked
DATE_SPREAD_SHARE = 0.05        # the date is shown as a range: plus or minus this share of the days ahead ...
DATE_SPREAD_MIN_DAYS = 1        # ... and at least this many days

# Fuel (a class-level guess; the operator's real budget is not public)
DESIGN_LIFE_YEARS = 15          # typical for a GEO or IGSO navigation satellite bus
FUEL_MIN_DAYS = 90              # fewer days of history than this: no yearly rate
YEARS_CAP = 30                  # "years left" above this is shown as "more than 30"

# What each column of the Δv table (ui/outlook.py fuel) is worked out from, written under its head so the page says it
# without a tooltip: {column: words}. yearly: the class's yearly budget in m/s; prior and reserve: what it is made of;
# budget: that over the design life; raise_: the end-of-life raise kept back.
FUEL_NOTES = {
    "spent": ("Full bar: {yearly:g} m/s a year, the yearly station-keeping budget assumed for this class of satellite "
              "({prior:g} m/s + {reserve:.0%} reserve). Not this satellite's own figure, which operators do not publish. "
              "Amber: over it."),
    "left": ("({life}-year design life × {yearly:g} m/s = {budget:g} m/s, ±35%) − Δv spent since launch at this year's "
             "rate − the end-of-life raise ({raise_} m/s), ÷ this year's rate. An estimate, not a measurement."),
    "tilt": "Its inclination now against its target. Green: within its tolerance; ends: twice the tolerance off.",
}
FUEL_OWN = "of {yearly:.0f} m/s a year: its operator's own budget over its design life"   # a row with its own budget
FUEL_OWN_NOTE = " {n} here use their operator's own budget instead, said on their row."

# The burn timeline's ghost marks
GHOST_HORIZON_DAYS = 45

# Satellite tile lines (ui/next_step.py tile_line): the date first, as a tile holds two lines and cuts off the rest
TILE_EXPECTED = "E-W manoeuvre expected {when}"
TILE_LEAVES = "Manoeuvre by {day}, or it leaves its deadband in {edge} d"
TILE_PASSED = "Latest date to manoeuvre passed on {day}; deadband edge in {edge} d"

# Why a satellite has no next manoeuvre worked out, by ui/next_step.py satellite_forecast status
NOT_DATED = {"settling": "manoeuvred recently", "stale": "too little recent orbit data",
             "no_data": "too little recent orbit data", "no_slot": "no listed slot"}

# The two dates the look ahead gives a satellite, as every picture and tooltip names them (ui/outlook.py,
# ui/figures/forecast_marks.py, ui/station_settings.py). Never "last chance" on its own: it is the last day an
# east-west manoeuvre can still keep the satellite inside its longitude deadband.
EXPECTED_WORDS = {"expected": "expected east-west manoeuvre", "latest": "latest date for an east-west manoeuvre"}
EXPECTED_TERM, LATEST_TERM, EDGE_TERM = "Expected east-west manoeuvre", "Latest date to manoeuvre", "Deadband edge reached"
LATEST_MEANS = "the last day an east-west manoeuvre still keeps it inside its longitude deadband"
# The outlook's key (ui/outlook.py): (colour, what the mark is, its shape)
OUTLOOK_KEY = [("var(--accent)", "expected east-west manoeuvre: the date its own cycle puts it, give or take"),
               ("var(--warn)", "latest date to manoeuvre: " + LATEST_MEANS, "square"),
               ("var(--bad)", "deadband edge reached, if it does not manoeuvre", "diamond")]

# Medium orbit: years until a plane reaches its limit
STEADY_DEG_PER_YEAR = 0.005     # a plane moving slower than this is "steady"
MEO_YEARS_CAP = 50
