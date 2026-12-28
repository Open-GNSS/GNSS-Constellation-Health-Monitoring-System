"""Settings for operating costs in the admin console."""
from pathlib import Path

from evidence.news_settings import X_SERVICE_CLOSED

LEDGER_FILE = Path(__file__).resolve().parent / "costs_ledger.csv"
COLUMNS = (
    "recorded_on",
    "service",
    "item",
    "kind",
    "amount",
    "currency",
    "charged_on",
    "covers_from",
    "covers_to",
    "every",
    "basis",
    "source",
    "note",
)
KINDS = ("recurring", "one-off", "usage", "refund")   # a refund's amount is written as a plain number and taken off
BASES = ("invoice", "receipt", "founder", "provider api", "price list")
PAID_BASES = ("invoice", "receipt", "founder", "provider api")
CURRENCY = "USD"
SERVICE_TOKENS = {"Cloudflare": "s-1", "Google Cloud": "s-2", "twitterapi.io": "s-3"}   # colours in ui/console.py
OTHER_TOKEN = "s-4"
LEDGER_URL = "https://github.com/Open-GNSS/GNSS-Constellation-Health-Monitoring-System/blob/main/evidence/costs_ledger.csv"
CREDIT_SERVICE = "twitterapi.io"
CREDIT_SERVICE_CLOSED = X_SERVICE_CLOSED   # closed for good: its credits are no longer a monthly cost
CREDIT_REFUND_SEEN = "2026-12-23"   # its refund page then said "Calculating": no amount and no date yet
CREDITS_PER_DOLLAR = 100_000
CREDITS_URL = "https://api.twitterapi.io/oapi/my/info"
CREDITS_LOG = "runs/x_credits.csv"
CREDITS_SINCE = "2026-10-27"
CREDITS_KEY_VARIABLE = "TWITTERAPI_IO_KEY"
NOT_COUNTED = ("DeepSeek: the Ask page and the news reader are paid from Sumanth's own DeepSeek account, which also pays for pull-request "
               "reviews, so it is not counted here (decided 17 Dec 2026). What the news reader used is in its own tile.")
HOW_TO_ADD = ("Add a line by pull request: one row per bill or receipt. Never change or remove a row; a newer "
              "price-list row for the same service and item replaces the older one. Money returned is a row of kind "
              "refund, its amount a plain number: it is taken off what was paid.")
