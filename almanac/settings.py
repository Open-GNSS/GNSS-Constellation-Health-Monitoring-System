from pathlib import Path
import json
"""Settings for the shared Almanac write client."""

ALMANAC_URL = "https://almanac.opengnss.org"
WRITE_PATH = "/v1/write"

TOKEN_ENV = {
    "status": "ALMANAC_TOKEN_STATUS",
    "risk": "ALMANAC_TOKEN_RISK",
    "registry": "ALMANAC_TOKEN_REGISTRY",
    "decider": "ALMANAC_TOKEN_DECIDER",
    "export": "ALMANAC_TOKEN_EXPORT",
}

ATTEMPTS = 6
BACKOFF_SECONDS = (10, 30, 90, 270, 300)
RETRY_AFTER_CAP_SECONDS = 600   # the longest one wait in a run; a longer Retry-After leaves the batch for the next run
TIMEOUT_SECONDS = (10, 60)
GSC_TIMEOUT_SECONDS = (10, 60)
# What each answer of POST /v1/write means is one table, shared with the Worker (cloudflare/almanac/answers.json).
# The client retries the answers it marks "retry", and any other 5xx (Cloudflare's edge answers 502 or 504 itself).
ANSWERS = json.loads((Path(__file__).resolve().parent.parent / "cloudflare" / "almanac" / "answers.json").read_text())["answers"]
RETRY_STATUSES = tuple(sorted({int(code) for code, row in ANSWERS.items() if row["client"] == "retry"} | set(range(500, 600))))
# "hold": the client's own setting is wrong for every batch (a token, the URL, a redirect, a request that cannot be
# made): the queue stays as it is and the job fails, rather than setting every batch aside.
HOLD_STATUSES = tuple(sorted({0, *range(300, 400)} | {int(code) for code, row in ANSWERS.items() if row["client"] == "hold"}))

OUTBOX = "outbox"
SENT = "sent"
REFUSED = "refused"

# Reading the snapshot (almanac/snapshot.py)
SNAPSHOT_SCHEMA = "almanac-snapshot/1"
READ_TIMEOUT_SECONDS = (3, 5)   # short: a page render waits on this at most once per READ_EVERY_SECONDS
READ_EVERY_SECONDS = 300   # the dashboard asks the Almanac at most this often per process; the pointer is cached 60 s

# Writers: source IDs, words and precedence are written once here.
LEFT_OUT_SOURCE = "registry-left-out"
GSC_SOURCE = "gsc-status"
NANU_SOURCE = "gps-nanu"
BROADCAST_LIVE_SOURCE = "broadcast-messages"
BROADCAST_SOURCE = "broadcast-health"
COMMISSIONING_SOURCE = "commissioning"
CATALOGUE_SOURCE = "catalogue"
RISK_SOURCE = "risk-engine"
ISRO_SOURCE = "isro-satellite-list"
LAUNCH_CORRECTION_SOURCE = "launch-corrections"
IGS_SOURCE = "igs-metadata"
SATELLITE_LIFE_SOURCE = "satellite-design-life"
BLOCK_LIFE_SOURCE = "block-design-life"
HELD_LONGITUDE_SOURCE = "held-longitudes"
GSC_STATUS_URL = "https://www.gsc-europa.eu/system-service-status/constellation-information"
GSC_NAGU_PAGE_URL = "https://www.gsc-europa.eu/notice-advisory-to-galileo-users-nagu-{number}"
GSC_NAGU_TEXT_URL = (
    "https://www.gsc-europa.eu/sites/default/files/NOTICE_ADVISORY_TO_GALILEO_USERS_NAGU_{number}.txt"
)
GSC_STATUS_WORDS = {"USABLE": "in service", "NOT USABLE": "not usable", "NOT AVAILABLE": "not usable"}
# NAVCEN's documented download points (Programmatically_Accessing_Archives.pdf); the www host answers with a 301.
NAVCEN_GPS_FILES = "https://www.navcen.uscg.gov/sites/default/files/gps/"
NANU_ADVISORY_URL = NAVCEN_GPS_FILES + "opsadvisory/current_opsadvisory.oa1"
NANU_CURRENT_URL = NAVCEN_GPS_FILES + "nanu/current_nanu.nnu"
NANU_TEXT_URL = NAVCEN_GPS_FILES + "nanu/{year}/{number}.nnu"
NANU_TIMEOUT_SECONDS = (10, 60)
NANU_STALE_DAYS = 2   # an advisory older than this (calendar days) stops deciding; it is issued daily
# What each NANU type states about now (almanac/nanu.py): open = not usable from its start until further notice;
# forecast = not usable inside its window, nothing before or after; closed = a report: not usable inside its window,
# in service from its stop; usable = in service from its start; decom = not usable, then retired; cancel = drops the
# forecast it references; None = nothing about a satellite's status.
NANU_TYPES = {
    "UNUSUFN": "open", "FCSTUUFN": "open",
    "FCSTDV": "forecast", "FCSTMX": "forecast", "FCSTRESCD": "forecast", "FCSTEXTD": "forecast",
    "UNUSABLE": "closed", "UNUNOREF": "closed", "FCSTSUMM": "closed",
    "USABINIT": "usable", "DECOM": "decom", "FCSTCANC": "cancel",
    "LAUNCH": None, "GENERAL": None, "LEAPSEC": None,
}
GSC_COLUMNS = (
    "Satellite Name", "SV ID", "Clock", "Status", "Active NAGU", "NAGU Type", "NAGU Subject",
)
SOURCES = (
    {"id": LEFT_OUT_SOURCE, "name": "Registry left_out.csv: a person's reviewed exclusion", "origin": "person"},
    {"id": GSC_SOURCE, "name": "European GNSS Service Centre: Galileo constellation status page and its NAGU notices",
     "origin": "operator"},
    {"id": NANU_SOURCE, "name": "US Coast Guard Navigation Center: GPS operational advisory and its NANUs",
     "origin": "operator"},
    {"id": BROADCAST_LIVE_SOURCE, "name": "Broadcast health flag, the satellite's newest messages in BKG's hourly and "
                                          "real-time navigation files", "origin": "operator"},
    {"id": BROADCAST_SOURCE, "name": "Broadcast health flag, IGS daily navigation file via BKG", "origin": "operator"},
    {"id": COMMISSIONING_SOURCE, "name": "OpenGNSS commissioning check, analysis/commissioning.py", "origin": "opengnss"},
    {"id": CATALOGUE_SOURCE, "name": "IGS satellite metadata and GCAT catalogue, registry", "origin": "gcat"},
    {"id": RISK_SOURCE, "name": "OpenGNSS risk rules v1, almanac/risk.py", "origin": "opengnss"},
    {"id": ISRO_SOURCE, "name": "ISRO, Satellites launched so far", "origin": "operator"},
    {"id": LAUNCH_CORRECTION_SOURCE, "name": "Registry launch_corrections.csv: a person's reviewed correction, with its source",
     "origin": "person"},
    {"id": IGS_SOURCE, "name": "International GNSS Service (IGS) satellite metadata file", "origin": "igs"},
    {"id": SATELLITE_LIFE_SOURCE, "name": "Registry bus_budgets.csv: a satellite's own published design life, with its source",
     "origin": "person"},
    {"id": BLOCK_LIFE_SOURCE, "name": "Registry design_life.csv: the design life published for its generation, with its source",
     "origin": "person"},
    {"id": HELD_LONGITUDE_SOURCE, "name": "Registry held_longitudes.csv: the longitude it is held at, with its source",
     "origin": "person"},
)
OPERATOR_LIST_RULE = "rule_3_operator_list"   # its date is the list's, not the day the satellite stopped
RULE_VERSION = "5"
# How long after it was observed a source's reading may still decide. An older one is kept as an input that lost, and
# the next rule decides. The daily file's newest message was 56 hours old on 25 Dec 2026, so less than three days
# would leave a satellite without a status whenever BKG's live files cannot be read. A source not named here has no
# limit: a person's exclusion stands until they change it. NANUs have their own (NANU_STALE_DAYS).
MAX_AGE_HOURS = {BROADCAST_LIVE_SOURCE: 72, BROADCAST_SOURCE: 72}
STATUS_KIND = "operating_status"
LIFECYCLE_KIND = "lifecycle_phase"
# Each kind's rules in written order: (rule id, the source it reads, why, as the page shows it under a satellite).
# The first rule whose source said something decides; the last rule (no source) is "nothing decides: unknown".
STATUS_RULES = (
    ("rule_1_left_out", LEFT_OUT_SOURCE, "a person's reviewed exclusion in the registry"),
    ("rule_2_operator_status", GSC_SOURCE,
     "the operator's own status page, the European GNSS Service Centre"),
    # the same rule for GPS: the two operators never speak about the same satellite (version 3)
    ("rule_2_operator_status", NANU_SOURCE,
     "the operator's own notices, the US Coast Guard Navigation Center's NANUs"),
    # one rule, two carriers of the same messages: BKG's live files, or the IGS daily file for a satellite they do not
    # give (version 4). Each satellite has one reading a run, never both (almanac/status.py).
    ("rule_3_broadcast_health", BROADCAST_LIVE_SOURCE, "the operator's own broadcast health flag"),
    ("rule_3_broadcast_health", BROADCAST_SOURCE, "the operator's own broadcast health flag"),
    # a list as old as its date: a message the satellite itself has sent since says more, so its flag comes first (version 5)
    (OPERATOR_LIST_RULE, ISRO_SOURCE, "the operator's own list of its satellites"),
    ("rule_4_commissioning", COMMISSIONING_SOURCE, "still moving to its slot or settling, by our orbit check"),
    ("rule_5_no_signal_and_ops_ended", CATALOGUE_SOURCE, "no signal ID today, and the catalogue says operations ended"),
    ("rule_6_unknown", None, "no source reports on it"),
)
# Lifecycle reads the same sources in another order: a satellite still moving or settling is commissioning even
# while it broadcasts (often flagged unhealthy), so our orbit check comes before the broadcast flag here.
LIFECYCLE_RULES = (
    ("lifecycle_1_left_out", LEFT_OUT_SOURCE, "a person's reviewed exclusion in the registry"),
    ("lifecycle_2_commissioning", COMMISSIONING_SOURCE, "still moving to its slot or settling, by our orbit check"),
    ("lifecycle_3_broadcast_health", BROADCAST_LIVE_SOURCE, "it broadcasts, by the operator's own health flag"),
    ("lifecycle_3_broadcast_health", BROADCAST_SOURCE, "it broadcasts, by the operator's own health flag"),
    ("lifecycle_4_no_signal_and_ops_ended", CATALOGUE_SOURCE, "no signal ID today, and the catalogue says operations ended"),
    ("lifecycle_5_unknown", None, "no source reports on it"),
)
RULE_TABLES = {STATUS_KIND: STATUS_RULES, LIFECYCLE_KIND: LIFECYCLE_RULES}
# Facts a person approves in registry/ (almanac/facts.py). As above: the first rule whose source said something decides.
DECLARED_USE_KIND = "declared_use"
LAUNCH_KIND = "launch_date"
DESIGN_LIFE_KIND = "design_life"
HELD_LONGITUDE_KIND = "held_longitude"
FACT_RULES = {
    DECLARED_USE_KIND: (
        ("declared_use_1_isro", ISRO_SOURCE, "ISRO's own list of its satellites"),
        ("declared_use_2_unknown", None, "no source says what it is used for"),
    ),
    LAUNCH_KIND: (
        ("launch_date_1_corrected", LAUNCH_CORRECTION_SOURCE, "a person's reviewed correction of the IGS file, with its source"),
        ("launch_date_2_igs", IGS_SOURCE, "the IGS satellite metadata file"),
        ("launch_date_3_unknown", None, "no source gives its launch date"),
    ),
    DESIGN_LIFE_KIND: (
        ("design_life_1_satellite", SATELLITE_LIFE_SOURCE, "a figure published for this satellite"),
        ("design_life_2_block", BLOCK_LIFE_SOURCE, "a figure published for its design generation"),
        ("design_life_3_unknown", None, "no source gives a design life"),
    ),
    HELD_LONGITUDE_KIND: (
        ("held_longitude_1_registry", HELD_LONGITUDE_SOURCE, "the registry's reviewed table, a source on every row"),
        ("held_longitude_2_unknown", None, "no source gives the longitude it is held at"),
    ),
}
FACT_RULE_VERSION = "1"   # apart from RULE_VERSION: a new status rule never decides these again
# More operating statuses than this changing in one run stops it for a person: the most in any run of the first eight days was 4.
MAX_STATUS_CHANGES = 15
BRANCH = "almanac"
# The last snapshot that passed the content check, on another host than the Almanac: what a process that has no copy of
# its own reads while the Almanac is down (almanac/snapshot.py). Written by scripts/almanac_status.py check.
SNAPSHOT_COPY = "snapshot.json"
SNAPSHOT_COPY_URL = ("https://raw.githubusercontent.com/Open-GNSS/GNSS-Constellation-Health-Monitoring-System/"
                     f"{BRANCH}/{SNAPSHOT_COPY}")
IDENTITY_JOB = "almanac-identity"
STATUS_JOB = "almanac-status"
DECIDER_JOB = "almanac-decider"
FACTS_JOB = "almanac-facts"
HISTORY_SYSTEMS = {"NavIC": "NavIC", "QZSS": "QZSS", "BeiDou": "BeiDou-3"}

# Risk v1: stored words from least to most severe; unknown is displayed as No data.
RISK_KIND = "risk"
RISK_JOB = "almanac-risk"
RISK_METHOD = "risk rules v1 (almanac/risk.py)"
RISK_SEVERITY = ("low", "no data", "moderate", "high", "out of service")
RISK_WORDS = {"low": "Low risk", "moderate": "Moderate risk", "high": "High risk",
              "out of service": "Out of service", "no data": "No data", "unknown": "No data"}
RISK_RULES = (
    ("risk_1_engine", RISK_SOURCE, "the risk engine checks every rule and keeps the most severe finding"),
    ("risk_2_unknown", None, "the risk engine has not reported on this entity"),
)
# Each finding points here for its one-sentence "How we decide".
RISK_FINDING_RULES = {
    "S1": "A satellite marked not usable or retired is out of service, confirmed only by another source origin.",
    "S2": "A satellite whose operating status is unknown has no status data.",
    "S3": "A satellite without a held design life has no design-life data.",
    "S4": "A satellite that has used at least 100% of its design life is high risk.",
    "S5": "A satellite that has used at least 80% but less than 100% of its design life is moderate risk.",
    "S6": "A missing, future or disputed launch date gives no age data, so age rules cannot decide.",
    "S0": "A satellite with no raised finding is low risk.",
    "P1": "A plane with no in-service members, or design life held for fewer than half, has no data.",
    "P2": "When at least half the in-service satellites in the plane reach design life within two years, the plane is high risk if that window starts within three years, otherwise moderate risk.",
    "P3": "Any satellite assigned to the plane that is high risk or out of service, whatever its operating status, makes the plane at least moderate risk.",
    "P4": "When half or more of the satellites assigned to a plane are out of service, the plane is high risk.",
    "P0": "A plane with no raised finding is low risk.",
    "C1": "A constellation takes its most severe plane word, or no data when it has no planes.",
}
