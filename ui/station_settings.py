"""The Station-keeping page's words (views/station_keeping.py, ui/station_story.py), in one place.

The page reads as three chapters. Each opens with a declaration: a finding worked out from today's data and written into
one of the sentences below. Then its picture, one plain line, and what every term means in a tooltip. Every limit quoted
in a tooltip is read from the settings the analysis itself uses (analysis/burn_class_settings.py,
analysis/forecast_settings.py, ui/figures/burns_settings.py, ui/limits.py), never typed again here.
"""
from analysis import burn_class_settings as S
from analysis.forecast_settings import (
    DASHBOARD_BOX_GEO_DEG, DASHBOARD_BOX_TILTED_DEG, FUEL_PRIOR_M_S_PER_YEAR, FUEL_PRIOR_RESERVE, NS_DV_PER_DEG,
    PLANNING_LEAD_DAYS,
)
from ui import limits
from ui import next_step_settings as N
from ui.burn_groups import OFF, OPEN, PLANNED, RESPONSE, ROUTINE
from ui.figures import burns_settings as B

# ---- the three chapters: (number, name) -------------------------------------------------------------------------------
HISTORY, PATTERNS, AHEAD = (1, "Burn detection and history"), (2, "Burn patterns and safety limits"), \
    (3, "Projections, estimates and analysis")

# ---- chapter 1: how a burn is found, and every burn found ------------------------------------------------------------
FOUND = "{names}: {found} found in {days} days of orbit records, {ew} east-west and {ns} north-south"
FOUND_NONE = "{names}: no manoeuvre found in {days} days of orbit records"
DETECT_TITLE = "A manoeuvre is found as a step in the orbit records"
DETECT_LINE = ("A manoeuvre changes the orbit at once, so it shows as a step between two consecutive element sets "
               "(CelesTrak, Space-Track GP history): a step in the semi-major axis is the {ew} kind, a step in the "
               "inclination the {ns} kind.")
# the two panels of the picture: (what is plotted, the step's symbol, the kind found); medium: what the kinds are called
# in a medium orbit, where no longitude is held
DETECT_PANELS = {"east-west": ("Semi-major axis", "Δa"), "north-south": ("Inclination", "Δi")}
DETECT_HOLDS = "holds for {n} more"
# The rule, for the page's help (ui/forecast_explainer.py): (term, the rule), the thresholds in use (the gear's
# settings) written in
DETECT_RULE = [
    ("Step", "|Δa| ≥ {sma:g} km for an east-west manoeuvre, |Δi| ≥ {inc:g}° for a north-south one, between two "
             "consecutive element sets, each smoothed by the median of three"),
    ("Stands out", "robust z-score of the step ≥ {z:g}: z = 0.6745 · (Δ − median Δ) / MAD, over the satellite's own "
                   "steps"),
    ("Holds", "the median of the {n} element sets after it differs from the median of the {n} before it by the same "
              "threshold, so a single bad record is not a manoeuvre"),
    ("Dated", "between the two element sets the step lies across: the manoeuvre is somewhere inside that window"),
]
TIMELINE_MOST = "{name} manoeuvred most often: {n} times in {days} days"
TIMELINE_QUIET = "no manoeuvre found for {names}"
TIMELINE_NONE = "No manoeuvre found for any satellite shown"
TIMELINE_READ = ("One row per satellite, time running left to right up to now; each mark is one manoeuvre found. Right "
                 "of now are the east-west manoeuvres expected next. Hover or tap a mark for its date, its size and "
                 "why it has its class.")
TIMELINE_RANGE = "Every orbit record held is drawn; the time range chosen at the top, {window}, sets the list under it."
NO_BURN = "no burn found in {days} days of records"
SINCE_HEAD = "since last<br>east-west"
SINCE_MEANS = "Days from the last east-west manoeuvre of each satellite to its newest element set"
EVERY_BURN = "Every manoeuvre found in the last {window}"

# The timeline's key, group by group: (heading, [(mark's class, words, key into TERMS)]). The marks are drawn by
# ui/theme.css (.tm) as Plotly draws them on the timeline (ui/burn_groups.py GROUP_SYMBOL).
KEY = [
    ("Shape: the kind of manoeuvre", [("tm kind", "east-west", "east-west"), ("tm kind ns", "north-south", "north-south")]),
    ("Fill: what it was", [("tm routine", "routine", ROUTINE), ("tm planned", "relocation or end of life", PLANNED),
                           ("tm response", "correction", RESPONSE), ("tm off", "atypical size or direction", OFF),
                           ("tm open", "class uncertain", OPEN)]),
    ("Lines", [("tl", "current cycle, since the last east-west manoeuvre", "cycle"),
               ("tl over", "longer than its usual interval", "cycle"), ("tl now", "now", "now")]),
    ("Right of now: expected, east-west", [("tm exp", "expected manoeuvre", "expected"),
                                           ("tm latest", "latest date to manoeuvre", "latest")]),
]

_BAND = f"{S.SIZE_BAND[0]:g} to {S.SIZE_BAND[1]:g} times its own median"
# What every term means: {key: (bold lead, [(term, short line with the numbers)], muted note)}
TERMS = {
    "east-west": ("East-west manoeuvre", [
        ("Changes", "the semi-major axis, and with it how fast the satellite drifts in longitude"),
        ("Holds", "the longitude inside its deadband"),
        ("Costs", "a few m/s or less each")], ""),
    "north-south": ("North-south manoeuvre", [
        ("Changes", "the inclination, the orbit's tilt to the equator"),
        ("Holds", "the inclination near its target"),
        ("Costs", f"about {NS_DV_PER_DEG:.0f} m/s per degree: the costliest kind")], ""),
    ROUTINE: ("Routine: like its own earlier manoeuvres", [
        ("Interval", f"inside the middle half of its earlier intervals, widened by {S.INTERVAL_MARGIN:.0%}"),
        ("Size", _BAND),
        ("Direction", "reverses the drift while inside its longitude deadband"),
        ("North-south", f"moves the inclination towards its target, {S.NS_MIN_GAP_DAYS} days or more after the last")],
        "Counted as routine."),
    PLANNED: ("Relocation or end of life: a planned move", [
        ("Relocation", f"two opposite manoeuvres of {S.RELOCATION_MIN_KM:g} km or more, drifting "
                       f"{S.RELOCATION_MIN_DRIFT:g}° a day or faster between them"),
        ("End of life", "a raise that ends at graveyard altitude")],
        "Counted neither as routine nor as irregular."),
    RESPONSE: ("Correction: the satellite was already off before the burn", [
        ("Outside its deadband", f"more than ±{S.BOX_GEO:g}° (geostationary) or ±{S.BOX_TILTED:g}° (inclined) from "
                                 "where it is kept"),
        ("Drifting fast", f"more than {S.DRIFT_TOLERANCE_GEO:g}° a day (geostationary)"),
        ("Cluster", f"{S.CLUSTER_BURNS} or more east-west manoeuvres within {S.CLUSTER_DAYS} days"),
        ("Reversal", f"an opposite east-west manoeuvre within {S.QUICK_REVERSAL_DAYS} days"),
        ("North-south", "its inclination was beyond its limit")],
        "Each mark's card names which of these it answered. Counted as irregular."),
    OFF: ("Atypical size or direction", [
        ("Direction", "an east-west manoeuvre that does not reverse the drift"),
        ("Size", f"outside {_BAND}")],
        "Counted as irregular."),
    OPEN: ("Class uncertain: found, but counted neither way", [
        ("Too early", f"fewer than {S.MIN_PRIORS} earlier manoeuvres of its own in the record, so it was compared "
                      "with other satellites' and the result has low confidence"),
        ("Interval only", "its size and direction are routine; only the interval since the one before is outside its "
                          "usual range"),
        ("Undecided", "its drift before the burn was too small to give a direction")],
        "It is a manoeuvre found in the records, so it is drawn; each mark's card names which of these applies."),
    "cycle": ("Current cycle", [
        ("From", "its last east-west manoeuvre"),
        ("To", "its newest element set"),
        ("Amber", "longer than three in four of its earlier intervals")], ""),
    "now": ("Now", [("Left of it", "manoeuvres found in the orbit records"),
                    ("Right of it", "east-west manoeuvres expected, from the drift fitted to the newest element sets")], ""),
    "expected": ("Expected east-west manoeuvre", [
        ("Kind", "east-west: it holds the longitude"),
        ("Date", "when its drift reaches the edge of the narrower band its own routine manoeuvres keep it in"),
        ("Size", "the Δa and Δv that send it back across that band: on each mark's card"),
        ("No size yet", f"with fewer than {N.MIN_ROUTINE_BURNS} routine manoeuvres in a year, "
                        f"{N.OWN_BOX_FALLBACK_SHARE:g} of the deadband is assumed")],
        "It changes if the operator manoeuvres first."),
    "latest": ("Latest date to manoeuvre", [
        ("Means", "the last day an east-west manoeuvre still keeps the satellite inside its longitude deadband"),
        ("Date", f"the day its drift reaches the deadband edge, less {PLANNING_LEAD_DAYS} days to plan"),
        ("After it", "the satellite leaves its deadband, and the correction costs more Δv each day")],
        "It changes if the operator manoeuvres first."),
    "deadband": ("Longitude deadband: the safety limit", [
        ("Is", "how far east or west of its slot a satellite may sit before it must manoeuvre back"),
        ("Geostationary", f"±{DASHBOARD_BOX_GEO_DEG:g}°, about 370 km either way"),
        ("Inclined", f"±{DASHBOARD_BOX_TILTED_DEG:g}°, at the centre of its figure of eight"),
        ("Gauge", "the shaded half is the deadband, the dot the satellite's longitude today")], ""),
    "interval": ("Interval between east-west manoeuvres", [
        ("Number", "the median of the days between one east-west manoeuvre and the next"),
        ("Steady", f"the middle half of its intervals spans at most {B.BURN_REGULAR_MAX_IQR_SHARE:.0%} of the median"),
        ("Uneven", "the middle half spans more than that"),
        ("Too few", f"fewer than {B.BURN_MIN_FOR_PATTERN} east-west manoeuvres in the record")], ""),
    "this-cycle": ("This cycle, on one scale of days for every satellite", [
        ("Bar", "days since its last east-west manoeuvre, up to now"),
        ("Shaded", "its usual interval: the middle half of its earlier intervals"),
        ("Line", "its median interval"),
        ("Amber", "now is past its usual interval")], ""),
    "classes": ("What its manoeuvres were, last 365 days", [
        ("Passes", f"no correction or atypical manoeuvre in the last {limits.CARE_RECENT_DAYS} days, and at most "
                   f"{limits.CARE_MAX_SHARE:.0%} of those counted"),
        ("Too few", f"fewer than {limits.CARE_MIN_JUDGED} manoeuvres counted"),
        ("Counted", "routine, correction and atypical; not a relocation, an end-of-life raise or a class uncertain")], ""),
}

# ---- chapter 2: the rhythm, the deadband, and what was routine --------------------------------------------------------
RHYTHM = "{names}: {steady} of {n} satellites on a steady east-west rhythm, every {span} days"
RHYTHM_NONE = "{names}: no satellite has a steady east-west rhythm in these records"
INSIDE = "; {inside} of {known} inside the longitude deadband today"
PATTERN_WORDS = {"regular": ("steady", "ok"), "irregular": ("uneven", "warn"), "too few": ("too few", "idle")}
PATTERN_HEADS = [("East-west interval", "interval"), ("This cycle", "this-cycle"), ("Longitude deadband", "deadband"),
                 ("Manoeuvre classes", "classes")]
PATTERN_LINE = ("An east-west manoeuvre turns the satellite's drift back across its longitude deadband, so a satellite "
                "that is looked after manoeuvres at even intervals and stays inside it.")
CARE_WORDS = {True: ("passes", "ok"), False: ("does not pass", "warn"), None: ("too few to rate", "idle")}
NO_POSITION = {"no_slot": "no slot listed for it", "no_data": "too few element sets to fit its longitude",
               "stale": f"its newest element set is over {N.STALE_ORBIT_DAYS} days old",
               "settling": f"it manoeuvred less than {N.FIT_MIN_SPAN_DAYS:g} days ago: its drift is not yet readable"}
RECORD = "{routine} of {decided} manoeuvres counted in the last 365 days were routine"
RECORD_NOT = "; the {n} that were not: {who}"
RECORD_NONE = "No manoeuvre of the last 365 days could be counted as routine or irregular yet"
RECORD_LINE = ("Not routine means a correction, or a manoeuvre of atypical size or direction: each word in the key "
               "opens what was tested.")
SCORE_TABLE = "Days since each satellite's last manoeuvre, as the score reads them"

# ---- chapter 3: what is expected next, and what it costs --------------------------------------------------------------
AHEAD_LINE = ("Each satellite's next east-west manoeuvre is dated twice from its drift today: when its own cycle "
              "expects it, and the latest date that still keeps it inside its longitude deadband.")
AHEAD_NONE = "{names}: no next manoeuvre can be dated from these orbit records yet"
FUEL_LEAST = "{name} has the least station-keeping propellant left by this estimate: {years}"
FUEL_PLENTY = "Every satellite has more than {years} years of station-keeping propellant left by this estimate"
FUEL_RATE = "Δv spent on station-keeping in the last 365 days, per satellite"
FUEL_LINE = (f"Years left is an estimate, not a measurement. It assumes a typical station-keeping budget for the class "
             f"({N.DESIGN_LIFE_YEARS}-year design life at {FUEL_PRIOR_M_S_PER_YEAR * FUEL_PRIOR_RESERVE:g} m/s a year, "
             "±35%), less what this year's Δv rate would have spent since launch. An operator's own budget replaces "
             "it where one is published.")

# ---- a medium-orbit constellation: the same three chapters, where they apply ------------------------------------------
MEDIUM_WORDS = {"east-west": "along-track", "north-south": "out-of-plane"}
MEDIUM_FOUND = "{name}: {found} found in the last {window}"
MEDIUM_NONE = "No manoeuvre found for {name} in the last {window}"
MEDIUM_NONE_EVER = "No manoeuvre found for {name} in any of its orbit records"
MEDIUM_TOO_SHORT = "{name}: too little orbit history to find a manoeuvre yet"
MEDIUM_LINE = ("{name} holds no longitude slot (medium orbit), so there is no east-west or north-south station-keeping: "
               "each satellite keeps its place along its plane with rare {along}.")
MEDIUM_PLANES = "{name}: no plane's RAAN offset is worked out from these orbit records yet"
MEDIUM_AHEAD = "{name}: nothing to project yet"
MEDIUM_AHEAD_LINE = ("A medium-orbit satellite holds no longitude deadband, so no next manoeuvre is dated; the years each "
                     "plane takes to reach its RAAN limit are with its planes, above.")
