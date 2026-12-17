"""Settings for the shared Almanac write client."""

ALMANAC_URL = "https://almanac.opengnss.org"
WRITE_PATH = "/v1/write"

TOKEN_ENV = {
    "status": "ALMANAC_TOKEN_STATUS",
    "registry": "ALMANAC_TOKEN_REGISTRY",
    "decider": "ALMANAC_TOKEN_DECIDER",
    "export": "ALMANAC_TOKEN_EXPORT",
}

ATTEMPTS = 6
BACKOFF_SECONDS = (10, 30, 90, 270, 300)
RETRY_AFTER_CAP_SECONDS = 600   # the longest one wait in a run; a longer Retry-After leaves the batch for the next run
TIMEOUT_SECONDS = (10, 60)
RETRY_STATUSES = (408, 429, *range(500, 600))

OUTBOX = "outbox"
SENT = "sent"
REFUSED = "refused"

# Reading the snapshot (almanac/snapshot.py)
SNAPSHOT_SCHEMA = "almanac-snapshot/1"
READ_TIMEOUT_SECONDS = (3, 5)   # short: a page render waits on this at most once per READ_EVERY_SECONDS
READ_EVERY_SECONDS = 300   # the dashboard asks the Almanac at most this often per process; the pointer is cached 60 s

# Writers: source IDs, words and precedence are written once here.
LEFT_OUT_SOURCE = "registry-left-out"
BROADCAST_SOURCE = "broadcast-health"
COMMISSIONING_SOURCE = "commissioning"
CATALOGUE_SOURCE = "catalogue"
SOURCES = (
    {"id": LEFT_OUT_SOURCE, "name": "Registry left_out.csv: a person's reviewed exclusion", "origin": "person"},
    {"id": BROADCAST_SOURCE, "name": "Broadcast health flag, IGS daily navigation file via BKG", "origin": "operator"},
    {"id": COMMISSIONING_SOURCE, "name": "OpenGNSS commissioning check, analysis/commissioning.py", "origin": "opengnss"},
    {"id": CATALOGUE_SOURCE, "name": "IGS satellite metadata and GCAT catalogue, registry", "origin": "gcat"},
)
RULE_VERSION = "1"
STATUS_KIND = "operating_status"
LIFECYCLE_KIND = "lifecycle_phase"
STATUS_RULES = (
    ("rule_1_left_out", "Person-listed exclusions override other status signals."),
    ("rule_2_broadcast_health", "The broadcast health flag is the latest operational word."),
    ("rule_3_commissioning", "A satellite still commissioning is testing, not operational."),
    ("rule_4_no_signal_and_ops_ended", "No current signal and ended operations means retired."),
    ("rule_5_unknown", "No deciding source fact defaults to unknown."),
)
LIFECYCLE_RULES = (
    ("lifecycle_1_left_out", "Person-listed spare, retired or testing exclusions set the lifecycle."),
    ("lifecycle_2_broadcast_health", "An operator's broadcast health flag shows an operational satellite."),
    ("lifecycle_3_commissioning", "Measured commissioning stage places the satellite in its lifecycle."),
    ("lifecycle_4_no_signal_and_ops_ended", "No current signal and ended operations means retired."),
    ("lifecycle_5_unknown", "No deciding source fact defaults to an unknown lifecycle."),
)
RULE_TABLES = {STATUS_KIND: STATUS_RULES, LIFECYCLE_KIND: LIFECYCLE_RULES}
# Each table has one rule per source in SOURCES order, followed by its unknown rule.
BRANCH = "almanac"
IDENTITY_JOB = "almanac-identity"
STATUS_JOB = "almanac-status"
DECIDER_JOB = "almanac-decider"
HISTORY_SYSTEMS = {"NavIC": "NavIC", "QZSS": "QZSS", "BeiDou": "BeiDou-3"}
