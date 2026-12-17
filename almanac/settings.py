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
READ_TIMEOUT_SECONDS = (5, 20)
READ_EVERY_SECONDS = 300   # the dashboard asks the Almanac at most this often per process; the pointer is cached 60 s
