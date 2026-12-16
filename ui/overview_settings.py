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
DEADBAND_TRAIL_DAYS = 30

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
