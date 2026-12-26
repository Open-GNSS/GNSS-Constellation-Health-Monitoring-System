"""The glossary's words (ui/glossary.py draws them on the Library): every technical term the dashboard uses, each
defined once. A tooltip or a help card that defines one of these takes it from here (said()).

Each entry: "term"; "az", what it is filed under when that is not the term itself; "symbol" (or abbreviation) and "unit",
"" when it has none; "means", its definition in one sentence, and "more", a second one or ""; "sources", (name, address)
of what the definition was checked against on 25 Dec 2026, or our own rule; "pages", the pages that use it, by title
(ui/shell.py PAGES); "picture", a key into ui/glossary.py pictures(), or none.
"""
from ui.overview_settings import RISK_CHANCE_SAYS
from ui.limits import SLOT_ALLOWED, SLOT_ALLOWED_TILTED
from ui import risk_rules_settings as rules

TITLE = "Glossary"
SECTION_TITLE = "Technical terms, A to Z"
SUMMARY = "{count} terms, each with its symbol, its unit, where the definition comes from and the pages that use it"
KEY = "library_glossary"   # the section's key (ui/reveal.py)
LINK = "/library?term={term}"   # the Library opens the glossary at this term (views/library.py reads ?term=)
ANCHOR = "term-{term}"
USED_ON, SOURCE = "Used on", "Source"
IN_GLOSSARY = "{term} in the glossary"   # the link at a tooltip's foot

_SPS = "https://www.gps.gov/sites/default/files/2025-07/2020-SPS-performance-standard.pdf"
_NASA = ("NASA, Basics of Space Flight: glossary", "https://science.nasa.gov/learn/basics-of-space-flight/glossary/")
_ITU_KEEPING = ("ITU-R S.484, station-keeping in longitude", "https://www.itu.int/dms_pubrec/itu-r/rec/s/R-REC-S.484-3-199203-I!!PDF-E.pdf")
_ITU_ORBITS = ("ITU Radio Regulations, as in 47 CFR § 2.1", "https://www.law.cornell.edu/cfr/text/47/2.1")
_NAVIC_ICD = ("ISRO, NavIC signal document for L5 and S", "https://www.isro.gov.in/media_isro/pdf/SateliteNavigation/irnss_sps_icd_version1.1-2017.pdf")
_IGS_METADATA = ("IGS, satellite metadata", "https://igs.org/mgex/metadata/")
_QZO = ("QZSS, Quasi-Zenith Satellite Orbit", "https://qzss.go.jp/en/technical/technology/orbit.html")
_NAVIPEDIA = "https://gssc.esa.int/navipedia/index.php/"
_NAVIPEDIA_IONO = ("Navipedia, Ionospheric Delay", _NAVIPEDIA + "Ionospheric_Delay")
_BANDS = [("Navipedia, Galileo signals", _NAVIPEDIA + "Galileo_Signal_Plan"), ("BeiDou signals", _NAVIPEDIA + "BeiDou_Signal_Plan"),
          ("QZSS signals", _NAVIPEDIA + "QZSS_Signal_Plan")]   # each gives its signals' carrier frequencies
_CELESTRAK_TLE = ("CelesTrak, two-line element set format", "https://celestrak.org/columns/v04n03/")
_RULES = ("OpenGNSS risk rules", rules.LINK.format(rule=rules.ALL))

_RULE = dict(rules.SCORE_ROWS)   # the Library's rule card, row by row: the score's words are the rule's, not a copy


def _cap(words):
    return words[0].upper() + words[1:]


def _sps(where):
    return (f"GPS SPS Performance Standard 2020, {where}", _SPS)


def _entry(term, means, more="", symbol="", unit="", sources=(), pages=(), picture="", az=""):
    return {"term": term, "means": means, "more": more, "symbol": symbol, "unit": unit, "sources": tuple(sources),
            "pages": tuple(pages), "picture": picture, "az": az or term}


TERMS = {
    "along-track-manoeuvre": _entry(
        "Along-track manoeuvre", "A small thruster firing along the direction of flight that adjusts the semi-major axis, and so keeps "
        "a satellite's place along its orbital plane.",
        sources=[("Dai and others 2019, manoeuvres of GPS satellites", "https://www.mdpi.com/2072-4292/11/16/1949"),
                 ("DLR, orbit control with along-track manoeuvres",
                  "https://ntrs.nasa.gov/api/citations/20080012717/downloads/20080012717.pdf"), _sps("table 3.2-3, note 1")],
        pages=["Station-keeping"]),
    "chance": _entry(
        "Chance (that a satellite stops)", "Our setting for how likely a satellite is to stop working, from how much of its design "
        "life it has used.", f"It is {RISK_CHANCE_SAYS}.", sources=[_RULES], pages=["Home", "Overview"]),
    "deadband": _entry(
        "Longitude deadband", "The range of longitude either side of its slot that a satellite must stay inside.",
        f"This dashboard allows ±{SLOT_ALLOWED['GEO']:g}° for a geostationary satellite and ±{SLOT_ALLOWED_TILTED:g}° for an "
        "inclined one, measured at the centre of its figure of eight.", unit="°",
        sources=[("ITU-R S.484, which recommends ±0.1° for the fixed-satellite service", _ITU_KEEPING[1])],
        pages=["Home", "Overview", "Station-keeping"], picture="deadband"),
    "delta-v": _entry(
        "Delta-v", "The change in velocity a manoeuvre gives a satellite.",
        "The propellant used grows with it, so the Δv spent each year says how fast the tank is emptying.", "Δv", "m/s",
        [("NASA, Basics of Space Flight: navigation", "https://science.nasa.gov/learn/basics-of-space-flight/chapter13-1/")],
        ["Overview", "Station-keeping"], "dv"),
    "design-life": _entry(
        "Design life", "The number of years a satellite is built to work to its specification.",
        "Many work past it; our risk rules compare a satellite's age with it.", unit="years",
        sources=[("ECSS, Glossary of terms, 2.3.146 lifetime",
                  "https://ecss.nl/wp-content/uploads/2023/10/ECSS-S-ST-00-01C_Rev.1(11October2023).pdf"),
                 ("NASA Goddard, spacecraft longevity",
                  "https://ntrs.nasa.gov/api/citations/20230008984/downloads/LExSO_Spacecraft%20Thoughts%20About%20Longevity_updated.pdf")],
        pages=["Home", "Overview"]),
    "dependability": _entry(
        "Dependability", _cap(rules.DEPENDABILITY_SAYS.format(what="a satellite's health")) + f": {_RULE['Dependability']}.",
        "Chance and loss have their own entries here.", unit="%", sources=[_RULES], pages=["Home", "Overview"]),
    "dop": _entry(
        "Dilution of precision", "How much the satellites' places in the sky multiply the range error into an error in "
        "position or time.", "Lower is better. PDOP is for position, HDOP its horizontal part, VDOP its vertical part, TDOP "
        "for time, and GDOP for position and time together.", "DOP",
        sources=[_sps("appendix C"), ("Navipedia, Positioning Error", _NAVIPEDIA + "Positioning_Error")],
        pages=["Geometry"]),
    "drift": _entry(
        "Longitude drift rate", "How fast a satellite's mean longitude moves, east or west.",
        "It follows from the semi-major axis: 1 km above the geostationary radius gives 0.013° a day to the west.", "λ̇", "° a day",
        [_ITU_KEEPING], ["Home", "Overview", "Station-keeping", "Geometry"]),
    "east-west-manoeuvre": _entry(
        "East-west manoeuvre", "A thruster firing that adjusts the semi-major axis, and with it the drift, to hold a satellite's "
        "longitude inside its deadband.", symbol="E-W", sources=[_ITU_KEEPING], pages=["Overview", "Station-keeping"]),
    "eccentricity": _entry(
        "Eccentricity", "How far an orbit is from a circle: the distance between the foci of its ellipse divided by the "
        "ellipse's major axis.", "0 is a circle.", "e", sources=[_NASA], pages=["Overview"]),
    "element-set": _entry(
        "Element set", "The numbers that describe one satellite's orbit at one moment, called its epoch.",
        "The pages also call it an orbit record. CelesTrak and Space-Track publish it as GP data, in the TLE or OMM format.",
        sources=[_CELESTRAK_TLE, ("GP data formats", "https://celestrak.org/NORAD/documentation/gp-data-formats.php")],
        pages=["Overview", "Station-keeping", "Geometry", "World map"]),
    "elevation-mask": _entry(
        "Elevation mask", "The angle above the horizon under which a satellite is not counted.",
        "Receivers commonly use one between 0° and 15°.", unit="°", sources=[_sps("section A.3.2")],
        pages=["Overview", "Geometry"]),
    "ephemeris": _entry(
        "Broadcast ephemeris", "The orbit values a satellite broadcasts about itself, from which a receiver works out where it is.",
        "They are good for a few hours, so the satellite sends new ones through the day.",
        sources=[("Navipedia, satellite coordinates", _NAVIPEDIA + "GPS_and_Galileo_Satellite_Coordinates_Computation"),
                 _sps("appendix C")], pages=["Overview"]),
    "epoch": _entry(
        "Epoch", "The date and time the values in an element set are for.",
        "A position at any other time is worked out from there.",
        sources=[_CELESTRAK_TLE], pages=["Overview"]),
    "geo": _entry(
        "Geostationary orbit", "A circular orbit over the equator that turns with the Earth, so the satellite stays over one "
        "longitude.", "Its altitude is about 35,786 km. This dashboard also calls a geosynchronous orbit tilted by less than 10° geostationary.",
        "GEO",
        sources=[("IADC Space Debris Mitigation Guidelines, 3.3.3",
                  "https://www.unoosa.org/documents/pdf/spacelaw/sd/IADC-2002-01-IADC-Space_Debris-Guidelines-Revision1.pdf"), _ITU_ORBITS],
        pages=["Home", "Overview", "Station-keeping", "Geometry", "Master map"]),
    "graveyard-orbit": _entry(
        "Graveyard orbit", "The orbit above the geostationary one where a satellite is left at the end of its life, out of "
        "the way of the working ones.", "Its lowest point should stay at least 200 km above the geostationary altitude. Satellites in medium Earth orbit "
        "have disposal orbits of their own.",
        sources=[("ITU-R S.1003, protection of the geostationary orbit",
                  "https://www.itu.int/dms_pubrec/itu-r/rec/s/R-REC-S.1003-2-201012-I!!PDF-E.pdf")],
        pages=["Home", "Overview", "Station-keeping"]),
    "health": _entry(
        "Health", f"{_cap(rules.HEALTH_SAYS)}: for a satellite, {_RULE['Health']}; for a constellation, "
        f"{rules.CONSTELLATION_HEALTH}.", unit="of 100", sources=[_RULES], pages=["Home", "Overview"]),
    "health-flag": _entry(
        "Health flag", "The part of the navigation message in which the operator says whether the satellite's signals may be "
        "used.", "The World map calls it broadcast health.", sources=[_sps("section 2.3.2")], pages=["Home", "Overview", "World map"]),
    "ground-track": _entry(
        "Ground track", "The path on the Earth's surface directly under a satellite as it moves.",
        "A geostationary satellite's is nearly a point; an inclined geosynchronous one's is a figure of eight.",
        sources=[("NASA, LRO ground track", "https://svs.gsfc.nasa.gov/3576"), _QZO], pages=["Overview", "Station-keeping"]),
    "igso": _entry(
        "Inclined geosynchronous orbit", "An orbit tilted to the equator that takes one turn of the Earth to go round, so the "
        "satellite traces a figure of eight over one longitude.", symbol="IGSO", sources=[_ITU_ORBITS, _QZO],
        pages=["Home", "Overview", "Station-keeping", "Geometry", "Master map"]),
    "inclination": _entry(
        "Inclination", "The angle between the orbit's plane and the plane of the Earth's equator.",
        "0° is an orbit over the equator.", "i", "°", [_ITU_ORBITS], ["Overview", "Station-keeping", "Geometry"], "inclination"),
    "ionospheric-delay": _entry(
        "Ionospheric delay", "The extra distance a signal seems to travel because the charged upper atmosphere slows it.",
        "It depends on the frequency, so a receiver that uses two frequencies can remove most of it.", unit="m",
        sources=[_NAVIPEDIA_IONO], pages=["Overview", "Geometry"]),
    "irregular-manoeuvre": _entry(
        "Irregular manoeuvre", "By our rule, a manoeuvre off the satellite's own routine: made after it had already strayed, in a "
        "cluster, undone at once, or of an unusual size or direction.", "Planned moves are counted neither way.",
        sources=[("our rule, as code", rules.REPO + "blob/main/analysis/burn_classes.py")], pages=["Home", "Overview", "Station-keeping"]),
    "l1": _entry("L1 band", "The carrier frequency 1575.42 MHz.", "GPS, NavIC's newer satellites, Galileo (E1), BeiDou-3 (B1C) "
                 "and QZSS each have an open signal on it.", "L1", "MHz", [_sps("section 2"), *_BANDS, ("ISRO, NavIC signal document for L1",
                 "https://www.isro.gov.in/media_isro/pdf/SateliteNavigation/NavIC_SPS_ICD_L1_final.pdf")], ["Overview"]),
    "l5": _entry("L5 band", "The carrier frequency 1176.45 MHz.", "GPS, NavIC, Galileo (E5a), BeiDou-3 (B2a) and QZSS each "
                 "have an open signal on it.", "L5", "MHz", [_sps("section 2"), *_BANDS, _NAVIC_ICD], ["Overview"]),
    "loss": _entry(
        "Loss (if a satellite stops)", f"How much worse a position is without it: {_RULE['Loss']}.", "It is 0 when the others fully cover for it, and 1 when no position is left without it.",
        sources=[_RULES], pages=["Overview"]),
    "meo": _entry(
        "Medium Earth orbit", "Any orbit between low Earth orbit and the geostationary orbit.",
        "GPS satellites fly in one at about 20,200 km and go round twice a day.", "MEO",
        sources=[("ESA, Types of orbits", "https://www.esa.int/Enabling_Support/Space_Transportation/Types_of_orbits"),
                 ("GPS.gov, Space Segment", "https://www.gps.gov/space-segment")],
        pages=["Home", "Overview", "Station-keeping", "Geometry", "Master map"]),
    "nagu": _entry(
        "Notice Advisory to Galileo Users", "The operator's notice of a planned or unplanned event that affects Galileo's signals or service.",
        "On the Master map, the notes on GLONASS satellites use the same letters for GLONASS's own notices.", symbol="NAGU", sources=[("European GNSS Service Centre, NAGUs", "https://www.gsc-europa.eu/system-service-status/nagu-information")],
        pages=["Overview", "Master map"]),
    "nanu": _entry(
        "Notice Advisory to Navstar Users", "The operator's notice of a change in the GPS constellation, such as planned maintenance or an "
        "outage.", symbol="NANU", sources=[("US Coast Guard Navigation Center, NANUs", "https://www.navcen.uscg.gov/nanu-abbreviations-and-descriptions")],
        pages=["Master map"]),
    "naqu": _entry(
        "Notice Advisory to QZSS Users", "The operator's notice of an outage, a fault or a planned event on a QZSS satellite.",
        symbol="NAQU", sources=[("QZSS, NAQU message", "https://sys.qzss.go.jp/dod/en/naqu.html")], pages=["Overview"]),
    "navigation-message": _entry(
        "Navigation message", "The data a satellite sends with its signal: its orbit (the ephemeris), its clock correction, "
        "its health and the time.", "Without it a receiver cannot use the satellite.", sources=[_sps("appendix C")],
        pages=["Home", "Overview", "World map"]),
    "north-south-manoeuvre": _entry(
        "North-south manoeuvre", "A thruster firing that keeps the inclination within its limit.",
        "The Moon and the Sun change a geostationary satellite's inclination by 0.75° to 0.95° a year.", "N-S",
        sources=[_ITU_KEEPING], pages=["Overview", "Station-keeping"]),
    "not-usable": _entry(
        "Not usable", "The status of a satellite whose operator says it is not to be used.",
        "It is said beside the score. Its dependability is 0, so its score is 0; with no data for its health it has no score.", sources=[_RULES], pages=["Home", "Overview"]),
    "orbital-plane": _entry(
        "Orbital plane", "The flat surface an orbit lies in.", "A constellation in medium Earth orbit spreads its satellites "
        "over several: GPS over six.", sources=[("GPS.gov, Space Segment", "https://www.gps.gov/space-segment")],
        pages=["Home", "Overview", "Station-keeping", "Geometry"]),
    "pdop": _entry(
        "Position dilution of precision", "How much the satellites' places in the sky multiply the range error into an error "
        "in position, horizontal and vertical together.", "The GPS standard promises 6 or less at least 98% of the time as a global average, and at least 88% at the worst site.", "PDOP",
        sources=[_sps("appendix C and section 3.8")], pages=["Overview", "Geometry"], picture="pdop"),
    "position-error": _entry(
        "Position error", "How far a position worked out from the satellites lands from the true place.",
        "It is about the range error times the dilution of precision.", unit="m", sources=[_sps("section B.2.1")],
        pages=["Overview", "Geometry"]),
    "prn": _entry(
        "Signal ID", "The number of the ranging code a satellite broadcasts, by which receivers tell it apart.",
        "It can pass from one satellite to another. GLONASS's older signals all share one code and differ in frequency instead, so "
        "its IDs, such as R01, are slot numbers.",
        "PRN", sources=[_IGS_METADATA, ("Navipedia, CDMA and FDMA techniques", _NAVIPEDIA + "CDMA_FDMA_Techniques"),
                          ("IGS, RINEX 3.05, section 4.5", "https://files.igs.org/pub/data/format/rinex305.pdf")],
        pages=["Overview", "Library", "Master map"]),
    "qzo": _entry(
        "Quasi-zenith orbit", "QZSS's inclined geosynchronous orbit, whose figure of eight is lopsided so that a satellite "
        "spends about 13 hours of each turn north of the equator, high over Japan.", symbol="QZO", sources=[_QZO],
        pages=["Overview", "Station-keeping"]),
    "raan": _entry(
        "Right ascension of the ascending node", "The angle, measured eastward along the equator from the vernal equinox, "
        "to the point where an orbit crosses the equator going north.", "It tells one orbital plane from another.", "RAAN, Ω", "°",
        [_NASA, _sps("section 3.2")], ["Home", "Overview", "Station-keeping", "Geometry"]),
    "range-error": _entry(
        "Range error", "The error in the distance measured to one satellite.",
        "The user range error (URE) is the part that comes from the satellite, its broadcast orbit and clock; the user "
        "equivalent range error (UERE) adds the ionosphere, the troposphere and the receiver.", "URE, UERE", "m",
        [_sps("sections 2.3.3 and A.4.5")], ["Overview", "Geometry"]),
    "relocation": _entry(
        "Relocation", "A planned move of a satellite from one slot to another.",
        "One manoeuvre starts it drifting and an opposite one stops it at the new slot.",
        sources=[("47 CFR § 25.118(e), relocation of space stations", "https://www.law.cornell.edu/cfr/text/47/25.118")],
        pages=["Home", "Overview", "Station-keeping"]),
    "s-band": _entry("S band", "Here, the carrier frequency 2492.028 MHz.", "NavIC has an open signal on it, beside its "
                     "L5 one.", "S", "MHz", [_NAVIC_ICD], ["Home", "Overview"]),
    "score": _entry(
        "Score", f"{_cap(rules.SCORE_SAYS)}: {_RULE['Score']}.", "With no data for health there is no score.",
        unit="of 100", sources=[_RULES], pages=["Home", "Overview"]),
    "semi-major-axis": _entry(
        "Semi-major axis", "Half the longest diameter of an orbit's ellipse: the orbit's size, from the Earth's centre.",
        "It sets how long one turn takes.", "a", "km", [_NASA], ["Overview", "Station-keeping"]),
    "silent": _entry(
        "Silent", "The status of a satellite that a source says is in use, but that no broadcast file holds a navigation "
        "message from.", f"It is {_RULE['Silent']}.", sources=[_RULES], pages=["Home", "Overview", "World map"]),
    "single-frequency": _entry(
        "Single and dual frequency", "Positioning with a signal on one carrier frequency, or on two.",
        "With one, the receiver estimates the ionospheric delay from a model and some error stays; with two, it can work nearly all "
        "of that delay out and remove it.", sources=[_NAVIPEDIA_IONO], pages=["Overview", "Geometry"]),
    "slot": _entry(
        "Slot", "The place a satellite is assigned to hold: a longitude for a geosynchronous one, a position along its "
        "orbital plane for one in medium Earth orbit.",
        sources=[("47 CFR § 25.210(j), assigned orbital longitude", "https://www.law.cornell.edu/cfr/text/47/25.210"),
                 _sps("section 3.2")], pages=["Home", "Overview", "Station-keeping"]),
    "source-grade": _entry(
        "Source grade", "How far a news source can be relied on, from A, whose word is enough on its own, to F, which "
        "cannot be judged yet.", "It grades the source, not the story.", sources=[("our grades, with who set each", rules.REPO + "blob/main/evidence/source_grades.csv")],
        pages=["Home", "Overview", "News"]),
    "station-keeping": _entry(
        "Station-keeping", "The manoeuvres that hold a satellite at its slot.", sources=[_ITU_KEEPING],
        pages=["Overview", "Station-keeping"]),
    "svn": _entry(
        "Space vehicle number", "The number of the spacecraft itself, which stays with it for life.", symbol="SVN",
        sources=[_IGS_METADATA], pages=["Master map"]),
    "tropospheric-delay": _entry(
        "Tropospheric delay", "The extra distance a signal seems to travel because the lower atmosphere slows it.",
        "It is the same at every frequency, so it is modelled, not removed.", unit="m",
        sources=[("Navipedia, Tropospheric Delay", _NAVIPEDIA + "Tropospheric_Delay")],
        pages=["Overview", "Geometry"]),
}


def said(term):
    """A term's definition as a row of a tooltip or a help card says it: its first sentence, no capital, no full stop."""
    means = TERMS[term]["means"].rstrip(".")
    return means[0].lower() + means[1:]
