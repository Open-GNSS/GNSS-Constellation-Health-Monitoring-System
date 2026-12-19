"""The words the Overview draws with, named once: the technical term for each score part, and the satellite states.

Each part is named on the page by its technical term (ui/measures.py COLUMNS defines each in the shared tooltip).
"""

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
WEAKEST_SCORED = "{term} scores {score:.0f} of 100, its lowest part"
DEADBAND_TRAIL_DAYS = 30

# The orbit answer's word for each band (analysis/score_rules.py STATUS_FROM), of the score or its weakest part.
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

OPERATOR_NOT_USABLE_WORDS = "not usable, by its operator"   # a satellite's risk reason when its operator overrides risk
RISK_LEGEND = ("Low risk", "Moderate risk", "High risk", "Out of service", "No data")   # almanac/settings.RISK_WORDS
# A satellite's score is its orbit score times its risk's factor, so the tile shows one number and one colour (the
# founder, 19 Dec: "having a 100 and all green and saying out of service is stupid"). Out of service is 0, as the
# constellation score already counts a not-usable satellite (ui/system_summary.score_from); No data leaves the score as
# measured. Moderate and High are a first setting, for the team to set.
RISK_SCORE_FACTORS = {"Low risk": 1.0, "Moderate risk": 0.9, "High risk": 0.7, "Out of service": 0.0, "No data": 1.0}
RISK_SCORE_WORDS = "{raw:.1f} orbit score × {factor:g} for {word}"   # how a tile's score was made, in its hover and card
RISK_ENGINE_SOURCE = ("OpenGNSS risk rules v1", "https://almanac.opengnss.org/v1/snapshot/latest")
OPERATOR_SOURCE_WORDS = "its operator's status page"   # when the snapshot names no source for an operator's word
NOT_USABLE_SENTENCE = "Its operator marks it not usable."
NOT_USABLE_NOTICE_FACE = "Its operator marks it not usable: {notice}."
NOTICE_FROM = "{number}, from {day}"

# The Reason row when we hold no notice from the operator, and where each operator publishes its notices: words, a
# link (none for the BeiDou and GLONASS operators' own sites: named in words only, founder 17 Dec), or a sentence
# when there is no such place. Keyed by registry name (BeiDou-3 and BeiDou-3 MEO are BeiDou).
REASON_NO_NOTICE = "No notice from the operator that we hold."
REASON_NO_SOURCE = "No source we read reports on it today."
REASON_PLACE_PREFIX = "The operator's notices: "
OPERATOR_NOTICES = {
    "Galileo": {"words": "European GNSS Service Centre, notices to Galileo users (NAGU)",
                "url": "https://www.gsc-europa.eu/system-service-status/nagu-information"},
    "GPS": {"words": "US Coast Guard Navigation Center notices (NANU), CelesTrak's copy",
            "url": "https://celestrak.org/GPS/NANU/"},
    "QZSS": {"words": "QZSS notices to users (NAQU)", "url": "https://sys.qzss.go.jp/dod/en/naqu/index.html"},
    "BeiDou": {"words": "BeiDou's test and assessment centre (CSNO-TARC)"},
    "GLONASS": {"words": "the GLONASS Information and Analysis Center (IAC)"},
    "NavIC": {"say": "We read no notices from ISRO."},
}

SCORE_OF_WORD = "orbit"
SCORE_WITH_RISK_WORD = "orbit × risk"   # under a score with its risk folded in (RISK_SCORE_FACTORS)
BEZEL_ARIA_WORDS = "Score {score:.1f} of 100; {checks}"

OPERATING_NOT_READ_WORDS = "Operating status not read"
OPERATING_NOT_REFRESHED_WORDS = "Operating status not refreshed; as of {words}"
OPERATING_AS_OF_WORDS = "Operating status as of {words}"
OPERATING_NO_TIME_WORDS = "a time not given"   # a snapshot whose time cannot be read: never "unknown"

DETAIL_LABELS = {
    "summary": "Summary",
    "answers": "Answers",
    "score": "Score",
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
SLOT_CONFIRM_WHY = ("Kept steadily {off:.1f}° from the slot in our table for 90 days or more: the table may be out of "
                    "date. Judged against the table until the team confirms it.")

# Each check on a satellite's tile (ui/three_measures.py tile_tags): {key: (the word under its square, its name, what
# it asks)}. The same checks as Home's heat map, in the same order.
TILE_CHECKS = {
    "orbit": ("orbit", "Orbit kept", "is it on the orbit it was placed in: every part of its orbit scores 80 or more of 100"),
    "station": ("station", "Station held", "is it at its own place among the others: in its slot and not drifting, or in "
                                           "step with its plane"),
    "clock": ("clock", "Clock steady", "does its atomic clock keep even time: no clock message more than 30 ns off what "
                                       "the one before predicted, all day"),
    "burns": ("burns", "Burn record", "is it looked after on a regular rhythm: no irregular thruster burn in 90 days, and "
                                      "at most a quarter of the year's burns irregular"),
    "flag": ("health flag", "Says healthy", "the health bit the satellite broadcasts about itself in its navigation "
                                            "message, read from BKG's real-time copy (the IGS daily file where it has none); shown, not scored"),
}
