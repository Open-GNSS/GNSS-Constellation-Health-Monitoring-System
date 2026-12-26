"""The Station-keeping page's words (views/station_keeping.py, ui/station_story.py), in one place.

The page reads as three chapters. Each opens with a declaration: a finding worked out from today's data and written into
one of the sentences below. Then its picture, one plain line, and what every term means in a tooltip (TERMS), its rule in full in the page's
help (RULES). Every limit quoted is read from the settings the analysis itself uses (analysis/burn_class_settings.py,
analysis/forecast_settings.py, ui/figures/burns_settings.py, ui/limits.py), never typed again here.
"""
from analysis import burn_class_settings as S
from analysis.forecast_settings import (
    DASHBOARD_BOX_GEO_DEG, DASHBOARD_BOX_TILTED_DEG, NS_DV_PER_DEG, PLANNING_LEAD_DAYS,
)
from ui import limits
from ui import next_step_settings as N
from ui.burn_groups import OFF, OPEN, PLANNED, RESPONSE, ROUTINE
from ui.figures import burns_settings as B
from ui.glossary_settings import said

# ---- the three chapters: (number, name) -------------------------------------------------------------------------------
HISTORY, PATTERNS, AHEAD = (1, "Manoeuvre detection and history"), (2, "Manoeuvre patterns and safety limits"), \
    (3, "Projections, estimates and analysis")

# ---- chapter 1: every burn found in the time range chosen at the top ({window}: "90 days"). The heading, the timeline's
# axis, its finding and the list under it all take that one range. How a burn is found is in the page's help. ----------
FOUND = "{names}: {found} found in the last {window}, {ew} east-west and {ns} north-south"
FOUND_NONE = "{names}: no {what} found in the last {window}"   # what: "manoeuvre", or "station-keeping manoeuvre"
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
    ("Dated", "by the end of the window it fell in, the first element set after it; the manoeuvre is somewhere between that "
              "one and the element set before, and its card on the timeline gives both"),
]
TIMELINE_MOST = "{name} manoeuvred most often: {times} in the last {window}"   # times: "6 times", "2 times each" for a tie
TIMELINE_ONCE = "{name} manoeuvred once in the last {window}"                   # nothing is "most often" at one each
# a satellite set aside: one line under the timeline, since it is never the finding above it
ASIDE = "set aside, not scored"
ASIDE_RAISED = "raised {km:,.0f} km out of its slot between {first} and {last}; set aside, not scored"
SAME_STEP = "same step, also "   # the list: one step found in both kinds is one row's manoeuvre twice, so the second says so
TIMELINE_QUIET = "no manoeuvre found for {names}"
TIMELINE_NONE = "No manoeuvre found for any satellite shown in the last {window}"
NO_BURN = "no manoeuvre found in the last {days} days"   # days: the range, or the satellite's own records when shorter
# A new satellite's manoeuvres before it parked (analysis/history_run.commissioning_burns): found the same way, but
# they raised its orbit and stopped its drift at its slot, so they are not station-keeping and are not scored.
COMMISSIONING = "orbit raising or drift to its slot"
COMMISSIONING_COUNTED = "found, not station-keeping, not scored"
COMMISSIONING_KEY = ("Before it parked", [("tm comm", f"{COMMISSIONING}: {COMMISSIONING_COUNTED}", "commissioning")])
PARKED = "parked {day}"
FOUND_ALSO = ", and {n} while {names} {was} raised and parked"          # after the heading's station-keeping count
# one line per such satellite under the timeline: what is true of its row, with the numbers
RAISED = "{found} on its way to its slot, {days}"
RAISED_PARKED = "; {since} since it parked on {day} ({ago} days)"      # since: "no station-keeping manoeuvre", or how many
RAISED_ON_WAY = "; it has not parked yet"
# why its usual east-west interval is not known yet (the pattern table's tooltip): (term, words)
NEW_LEAD = "{name}: east-west interval not known yet"
NEW_PARKED = [("Station-keeping record", "starts on the day it parked, {day}"),
              ("Scored", "from {scored}, {days} days after it parked: about one station-keeping cycle of settled records")]
NEW_ON_WAY = [("Station-keeping record", "starts on the day it parks: it is still on its way to its slot"),
              ("Scored", "{days} days after it parks")]
SINCE_HEAD = "since last<br>east-west"
SINCE_MEANS = "Days from the last east-west manoeuvre of each satellite to its newest element set"
EVERY_BURN = "Every station-keeping manoeuvre found in the last {window}"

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
# What every term's tooltip says, read at a glance: {key: (lead, one or two short lines, note)}. Its picture (ui/station_story.py
# PICTURES) leads. The rule in full, with every limit, is RULES below, in the page's help.
TERMS = {
    "east-west": ("East-west manoeuvre", [
        ("Holds", "the longitude, inside its deadband"),
        ("Costs", "a few m/s or less each")], ""),
    "north-south": ("North-south manoeuvre", [
        ("Holds", "the inclination, near its target"),
        ("Costs", f"about {NS_DV_PER_DEG:.0f} m/s per degree")], ""),
    ROUTINE: ("Routine: like its own earlier manoeuvres", [
        ("Compared", "interval, size and direction"),
        ("Counted", "as routine")], ""),
    PLANNED: ("Relocation or end of life: a planned move", [
        ("Relocation", "two large, opposite manoeuvres"),
        ("End of life", "a raise to graveyard altitude")], ""),
    RESPONSE: ("Correction: it was already off before the manoeuvre", [
        ("Such as", "outside its deadband, or drifting fast"),
        ("Counted", "as irregular")], ""),
    OFF: ("Atypical size or direction", [
        ("Size", f"outside {_BAND}"),
        ("Counted", "as irregular")], ""),
    OPEN: ("Class uncertain: found, but counted neither way", [
        ("Why", "often too few earlier manoeuvres to compare with")], ""),
    "commissioning": ("Before it parked: raised, then stopped at its slot", [
        ("Counted", "not station-keeping: not scored"),
        ("Record", "starts on the day it parked")], ""),
    "cycle": ("Current cycle", [
        ("Runs", "from its last east-west manoeuvre to now"),
        ("Amber", "longer than usual")], ""),
    "now": ("Now", [("Left", "manoeuvres found"), ("Right", "manoeuvres expected, from its drift")], ""),
    "expected": ("Expected east-west manoeuvre", [
        ("When", "it reaches the edge of the band it usually keeps")],
        "It changes if the operator manoeuvres first."),
    "latest": ("Latest date to manoeuvre", [
        ("Means", "the last day that keeps it inside its deadband")],
        "It changes if the operator manoeuvres first."),
    "deadband": ("Longitude deadband: its allowed range", [
        ("Geostationary", f"±{DASHBOARD_BOX_GEO_DEG:g}°, about 370 km either way"),
        ("Inclined", f"±{DASHBOARD_BOX_TILTED_DEG:g}°")], ""),
    "interval": ("East-west interval: days between manoeuvres", [
        ("Number", "the median"),
        ("Steady", f"the middle half spans {B.BURN_REGULAR_MAX_IQR_SHARE:.0%} of it or less")], ""),
    "this-cycle": ("This cycle: days since its last east-west manoeuvre", [
        ("Shaded", "its usual interval"),
        ("Amber", "past it")], ""),
    "classes": (f"Manoeuvre classes, last {S.WINDOW_DAYS} days", [
        ("Bar", "its manoeuvres by class: point at it for the counts"),
        ("6 of 6", "routine ones, of those classified")], ""),
    # the heads of the Δv table (ui/outlook.py), whose numbers it writes in
    "spent": ("Δv spent on station-keeping in a year", [
        ("Counted", "its manoeuvres of the last 365 days"),
        ("Full bar", "{yearly:g} m/s, an assumed budget; amber past it")], ""),
    "left": ("Years left, an estimate", [
        ("Assumed", "a budget for {life} years, ±35%"),
        ("Less", "what this year's rate has used since launch")], ""),
    "tilt": ("Inclination against its target", [
        ("Green", "within its tolerance"),
        ("Held by", f"north-south manoeuvres, about {NS_DV_PER_DEG:.0f} m/s per degree")], ""),
}

# Where each tooltip's one link goes. A common term: its entry in the glossary (ui/glossary_settings.py). The rest: the
# entry of the page's help (its section, HELP_KEY) with their rule, whose id is HELP_ID; for the Δv table's three heads
# and the outlook, that is a line or a card of ui/forecast_explainer.py, by its name.
IN_GLOSSARY = {"east-west": "east-west-manoeuvre", "north-south": "north-south-manoeuvre", "deadband": "deadband"}
HELP_KEY, HELP_ID = "forecast_how", "sk-how-{key}"
DATED = "How the next manoeuvre is dated"
HELP_LINES = {"Δv spent a year": "spent", "Years left": "left", "Inclination gauge": "tilt", DATED: "dated"}

# The same terms' rules in full, for the page's help (ui/forecast_explainer.py): {key: (lead, [(term, line)], note)}
RULES = {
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
    RESPONSE: ("Correction: the satellite was already off before the manoeuvre", [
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
        ("Undecided", "its drift before the manoeuvre was too small to give a direction")],
        "It is a manoeuvre found in the records, so it is drawn; each mark's card names which of these applies."),
    "classes": (f"Manoeuvre classes: what each satellite's manoeuvres of the last {S.WINDOW_DAYS} days were", [
        ("Bar", "that satellite's part of the constellation's bar under the table, in the same colours"),
        ("On hover or tap", "the bar opens to show each class's count, and its card lists them"),
        ("6 of 6 routine", "routine manoeuvres of its classified ones"),
        ("Passes", f"no correction or atypical manoeuvre in the last {limits.CARE_RECENT_DAYS} days, and at most "
                   f"{limits.CARE_MAX_SHARE:.0%} of those counted"),
        ("Too few", f"fewer than {limits.CARE_MIN_JUDGED} manoeuvres counted"),
        ("Counted", "routine, correction and atypical; not a relocation, an end-of-life raise or a class uncertain")], ""),
    "commissioning": ("Orbit raising or drift to its slot: a new satellite's manoeuvres before it parked", [
        ("Orbit raising", "large steps up in the semi-major axis, from its transfer orbit"),
        ("Drift to its slot", "the steps that stop its drift along the belt at its longitude"),
        ("Found", "the same way as every other manoeuvre: a step in the orbit records"),
        ("Counted", "not station-keeping: not classed, and not scored")],
        "Its station-keeping record starts on the day it parked."),
    "deadband": ("Longitude deadband: the safety limit", [
        ("Is", said("deadband")),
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
}

# ---- chapter 2: the rhythm, the deadband, and what was routine. It reads the year the score reads ({days}: 365),
# whatever time range is chosen at the top, and its heading says so. ---------------------------------------------------
RHYTHM = "{names}, over the last {days} days: {steady} of {n} satellites on a steady east-west rhythm, every {span} days"
RHYTHM_NONE = "{names}, over the last {days} days: no satellite has a steady east-west rhythm"
CLASSES_LEAD = "{name}: {found} in the last {days} days"   # the manoeuvre classes column: each bar's card
CLASSES_NOTE = "Manoeuvre record: {verdict}"
INSIDE = "; {inside} of {known} inside the longitude deadband today"
PATTERN_WORDS = {"regular": ("steady", "ok"), "irregular": ("uneven", "warn"), "too few": ("too few", "idle")}
PATTERN_HEADS = [("East-west interval", "interval"), ("This cycle", "this-cycle"), ("Longitude deadband", "deadband"),
                 ("Manoeuvre classes", "classes")]
PATTERN_LINE = ("An east-west manoeuvre turns the satellite's drift back across its longitude deadband, so a satellite "
                "that is looked after manoeuvres at even intervals and stays inside it.")
CARE_WORDS = {True: ("passes", "ok"), False: ("does not pass", "warn"), None: ("too few to rate", "idle")}
NO_POSITION = {"no_slot": "no slot listed for it", "no_data": "too few element sets to fit its longitude",
               "stale": f"its newest element set is over {N.STALE_ORBIT_DAYS} days old",
               "settling": "it manoeuvred too recently: its drift is not yet readable"}
RECORD = "{routine} of {decided} classified manoeuvres in the last 365 days were routine"   # one fact, one base
# The line under the heading: whose burns were irregular, then the found burns left unclassified (the bar draws them).
RECORD_NOT = "Irregular manoeuvres: {who}."
RECORD_MORE = " and {n} more"   # burns of satellites past the three named, so the names add up to the irregular count
RECORD_REST = "Not classified: {parts}."
CLASSES_ROUTINE, CLASSES_NONE = "{routine} of {classified} routine", "none classified"   # routine of those classified: the card's base
RECORD_NONE = "No manoeuvre of the last 365 days could be counted as routine or irregular yet"
RECORD_LINE = ("Not routine means a correction, or a manoeuvre of atypical size or direction: each word in the key "
               "opens what was tested.")
SCORE_TABLE = "Days since each satellite's last manoeuvre, as the score reads them"
# the line under that table: what the score reads that the chart above does not, so two answers are never left unexplained
SCORE_READS = ("The score counts days to each satellite's newest orbit record, not to today. It reads only the days on which at "
               "least 75% of the constellation's satellites have a record, so it misses some of the manoeuvres charted above and "
               "its intervals can be longer: \"reads 4 of 6\" is how many it has.")
SCORE_READS_NEW = " No pattern yet: {names}, parked lately; the score still reads the manoeuvres that raised {them}."

# ---- chapter 3: what is expected next, and what it costs --------------------------------------------------------------
AHEAD_LINE = ("Each satellite's next east-west manoeuvre is dated twice from its drift today: when its own cycle "
              "expects it, and the latest date that still keeps it inside its longitude deadband.")
PICKED = "{n} of its {of} satellites, those picked"   # Compare: what a bar or an outlook covers
AHEAD_NONE = "{names}: no next manoeuvre can be dated from these orbit records yet"
FUEL_LEAST = "{name} has the least station-keeping propellant left by this estimate: {years}"
FUEL_PLENTY = "Every satellite with an estimate has more than {years} years of station-keeping propellant left by this estimate"
FUEL_RATE = "Δv spent on station-keeping in the last 365 days, per satellite"

# ---- a medium-orbit constellation: the first two chapters, as they apply --------------------------------------------
MEDIUM_WORDS = {"east-west": "along-track", "north-south": "out-of-plane"}
MEDIUM_FOUND = "{name}: {found} found in the last {window}"
MEDIUM_NONE = "No manoeuvre found for {name} in the last {window}"
MEDIUM_NONE_EVER = "No manoeuvre found for {name} in any of its orbit records"
MEDIUM_TOO_SHORT = "{name}: too little orbit history to find a manoeuvre yet"
MEDIUM_LINE = ("{name} holds no longitude slot (medium orbit), so there is no east-west or north-south station-keeping: "
               "each satellite keeps its place along its plane with rare {along}.")
MEDIUM_PLANES = "{name}: no plane's RAAN offset is worked out from these orbit records yet"
MEDIUM_AHEAD_LINE = ("A medium-orbit satellite holds no longitude deadband, so no next manoeuvre is dated; the years each "
                     "plane takes to reach its RAAN limit are with its planes, above.")
