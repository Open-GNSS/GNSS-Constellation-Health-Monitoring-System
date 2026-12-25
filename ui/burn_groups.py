"""What part of the burn picture a classified burn belongs to (ui/burn_ledger.py, ui/figures/burns.py): the grouping, its
words and its colours, in one place and without Streamlit."""
from analysis import burn_class_settings as S
from analysis.burn_classes import (
    ARTEFACT, DECIDED, DISPOSAL, OFF_CYCLE, OFF_PATTERN, RELOCATION, RESPONSE as RESPONSE_CLASS, ROUTINE_EW, ROUTINE_NS,
)
from ui import palette

ROUTINE, PLANNED, RESPONSE, OFF, OPEN = "routine", "planned", "response", "off", "open"   # the picture's groups
ARTEFACT_GROUP = "artefact"
# (group, its words) in the order drawn, left to right. "open" is every burn found whose class is not counted: only the
# interval is off, the satellite had too few earlier burns of its own to compare with, or no test decides (why()).
GROUPS = ((ROUTINE, "routine"), (PLANNED, "relocation or end of life"), (RESPONSE, "correction"),
          (OFF, "atypical size or direction"), (OPEN, "class uncertain"))
# The shape variant each group takes in a Plotly figure, added to the kind's circle or diamond, so shape says it as well
# as colour: filled, open, open with an x, open with a +, open with a dot. (A filled x or + is invisible: Plotly draws
# the x in the outline colour, which here is the fill colour.)
GROUP_SYMBOL = {ROUTINE: "", PLANNED: "-open", RESPONSE: "-x-open", OFF: "-cross-open", OPEN: "-open-dot"}
# What each group counts as, said after the burn's kind in a tooltip.
VERDICT = {ROUTINE: "counted: routine", PLANNED: "planned: counted neither way", RESPONSE: "counted: irregular",
           OFF: "counted: irregular", OPEN: "counted neither way", ARTEFACT_GROUP: "a record error, left out"}
COUNT_KEYS = tuple(key for key, _ in GROUPS) + (ARTEFACT_GROUP,)
CONFIDENCE_WORDS = {"high": "high, every test agrees", "medium": "medium, probably right",
                    "low": "low, a guess: not counted"}
# Why a burn is in its group, where the classifier left no note of its own (why()).
WHY = {ROUTINE_EW: "it reverses the drift inside its longitude deadband, at its usual size or interval",
       ROUTINE_NS: "it moves the inclination towards its target, at its usual size or after its usual gap",
       OFF_CYCLE: "its size and direction are routine; only the interval since the one before is outside its usual range",
       "peers": (f"fewer than {S.MIN_PRIORS} earlier manoeuvres of its own in the record, so it was compared with the manoeuvres "
                 "of other satellites: it looks like {found}, at low confidence"),
       "no norm": f"fewer than {S.MIN_PRIORS} earlier manoeuvres of its own, and too few from other satellites, to compare with",
       "undecided": "no test decides: its drift before the manoeuvre was too small to give a direction, or it did not move "
                    "towards its target"}


# The same in one short line, for a mark's hover; the full one is in the list of manoeuvres.
WHY_SHORT = {ROUTINE_EW: "it reverses the drift, at its usual size or interval",
             ROUTINE_NS: "it moves the inclination towards its target",
             OFF_CYCLE: "only its interval is outside the usual range",
             "peers": "too few earlier manoeuvres of its own; it looks like {found}",
             "no norm": "too few earlier manoeuvres to compare with",
             "undecided": "no test decides"}


def group_of(burn_class, counted):
    """Which part of the picture one burn belongs to (a counted burn is a decided one at medium confidence or better)."""
    if burn_class == ARTEFACT:
        return ARTEFACT_GROUP
    if burn_class in (RELOCATION, DISPOSAL):
        return PLANNED
    if counted and burn_class in (ROUTINE_EW, ROUTINE_NS):
        return ROUTINE
    if counted and burn_class == RESPONSE_CLASS:
        return RESPONSE
    if counted and burn_class == OFF_PATTERN:
        return OFF
    return OPEN


def why(burn_class, counted, note="", short=False):
    """Why one burn is in its group, from what the classifier tested (analysis/burn_classes.py): for a correction what
    it answered, for a burn whose class is uncertain what was missing. Degrees are written as the sign, a burn as the page's word. short: one line,
    for a hover (WHY_SHORT)."""
    words = WHY_SHORT if short else WHY
    note = str(note or "").replace(" degrees/day", "° a day").replace(" degrees", "°").replace("burn", "manoeuvre")
    if burn_class in DECIDED and not counted:   # decided against its peers only: the one way a decided class is low
        return words["peers"].format(found=burn_class)
    if group_of(burn_class, counted) == OPEN and burn_class != OFF_CYCLE:
        return words["no norm" if "too little history" in note else "undecided"]
    return words.get(burn_class) or note


# The colour of each group in a Plotly figure (palette constants, mapped to the theme); None is drawn outlined and empty.
COLOURS = {ROUTINE: palette.OK, PLANNED: palette.IDLE, RESPONSE: palette.BAD, OFF: palette.WARN}
