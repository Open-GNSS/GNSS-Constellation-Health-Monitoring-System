"""What the Library's shelves hold: the datasets we make and offer (and how to get, use and cite it), the data
others make that we use (and where to go for it), the people already doing this work, and the citations.
The page is views/library.py; the cards are built in ui/shelf.py.

Licences follow NOTICE and LICENSE-DATA. Only the project's own data is offered for download; everything else is
credited to its owner and linked.
"""

from evidence.settings import RELIABILITY_GRADES

# The shelves, in the page's order: (title, icon, the section a jump to it opens). views/library.py draws them.
SHELVES = {
    "stories": ("Stories", "broadcast", "library_stories"),
    "satellites": ("Satellites and their lives", "rocket", "library_systems"),
    "datasets": ("Datasets", "database", "library_ours"),
    "scores": ("How we score", "calculator", "library_risk"),
    "cite": ("How to cite", "quote", "library_cite"),
}
STORIES_SHOWN = 6   # the newest stories on the shelf; the News page has them all
RAW = "https://raw.githubusercontent.com/Open-GNSS/GNSS-Constellation-Health-Monitoring-System/"
DASHBOARD_LINK = "https://dashboard.opengnss.org"
OUR_LICENCE = ("CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/")
OUR_CREDIT = "data from OpenGNSS (opengnss.org)"   # NOTICE
GCAT_CREDIT = "data from GCAT (J. McDowell, planet4589.org/space/gcat)"   # NOTICE; evidence.settings.GCAT_CITATION

# Jobs the administration console does not list (evidence/console_settings.py JOBS): workflow -> name.
JOB_NAMES = {"source-record.yml": "Source record"}
ORBIT_GAP, FITTED, HEARD = "orbit_gap", "fitted", "heard"   # files read from the orbit-checks branch (ui/data.py)

# ---- Our datasets: the data this project makes and offers to everyone, most distinctive first. Each should be one
# no other source publishes: that is ours to check before adding one, never a claim written on the page. (The
# launched/lost/kept counts are left out: GCAT and others publish the same; the Library still shows them.)
# file: ("repo", path in the repository) or ("published", ORBIT_GAP, FITTED or HEARD). new: the card says so. date: ("column", name) the newest value
# in a CSV column, ("json", key), or None. job: (workflow, schedule group) or "hand". fields: (name, what it means).
# On the card: purpose (one line) and source; fresh_days: the age in days past which the file is late (None: no
# expected age, as for a file kept by hand). what, made, fields, example and not_for open from the name as a tooltip.
OURS = {
    "orbit_gap": {
        "name": "Orbit record check", "icon": "map", "file": ("published", ORBIT_GAP), "date": ("json", "day"),
        "job": ("rinex-check.yml", ""), "address": RAW + "orbit-checks/orbit_gap.json",
        "purpose": "Daily distance between each satellite's newest GP record (TLE/OMM) and its broadcast ephemeris.",
        "source": "CelesTrak and Space-Track GP records; broadcast ephemeris (the IGS file or BKG's hourly copy, via BKG)", "fresh_days": 2,
        "what": "Every day, how far each followed satellite's newest public orbit record is from the positions the "
                "satellite broadcasts itself.",
        "made": "Every day, the newest public orbit records (CelesTrak, Space-Track) compared with the positions in the "
                "IGS broadcast navigation files, via BKG, or in BKG's hourly copy on a day without one.",
        "fields": [("day", "the UTC day checked"),
                   ("satellites[].satellite, signal_id", "the satellite and its signal ID that day"),
                   ("record_epoch", "the time of the public orbit record compared"),
                   ("typical_km, largest_km", "the median and the largest distance between the record and the broadcast "
                                              "positions over the day, in km"),
                   ("mostly", "which way the record is off: ahead of or behind the satellite on its path, or off its orbit plane"),
                   ("note", "why a satellite was not compared, such as not in the day's broadcast file"),
                   ("fitted_km", "how far yesterday's fitted orbit (the next card) is from today's broadcast positions"),
                   ("health, accuracy_m", "the health flag and the accuracy the satellite broadcast that day"),
                   ("clock", "how steadily its clock ran that day")],
        "example": "typical_km 3.2 for a satellite: its newest public record placed it about 3 km from where it said it "
                   "was that day.",
        "not_for": "Navigation or precise positioning. It checks public records; it is not a precise orbit."},
    "fitted": {
        "name": "Orbits fitted to broadcast positions", "icon": "planet", "file": ("published", FITTED),
        "date": ("json", "day"), "job": ("rinex-check.yml", ""), "address": RAW + "orbit-checks/fitted_orbits.json",
        "purpose": "A daily orbit fitted to each satellite's broadcast ephemeris, as an OMM record for SGP4.",
        "source": "Broadcast ephemeris (the IGS file or BKG's hourly copy, via BKG)", "fresh_days": 2,
        "what": "An orbit fitted to a day of each satellite's own broadcast positions, ready for the SGP4 propagator.",
        "made": "Made here from IGS broadcast navigation files, or BKG's hourly copy on a day without one; it stands in when a satellite's public record is days old.",
        "fields": [("day", "the UTC day the broadcast positions are from"),
                   ("satellites[].satellite, signal_id, norad", "the satellite, its signal ID and catalogue number"),
                   ("row", "the fitted orbit, in the same fields as CelesTrak's GP records (OMM), for SGP4"),
                   ("fit_km", "how closely the orbit fits the day's broadcast positions (root mean square, km)"),
                   ("note", "why no orbit was fitted, such as too few broadcast positions")],
        "example": "Give a satellite's row to an SGP4 library that reads OMM records and propagate it a few hours ahead; "
                   "check fit_km first.",
        "not_for": "Anything that needs metre accuracy, or propagating days ahead: a one-day fit ages like any record."},
    "heard": {
        "name": "Signals heard from each satellite", "icon": "broadcast", "file": ("published", HEARD), "new": True,
        "date": ("json", "day"), "job": ("rinex-check.yml", ""), "address": RAW + "orbit-checks/signals_heard.json",
        "purpose": "Which signals six IGS ground stations received from each satellite that day.",
        "source": "IGS station observation files (BKG)", "fresh_days": 2,
        "what": "For each followed satellite, every signal the stations received that day, and which stations received it.",
        "made": "Every day, from the observation files of six stations of the International GNSS Service (IGS), via BKG.",
        "fields": [("day", "the UTC day the observations are from"),
                   ("stations[].code, place, read", "each station, where it is, and whether its file could be read that day"),
                   ("satellites[].satellite, signal_id", "the satellite and its signal ID that day"),
                   ("satellites[].signals", "each signal received, with the stations that received it")],
        "example": "A satellite with L5 and no S: no station received its S-band signal that day.",
        "not_for": "Proof that a signal is off: a station records only what its receiver can track and see."},
    "planned": {
        "name": "Planned launches", "icon": "rocket", "file": ("repo", "registry/planned_launches.csv"), "new": True,
        "date": ("column", "read_on"), "job": "hand", "address": RAW + "main/registry/planned_launches.csv",
        "purpose": "Launch dates stated for navigation satellites: who said each, when, and how it moved.",
        "source": "Operators, launch providers, governments and journalists", "fresh_days": None,
        "what": "One row for each time a source gave a date or a rocket for a planned launch. Older rows stay, so a slip shows.",
        "made": "Gathered by hand from public statements; a row holds only what that source said.",
        "fields": [("launch_key, constellation, satellites", "which launch the row is about; its rows share a key"),
                   ("date_words, date_from, date_to", "the date as said, and the first and last day those words allow"),
                   ("launch_vehicle, launch_provider", "the rocket and who flies it, where the source names them"),
                   ("said_by, said_on, source_kind", "who said it, when, and what kind of source they are"),
                   ("source_name, link, read_on", "where it was published, and the day we read it")],
        "example": "Take a launch_key's rows in order of said_on: the dates show how far the launch has moved.",
        "not_for": "A full launch schedule: a launch that is not here is one we found no statement about."},
    "stops": {
        "name": "Satellites that left service", "icon": "power", "file": ("repo", "registry/stops.csv"), "new": True,
        "date": ("column", "stopped_on"), "job": "hand", "address": RAW + "main/registry/stops.csv",
        "purpose": "The day each navigation satellite left service for good, with its source.",
        "source": "Operator notices, the IGS satellite metadata file, press reports", "fresh_days": None,
        "what": "Satellites that were in service and left it for good, planned or not. The risk rules count from it.",
        "made": "Gathered by hand: from the operator's notices for GPS and Galileo, from the day the signal ID ended for GLONASS "
                "and BeiDou, and from reports for NavIC.",
        "fields": [("svn, name", "the space vehicle number and the satellite's name"),
                   ("stopped_on", "its first day out of service; empty for one that never joined the main constellation"),
                   ("what", "what happened, or which notice says so"),
                   ("source_name, source_link", "the public source for the date")],
        "example": "Join on svn to the IGS satellite metadata file for the launch date, and get each satellite's years in service.",
        "not_for": "Short outages, or designs older than the ones flying today: neither is listed."},
    "lifecycles": {
        "name": "Satellite lifecycles", "icon": "satellite", "file": ("repo", "registry/lifecycle_events.csv"),
        "date": ("column", "at_utc"), "job": "hand", "address": RAW + "main/registry/lifecycle_events.csv",
        "purpose": "NVS-01, NVS-02 and NVS-03 step by step, each step with its public source.",
        "source": 'Operator mission pages, Space-Track GP history, press reports', "fresh_days": None,
        "what": "Each step in the lives of India's second-generation navigation satellites, with a public source for "
                "every step.",
        "made": "Gathered by hand from the operators' mission pages and updates.",
        "fields": [("satellite, step, title", "the satellite, which step of its life, and the step's name"),
                   ("from_utc, at_utc, when", "when the step began and happened, and how exact that is (at, by, about, "
                                               "on the day, in the month)"),
                   ("evidence, result", "what kind of source states it (operator, orbit records, press), and the outcome"),
                   ("detail", "what happened, in words"),
                   ("source_name, source_link", "the public source for this step"),
                   ("picture, picture_credit", "a Wikimedia Commons file and its credit, where there is one")],
        "example": "The NVS-01 rows run from built and tested to in navigation service, each with its date and source.",
        "not_for": "Other satellites, or an official timeline: only steps a public source states are here."},
    "sources": {
        "name": "News sources and their grades", "icon": "search", "file": ("repo", "evidence/source_grades.csv"),
        "date": ("column", "graded_on"), "job": ("source-record.yml", ""), "address": RAW + "main/evidence/source_grades.csv",
        "purpose": 'Every news source the dashboard reads, with a reliability grade from A to F.',
        "source": 'The team, and a rule on what each source reported', "fresh_days": None,
        "what": "Every news source the dashboard reads, with a grade for how far to rely on it, from A to F.",
        "made": "Graded by the team. A rule counts each week the launches and status reports a source got right or wrong, and can change its grade.",
        "fields": [("source_id, name", "the source's address and name"),
                   ("reliability", "; ".join(f"{grade} {meaning}" for grade, meaning in RELIABILITY_GRADES.items())),
                   ("graded_by, graded_on, reason", "who graded it, when, and why")],
        "example": "Keep the rows with reliability A: the sources whose word is enough on its own.",
        "not_for": "Judging one article: a grade says how often a source held before."},
    "figures": {
        "name": "Money stated by public sources", "icon": "coin", "file": ("repo", "registry/library_figures.csv"),
        "date": None, "job": "hand", "address": RAW + "main/registry/library_figures.csv",
        "purpose": 'Programme costs as public sources state them, in their own currency and year.',
        "source": 'Public sources, gathered by hand', "fresh_days": None,
        "what": "What public sources say each programme cost, in their own currency and year, each with its source.",
        "made": "Gathered by hand; nothing is converted or estimated.",
        "fields": [("system, programme", "the constellation and the part of it the figure is for"),
                   ("value, unit, year_of_figure", "the figure as the source states it"),
                   ("covers", "what the figure includes and leaves out"),
                   ("source_name, source_link, status", "where it comes from, and whether the team has reviewed it")],
        "example": "Read covers before using a figure: some are two satellites, some a whole programme.",
        "not_for": "Comparing constellations: the figures cover different things, years and currencies."},
}

# ---- Others' data we use: whose it is, what we use it for, where to go. Not offered here.
OTHERS = [
    ("GCAT, J. McDowell's catalogue of space objects", "database", "https://planet4589.org/space/gcat/",
     "The counts per constellation, each satellite's end of operations, and how each rocket's launches went.", ("archive.yml", "catalogues")),
    ("IGS satellite metadata file", "satellite", "https://files.igs.org/pub/station/general/",
     "Which satellite is which, signal IDs over time, and launch dates.", ("registry-update.yml", "")),
    ("Broadcast navigation files: IGS's, or BKG's hourly copy, via BKG", "broadcast", "https://igs.bkg.bund.de/",
     "Each day's broadcast ephemeris, for the orbit record check and the fitted orbits. ESA's copy of the IGS file stands in when BKG's "
     "is missing, and BKG's own hourly copy on a day without an IGS file.",
     ("rinex-check.yml", "")),
    ("BKG's hourly and real-time navigation files", "power", "https://igs.bkg.bund.de/",
     "Each satellite's newest broadcast health flag, which its operating status comes from.", ("live-files.yml", "")),
    ("IGS station observation files, via BKG", "search", "https://igs.bkg.bund.de/",
     "Which signals six ground stations received from each satellite.", ("rinex-check.yml", "")),
    # the operators' notices are read by the job that follows each RINEX check (almanac/settings.py SOURCES)
    ("GPS notices (NANU), US Coast Guard Navigation Center", "radar", "https://www.navcen.uscg.gov/gps-nanus-almanacs-opsadvisories-sof",
     "Which GPS satellites their operator says are not usable.", ("rinex-check.yml", "")),
    ("Galileo notices (NAGU), European GNSS Service Centre", "radar",
     "https://www.gsc-europa.eu/system-service-status/nagu-information",
     "Which Galileo satellites their operator says are not usable.", ("rinex-check.yml", "")),
    ("ISRO's list of its satellites", "radar", "https://www.isro.gov.in/IRNSS_Programme.html",
     "What each NavIC satellite is used for, and whether it is in use.", "person"),
    ("CODE's global ionosphere map", "planet", "https://www.aiub.unibe.ch/research/code___analysis_center/index_eng.html",
     "The ionospheric delay in the position error; ESA's map stands in when CODE's is late.", ("uere-map.yml", "")),
    ("NeQuick-G, Galileo's ionosphere correction", "planet",
     "https://www.gsc-europa.eu/sites/default/files/sites/all/files/Galileo_Ionospheric_Model.pdf",
     "The correction taken off Galileo's ionospheric delay in the position error, with its tables. © EU 2011-2026.", "hand"),
    ("CelesTrak's orbit records", "satellite", "https://celestrak.org/",
     "The newest public orbit record of each satellite.", ("archive.yml", "orbital")),
    ("Space-Track.org's orbit records", "hourglass", "https://www.space-track.org/",
     "A year of orbit records for NavIC, QZSS and BeiDou-3, and for the few satellites CelesTrak's navigation list leaves out.", ("orbit-history.yml", "")),
    ("News publishers", "broadcast", "",
     "Headlines and short excerpts on the News page, each linked to its article.", ("archive.yml", "news")),
    ("Natural Earth", "map", "https://www.naturalearthdata.com/", "The land outline under the world maps.", "hand"),
]

# ---- Others who collect and share GNSS data, per constellation, from the team's source list (evidence/source_grades.csv
# and source_candidates.csv). Go to them; we credit them. (constellation, [(who, what they do, link)]).
COLLEAGUES = [
    ("Every constellation", [
        ("Jonathan McDowell", "GCAT and Jonathan's Space Report: every launch and every object in orbit",
         "https://planet4589.org/space/jsr/latest.html"),
        ("International GNSS Service (IGS)", "the satellite metadata file and the broadcast and precise orbits",
         "https://igs.org/"),
        ("CelesTrak", "public orbit records, republished for everyone", "https://celestrak.org/"),
        ("Inside GNSS", "specialist GNSS news", "https://insidegnss.com/"),
        ("GPS World", "specialist GNSS news", "https://www.gpsworld.com/")]),
    ("NavIC", [
        ("IndianSpaceflight", "a NavIC page with each satellite's status, and ISRO's replies to information requests",
         "https://www.indianspaceflight.in/navic"),
        ("Indian Space Progress (Jatan Mehta)", "a monthly report on Indian space", "https://jatan.space/"),
        ("ISRO", "the operator's NavIC programme page", "https://www.isro.gov.in/IRNSS_Programme.html")]),
    ("QZSS", [("Cabinet Office of Japan", "the operator's notices to QZSS users", "https://sys.qzss.go.jp/dod/en/naqu.html")]),
    ("GPS", [("US Coast Guard Navigation Center", "the official notices to GPS users", "https://navcen.uscg.gov/")]),
    ("Galileo", [
        ("European GNSS Service Centre", "the operator's notices to Galileo users",
         "https://www.gsc-europa.eu/system-service-status/nagu-information"),
        ("European Spaceflight (Andrew Parsonson)", "news of European launches", "https://europeanspaceflight.com/")]),
    ("BeiDou-3", [
        ("China Space Bulletin (Andrew Jones)", "a journalist's reports on China's space programme",
         "https://chinaspacenewsroundup.substack.com/"),
        ("China Space Monitor (Blaine Curcio)", "an analyst's monthly newsletter on China's space sector",
         "https://chinaspacemonitor.substack.com/")]),
    ("GLONASS", [("RussianSpaceWeb (Anatoly Zak)", "a journalist's history and news of GLONASS",
                  "https://www.russianspaceweb.com/glonass.html")]),
]

# ---- How to cite: every form in one place. Short: organisation (year). title. url.
# Long: add version/date, licence and accessed time.
CITATION_FORMATS = {
    "short": "{organisation} ({year}). {title}. {url}",
    "long": "{organisation} ({year}). {title}. Version/date: {version}. Licence: {licence}. {url}. Accessed {accessed} UTC.",
}
DASHBOARD_CITATION = {"organisation": "OpenGNSS", "title": "OpenGNSS GNSS Health Monitor", "url": DASHBOARD_LINK}
DATASET_CITATION_NOTE = ("Each of our datasets: Copy short citation or Copy long citation on its card, under "
                         "Our datasets.")

OUTSIDE_CITATIONS = [
    ("GCAT", GCAT_CREDIT + "."),
    ("IGS", "Acknowledge the International GNSS Service (IGS) for its satellite metadata file and broadcast files."),
    ("Space-Track.org and CelesTrak", "Credit Space-Track.org and CelesTrak for orbit records, under their terms of use."),
    ("CODE", "Dach, R., S. Schaer, D. Arnold, E. Brockmann, M. Kalarus, C. Kobel, M. Lasser, P. Stebler, A. Jaeggi (2026). "
             "CODE rapid product series for the IGS. Published by Astronomical Institute, University of Bern. "
             "DOI: 10.48620/97772."),
    ("NeQuick-G", "European Commission (2016). Ionospheric Correction Algorithm for Galileo Single Frequency Users, "
                  "issue 1.2. © EU 2011-2026."),
    ("Natural Earth", "Made with Natural Earth."),
]
