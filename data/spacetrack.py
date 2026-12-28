"""The newest GP orbit record of each wanted satellite from Space-Track's API."""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock

import requests

from data import celestrak
from evidence.archive import min_gap
from evidence.settings import USER_AGENT

LOGIN = "https://www.space-track.org/ajaxauth/login"
LOGOUT = "https://www.space-track.org/ajaxauth/logout"
QUERY = "https://www.space-track.org/basicspacedata/query/class/gp/NORAD_CAT_ID/{ids}/format/json"
EVERY = min_gap(LOGIN)
# Repeated wrong logins can lock the account.
REFUSED_WAIT = timedelta(hours=24)
SAVED = Path.home() / ".cache" / "gnss-health-monitor" / "spacetrack.json"

# rows: {norad: [history row, ...]}; tried: the last refresh try; fetched: the last try that brought rows;
# refused_until: while a refused login is cooling down; note: short status words for the dashboard.
state = {"rows": {}, "tried": None, "fetched": None, "refused_until": None, "note": "ok"}
_lock = Lock()


class SpaceTrackError(Exception):
    """Space-Track did not answer with GP JSON we can use."""


class LoginRefused(SpaceTrackError):
    """The login details were refused."""


class Busy(SpaceTrackError):
    """Space-Track refused or did not answer this time."""


class LoginUnanswered(Busy):
    """The login was sent and nothing says that it was accepted: it may have been refused."""


def _epoch(text):
    at = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _login_failed(text):
    said = (text or "").lower()
    packed = "".join(ch for ch in said if ch not in " \t\r\n\"'")
    return "loginfailed" in packed or "login:failed" in packed


def _check(reply, login=False):
    status = reply.status_code
    if status == 200:
        return
    if login and status in (401, 403):
        raise LoginRefused("Space-Track login refused.")
    if login or status in (401, 403):   # an error page in the login's place, or a login that opened nothing
        raise LoginUnanswered("Space-Track is busy.")
    if status == 429 or status >= 500:
        raise Busy("Space-Track is busy.")
    raise SpaceTrackError(f"Space-Track status {status}.")


def fetch(username, password, norad_ids):
    """{NORAD ID: newest GP row in history-history shape} for the wanted satellites Space-Track has."""
    if not norad_ids:
        return {}

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    try:
        try:
            login = session.post(LOGIN, data={"identity": username, "password": password}, timeout=30)
        except requests.ConnectTimeout as error:   # it never reached Space-Track
            raise Busy("Space-Track is busy.") from error
        except requests.RequestException as error:
            raise LoginUnanswered("Space-Track is busy.") from error
        _check(login, login=True)
        if _login_failed(getattr(login, "text", "")):
            raise LoginRefused("Space-Track login refused.")

        ids = ",".join(str(norad) for norad in sorted({int(norad) for norad in norad_ids}))
        try:
            reply = session.get(QUERY.format(ids=ids), timeout=60)
        except requests.RequestException as error:
            raise Busy("Space-Track is busy.") from error
        _check(reply)

        rows = reply.json()
        newest = {}
        for row in rows:
            norad = int(row["NORAD_CAT_ID"])
            if norad not in newest or _epoch(row["EPOCH"]) > _epoch(newest[norad]["EPOCH"]):
                newest[norad] = row
        return {norad: celestrak.as_history_row(row) for norad, row in newest.items()}
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as error:   # what one who is not logged in gets
        raise LoginUnanswered("Space-Track reply was not GP JSON.") from error
    finally:
        try:
            session.get(LOGOUT, timeout=30)
        except Exception:
            pass


def _copy():
    return {**state, "rows": {norad: list(rows) for norad, rows in state["rows"].items()}}


def as_saved():
    """`state` as JSON can hold it: what SAVED and the Almanac's file newer_orbits both are. It never holds the login."""
    return {
        "source": "Source: Space-Track.org",   # asked for where these records are passed on (README.md)
        "rows": {str(norad): rows for norad, rows in state["rows"].items()},
        "tried": state["tried"] and state["tried"].isoformat(),
        "fetched": state["fetched"] and state["fetched"].isoformat(),
        "refused_until": state["refused_until"] and state["refused_until"].isoformat(),
        "note": state["note"],
    }


def _save():
    """Write `state` to SAVED, whole or not at all."""
    SAVED.parent.mkdir(parents=True, exist_ok=True)
    spare = SAVED.with_suffix(".tmp")
    spare.write_text(json.dumps(as_saved()))
    os.replace(spare, SAVED)


def from_saved(held):
    """as_saved() undone. Raises ValueError, KeyError, TypeError or AttributeError on anything else."""
    return {
        "rows": {int(norad): rows for norad, rows in held["rows"].items()},
        "tried": held["tried"] and datetime.fromisoformat(held["tried"]),
        "fetched": held["fetched"] and datetime.fromisoformat(held["fetched"]),
        "refused_until": held.get("refused_until") and datetime.fromisoformat(held["refused_until"]),
        "note": held.get("note", "ok"),
    }


def _load():
    """Fill an empty `state` from SAVED. A missing or unreadable file leaves it empty."""
    try:
        state.update(from_saved(json.loads(SAVED.read_text())))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return


def _merge(found):
    """Add each new record to the rows held; one already held (same EPOCH) is not added twice."""
    for norad, rows in found.items():
        held = state["rows"].setdefault(norad, [])
        known = {old["EPOCH"] for old in held}
        held.extend(row for row in rows if row["EPOCH"] not in known)


def take(published):
    """For the dashboard, which never asks Space-Track with the server's login: add the records in the Almanac's file
    newer_orbits (scripts/live_files.py) to those held. None, or a file of another shape, changes nothing. The records this
    machine fetched itself before that job did are read from SAVED once, and are held on."""
    with _lock:
        if state["tried"] is None:
            _load()
        try:
            found = from_saved(published)
            _merge(found["rows"])
        except (ValueError, KeyError, TypeError, AttributeError):
            return
        state.update({key: found[key] for key in ("tried", "fetched", "refused_until", "note")})


def refresh(norad_ids, now, login):
    """Fetch these satellites when due and a login is present; otherwise keep what is held. For scripts/live_files.py."""
    with _lock:
        if state["tried"] is None:
            _load()
        if not norad_ids:
            return _copy()
        if login is None:
            state["note"] = "no login"
            return _copy()
        if state["refused_until"] and now < state["refused_until"]:
            state["note"] = "login refused"
            return _copy()
        if state["tried"] and now - state["tried"] < EVERY:
            return _copy()

        state["tried"] = now
        try:
            found = fetch(login[0], login[1], norad_ids)
        except LoginRefused:
            state["note"] = "login refused"
            state["refused_until"] = now + REFUSED_WAIT
        except LoginUnanswered:
            state["note"] = "busy"
            state["refused_until"] = now + REFUSED_WAIT
        except Busy:
            state["note"] = "busy"
            state["refused_until"] = None
        except SpaceTrackError:
            state["note"] = "busy"
            state["refused_until"] = None
        else:
            _merge({norad: [row] for norad, row in found.items()})
            state["note"] = "ok"
            state["refused_until"] = None
            state["fetched"] = now if found else state["fetched"]
        try:
            _save()
        except OSError:
            pass
        return _copy()
