"""Count each rocket's launches from GCAT's launch list into registry/rockets.csv, which the planned launches read.

    python scripts/count_rocket_launches.py            # reads the list from planet4589.org
    python scripts/count_rocket_launches.py launch.tsv # or a copy on disk

`results` has one letter a launch, oldest first: S reached its orbit, P reached orbit short of what was planned, F failed.
"""
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evidence.gcat import read_rows
from evidence.registry_settings import REGISTRY_ROCKET_COLUMNS, REGISTRY_ROCKETS_FILE, ROCKET_TYPES
from evidence.registry_tables import write_table

ORBITAL = ("O", "D")   # a launch to Earth orbit or beyond it: a suborbital test is not counted
LAUNCH_LIST = "https://planet4589.org/space/gcat/tsv/launch/launch.tsv"


def result(code):
    """GCAT's launch code (OS, OF, OS85, DS ...) as S, P or F. Its second letter is success or failure; digits after an S
    say how much of the launch succeeded, out of 100."""
    if len(code) < 2 or code[1] not in "SF":
        return ""   # not known yet, or not an attempt to reach orbit
    return "F" if code[1] == "F" else "P" if code[2:].isdigit() else "S"


def count(text, counted_on):
    """One row per rocket in ROCKET_TYPES."""
    launches = read_rows(text, ["LV_Type", "LaunchCode", "Launch_Date"])
    rows = []
    for rocket, types in ROCKET_TYPES.items():
        flown = [(result(row["LaunchCode"]), " ".join(row["Launch_Date"].split()[:3])) for row in launches
                 if re.match(types, row["LV_Type"]) and row["LaunchCode"][:1] in ORBITAL]
        flown = [(said, day) for said, day in flown if said]
        missed = [day for said, day in flown if said != "S"]
        if not flown:
            raise ValueError(f"The launch list has no launch of {rocket}: its names may have changed.")
        last = datetime.strptime(missed[-1], "%Y %b %d").date().isoformat() if missed else ""
        rows.append([rocket, "".join(said for said, _ in flown), last, counted_on, LAUNCH_LIST])
    return rows


if __name__ == "__main__":
    if len(sys.argv) > 1:
        text = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
    else:
        answer = requests.get(LAUNCH_LIST, timeout=60)
        answer.raise_for_status()
        text = answer.text
    write_table(REGISTRY_ROCKETS_FILE, REGISTRY_ROCKET_COLUMNS, count(text, f"{datetime.now(timezone.utc):%Y-%m-%d}"))
