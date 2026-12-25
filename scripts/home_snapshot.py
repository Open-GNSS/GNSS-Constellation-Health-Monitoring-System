"""Count Home's rows once, on GitHub, so the dashboard does not count them on every cold start.

    python scripts/home_snapshot.py --out orbit-data/home_snapshot.json

Each deploy restarts the dashboard, and a restart loses every count it kept, so the first visitor after one
would wait for every constellation to be assessed. This runs the dashboard's own counting (ui.data.refresh, then
ui.scores.summary per part, at the default limits) and writes it as one small file beside the
orbit copy on branch orbit-data. Home reads that file while it is fresh (ui/home_data.py, published) and counts live
otherwise. Space-Track is asked when SPACETRACK_USERNAME and SPACETRACK_PASSWORD are set, as on the server.
"""
import argparse
import json
import logging
import sys
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

warnings.filterwarnings("ignore")      # Streamlit warns that it runs without a page; the counting does not need one
logging.disable(logging.WARNING)

from almanac import snapshot as almanac_snapshot  # noqa: E402
from data import last_good  # noqa: E402
from ui import data, next_step_data, scores, systems  # noqa: E402


def _plain(value):
    """numpy numbers as plain ones, for json."""
    if hasattr(value, "item"):
        return value.item()
    raise TypeError(f"{type(value).__name__} is not JSON")


def read_inputs():
    """Everything the scores are made from (ui.scores.INPUTS), asked for up to three times. Stops the job when something
    every constellation needs cannot be read: Home keeps the last file while it is fresh, then counts live. A
    constellation without a file of its own is left out."""
    for wait in (0, 20, 60):
        if wait:
            time.sleep(wait)
            last_good.ask_again()
            almanac_snapshot.read(force=True)
        data.refresh()
        missing = {words for names in systems.SYSTEMS.values() for name in names for words in scores.missing(name)}
        if not missing:
            return
    if missing - scores.OWN_INPUTS:
        sys.exit(f"Not read: {' and '.join(sorted(missing))}. Nothing written.")


def snapshot(now):
    """{"made", "window_days", "parts": {part: summary}, "next_steps": {part: [text, tone, as_of]},
    "next_figures": {part: html}} for every part of every constellation that could be counted."""
    read_inputs()
    parts, steps, figures = {}, {}, {}
    for names in systems.SYSTEMS.values():
        for name in names:
            try:
                result = data.load(name)
                parts[name] = scores.summary(name)
            except Exception as error:   # one that fails is counted live by Home, as before; the others are kept
                print(f"{name} not counted: {type(error).__name__}: {error}", file=sys.stderr)
                continue
            try:   # "what should happen next": left out when it fails, and Home works it out itself
                steps[name] = list(next_step_data.constellation_line(name, result))
                figures[name] = next_step_data.outlook_html(name, result, compact=True)
            except Exception as error:
                print(f"{name} next step not worked out: {type(error).__name__}: {error}", file=sys.stderr)
    # window_days: not read here any more; a server still on the code before 25 Dec 2026 refuses a file without it
    return {"made": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "window_days": 90, "parts": parts,
            "next_steps": steps, "next_figures": figures}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    payload = snapshot(datetime.now(timezone.utc))
    if not payload["parts"]:
        sys.exit("No constellation could be counted; nothing written.")
    args.out.write_text(json.dumps(payload, default=_plain, separators=(",", ":")))
    print(f"Counted {len(payload['parts'])} parts at {payload['made']}.")


if __name__ == "__main__":
    main()
