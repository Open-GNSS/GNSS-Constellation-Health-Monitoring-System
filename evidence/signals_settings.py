"""Signals as declared: the settings analysis/signals_seen.py and scripts/signals_check.py read. The declared table's
file name and columns are with the other registry tables, in evidence/registry_settings.py."""

# A RINEX observation code is type letter, band digit, attribute (C5A). For NavIC the digit names the band.
NAVIC_BAND_DIGITS = {"5": "L5", "9": "S", "1": "L1"}
# A Trimble receiver writes a pseudorange pinned at 2^24 or 2^26 m (or a metre under) when the true value is out of
# its range: the 2026-11-15 file at BHPL00IND has IRNSS-1E's range falling smoothly to 16777216.000 and staying there.
# The S-band value then follows the pinned L5 one, 1 to 100 m off it (IRNSS-1F's sat 5 to 26 m under 2^26 all day).
# Such a value is no measurement, so that epoch does not count. A real range comes within 1 km of either only while
# passing through, for a few epochs.
PLACEHOLDER_PSEUDORANGES_M = (2.0 ** 24, 2.0 ** 26)
PLACEHOLDER_WITHIN_M = 1000.0
# IGS stations whose daily 30 s observation files BKG serves without a login, and which record NavIC: BHPL00IND
# (Bhopal, Trimble) records L5 and S; NNOR00AUS (New Norcia) and MAL200KEN (Malindi), both Septentrio, record L5 and L1.
SIGNALS_STATIONS = ("BHPL00IND", "NNOR00AUS", "MAL200KEN")
