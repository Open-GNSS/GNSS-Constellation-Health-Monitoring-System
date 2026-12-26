"""One saved real day: every file the dashboard downloads, as published on 25 Dec 2026, for the `real_day` fixture
(tests/conftest.py). The app's own download code asks for them, so a test sees the dashboard the public saw, and can
refuse any file, as GitHub or CelesTrak sometimes does.

Three parts are not as published. The slot positions come from the made-up orbit history (tests/fixtures/orbit_history),
as Space-Track's may not be passed on, so the scores are those of this saved day and not the ones the site showed.
Each position-error file is cut to the 15 minutes the page reads: whole, they are 12 MB. And each coverage file's
"accuracy_loss" (ui/coverage_loss.py) was worked out on 26 Dec from this day's orbits, for the satellites the file counted
and the silent ones: that day's files still held the loss by the rule before.

To save a new day (a file changed shape, or the dashboard reads a new one): `python tests/real_day.py`, change NOW, copy
the registry tables again, and write the new scores in tests/test_real_day.py after checking why each one moved.
"""
import gzip
import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
import time_machine

FILES = Path(__file__).parent / "fixtures" / "real_day"
OWN_REGISTRY = "REGISTRY_OF_THE_SAVED_DAY"   # set: the app reads fixtures/real_day/registry, not today's tables
NOW = datetime(2026, 12, 25, 9, 20, tzinfo=timezone.utc)
BRANCHES = "https://raw.githubusercontent.com/Open-GNSS/GNSS-Constellation-Health-Monitoring-System/"
ALMANAC = "https://almanac.opengnss.org/v1/snapshot/"
# What can be refused: {name: the start of its addresses}.
SOURCES = {"orbits": BRANCHES + "orbit-data/latest_gnss.json", "news": BRANCHES + "news-data/latest_news.json",
           "daily check": BRANCHES + "orbit-checks/orbit_gap.json",
           "fitted orbits": BRANCHES + "orbit-checks/fitted_orbits.json",
           "fit accuracy": BRANCHES + "orbit-checks/fit_accuracy.json",
           "signals heard": BRANCHES + "orbit-checks/signals_heard.json", "coverage": BRANCHES + "coverage-data/",
           "position error": BRANCHES + "uere-data/", "operating status": ALMANAC,
           "operating status, copy on GitHub": BRANCHES + "almanac/snapshot.json"}
# Asked for, and not saved: the page then counts for itself (Home) or reads its saved copy (BKG's live files).
NOT_SAVED = (BRANCHES + "orbit-data/home_snapshot.json", "https://igs.bkg.bund.de/")


def _file(url):
    if url == ALMANAC + "latest":
        return "pointer.json"
    if url.startswith(ALMANAC):
        return "snapshot.json"
    return ("uere-" if "/uere-data/" in url else "") + url.rsplit("/", 1)[1]


def saved(name):
    """One saved file's bytes, or None: that day had no such file."""
    path = FILES / f"{name}.gz"
    return gzip.decompress(path.read_bytes()) if path.exists() else None


class RealDay:
    """The internet of that day. `refused` names the SOURCES that do not answer; `asked` counts what was asked for."""
    def __init__(self):
        self.refused, self.asked, self.unknown = set(), Counter(), []

    def request(self, session, method, url, **_):
        source = next((name for name, start in SOURCES.items() if url.startswith(start)), None)
        self.asked[source] += 1
        if source in self.refused:
            raise requests.ConnectTimeout(f"{source} refused")
        body, reply = source and saved(_file(url)), requests.Response()
        if not body and not url.startswith(NOT_SAVED):
            self.unknown.append(url)   # a new file: save it here, and name its source in SOURCES
        reply.url, reply.status_code, reply._content = url, 200 if body else 404, body or b"404: Not Found"
        return reply

    @staticmethod
    def at(**later):
        """The clock stopped at the saved moment, or at timedelta(**later) after it."""
        return time_machine.travel(NOW + timedelta(**later), tick=False)


if __name__ == "__main__":   # needs the internet; broadcast_live.json is the app's own saved copy (data.broadcast_live.SAVED)
    now = datetime.now(timezone.utc)
    today = f"{now:%Y-%m-%d}"
    addresses = [start for start in SOURCES.values() if start.endswith(".json")]
    addresses += [f"{SOURCES['coverage']}{name}{kind}-{today}.json" for kind in ("", "-fine")
                  for name in ("NavIC", "QZSS", "BeiDou", "GPS", "GLONASS", "Galileo")]
    addresses += [ALMANAC + "latest"]
    for address in addresses:
        reply = requests.get(address, timeout=60)
        reply.raise_for_status()
        (FILES / f"{_file(address)}.gz").write_bytes(gzip.compress(reply.content, mtime=0))
        if address == ALMANAC + "latest":
            addresses.append(ALMANAC + reply.json()["key"])
    sys.path.insert(0, str(FILES.parents[2]))
    from ui import uere_data, uere_settings   # a day's file is up to 11 MB: saved as the one window of it the page reads
    for name in uere_settings.FILE_NAMES:
        window = json.dumps(uere_data.window(name, today, now), separators=(",", ":")).encode()
        (FILES / f"{_file(uere_data.url(name, today))}.gz").write_bytes(gzip.compress(window, mtime=0))
