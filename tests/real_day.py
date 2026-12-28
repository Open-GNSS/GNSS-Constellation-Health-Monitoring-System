"""One saved real day: every file the dashboard downloads, as published on 25 Dec 2026, for the `real_day` fixture
(tests/conftest.py), handed out as the Almanac does. The app's own download code asks for them, so a test sees the dashboard
the public saw, and can refuse any file.

Four parts are not as published. The slot positions come from the made-up orbit history (tests/fixtures/orbit_history),
as Space-Track's may not be passed on, so the scores are those of this saved day and not the ones the site showed.
Each position-error file is cut to the 15 minutes the page reads: whole, they are 12 MB. And each coverage file's
"accuracy_loss" (ui/coverage_loss.py) was worked out on 26 Dec from this day's orbits, for the satellites the file counted
and the silent ones: that day's files still held the loss by the rule before. The file of Space-Track's newer orbits did not
exist yet: the one here is made up, a try that brought no record.

To save a new day (a file changed shape, or the dashboard reads a new one): `python tests/real_day.py`, change NOW, copy
the registry tables again, and write the new scores in tests/test_real_day.py after checking why each one moved.
"""
import gzip
import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import cache
from pathlib import Path

import requests
import time_machine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from almanac.files import SCHEMA, catalogue, fetch, slot  # noqa: E402

FILES = Path(__file__).parent / "fixtures" / "real_day"
OWN_REGISTRY = "REGISTRY_OF_THE_SAVED_DAY"   # set: the app reads fixtures/real_day/registry, not today's tables
NOW = datetime(2026, 12, 25, 9, 20, tzinfo=timezone.utc)
V1 = "https://almanac.opengnss.org/v1/"
ALMANAC = V1 + "snapshot/"
# What can be refused: {name: the start of its addresses}. A page that asks for any other address fails its test
# (tests/test_every_page.py): the dashboard gets its data from the Almanac alone.
SOURCES = {"orbits": V1 + "files/latest_gnss/", "news": V1 + "files/latest_news/", "daily check": V1 + "files/orbit_gap/",
           "fitted orbits": V1 + "files/fitted_orbits/", "fit accuracy": V1 + "files/fit_accuracy/",
           "signals heard": V1 + "files/signals_heard/", "coverage": V1 + "files/coverage-", "position error": V1 + "files/uere-",
           "broadcast health": V1 + "files/broadcast_live/", "newer orbits": V1 + "files/newer_orbits/",
           "list of files": V1 + "files", "operating status": ALMANAC}


def _file(url):
    """The saved file that answers an address of the Almanac's, without the ".gz" it is saved with."""
    if url == ALMANAC + "latest":
        return "pointer.json"
    if url.startswith(ALMANAC):
        return "snapshot.json"
    name, day = url.removeprefix(V1 + "files/").split("/")[:2]
    return name.removeprefix("coverage-") + ("" if day == "current" else f"-{day}") + ".json"


@cache
def listed():
    """The Almanac's lines on that day: every saved file, under the names the jobs send them by."""
    files = []
    for path in sorted(FILES.glob("*.json.gz")):
        stem = path.name.removesuffix(".json.gz")
        if stem in ("pointer", "snapshot"):
            continue
        name, day = slot(stem)
        if day and not name.startswith("uere-"):
            name = "coverage-" + name
        sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        files.append({"name": name, "day": day, "sha256": sha256, "key": f"files/{name}/{day or 'current'}/{sha256}.json.gz",
                      "size": path.stat().st_size, "made_at": f"{NOW:%Y-%m-%dT%H:%M:%SZ}", "run": "saved"})
    return files


def saved(name):
    """One saved file's bytes, or None: that day had no such file."""
    path = FILES / f"{name}.gz"
    return gzip.decompress(path.read_bytes()) if path.exists() else None


def _source(url):
    if url == SOURCES["list of files"]:
        return "list of files"
    return next((name for name, start in SOURCES.items() if name != "list of files" and url.startswith(start)), None)


class RealDay:
    """The internet of that day. `refused` names the SOURCES that do not answer; `asked` counts what was asked for. A refused
    file is listed with another SHA-256, as a newer one just sent: a copy already held would not be asked for again."""
    def __init__(self):
        self.refused, self.asked, self.unknown = set(), Counter(), []

    def request(self, session, method, url, **_):
        source = _source(url)
        self.asked[source] += 1
        if source in self.refused:
            raise requests.ConnectTimeout(f"{source} refused")
        body, reply = None, requests.Response()
        if source == "list of files":
            files = [{**line, "sha256": "0" * 64} if _source(V1 + line["key"]) in self.refused else line for line in listed()]
            body = json.dumps({"schema": SCHEMA, "files": files}).encode()
        elif source and url.startswith(V1 + "files/"):   # as it was sent: gzipped
            path = FILES / f"{_file(url)}.gz"
            body = path.read_bytes() if path.exists() else None
        elif source:
            body = saved(_file(url))
        if not body:
            self.unknown.append(url)   # a new file: save it here, and name its source in SOURCES
        reply.url, reply.status_code, reply._content = url, 200 if body else 404, body or b"404: Not Found"
        return reply

    @staticmethod
    def at(**later):
        """The clock stopped at the saved moment, or at timedelta(**later) after it."""
        return time_machine.travel(NOW + timedelta(**later), tick=False)


if __name__ == "__main__":   # needs the internet
    from ui import uere_data   # a day's file is up to 11 MB: saved as the one window of it the page reads
    now = datetime.now(timezone.utc)
    today = f"{now:%Y-%m-%d}"
    windows = {slot(uere_data.us.file_name(name, today), "uere-"): name for name in uere_data.us.FILE_NAMES}
    for (name, day), entry in catalogue().items():
        if day in (None, today) and name != "newer_orbits":   # Space-Track's records: made up here, see above
            payload = uere_data.window(windows[name, day], day, now) if (name, day) in windows else fetch(entry)
            (FILES / f"{_file(V1 + entry['key'])}.gz").write_bytes(gzip.compress(json.dumps(payload, separators=(",", ":")).encode(), mtime=0))
    pointer = requests.get(ALMANAC + "latest", timeout=60)
    snapshot = requests.get(ALMANAC + pointer.json()["key"], timeout=60)
    for name, reply in (("pointer", pointer), ("snapshot", snapshot)):
        reply.raise_for_status()
        (FILES / f"{name}.json.gz").write_bytes(gzip.compress(reply.content, mtime=0))
