"""Which signals each satellite sends, and how we hear it: the stations and the names of the signals, in one place.

Change a value here by pull request. Nothing else needs editing.
"""

# The IGS observation files the daily check reads (scripts/signals_heard.py), from BKG's IGS data centre, open and with
# no login. Each station is a fixed receiver that records every signal it tracks, from every constellation it can,
# every 30 seconds. {BKG's station code: (short name, place, why this one)}. Together they put every constellation,
# the regional ones too, in view of at least one receiver that can track it (checked in their file headers, 16 Nov 2026).
STATIONS = {
    "IISC00IND": ("IISC", "Bengaluru, India", "under NavIC's coverage; its receiver also tracks QZSS and the four global constellations"),
    "MIZU00JPN": ("MIZU", "Mizusawa, Japan", "under QZSS's coverage; also tracks NavIC and the four global constellations"),
    "DARW00AUS": ("DARW", "Darwin, Australia", "the southern part of QZSS's and BeiDou's orbits; also tracks NavIC and the four global constellations"),
    "WTZR00DEU": ("WTZR", "Wettzell, Germany", "Europe: GPS, GLONASS, Galileo and BeiDou (its receiver does not track QZSS)"),
    "HRAO00ZAF": ("HRAO", "Hartebeesthoek, South Africa", "Africa and the southern hemisphere; tracks all six constellations"),
    "BOGT00COL": ("BOGT", "Bogota, Colombia", "the Americas: GPS, GLONASS, Galileo and BeiDou (its receiver does not track QZSS or NavIC)"),
}
# Where each station's file is fetched, in this order: the next only when the one before did not give it (the same
# rule as BROADCAST_SOURCES in evidence/settings.py). ESA GSSC had all six stations' files for 18 Nov 2026 (checked 20 Nov).
FILE_SOURCES = (
    ("BKG", "https://igs.bkg.bund.de/root_ftp/IGS/obs/{year}/{doy:03d}/{code}_R_{year}{doy:03d}0000_01D_30S_MO.crx.gz"),
    ("ESA GSSC", "ftp://gssc.esa.int/gnss/data/daily/{year}/{doy:03d}/{code}_R_{year}{doy:03d}0000_01D_30S_MO.crx.gz"),
)
FOLDER = "https://igs.bkg.bund.de/root_ftp/IGS/obs/{year}/{doy:03d}/"
SAMPLE_EVERY = 20   # read one 30-second epoch in 20 (one in ten minutes). Our choice: a satellite in view stays in view for
                    # hours, so the day's signals are the same as from every epoch, for a twentieth of the reading.

# RINEX 3 observation codes. A code is a type letter, a band digit and an attribute letter ("C1C": pseudorange, band 1,
# attribute C). A satellite sends a signal if a receiver records a pseudorange (C) or carrier phase (L) code for it.
# Source: RINEX 3.05, section 5.1 and table A2 (https://files.igs.org/pub/data/format/rinex305.pdf), and for each
# signal's name the constellation's interface document: IS-GPS-200/705/800, Galileo OS SIS ICD, BeiDou ICD (B1I, B1C,
# B2a, B2b, B3I), GLONASS ICD, IS-QZSS-PNT, IRNSS ICD. {constellation letter: [(band digit, attribute letters, name)]}
SIGNALS = {
    "G": [("1", "C", "L1 C/A"), ("1", "SLX", "L1C"), ("1", "PWYN", "L1 P(Y)"), ("1", "M", "L1 M"),   # W, N: P(Y) tracked without its code
          ("2", "C", "L2 C/A"), ("2", "SLX", "L2C"), ("2", "PWYND", "L2 P(Y)"), ("2", "M", "L2 M"),   # 2D: semi-codeless P(Y), not L2C; M: the military code
          ("5", "IQX", "L5")],
    "R": [("1", "CP", "G1"), ("4", "ABX", "G1a"), ("2", "CP", "G2"), ("6", "ABX", "G2a"), ("3", "IQX", "G3")],
    "E": [("1", "ABCXZ", "E1"), ("5", "IQX", "E5a"), ("7", "IQX", "E5b"), ("8", "IQX", "E5 (AltBOC)"),
          ("6", "ABCXZ", "E6")],
    "C": [("2", "IQX", "B1I"), ("1", "DPX", "B1C"), ("1", "ANSLZ", "B1A"), ("5", "DPX", "B2a"),
          ("7", "IQX", "B2I"), ("7", "DPZ", "B2b"), ("8", "DPX", "B2 (a+b)"), ("6", "IQX", "B3I"), ("6", "DPZ", "B3A")],
    "J": [("1", "C", "L1 C/A"), ("1", "SLX", "L1C"), ("1", "B", "L1Sb"), ("1", "Z", "L1S"), ("2", "SLX", "L2C"),
          ("5", "IQX", "L5"), ("5", "DPZ", "L5S"), ("6", "SLXZ", "L6"), ("6", "E", "L6E")],
    "I": [("5", "ABCX", "L5"), ("9", "ABCX", "S"), ("1", "DPX", "L1")],
}
# Open civil ranging signals only, named as SIGNALS names them (the same ICDs as the table above). Two signals on one
# carrier band (e.g. L1 C/A and L1C) are one band for dual-frequency geometry.
CIVIL_BANDS = {
    "G": {"L1 C/A": "L1", "L1C": "L1", "L2C": "L2", "L5": "L5"},
    "R": {"G1": "L1", "G1a": "L1", "G2": "L2", "G2a": "L2", "G3": "L5"},
    "E": {"E1": "L1", "E5a": "L5", "E5b": "L5", "E5 (AltBOC)": "L5", "E6": "L6"},
    "C": {"B1I": "L1", "B1C": "L1", "B2a": "L5", "B2I": "L5", "B2b": "L5", "B2 (a+b)": "L5", "B3I": "L6"},
    "J": {"L1 C/A": "L1", "L1C": "L1", "L2C": "L2", "L5": "L5", "L6": "L6", "L6E": "L6"},   # L1S, L1Sb, L5S: augmentation
    "I": {"L1": "L1", "L5": "L5", "S": "S"},
}


def signal_name(system, code):
    """The plain signal name for a satellite of `system` ("G") and the band and attribute of an observation code
    ("1C"), or "band 1" when the table above does not know it, so a new code is shown, never dropped."""
    for band, attributes, name in SIGNALS.get(system, []):
        if code[0] == band and code[1:2] in attributes:
            return name
    return f"band {code[0]}"


# What a declared signal's day was (ui/signals_view.py compare): {state: (chip colour, bar segment, the words)}.
# "missing" is the only one that points at the satellite: a station that recorded it tracks that signal from other
# satellites, yet not from it. "No data" and "encrypted" say what the data cannot tell. A receiver "tracks" a signal
# when it locks onto it and records measurements; the state keys keep their first names.
SIGNAL_STATES = {
    "heard": ("ok", "ok", "tracked"),
    "missing": ("bad", "bad", "not tracked where a station should have: likely not transmitted"),
    "unseen": ("idle", "idle", "no data: no station tracked the satellite that day"),
    "untracked": ("idle", "idle", "no data: no station that tracks this signal had it in view"),
    "closed": ("idle", "out", "encrypted, not public: it needs special access, so public receivers cannot track it"),
    "extra": ("accent", "accent", "tracked, not in the declared list"),
}
# The section's key, in the bar's order: (segment, short word, what it says about the satellite).
SIGNAL_KEY = [
    ("ok", "tracked", "at least one station recorded a pseudorange or carrier phase on it: the satellite was transmitting it"),
    ("bad", "not tracked", "a station that tracks this signal from other satellites recorded this satellite, but not this "
                           "signal: likely not transmitted"),
    ("idle", "no data", "no station that can track it had the satellite in view: this says nothing about the satellite"),
    ("out", "encrypted, not public", "only a receiver with special access, a military or government one, can use it: public "
                                     "receivers cannot track it"),
    ("accent", "tracked, not declared", "recorded by a station, but not in the operator's documents we hold"),
]
# How a signal comes to count as tracked, as three steps drawn at the top of the section: (icon, step, words).
# {documents}: "3 documents"; {stations}: "6 IGS ground stations"; {day}: the day read.
SIGNAL_STEPS = [
    ("quote", "Declared", "{documents} from the operator list the signals each satellite design transmits"),
    ("radar", "Tracked", "{stations}: each records every signal its receiver locks onto, every 30 seconds"),
    ("database", "Read", "their RINEX observation files for {day}: a measurement on a signal from a satellite shows it "
                         "was transmitting that signal"),
]
SIGNAL_TITLE = "Signals: declared by the operator, tracked by IGS stations"
SIGNAL_MEANING = ("A signal counts as tracked when at least one station's receiver recorded a pseudorange or carrier "
                  "phase for it from that satellite during the day. It shows the satellite was transmitting that signal, "
                  "not how good the signal was.")
