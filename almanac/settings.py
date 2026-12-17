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
READ_TIMEOUT_SECONDS = (5, 20)
READ_EVERY_SECONDS = 300   # the dashboard asks the Almanac at most this often per process; the pointer is cached 60 s
