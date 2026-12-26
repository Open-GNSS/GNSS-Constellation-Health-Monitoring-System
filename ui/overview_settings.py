"""The words the Overview draws with, named once: the technical term for each score part, and the satellite states.

Each part is named on the page by its technical term (ui/measures.py COLUMNS defines each in the shared tooltip).
"""
from ui.risk_rules_settings import ALL as RULES_ALL, CHANCE, LOSS_SAYS, LINK as RULES_LINK, SCORE_WHY

# A score part's label (analysis/score_rules.py SCORE_PARTS, ui/meo_overview.py LABELS) to its technical term.
PART_TERMS = {
    "Inclination": "inclination", "Drift": "longitude drift rate", "Longitude": "mean longitude",
    "Upkeep": "manoeuvre cadence", "Regularity": "manoeuvre regularity",
    # medium orbits, judged by plane
    "Plane": "RAAN offset", "Spacing": "along-track spacing", "Height": "semi-major axis", "Eccentricity": "eccentricity",
}

# Calm tiles: one sentence and one picture.
WEAKEST_SENTENCE_FROM = 80
# A weak part on the card's face, said with its measured value and limit (ui/measures.py part_words); a part with no
# single measured value says what its number is. Never a bare "(0)".
WEAKEST_MEASURED = "{term} {now}, {where} its limit of {should}"
WEAKEST_SCORED = "{term} scores {score} of 100, its lowest part"
DEADBAND_TRAIL_DAYS = 30

# The orbit answer's word for each band (analysis/score_rules.py STATUS_FROM), of the orbit score.
ORBIT_WORDS = {"Healthy": "normal", "Fair": "marginal", "Degraded": "degraded", "Critical": "critical"}

ANSWER_LABELS = {"orbit": "Orbit", "operating": "Operating status", "signals": "Signals"}

# Every operating status the status engine can decide (cloudflare/almanac/migrations/0001_core.sql): its words and tone.
# "unknown" (no source reports on it) and None (the status was not read) are said as no data.
OPERATING_TONE = {"in service": "ok", "not usable": "bad", "testing": "accent", "spare": "idle", "retired": "idle",
                  "unknown": "idle", None: "idle"}
OPERATING_WORDS = {"in service": "in service", "not usable": "not usable", "testing": "testing", "spare": "spare",
                   "retired": "retired", "unknown": "no data", None: "no data"}
OPERATING_NO_DATA_WORD = "no data"
OPERATING_NO_DATA_SOURCE = "the operator gave no status we hold"
OPERATING_DECLARED_SOURCE = "no status for today; {source} says: {what}"
OPERATING_NOT_READ_SOURCE = "operating status not read"
OPERATING_SOURCE_PREFIX = "from {why}"

ORBIT_SOURCE_PREFIX = "our measurement, from its orbit records"
ORBIT_WEAK_PART = "{term} {value}, below {limit}"
SIGNALS_SOURCE_PREFIX = "IGS daily observation files, {day}"
SIGNALS_CLOCK_PREFIX = "clock {clock}"
SIGNALS_DAY_FALLBACK = "the latest day"

SIGNALS_TRACKED_WORDS = "{heard} of {open} open signals tracked"
SIGNALS_NOT_TRACKED_WORDS = "{missing} of {open} open signals not tracked"
SIGNALS_NO_DATA_WORD = "no data"

# A satellite's score is its health × its dependability / 100 (ui/satellite_score.py). Dependability is
# 100 × (1 − chance × loss). These are the chances that a satellite stops, by the risk engine's word for its age:
# under 80% of its design life, 80% to 100%, past it. A first setting, for the team to set. The chance alone
# never lowers a score: an old satellite that others cover for costs the user nothing (the founder, 20 Dec). No data
# has no chance here on purpose: the score then is health alone and the card says what is missing.
RISK_CHANCE = {"Low risk": 0.0, "Moderate risk": 0.1, "High risk": 0.3}
RISK_CHANCE_SAYS = CHANCE.format(low=RISK_CHANCE["Low risk"], moderate=RISK_CHANCE["Moderate risk"], high=RISK_CHANCE["High risk"])
# The Risk card uses the engine's risk words at every level (founder, 21 Dec: one set of words, or it confuses). A
# satellite row's sentence says how much of its design life it has used: with no rule raised, this in place of the
# engine's "No risk rule is raised for …". Only the words shown change: the engine's stored values, rule ids and rule
# texts stay as they are (almanac/settings.py).
WITHIN_SAYS = "{name} has used {used}% of its {years:g}-year design life."
# A high or moderate satellite's row then says what its risk does to its score, in the tile's own words (LOSS_*), so
# "High risk" beside a tile scoring 100 does not read as a contradiction.
RISK_SCORE_CLAUSE = "{lost}, so its dependability is {dependability:.1f}% and its score {score:.1f}."
RISK_ENGINE_SOURCE = ("OpenGNSS risk rules v1", RULES_LINK.format(rule=RULES_ALL))   # the rules on the Library
LOSS_READ_EVERY_SECONDS = 3600   # the figures change once a day; Home reads every constellation's, so not each 10 minutes
LOSS_SOURCE_WORDS = "Coverage file, {day}"
OPERATOR_SOURCE_WORDS = "its operator's status page"   # when the snapshot names no source for an operator's word
# The one line that says why, in two halves: its age, then what stops with it.
AGE_PAST = "Past its {years:g}-year design life"
AGE_THROUGH = "{used}% through its {years:g}-year design life"
LOSS_ALL = "no other satellite can cover for it"
LOSS_NONE = "losing it changes nothing: others cover"
LOSS_SOME = "losing it takes {share} of the service"
MARKED_SAYS = "Marked {status} by its operator"
MARKED_WHY = "Its operator marks it {status}, so its dependability is 0"
MISSING_NOT_READ = "The operating status was not read."
NOT_CHECKED_SAYS = "No data: added since the last daily check"   # a satellite followed since then
MISSING_RISK = "Its risk has not been worked out."
MISSING_LOSS = "What its loss would cost has not been published yet."
MISSING_NOT_COUNTED = "It is not among the satellites counted for coverage."
# The one number, opened: its two parts and the multiplication, with a part that has no data left out and named.
SCORE_SUM = "Health {health:.1f} × dependability {dependability:.1f}% = {score:.1f}"
SCORE_HEALTH_ALONE = "Health alone, {health:.1f}: dependability has no data"
SCORE_NO_HEALTH = "No score: health has no data"
SCORE_OF = "of 100"   # under the number
# What Dependability means, opened from its name in the card (ui/tooltip.py glance: lead, lines, note).
DEPENDABILITY_MEANS = ("How far the service can count on this satellite", [
    ("", "Dependability", "100 × (1 − chance × loss); 0 for one its operator marks not usable or retired"),
    ("", "Chance", f"that it stops, our setting: {RISK_CHANCE['Low risk']:g} under 80% of its design life, "
                   f"{RISK_CHANCE['Moderate risk']:g} from 80%, {RISK_CHANCE['High risk']:g} past it"),
    ("", "Loss", LOSS_SAYS + ", worked out daily")], "")
NOT_USABLE_SENTENCE = "Its operator marks it not usable."
NOT_USABLE_NOTICE_FACE = "Its operator marks it not usable: {notice}."
NOTICE_FROM = "{number}, from {day}"

# The Reason row when we hold no notice from the operator, and where each operator publishes its notices: words, a
# link (none for the BeiDou and GLONASS operators' own sites: named in words only, founder 17 Dec), or a sentence
# when there is no such place. Keyed by registry name (BeiDou-3 and BeiDou-3 MEO are BeiDou).
REASON_NO_NOTICE = "No notice from the operator that we hold."
REASON_NO_SOURCE = "No source we read reports on it today."
REASON_DECLARED = "No source we read reports on it each day."
REASON_PLACE_PREFIX = "The operator's notices: "
OPERATOR_NOTICES = {
    "Galileo": {"words": "European GNSS Service Centre, notices to Galileo users (NAGU)",
                "url": "https://www.gsc-europa.eu/system-service-status/nagu-information"},
    "GPS": {"words": "US Coast Guard Navigation Center notices (NANU)",
            "url": "https://www.navcen.uscg.gov/gps-nanus-almanacs-opsadvisories-sof"},
    "QZSS": {"words": "QZSS notices to users (NAQU)", "url": "https://sys.qzss.go.jp/dod/en/naqu/index.html"},
    "BeiDou": {"words": "BeiDou's test and assessment centre (CSNO-TARC)"},
    "GLONASS": {"words": "the GLONASS Information and Analysis Center (IAC)"},
    "NavIC": {"say": "We read no notices from ISRO."},
}

# The plane strip's key: the tiles' score bands (analysis/score_rules.py STATUS_FROM), as calm marks
# (tone, filled, dashed), and the two states that have no band.
PLANE_LEGEND = (("Score 80 or more", "ok", True, False), ("60 to 79", "warn", True, False), ("Under 60", "bad", True, False),
                ("Silent, or not usable", "bad", False, False), ("No score", "idle", False, True))
BEZEL_ARIA_WORDS = "Score {score:.1f} of 100; {checks}"

OPERATING_NOT_READ_WORDS = "Operating status not read"
OPERATING_NOT_REFRESHED_WORDS = "Operating status not refreshed; as of {words}"
OPERATING_AS_OF_WORDS = "Operating status as of {words}"
OPERATING_NO_TIME_WORDS = "a time not given"   # a snapshot whose time cannot be read: never "unknown"

DETAIL_LABELS = {
    "summary": "Summary",
    "answers": "Answers",
    "score": "Score",
    "status": "Status",
    "weakest": "Weakest",
    "slot": "Slot",
    "decision": "Decision",
    "health_flag": "Health flag",
    "source": "Source",
    "operator_notice": "Operator's notice",
    "event_start": "Event start",
    "event_end": "Event end",
    "reason": "Reason",
    "checks_fallback": "Checks",
    "checks_not_read": "not read today",
}

# The four score bands (analysis/score_rules.py STATUS_FROM) as the state bar draws them: the band's class, and whether
# its segment is hatched (Critical shares Degraded's colour, so shape tells them apart).
STATE_CLASS = {"Healthy": "ok", "Fair": "warn", "Degraded": "bad", "Critical": "bad crit"}

# Said for a satellite whose slot in our table is in doubt (ui/next_step.py's confirm flag; docs/team-confirm-slots.md).
SLOT_CONFIRM = "slot to confirm"
# Compare: who is not in the limits table, and why
COMPARE_LEFT = ("Not in this table: {names}. It is for scored satellites that hold a longitude slot; a medium-orbit one is judged "
                "in its plane, on its own page.")
SLOT_CONFIRM_WHY = ("Kept steadily {off:.1f}° from the slot in our table for 90 days or more: the table may be out of "
                    "date. Judged against the table until the team confirms it.")

# Each check on a satellite's tile (ui/three_measures.py tile_tags): {key: (the word under its square, its name, what
# it asks)}. The same checks as Home's heat map, in the same order.
TILE_CHECKS = {
    "orbit": ("orbit", "Orbit kept", "is it on the orbit it was placed in: every part of its orbit scores 80 or more of 100"),
    "station": ("station", "Station held", "is it at its own place among the others: in its slot, or in step with "
                                           "its plane"),
    "clock": ("clock", "Clock steady", "does its atomic clock keep even time: no clock message more than 30 ns off what "
                                       "the one before predicted, all day"),
    "burns": ("burns", "Manoeuvre record", "is it looked after on a regular rhythm: no irregular manoeuvre in 90 days, and "
                                      "at most a quarter of the year's manoeuvres irregular"),
    "flag": ("health flag", "Says healthy", "the health bit the satellite broadcasts about itself in its navigation "
                                            "message, read from BKG's hourly and real-time copies (the IGS daily file where they have none); shown, not scored"),
}
