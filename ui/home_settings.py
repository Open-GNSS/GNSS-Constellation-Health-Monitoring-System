"""The Home page's words and choices, in one place. Change a value here by pull request; nothing else needs editing.

The numbers marked "our choice" are not from a standard: they are named on the page, in "Need help reading this page?".
"""
from datetime import timedelta

from evidence.registry_tables import dashboard_registry_rows
from evidence.settings import ORBIT_DATA_URL
from ui import limits
from ui.limits import MISSION
from ui.overview_settings import SCORE_WHY

_MADE_BY = limits.CLOCK_SUPPLIER["NavIC"]   # (who made the lost clocks, as the sources say it; [(source, link)])
# {constellation: what is known of the atomic clocks it lost}: in Home's help and its Overview's (ui/nutshell_health.py)
LOST_CLOCKS = {"NavIC": f"NavIC: {_MADE_BY[0][0].lower()}{_MADE_BY[0][1:].rstrip('.')} "
                        f"({'; '.join(name for name, _ in _MADE_BY[1])}). "
                        "IRNSS-1F: its atomic clock stopped working, 3 days after it finished its 10-year design life "
                        "(the sources give 10 or 13 March 2026). When each satellite lost its clocks, and who reported "
                        "it, is on its tile on Overview"}

# Home's counts, made by the archive job when the orbit copy changes, and at least every 8 hours (HOME_COUNT_EVERY) (scripts/home_snapshot.py, .github/workflows/archive.yml).
SNAPSHOT_URL = ORBIT_DATA_URL + "home_snapshot.json"
# Older than this and Home counts again itself. Our choice: counts are made at least every 8 hours, so one missed
# run is covered.
SNAPSHOT_MAX_AGE = timedelta(hours=14)

# Who runs each system and where it serves, for a reader new to them: {system (ui/systems.py): (who, where)}.
SYSTEMS = {
    "NavIC": ("India", "regional: India and 1,500 km around"),
    "QZSS": ("Japan", "regional: Japan and Asia-Oceania"),
    "BeiDou-3": ("China", "global"),
    "GPS": ("United States", "global"),
    "GLONASS": ("Russia", "global"),
    "Galileo": ("European Union", "global"),
}

# What the page does not yet take into account for one system, said in its row: {name: one plain sentence}.
CAVEATS = {}

# An opened card's heat map (views/home.py _heat): a row per check, a square per satellite in name order, and the
# words its tooltip says for each answer. {satellite key: (row words, {True: passes, False: fails, None: not judged})}.
HEAT_ROWS = {
    "orbit": ("orbit kept", {True: "orbit as designed", False: "part of its orbit scores below 80 of 100", None: "orbit not judged"}),
    "station": ("station held", {True: "holds its station: in its longitude deadband, or in step in its plane",
                                 False: "off the slot in our table by more than its longitude deadband, or out of step in its plane",
                                 None: "station not judged"}),
    "clock_steady": ("clock steady", {True: "clock steady: no step past 30 ns in the day",
                                      False: "clock stepped past 30 ns in the day", None: "no clock figures today"}),
    "care": ("manoeuvre record", {True: "no irregular manoeuvre", False: "made irregular manoeuvres", None: "too few manoeuvres judged"}),
}
HEAT_CONFIRM = "slot to confirm: kept steadily off the slot in our table"   # a station not held where the table may be out of date
# The broadcast rows: what the satellite says of itself in its broadcast (BKG's live copies, else the IGS daily file), and whether that matches our count.
# The heat map's weight column: its head, and what the two rows outside the score say there.
HEAT_WEIGHT_HEAD = "Weight in health"
HEAT_MEASURE = {"clock_steady": "clock"}   # a row's key where the score names that measure differently
HEAT_NOT_SCORED = "shown, not scored"
HEAT_SCALES = "multiplies health: × {share:.2f}"   # the in-service row: the share in service (ui/almanac_status.py counts_in_service)
HEAT_IN_SERVICE = ("in service", {"in service": ("ok", "in service"), "not usable": ("drop", "not usable, by its operator"),
                                   "unknown": ("idle", "no data"), None: ("idle", "status not read")})
HEAT_SILENT = "silent: no navigation message"
HEAT_NOT_IN_FILE = "not in the broadcast file"   # no message from one that is not called silent
HEAT_TEST = "flown as a test: left out of the share in service"
# a status other than these (testing, spare, retired) is said in its own word, not as no data
HEAT_SAYS = ("says healthy", {"ok": ("ok", "flags itself healthy"), "bad": ("drop", "flags itself unhealthy"),
                              "silent": ("drop", "silent: no navigation message"), None: ("idle", "no broadcast check read")})
HEAT_MATCH = ("flag matches our check", {True: "its flag matches our check", False: "its flag and our check disagree",
                                         None: "no flag to compare"})
HEAT_SET_ASIDE = "set aside: not scored"
HEAT_KEY = [("ok", "passes"), ("drop", "fails"), ("idle", "not judged"), ("out", "set aside")]

# Home headline (views/home.py _headline): the muted words after the big count and the five-part bar's legend labels.
HEADLINE_IN_PLACE = "in service, healthy and in place, across {constellations}"
HEADLINE_BAR = [("ok", "in service, healthy and in place"), ("warn", "in service, not counted healthy"),
                ("silent", "silent: no navigation message"),   # an empty square; cross and dash: no card mark means otherwise
                ("no", "not usable, by its operator"), ("none", "no data")]

# "Worth a look": the rules, in the order their findings are listed. {rule: (name, what it compares)}.
RULES = {
    "silent": ("Tracked but silent", "the satellites we track against the broadcast file"),
    "disagree": ("Two sources disagree", "the operator's own health flag against our orbit check"),
    "slot": ("Slot listed elsewhere", "the slot the IGS satellite metadata file lists against our slot table, with "
                                      "where the satellite's orbit record keeps it"),
    "clock": ("Clock stepped", "each new clock message against what the one before it predicted"),
    "plane": ("Plane out of step", "one orbital plane against its sister planes"),
    "odd": ("Odd one out", "one satellite's score against the others in its constellation"),
}
ODD_SPREADS = 3.0        # a score this many spreads under its system's median is the odd one out. Our choice.
ODD_SPREAD_FLOOR = 5.0   # the spread is never taken as less than this many points, so a system of all 100s does
                         # not raise a 99. Our choice.
SLOT_LISTED_APART_DEG = 0.5   # the IGS file lists slots in whole degrees (111.75 is "112E", 32.5 is "033E"), so up to
                              # 0.5° is its rounding: a listing further than this from our slot table is a finding.
ODD_NEEDS = 5            # fewer scored satellites than this is too few to call one odd
FINDINGS_SHOWN = 5       # the rest sit in the expandable section

# Findings that are known and expected, so they are counted but not listed first: {(rule, system, satellite or plane):
# why}. Add or remove one by pull request, which is its approval record.
EXPLAINED = {
    ("disagree", "Galileo", "GSAT0201"): "launched into a wrong, eccentric orbit in 2014; flagged by Galileo itself",
    ("disagree", "Galileo", "GSAT0202"): "launched into a wrong, eccentric orbit in 2014; flagged by Galileo itself",
}

# "Need help reading this page?": the same order the whole dashboard follows. (icon in ui/icons.py MASKED, heading,
# [(term, words, picture)]). A plain string among the points starts a group under that small heading. words is one
# short line or a list of short bullets. picture, drawn before the term, is an icon name (ui/icons.py MASKED), a
# state's mark ("mark:ok", "mark:warn", "mark:silent", "mark:no", "mark:none": the bar's parts, ui/theme.css), "gauge" (a small score ring) or "weights" (the
# mission weights as bars, from ui/limits.py), or "" for none.
_REGIONAL_COUNT = " or ".join(str(n) for n in sorted({len(dashboard_registry_rows(name)) for name in MISSION}))   # counted: we follow this many
HOW = [
    ("radar", "What is measured", [
        "The score",
        ("Score", [("Means", SCORE_WHY),
                   ("Health", "the four key health attributes, each its share of satellites that pass times its weight, "
                              "then the whole times the share of its satellites in use"),
                   ("Dependability", "that of every satellite in use, multiplied together: 100% less its probability of "
                                     "leaving service within 12 months, from its age and how often its constellation's "
                                     "satellites have left service, times the position accuracy that would go with it. One with no data "
                                     "for it is left out and counted"),
                   ("A satellite's", "its orbit score today is its health, times its own dependability"),
                   ("The ring", "the constellation's satellites, coloured by state")], "gauge"),
        ("Weights", [("Means", "how much each attribute counts towards the 100; together they make 100%"),
                     ("Set by", "what a failure costs the constellation's users (our choice, open to change)"),
                     ("Manoeuvre record", "10% for every constellation, taken evenly from the other three, so clock, station "
                                     "and orbit each give up a tenth of their weight (our choice, for the team to "
                                     "confirm)"),
                     ("Regional", _REGIONAL_COUNT + " satellites, all in every user's sky, none spare: one bad clock spoils "
                                  "every position fix"),
                     ("Global", "8 to 12 satellites in view: a receiver can leave out one bad clock")], "weights"),
        "The states round the score",
        ("In service, healthy and in place", [("Means", "its operator has it in service, it is neither silent nor "
                                                       "flagged unhealthy, its health today is 80 or more "
                                                       "of 100, and it is where it should be: in its slot, or in step with its plane"),
                                              ("The next 12 months", "how likely it is to leave service lowers its "
                                                                     "dependability, and so its score, never this count"),
                                              ("Colours", "our line: green from 80, amber from 60")], "mark:ok"),
        ("In service, not counted healthy", [("Means", "its operator has it in service, but it is not healthy and in "
                                                       "place; the card names the first of these that applies"),
                                 ("Flagged unhealthy", "the health flag it broadcasts says unhealthy"),
                                 ("Set aside", "retired: moved up to a graveyard orbit, above the working ones, after its "
                                               "service ended; never judged"),
                                 ("Off its slot", "outside its slot's longitude deadband (one held over a longitude)"),
                                 ("Off its plane, out of step", "its RAAN offset, or its gap to its neighbours along "
                                                                "the plane, is outside the limit (one in a medium orbit)"),
                                 ("Not in its listed plane", "the IGS satellite file lists it in another plane"),
                                 ("Health under 80", "its orbit score today is under 80 of 100"),
                                 ("No slot to check against", "one in a medium orbit whose slot is not in our slot "
                                                              "table, is shared with a satellite nearer it, or is not "
                                                              "given; not a fault found"),
                                 ("Position not known, no score",
                                  "nothing to show it healthy, which is not a fault found")],
         "mark:warn"),
        ("Silent: no navigation message", [("Means", "a source says it is in use, but neither the newest IGS daily broadcast file nor BKG's "
                                                     "live copies hold a navigation message from it, so a receiver "
                                                     "cannot use it; stations may still track its signal"),
                                          ("Counted?", "in the total, never healthy or in use, whatever its own score; "
                                                       "it lowers the constellation's share in service. A test satellite is left out of that share, but "
                                                       "still counts in the orbit and station checks"),
                                          ("A late file", "is no data, not silence: a satellite the other file holds, or "
                                                          "a constellation with no messages at all, is never called silent")],
         "mark:silent"),
        ("Not usable, by its operator", [("Means", "the operating status we hold for it says not usable"),
                                         ("Counted?", "in the total, never healthy or in use"),
                                         ("Its own score", "0: nobody can count on it, so its dependability is 0. "
                                                          "With no health it has no number")], "mark:no"),
        ("No data", [("Means", "we hold no operating status for it, or it is set aside. One with no "
                                 "navigation message stays here, with no score, when no source says it is in use"),
                     ("Counted?", "in the total, never healthy; not a fault found")], "mark:none"),
        "Key health attributes",
        ("Orbit kept", [("Means", "the satellite is on the orbit it was placed in"),
                        ("Passes when", "every part of its orbit scores 80 or more of 100: its inclination for one held over a "
                                        "longitude; its plane, inclination, semi-major axis and eccentricity for one in a medium orbit"),
                        ("Why it matters", "a receiver's sums assume that orbit")], "planet"),
        ("Station held", [("Means", "the satellite stays at its own place among the others"),
                          ("Passes when", "it is inside its longitude deadband, or keeps its spacing in its plane"),
                          ("Drift", "does not fail it: Home warns when it must manoeuvre within 30 days to stay "
                                    "inside its deadband"),
                          ("Why it matters", "coverage depends on where each satellite is; how often it manoeuvres to stay "
                                             "there is on its own page")], "satellite"),
        ("Clock steady", [("Means", "the satellite's atomic clock keeps even time"),
                          ("Passes when", "all day, each clock message lands within 30 ns of what the one before "
                                          "predicted (30 ns is our line)"),
                          ("Why it matters", "a position is worked out from time: 1 ns off is 30 cm off"),
                          ("Lost clocks", LOST_CLOCKS["NavIC"])],
         "hourglass"),
        "Extra details",
        ("In service", [("Means", "the operator has the satellite in service, by the operating status we hold for it"),
                        ("From", "the health flag the operator broadcasts, our check of a new satellite's first months, the "
                                 "satellite catalogue's retired list, and reasons written in our satellite registry"),
                        ("In the score", "it scales the constellation's health by the share in service and not silent, "
                                         "out of those in service, not usable and silent; one with no data, set "
                                         "aside, still moving to its slot or flown as a test is in neither")], "power"),
        ("Says healthy", [("Means", "the broadcast health flag each satellite sends about itself"),
                          ("From", "BKG's hourly and real-time copies of the broadcast messages, read every 20 minutes (the IGS daily file where they have none)"),
                          ("In the score", "shown on an opened card, not multiplied into the score")], "broadcast"),
        ("Flag matches our check", [("Means", "the operator's flag says healthy exactly where our orbit check does"),
                                    ("Why it matters", "where they differ, one of the two needs a closer look")],
         "circle-check"),
        ("Signals tracked", [("Means", "the signals that IGS receivers around the world recorded from each satellite on the latest day"),
                           ("Measured by", "their 30-second observation files from BKG's IGS data centre, one reading in "
                                           "ten minutes; tracked by at least one station"),
                           ("Limits", "tracked means a receiver recorded a measurement on it, not that the signal was good; a "
                                      "signal no station tracks (none of ours tracks NavIC's S band) shows as no data; "
                                      "shown, not scored")], "broadcast"),
        ("Manoeuvre record", [("Means", "how regularly the operator looks after the satellite, read from what kind each of its "
                                   "manoeuvres was"),
                         ("First principles", "a satellite is kept in its slot by small manoeuvres on a rhythm the operator "
                                              "sets; a manoeuvre on that rhythm is routine, a relocation or the raise to a "
                                              "graveyard orbit at the end of life is planned, and a manoeuvre made because "
                                              "the satellite had already strayed, in a cluster, or out of its usual "
                                              "size or direction is a sign the rhythm was missed"),
                         ("Irregular", "a response (made after it was outside its longitude deadband or drift limit, in a cluster, or "
                                       "reversed at once) or off its pattern, judged at medium confidence or better; "
                                       "planned moves count neither way"),
                         ("Passes when", "no irregular manoeuvre in the last 90 days and at most 25% of its judged manoeuvres "
                                         "in 365 days irregular; with fewer than 3 judged manoeuvres it is not judged"),
                         ("From", "the manoeuvres found in CelesTrak and Space-Track tracking records; a manoeuvre is found "
                                  "within the days between two records, so it is a kind judged from the orbit, not "
                                  "an operator's log"),
                         ("Limits", "our rule, for the team to confirm; medium orbits rarely show any manoeuvres yet: "
                                    "their records are too short, so the other three count for its whole score")],
         "rocket"),
        ("Irregular manoeuvres", [("Means", "of the manoeuvres judged in 365 days, how many were irregular, with the range "
                                      "that count allows (a 95% interval)"),
                             ("Too few to rate", "under 8 judged manoeuvres: the share is shown only as a count"),
                             ("Shown, with the score", "the same manoeuvres make the manoeuvre record that counts in the score")],
         "rocket"),
    ]),
    ("calculator", "How", [
        ("Two sources, never mixed", ["orbit and station: public tracking records from CelesTrak and Space-Track",
                                      "clock: the IGS daily broadcast file; flag: BKG's hourly and real-time copies",
                                      "where the two disagree, the flag matches our check row of an opened card shows it"], "database"),
        ("Counted ahead", ["The scores and counts are made after each new copy of the orbits, of the operating status and of the day's coverage", "the headline says when they were made"],
         "hourglass"),
        ("Default limits", ["Home always uses the default limits",
                            "limits moved on a constellation's page apply there only"], "tool"),
        ("Findings by rule", ["each comes from a named rule, never a hand pick; the largest of each rule first",
                              "odd one out: 3 spreads under the median (our line)"], "search"),
    ]),
    ("rocket", "What we are working towards", [
        ("Signals against the declared list", ["whether each satellite sends every signal its operator declares",
                                               "tracked signals are compared with the declared list now (Overview, each constellation); "
                                               "a station that tracks NavIC's S band is still to be added"], "broadcast"),
        ("Measured accuracy", ["how accurate each signal and clock really are",
                               "needs precise orbit and clock products we do not read yet"], "radar"),
        ("New satellites", ["on its way to its slot, or there under 30 days", "named on its card, not yet scored"],
         "satellite"),
        ("Working together", ["open to working with anyone measuring these constellations",
                              "data, methods, or a review of ours"], "quote"),
    ]),
]

# Where to write to us, shown under "Working together". Mail to it goes to the console's Contact inbox through the
# newsletters Worker (cloudflare/newsletters); live since 17 Nov 2026. Set it to "" to hide it if the routing ever stops.
CONTACT_ADDRESS = "contact@opengnss.org"

# The words on a row that "Need help reading this page?" explains: {words on the row: the heading of the card that explains
# them}. On the row they are a link to that card, landing on the point itself when its term is the same words.
HOW_LINKS = {
    "score": "What is measured",
    "flag matches our check": "What is measured",
    "in service, healthy and in place": "What is measured",
    "in service, not counted healthy": "What is measured",
    "silent: no navigation message": "What is measured",
    "not usable, by its operator": "What is measured",
    "no data": "What is measured",
    "new, not scored yet": "What we are working towards",
    "orbit kept": "What is measured",
    "station held": "What is measured",
    "clock steady": "What is measured",
    "manoeuvre record": "What is measured",
    "irregular manoeuvres": "What is measured",
    "in service": "What is measured",
    "says healthy": "What is measured",
    "not scored yet": "What we are working towards",
}

# One colour per key health attribute in the weight bars: Home's help and each Overview's help.
WEIGHT_TONES = {"clock": "accent", "orbit": "ok", "station": "warn", "care": "idle"}
