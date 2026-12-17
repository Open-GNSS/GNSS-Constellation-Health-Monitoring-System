from pathlib import Path
import json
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
# Each kind's rules in written order: (rule id, the source it reads, why, as the page shows it under a satellite).
# The first rule whose source said something decides; the last rule (no source) is "nothing decides: unknown".
STATUS_RULES = (
    ("rule_1_left_out", LEFT_OUT_SOURCE, "a person's reviewed exclusion in the registry"),
    ("rule_2_broadcast_health", BROADCAST_SOURCE, "the operator's own broadcast health flag"),
    ("rule_3_commissioning", COMMISSIONING_SOURCE, "still moving to its slot or settling, by our orbit check"),
    ("rule_4_no_signal_and_ops_ended", CATALOGUE_SOURCE, "no signal ID today, and the catalogue says operations ended"),
    ("rule_5_unknown", None, "no source reports on it"),
)
# Lifecycle reads the same sources in another order: a satellite still moving or settling is commissioning even
# while it broadcasts (often flagged unhealthy), so our orbit check comes before the broadcast flag here.
LIFECYCLE_RULES = (
    ("lifecycle_1_left_out", LEFT_OUT_SOURCE, "a person's reviewed exclusion in the registry"),
    ("lifecycle_2_commissioning", COMMISSIONING_SOURCE, "still moving to its slot or settling, by our orbit check"),
    ("lifecycle_3_broadcast_health", BROADCAST_SOURCE, "it broadcasts, by the operator's own health flag"),
    ("lifecycle_4_no_signal_and_ops_ended", CATALOGUE_SOURCE, "no signal ID today, and the catalogue says operations ended"),
    ("lifecycle_5_unknown", None, "no source reports on it"),
)
RULE_TABLES = {STATUS_KIND: STATUS_RULES, LIFECYCLE_KIND: LIFECYCLE_RULES}
BRANCH = "almanac"
IDENTITY_JOB = "almanac-identity"
STATUS_JOB = "almanac-status"
DECIDER_JOB = "almanac-decider"
HISTORY_SYSTEMS = {"NavIC": "NavIC", "QZSS": "QZSS", "BeiDou": "BeiDou-3"}
