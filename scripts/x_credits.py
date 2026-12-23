"""Read twitterapi.io's remaining prepaid credits and append one reading to the archive."""
import argparse
import csv
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib import error, request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evidence import costs_settings  # noqa: E402


def fetch_credits(opener=request.urlopen):
    """(credits_left, problem). On trouble, credits_left is None and problem is plain words."""
    key = (os.environ.get(costs_settings.CREDITS_KEY_VARIABLE) or "").strip()
    if not key:
        return None, f"no {costs_settings.CREDITS_KEY_VARIABLE} value"
    try:
        with opener(request.Request(costs_settings.CREDITS_URL, headers={"X-API-Key": key}), timeout=30) as reply:
            payload = json.loads(reply.read().decode("utf-8"))
    except error.HTTPError as failure:
        if failure.code == 410:
            return None, "twitterapi.io has closed for good (HTTP 410); no reading written"
        return None, f"twitterapi.io credits could not be read (HTTP {failure.code})"
    except (error.URLError, TimeoutError, ValueError, OSError):
        return None, "twitterapi.io credits could not be read"
    credits = payload.get("recharge_credits") if isinstance(payload, dict) else None
    if type(credits) is not int or credits < 0:
        return None, "twitterapi.io credits answer had no whole, non-negative recharge_credits"
    return credits, ""


def append_reading(archive, credits_left, checked_at=None):
    checked = checked_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    log = Path(archive) / costs_settings.CREDITS_LOG
    log.parent.mkdir(parents=True, exist_ok=True)
    first = not log.exists()
    with log.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if first:
            writer.writerow(("checked_at", "credits_left"))
        writer.writerow((checked, credits_left))


def run(archive, opener=request.urlopen):
    credits_left, problem = fetch_credits(opener)
    if credits_left is None:
        print(problem)
        return 0
    append_reading(archive, credits_left)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, help="archive repository folder")
    raise SystemExit(run(parser.parse_args().archive))


if __name__ == "__main__":
    main()
