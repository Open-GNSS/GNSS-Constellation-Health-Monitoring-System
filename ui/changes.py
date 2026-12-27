"""Major changes readers should know about, listed in the notices inbox behind the bell (ui/notices.py) on every
page that shows the constellation.

To announce a change, add an entry to CHANGES (newest first is not required; show() sorts). Each says in plain
language what happened and what it means for the reader, and where it came from.
"""
from dataclasses import dataclass
from datetime import datetime
from ui import notices

STATUS = "accent"   # the notice colour (ui/palette.py ACCENT): news, not a fault


@dataclass(frozen=True)
class Change:
    id: str
    date: str                  # "2026-04-21", or "2026-04" when only the month is known
    constellations: tuple      # names as the top bar spells them
    headline: str              # one plain sentence
    meaning: str               # what it means for the reader
    source: str                # who said so
    link: str = ""             # where to read it, when there is a public address


CHANGES = [
    Change(
        id="galileo-nequick-g",
        date="2026-12-27",
        constellations=("NavIC", "QZSS", "BeiDou-3", "BeiDou-3 MEO", "GPS", "GLONASS", "Galileo"),
        headline="Position error on single frequency now corrects Galileo's satellites for the ionosphere with NeQuick-G, "
                 "the model Galileo broadcasts, not with GPS's.",
        meaning="The satellites did not change; the calculation did. The usual error is lower and the day's worst is "
                "slightly higher. Galileo alone on 27 Dec 2026, before → after: median over places and times 2.0 → 1.4 m, "
                "worst 8.4 → 8.8 m. Every constellation together, which counts Galileo's satellites: median 1.9 → 1.3 m, "
                "worst 6.5 → 6.2 m. Dual frequency and every other constellation alone did not change.",
        source="European Commission, Ionospheric Correction Algorithm for Galileo Single Frequency Users, September 2016 "
               "(© EU 2011-2026), linked in the Library; before and after with the ionosphere map of 25 Dec 2026",
    ),
    Change(
        id="leaving-service-from-the-record",
        date="2026-12-27",
        constellations=("NavIC", "QZSS", "BeiDou-3", "BeiDou-3 MEO", "GPS", "GLONASS", "Galileo"),
        headline="The probability that a satellite leaves service within 12 months, which lowers its score, now comes "
                 "from its constellation's own record, not from a fixed figure for its age.",
        meaning="The satellites did not change overnight; the rule did. Each satellite is judged by how many of its "
                "constellation's own satellites have left service, and by how much of its design life it has used. It "
                "counts as healthy and in place by its health today, not by its score. Scores on the data of 26 Dec "
                "2026, before → after: NavIC 26 → 27, QZSS 67 → 63, BeiDou-3 85 → 89, GPS 82 → 92, GLONASS 74 → 78, "
                "Galileo 80 → 82.",
        source="Our record of the 55 satellites that had left service by 26 Dec 2026; see the Library, Risk rules",
    ),
    Change(
        id="beidou3-slot-swap",
        date="2026-04",
        constellations=("BeiDou-3",),
        headline="BeiDou-3 satellites G1 and G4 swapped orbital slots: G1 is now at 160°E and G4 at 140°E.",
        meaning="G1 and G4 are judged against their new slots, so their longitude scores follow the new places. "
                "G4 (PRN 1) left 160°E first, so 140°E, the main slot, was never empty; G1 (PRN 4) then moved to "
                "160°E, the constellation's spare slot. The IGS satellite file still lists G1 at 140°E (checked "
                "16 Oct 2026).",
        source="The team's dashboard note, citing the China Satellite Navigation Office (CSNO) April 2026 "
               "re-designation; the CSNO notice itself not yet seen",
    ),
    Change(
        id="beidou3-signal-ids",
        date="2026-04-21",
        constellations=("BeiDou-3",),
        headline="The signal IDs C01 to C04 moved from four BeiDou-2 satellites to the four BeiDou-3 geostationary satellites.",
        meaning="Older files and charts that use C01 to C04 may mean a BeiDou-2 satellite. G1 was C59, then C62, and "
                "has been C04 since 21 Apr 2026. All 7 BeiDou-3 geostationary and inclined geosynchronous satellites "
                "we track changed ID in March and April 2026; the swap itself took place between 17 and 21 Apr 2026.",
        source="IGS satellite metadata file, checked 16 Oct 2026",
    ),
]


def for_constellations(names):
    """The changes that apply to any of `names`, newest first."""
    return sorted((c for c in CHANGES if set(c.constellations) & set(names)), key=lambda c: c.date, reverse=True)


def _when(date):
    return (datetime.strptime(date, "%Y-%m-%d").strftime("%-d %b %Y") if len(date) > 7
            else datetime.strptime(date, "%Y-%m").strftime("%b %Y"))


def words(change):
    """One change as a notice: when, for which systems, what happened, what it means for the reader, who said so."""
    return (f"{_when(change.date)} · {', '.join(change.constellations)}: {change.headline} What it means: "
            f"{change.meaning} Source: {change.source}" + (f" ({change.link})" if change.link else ""))


def post(names):
    """Send the changes for the constellations in view to the notices inbox, as news; marked read there, one stays
    read for the session."""
    for change in for_constellations(names):
        notices.post(words(change), STATUS)
