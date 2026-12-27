"""Words and links for the risk rules on the Library (ui/risk_rules.py). The rules themselves are the engine's
(almanac/settings.py RISK_FINDING_RULES, RISK_SEVERITY, RISK_WORDS); the score's are in ui/overview_settings.py
and analysis/stop_chance.py."""
from almanac.settings import ALMANAC_URL
from evidence.sources import IGS_SATELLITE_METADATA_URL

VERSION = 1
TITLE = "Risk rules"
# Every link to the rules: the Library opens their section at the rule (views/library.py reads ?rule=).
LINK = "/library?rule={rule}"
ALL = "all"   # ?rule=all: the section, at its top
ANCHOR = "risk-rule-{rule}"   # lower case, so a page never prints a rule id where the reader reads words
CARD_LINK = "Every risk rule, on the Library"   # the Risk card's link, under How we decide
SUMMARY = "version {version}, {when} · {count} rules"
NOT_PUBLISHED = "not published yet"

# The chain, each level decided from the one before it.
CHAIN = (("Satellite", "its status, launch date and design life"),
         ("Plane", "its satellites"),
         ("Constellation", "its worst plane"))
LEVELS = (("S", "Satellite"), ("P", "Plane"), ("C", "Constellation"))
WORDS_TITLE = "Words, in the order they count: the later one wins"   # so "No data" outranks "Low risk"

SCORE_TITLE = "A satellite's score"
LOSS_SAYS = ("the share of position accuracy that goes if this satellite alone leaves service: accuracy is 1 ÷ PDOP, 0 where there "
             "is no position, averaged over the places served and the day")
# what each number says, in the words the Library's glossary takes too (ui/glossary_settings.py)
SCORE_SAYS, HEALTH_SAYS = "how much working service you can count on", "how much works now"
DEPENDABILITY_SAYS = "how much of {what} we can expect to keep"
CONSTELLATION_HEALTH = "the checks on its satellites times the share in use"
SCORE_WHY = (f"The score says {SCORE_SAYS}. Health is {HEALTH_SAYS} and dependability "
             f"{DEPENDABILITY_SAYS.format(what='that')}, so the two multiply.")
# Always "probability of leaving service", never "chance" or "probability" alone: of what is the point (founder, 26 Dec).
CHANCE_NAME = "Probability of leaving service"
CHANCE_MEANS = "how likely the satellite is to leave service for good within the next 12 months, planned retirement included"
CHANCE_FROM = ("how often its own constellation's satellites have left service, times how much of its design life it has used, so "
               "it keeps rising past the design life")
CHANCE_SAYS = f"{CHANCE_MEANS}: {CHANCE_FROM}"
SCORE_ROWS = (
    ("Health", "today's orbit score, as measured"),
    ("Dependability", "100 × (1 − probability of leaving service × loss); 0 for one its operator marks not usable or retired: nobody can count on it"),
    (CHANCE_NAME, CHANCE_SAYS),
    ("Loss", LOSS_SAYS + ", from the daily coverage file"),
    ("Score", "Health × Dependability ÷ 100; with no data for Dependability, Health alone, and the card says why"),
    ("Why multiply", SCORE_WHY + " An average would give a dead satellite that is brand new 50."),
    ("Silent", "said beside the score and never changes it; a silent satellite never counts as healthy or in use, whatever "
               "its score"),
    ("A constellation's", f"its health, {CONSTELLATION_HEALTH}, times the Dependability of every "
                          "satellite in use, multiplied together and rounded once; a satellite in use with no "
                          "Dependability data is left out and counted"),
)
# The record each constellation's probability comes from (registry/stops.csv), one row each.
STOPS_TITLE = "Satellites that left service"
STOPS_MEANS = ("Left service", "it was in service, left it and has not come back, planned retirements included: its signal ID was withdrawn or moved "
               "off its slot, its operator removed it, or all its atomic clocks failed. An outage does not count. Satellites "
               "flown as a test, never made part of the main constellation, or with no design life held are not counted. Half a satellite is added to "
               "each count, so none recorded is never read as a probability of 0")
STOPS_NAMES = {"BeiDou-3": "BeiDou-2 and BeiDou-3"}   # one record: all that left service so far are BeiDou-2 satellites
STOPS_SAYS = ("{stops} of {satellites} satellites, in {years:,.0f} years of work between them: {chance:.1f}% probability of leaving service for one "
              "in the 12 months around the end of its design life")
STOPS_NONE = "no data: no design life is held for any of its satellites"
# What a constellation's record does not hold exactly, said after its figures.
STOPS_UNSURE = {"NavIC": ". The days IRNSS-1C, 1D, 1E and 1G left service are not published, only that they had by July 2025, so the "
                         "day that was reported, 24 July 2025, is used",
                "GLONASS": ". Some of those that left service still broadcast, on a signal ID that has no slot in the constellation; "
                           "each counts as having left on the day it lost its slot",
                "Galileo": ". GSAT0201 and GSAT0202 are not counted: put in the wrong orbit at launch, they were usable only as "
                           "extras, from 30 November 2020 to February 2021"}
# The rule asked about the past, each 12 months from what our record dates before they began (stop_chance.tested()).
TESTED_LABEL = "Tested on past years"
TESTED_SAYS = ("each year since {since}, from only the launches and departures dated before it (with the corrected dates and the design lives we hold today, not those known at the time), "
               "it expected {expected:.0f} satellites in all to leave service within 12 months; {left} did. New satellites launched to "
               "replace them are not predicted")
EXAMPLE = ("NavIC", "IRNSS-1B")   # (constellation, satellite) worked from today's figures
EXAMPLE_LABEL = "Example"
EXAMPLE_SAYS = ("{name} ({constellation}) has used {used}% of its {years:g}-year design life, so its probability of leaving service within 12 months is {chance:.3f}; {lost}, "
                "so its loss is {loss:g}. Dependability = 100 × (1 − {chance:.3f} × {loss:g}) = {dependability:.1f}.")
EXAMPLE_MISSING = "Today's figures for {name} are not published yet."

SOURCES_TITLE = "Where the inputs come from"
REPO = "https://github.com/Open-GNSS/GNSS-Constellation-Health-Monitoring-System/"
STOPS_TABLE = ("record of satellites that left service, each with its source", REPO + "blob/main/registry/stops.csv")
SOURCES = (
    ("Launch date", (("IGS satellite metadata file", IGS_SATELLITE_METADATA_URL),
                     ("checked against SATCAT", "https://celestrak.org/satcat/search.php"))),
    ("Design life", (("design-life table, each block with its source", REPO + "blob/main/registry/design_life.csv"),)),
    ("Operating status", (("status rules: an operator's own page, then its broadcast health flag",
                           REPO + "blob/main/almanac/settings.py"),
                          ("IGS daily navigation file via BKG", "https://igs.bkg.bund.de/"))),
    ("Left service", (STOPS_TABLE, ("signal IDs, from the IGS satellite metadata file", IGS_SATELLITE_METADATA_URL))),
    ("Loss", (("daily coverage file", REPO + "tree/coverage-data"),)),
)
# The newest published file's address (its "key"), not the file: the page holds no copy of the address, and fetching
# it on every Library page is not worth a click saved.
DATA = ("Data: where the newest published file is (JSON)", ALMANAC_URL + "/v1/snapshot/latest")
CODE = ("the rules as code", REPO + "blob/main/almanac/risk.py")
