"""The newest element set of each wanted satellite from CelesTrak's public GP API, no credentials.

Each fetch also keeps which satellites CelesTrak's GNSS group lists: the dashboard's
meaning of "in service".

The rows are held in memory only and merged onto the orbit history when it is read; the
tracked data/*.json files are never rewritten. CelesTrak asks that unchanged data is not
fetched more than every 2 hours (MIN_GAP_BETWEEN_DOWNLOADS in evidence/settings.py, shared with the collector),
so a direct fetch happens at most that often unless the last one failed.
The dashboard never contacts celestrak.org: it reads only the collector's copy of the GNSS group in the Almanac
(latest_gnss, fetched from GitHub's machines, which CelesTrak still answers), looking for a newer copy every
COPY_LOOK_GAP (evidence/settings.py): CelesTrak's 2 hours do not apply to reading the copy.
The scheduled jobs read that same copy (orbit-ages, rinex-check); only the collector's orbital group
(.github/workflows/archive.yml, every 2 hours) downloads from CelesTrak.
The last state is also saved to a file outside the repository, so a restarted dashboard reads it instead of
downloading again: restarts in a row once got this machine blocked (17 Oct 2026, issue 76).
"""
import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock

import requests
from sgp4 import exporter, omm
from sgp4.api import Satrec

from almanac import files
from data import last_good
from evidence.archive import min_gap
from evidence.settings import COPY_LOOK_GAP

URL = "https://celestrak.org/NORAD/elements/gp.php"
CATALOGUE_URL = "https://celestrak.org/satcat/records.php"
# The archive job's newest copy of the GNSS group (scripts/latest_orbits.py), read when CelesTrak refuses.
COPY = "latest_gnss"   # its name in the Almanac
TIMEOUT = 8          # seconds per request
EVERY = min_gap(URL)   # between two downloads from CelesTrak itself
LOOK_EVERY = COPY_LOOK_GAP   # between two looks at the collector's copy
LOOK_AGAIN = timedelta(minutes=1)   # the same after a look that failed with no orbits held: nothing can be scored
# One saved copy per user, shared by every checkout and worktree on the machine, outside the repository.
SAVED = Path.home() / ".cache" / "gnss-health-monitor" / "celestrak.json"
MU = 398600.4418     # km^3/s^2: Space-Track's SEMIMAJOR_AXIS comes from the mean motion with this

# rows: {norad: [history row, ...]}; listed: the NORAD IDs in the GNSS group at the last fetch that
# worked, None before one has; tried: when the last fetch was tried; fetched: the last one that
# brought rows; ok: whether the last try worked; failing_since: the first try of the failures in a row, None while
# working; copy_at: when the archive job took the copy in use while CelesTrak fails, None otherwise.
# One copy per server, shared by every viewer.
# ponytail: rows grow by one per satellite per fetch while the server runs; trim them if it stays up for months.
state = {"rows": {}, "listed": None, "tried": None, "fetched": None, "ok": True, "failing_since": None,
         "copy_at": None}
_lock = Lock()


def as_history_row(row):
    """A CelesTrak OMM row in the orbit history's shape: values as text, plus SEMIMAJOR_AXIS and the TLE lines."""
    satellite = Satrec()
    omm.initialize(satellite, row)
    line1, line2 = exporter.export_tle(satellite)
    radians_per_second = float(row["MEAN_MOTION"]) * 2 * math.pi / 86400
    text = {key: value if value is None or isinstance(value, str) else str(value) for key, value in row.items()}
    return {**text, "SEMIMAJOR_AXIS": f"{(MU / radians_per_second ** 2) ** (1 / 3):.3f}",
            "TLE_LINE1": line1, "TLE_LINE2": line2}


def _get(url=URL, empty_text="", **query):
    reply = requests.get(url, params={**query, "FORMAT": "json"}, timeout=TIMEOUT)
    if reply.status_code == 404:   # "No GP data found" for that satellite
        return []
    reply.raise_for_status()
    try:
        return reply.json()
    except ValueError:
        if empty_text and getattr(reply, "text", "").strip().startswith(empty_text):
            return []
        raise


def fetch(norad_ids):
    """({norad: history row} for each wanted satellite CelesTrak has, {NORAD IDs the GNSS group lists}).

    The GNSS group in one request, then one per wanted satellite it leaves out.
    Raises requests.RequestException, or ValueError/KeyError on a reply that is not GP JSON.
    """
    wanted, group = set(norad_ids), _get(GROUP="gnss")
    listed = {int(row["NORAD_CAT_ID"]) for row in group}
    rows = [row for row in group if int(row["NORAD_CAT_ID"]) in wanted]
    for norad in sorted(wanted - listed):
        rows += _get(CATNR=norad)
    return {int(row["NORAD_CAT_ID"]): as_history_row(row) for row in rows}, listed


def fetch_copy(norad_ids):
    """fetch()'s result from the collector's copy of the GNSS group in the Almanac, plus when the collector took it (aware UTC).

    The group, plus the tracked satellites it leaves out that the job asked for one by one (outside_group), as fetch()
    does; only the group counts as listed. No request per satellite from here. Raises as fetch() does.
    """
    group, outside, taken = copy_rows()
    wanted = set(norad_ids)
    listed = {int(row["NORAD_CAT_ID"]) for row in group}
    found = {int(row["NORAD_CAT_ID"]): as_history_row(row) for row in [*outside, *group]
             if int(row["NORAD_CAT_ID"]) in wanted}
    return found, listed, taken


def copy_rows():
    """(the GNSS group's rows, the tracked satellites' rows the group leaves out, when the copy was first fetched) as
    CelesTrak wrote them, from the collector's copy in the Almanac. Raises as fetch_copy() does."""
    try:
        copy = last_good.current(COPY)
    except files.FilesError as error:
        raise ValueError(str(error)) from error
    taken = datetime.fromisoformat(copy["fetched_at"].replace("Z", "+00:00"))
    return copy["rows"], copy.get("outside_group", []), taken if taken.tzinfo else taken.replace(tzinfo=timezone.utc)


def catalogue_entry(norad):
    """The first SATCAT row for one catalogue number, or None when SATCAT lists nothing."""
    rows = _get(url=CATALOGUE_URL, empty_text="No SATCAT records found", CATNR=norad)
    return rows[0] if rows else None


def _save():
    """Write `state` to SAVED, whole or not at all."""
    SAVED.parent.mkdir(parents=True, exist_ok=True)
    held = {"rows": {str(norad): rows for norad, rows in state["rows"].items()},
            "listed": None if state["listed"] is None else sorted(state["listed"]), "ok": state["ok"],
            "tried": state["tried"] and state["tried"].isoformat(),
            "fetched": state["fetched"] and state["fetched"].isoformat(),
            "failing_since": state["failing_since"] and state["failing_since"].isoformat(),
            "copy_at": state["copy_at"] and state["copy_at"].isoformat()}
    spare = SAVED.with_suffix(".tmp")
    spare.write_text(json.dumps(held))
    os.replace(spare, SAVED)


def _load():
    """Fill an empty `state` from SAVED. A missing or unreadable file leaves it empty."""
    try:
        held = json.loads(SAVED.read_text())
        state.update(rows={int(norad): rows for norad, rows in held["rows"].items()},
                     listed=None if held["listed"] is None else set(held["listed"]), ok=held["ok"],
                     tried=held["tried"] and datetime.fromisoformat(held["tried"]),
                     fetched=held["fetched"] and datetime.fromisoformat(held["fetched"]),
                     failing_since=held.get("failing_since") and datetime.fromisoformat(held["failing_since"]),
                     copy_at=held.get("copy_at") and datetime.fromisoformat(held["copy_at"]))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return


def refresh(norad_ids, now, clicked=False, direct=True):
    """Fetch when the last try is EVERY old (LOOK_EVERY with `direct=False`: a look at the copy), or on a click: always
    with `direct=False`, only after a failed try with `direct=True`; otherwise keep what is held.

    With `direct` (the default, for the scripts that run on GitHub) the request goes to CelesTrak; a failure keeps
    the rows and the listing already held and sets ok to False; the archive job's copy then fills in what it can.
    With `direct=False` (the dashboard) no request goes to CelesTrak at all: only the archive job's copy is read, and
    a click always reads that copy (CelesTrak's 2-hour rule does not apply to it).
    Returns a copy of `state`.
    Every try, failed or not, is saved, so a restart keeps to the same 2 hours.
    """
    with _lock:
        if state["tried"] is None:
            _load()
        tried = state["tried"]
        is_due = due(now, direct)
        if is_due or (clicked and (not direct or not state["ok"])):
            state["tried"] = now
            if direct:
                try:
                    found, listed = fetch(norad_ids)
                except (requests.RequestException, ValueError, KeyError):
                    state["ok"] = False
                    state["failing_since"] = state["failing_since"] or now
                    try:
                        found, listed, taken = fetch_copy(norad_ids)
                    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
                        pass   # no copy either: keep what is held, as before
                    else:
                        _merge(found)
                        state["listed"], state["copy_at"] = listed, taken
                        state["fetched"] = max(filter(None, [state["fetched"], taken])) if found else state["fetched"]
                else:
                    _merge(found)
                    state["ok"], state["listed"], state["failing_since"], state["copy_at"] = True, listed, None, None
                    state["fetched"] = now if found else state["fetched"]
            else:
                try:
                    found, listed, taken = fetch_copy(norad_ids)
                except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
                    if not is_due and state["ok"]:
                        # A click's extra read failed, but the copy held is still good, and shared by every
                        # visitor: keep it, and keep the next automatic read on time.
                        state["tried"] = tried
                    else:
                        state["ok"], state["copy_at"] = False, None   # no copy in use: the header says it is failing
                        state["failing_since"] = state["failing_since"] or now
                else:
                    _merge(found)
                    state["ok"], state["listed"], state["failing_since"], state["copy_at"] = True, listed, None, taken
                    state["fetched"] = max(filter(None, [state["fetched"], taken]), default=None)   # a cached older copy never turns the clock back
            try:
                _save()
            except OSError:
                pass   # an unwritable disk costs only the saved copy, never the dashboard
        return {**state, "rows": {norad: list(rows) for norad, rows in state["rows"].items()}}


def _merge(found):
    """Add each new element set to the rows held; one already held (same EPOCH) is not added twice."""
    for norad, row in found.items():
        held = state["rows"].setdefault(norad, [])
        if row["EPOCH"] not in {r["EPOCH"] for r in held}:
            held.append(row)


def wait(direct=False):
    """How long after the last try the next automatic one is due."""
    if direct:
        return EVERY
    return LOOK_EVERY if state["ok"] or state["rows"] else LOOK_AGAIN


def due(now, direct=False):
    """Whether the next automatic try is due: a look at the copy (the dashboard) or, with `direct`, a download."""
    return state["tried"] is None or now - state["tried"] >= wait(direct)
