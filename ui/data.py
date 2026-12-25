"""The dashboard's data: one call per constellation, kept until the hour changes, a setting does, or fresh rows arrive."""
import json
import os
from datetime import date, datetime, timezone
from functools import lru_cache

import pandas as pd
import requests
import streamlit as st

from analysis.broadcast_orbit import NOT_IN_FILE, broadcast_at, glonass_word, system_time
from analysis.history_run import assess_constellation
from analysis.meo_run import assess_meo
from config.config import BEIDOU3_SATS, GENERATIONS, MEO_SATS, NAVIK_SATS, QZSS_SATS
from data import broadcast_live, celestrak, spacetrack
from data.orbit_history import load_orbit_history
from evidence.settings import BROADCAST_REALTIME_SOURCE, ORBIT_ALERT_DAYS, ORBIT_STALE_DAYS
from evidence.registry_tables import dashboard_registry_rows, generation_satellites, judged_by_plane
from ui.age_rule import orbit_age_status

SATELLITES = {"NavIC": NAVIK_SATS, "QZSS": QZSS_SATS, "BeiDou-3": BEIDOU3_SATS, **MEO_SATS}
TRACKED = {name: [norad for norad in sats.values() if norad is not None] for name, sats in SATELLITES.items()}
# A viewer's own Space-Track login, rows and bookkeeping. These are session_state keys only: the login is
# never written to disk, cached, logged, or put on the page. Streamlit drops session_state when the visit ends.
OWN_LOGIN = "_spacetrack_login"
OWN_ROWS = "_spacetrack_rows"
OWN_TRIED = "_spacetrack_tried"
OWN_NOTE = "_spacetrack_note"
# The public copy the daily RINEX job publishes to the orbit-checks branch.
ORBIT_GAP_URL = ("https://raw.githubusercontent.com/Open-GNSS/"
                 "GNSS-Constellation-Health-Monitoring-System/orbit-checks/orbit_gap.json")
FITTED_URL = ("https://raw.githubusercontent.com/Open-GNSS/"
              "GNSS-Constellation-Health-Monitoring-System/orbit-checks/fitted_orbits.json")
FIT_ACCURACY_URL = ("https://raw.githubusercontent.com/Open-GNSS/"
                    "GNSS-Constellation-Health-Monitoring-System/orbit-checks/fit_accuracy.json")
SIGNALS_URL = ("https://raw.githubusercontent.com/Open-GNSS/"
               "GNSS-Constellation-Health-Monitoring-System/orbit-checks/signals_heard.json")
# Every registry satellite of the generation each constellation shows, tracked or not (the 3D view's "All").
# A MEO system's is the satellites it tracks: CelesTrak's GNSS group holds them, and asking for each
# retired one by itself would mean dozens of requests every refresh.
GENERATION = {name: generation_satellites(*GENERATIONS[name]) for name in GENERATIONS}
GENERATION |= {name: list(dashboard_registry_rows(name).values()) for name in MEO_SATS}


@st.cache_data(ttl=1200, show_spinner=False)
def _published_gap():
    """The published orbit-gap payload, or {} when it cannot be read."""
    try:
        payload = requests.get(ORBIT_GAP_URL, timeout=8).json()
    except (requests.RequestException, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def orbit_gap():
    """The published orbit-gap payload with each satellite's newest broadcast health (with_broadcast), or {} when it
    cannot be read. Put together on every call, so a copy refreshed behind the page (data/broadcast_live.py) shows at
    the next click."""
    payload = _published_gap()
    return with_broadcast(payload, broadcast_live.statuses()) if payload else {}


# How old the newest IGS daily broadcast file may be and still say alone that a satellite was not heard: as far back as the
# job looks for one (scripts/orbit_record_gap.py newest_day).
DAILY_OLDEST_DAYS = 3


def _today():
    return datetime.now(timezone.utc).date()


def with_broadcast(payload, live):
    """The payload with each satellite's broadcast health from the newest message we have. The page and the status
    engine (scripts/almanac_status.py) both read it here, so they cannot differ. `live` is
    data/broadcast_live.py's answer from BKG's two live copies. A satellite they do not give, or whose health they do
    not give clearly, keeps the daily file's word, unless they cover its constellation for the whole day.

    Added: per row "silent": no navigation message, so not in the live copies, and they cover its constellation for the
    whole day, or the newest daily file, which held its constellation, has not got it either. That file says so for
    DAILY_OLDEST_DAYS days alone, and for as long as the live copies hold others of the constellation: a silence already
    known stands until the satellite is heard. A file that is late, thin or unreadable makes no satellite silent.
    "last_heard" is then the daily file's day where that file has it. Also "health_from" ("real-time" or "daily"),
    "broadcast_heard" (when the message was sent, UTC) and, from a live copy, "broadcast_file", "broadcast_sha256" and
    "health_word" (the health as the file writes it); per constellation letter "broadcast_newest" (the newest record
    time, "" when there is no broadcast data for it) and "broadcast_source"."""
    leap = payload.get("leap_seconds")
    rows, newest, source = [], {}, {}
    satellites = payload.get("satellites", [])
    heard_live = {signal_id[0] for signal_id in live["statuses"]}
    in_daily = {(row.get("signal_id") or " ")[0] for row in satellites if row.get("note") != NOT_IN_FILE}
    try:
        recent = (_today() - date.fromisoformat(payload["day"])).days <= DAILY_OLDEST_DAYS
    except (KeyError, TypeError, ValueError):
        recent = False
    for row in satellites:
        row = dict(row)
        signal_id = row.get("signal_id") or " "
        letter, status = signal_id[0], live["statuses"].get(signal_id)
        absent = row.get("note") == NOT_IN_FILE
        row["silent"] = not status and (letter in live["judged"] or (
            absent and letter in in_daily and (recent or letter in heard_live)))
        if row["silent"] and not absent:
            row["last_heard"] = payload.get("day")
        if status and absent:   # heard since, so not missing
            del row["note"]
        if (status and status["health"] is not None) or letter in live["judged"]:
            status = status or {}
            at = status.get("newest")
            if at and letter != "R" and leap is not None:   # own system time to UTC
                at -= system_time(at, signal_id, leap) - at
            row.update(health=status.get("health"), accuracy_m=status.get("accuracy_m"),
                       broadcast_newest=at.isoformat() if at else None, health_from="real-time",
                       broadcast_file=status.get("file"), broadcast_sha256=status.get("sha256"),
                       health_word=status.get("word"))
            if not status:
                row["note"] = NOT_IN_FILE
            toc = status.get("newest")
            source[letter] = BROADCAST_REALTIME_SOURCE[0]
        else:
            row["health_from"] = "daily"
            if letter == "R" and row.get("health") is not None:   # the daily file gives the word without its second bit
                health, clear = glonass_word(row["health"])
                row["health"] = health if clear else None
            toc = datetime.fromisoformat(row["broadcast_newest"]) if row.get("broadcast_newest") else None
            source.setdefault(letter, payload.get("broadcast_from") or "IGS daily file")
        if toc:   # a payload with no leap seconds costs 18 s, never the date
            row["broadcast_heard"] = broadcast_at(toc, signal_id, leap or 0).isoformat()
        if row.get("health") is not None:
            newest[letter] = max(newest.get(letter, ""), str(row.get("broadcast_newest") or payload.get("day") or ""))
        rows.append(row)
    return {**payload, "satellites": rows, "broadcast_newest": newest, "broadcast_source": source}


@st.cache_data(ttl=3600, show_spinner=False)
def fitted_orbits():
    """The published fitted-orbit JSON, or {} when it cannot be read."""
    try:
        payload = requests.get(FITTED_URL, timeout=8).json()
    except (requests.RequestException, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


@st.cache_data(ttl=3600, show_spinner=False)
def fit_accuracy():
    """The published fitted-record accuracy JSON (scripts/fit_accuracy.py), or {} when it cannot be read."""
    try:
        payload = requests.get(FIT_ACCURACY_URL, timeout=8).json()
    except (requests.RequestException, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def measured_drift(satellite):
    """{days on: median km} this satellite's fitted records were measured off its broadcast orbit, or {}."""
    for entry in fit_accuracy().get("satellites") or []:
        # a published file is outside data: skip what is not in the expected shape rather than break the page
        if isinstance(entry, dict) and entry.get("satellite") == satellite and isinstance(entry.get("ages"), dict):
            return {int(age): stats["median_km"] for age, stats in entry["ages"].items()
                    if str(age).isdigit() and isinstance(stats, dict)
                    and isinstance(stats.get("median_km"), (int, float)) and not isinstance(stats["median_km"], bool)}
    return {}


@st.cache_data(ttl=3600, show_spinner=False)
def signals_heard():
    """The published signals-heard JSON (scripts/signals_heard.py), or {} when it cannot be read."""
    try:
        payload = requests.get(SIGNALS_URL, timeout=8).json()
    except (requests.RequestException, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def fitted_by_norad():
    """{norad: (row, fit_km)} for every published fitted record that carries a row."""
    out = {}
    payload = fitted_orbits()
    for row in (payload.get("satellites") if isinstance(payload, dict) else None) or []:
        # a published file is outside data: skip any entry not in the expected shape rather than break the page
        if not isinstance(row, dict) or not isinstance(row.get("row"), dict) or not str(row.get("norad", "")).isdigit():
            continue
        out[int(row["norad"])] = (row["row"], row.get("fit_km"))
    return out


# Keyed by the hour, so a new entry (2 to 4 MB) every hour per constellation: without a bound they pile up past the
# server's 1 GB, shared with the console, within a few days. 24 holds every constellation at a few time ranges.
# `fresh` holds every live row, whole, so a new row or a visitor's own rows give another entry. As JSON because Streamlit
# reads a dict value by value: 60 ms a call for GPS on 23 Dec against 2 ms, several calls a page, more with every copy.
_BY_CONTENT = {dict: lambda held: json.dumps(held, default=repr)}


@st.cache_data(show_spinner=False, max_entries=24, hash_funcs=_BY_CONTENT)
def _assess(constellation, window_days, params, now, fresh):
    assess_any = assess_meo if judged_by_plane(constellation) else assess_constellation
    return assess_any(constellation, now, window_days, params, fresh)


@st.cache_data(show_spinner=False, max_entries=240, hash_funcs=_BY_CONTENT)   # two dates each
def _dates(*asked):
    result = _assess(*asked)
    return result["data_time"], pd.to_datetime(result["history"]["EPOCH"]).min().date()


@st.cache_data(show_spinner=False)
def _history_newest():
    """{norad: the newest history EPOCH} for every tracked satellite: only the newest, as the files are tens of MB
    and Streamlit copies a cached result on every run."""
    newest = {}
    for constellation, satellites in SATELLITES.items():
        history = (load_orbit_history(constellation) or {}).get("satellites") or {}
        for name, norad in satellites.items():
            if norad is not None and history.get(name):
                newest[int(norad)] = max(row["EPOCH"] for row in history[name] if row.get("EPOCH"))
    return newest


def _server_login():
    """(username, password) from the server's env or secrets, else None."""
    username, password = os.environ.get("SPACETRACK_USERNAME"), os.environ.get("SPACETRACK_PASSWORD")
    if username and password:
        return username, password
    try:
        creds = st.secrets["spacetrack"]
        username, password = creds["username"], creds["password"]
        return (username, password) if username and password else None
    except Exception:
        return None


def _epoch(value):
    if value is None:
        return None
    if hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    try:
        at = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _newest(rows):
    dated = [(row, _epoch(row.get("EPOCH"))) for row in rows]
    dated = [(row, at) for row, at in dated if at is not None]
    return max(dated, key=lambda item: item[1]) if dated else (None, None)


def _status(age_days):
    return orbit_age_status(age_days)


def _fitted_rule(fitted_at, other_ats, now):
    """Whether a fitted record may stand in: it must beat every other record, and the newest other
    must already be at least ORBIT_ALERT_DAYS old (or there must be no other record)."""
    if fitted_at is None:
        return False
    if not other_ats:
        return True
    newest = max(other_ats)
    return fitted_at > newest and (now - newest).total_seconds() / 86400 >= ORBIT_ALERT_DAYS


def _merge_rows(*groups):
    merged, seen = [], set()
    for rows in groups:
        for row in rows:
            epoch = row.get("EPOCH")
            if epoch and epoch not in seen:
                merged.append(row)
                seen.add(epoch)
    return merged


def _own_rows():
    """The viewer's Space-Track rows, held only in their session."""
    return st.session_state.get(OWN_ROWS, {})


@lru_cache(maxsize=512)   # a few versions of each tracked satellite
def _newest_time(epochs):
    """The newest of some record times, or None. Kept in memory every visitor shares: never given a viewer's own."""
    return max(filter(None, map(_epoch, epochs)), default=None)


def _stale_or_missing_tracked(now, celestrak_rows, own_rows=None):
    stale = []
    history = _history_newest()
    own_rows = {} if own_rows is None else own_rows
    for norad in sorted({norad for norads in TRACKED.values() for norad in norads}):
        shared = (*celestrak_rows.get(norad, []), *spacetrack.state["rows"].get(norad, []))
        times = [_newest_time((history.get(norad), *(row.get("EPOCH") for row in shared))),
                 _newest(own_rows.get(norad, []))[1]]
        newest_at = max(filter(None, times), default=None)
        if newest_at is None or (now - newest_at).total_seconds() / 86400 >= ORBIT_ALERT_DAYS:
            stale.append(norad)
    return stale


def refresh(clicked=False):
    """Pull the newest element sets from the archive job's CelesTrak copy when one is due. Returns its state.

    The dashboard never contacts CelesTrak itself (see data.celestrak.refresh, direct=False). Asks for the tracked
    satellites and every other satellite of their generations."""
    now = datetime.now(timezone.utc)
    wanted = {n for norads in TRACKED.values() for n in norads}
    wanted |= {int(row["catalogue_no"]) for rows in GENERATION.values() for row in rows if row["catalogue_no"]}
    live = celestrak.refresh(sorted(wanted), now, clicked, direct=False)
    stale = _stale_or_missing_tracked(now, live["rows"])
    # Always called: with none stale it asks nothing, but reads the saved copy after a restart.
    spacetrack.refresh(stale, now, _server_login())
    # The viewer's own login is asked about the same stale set, recomputed so their rows already held count too.
    own_refresh(_stale_or_missing_tracked(now, live["rows"], _own_rows()), now)
    return live


def own_refresh(stale, now):
    """Fetch stale satellites with the viewer's own Space-Track login, at most once an hour, into session_state.

    The login and rows stay in st.session_state only. A refused login is forgotten immediately; a busy or bad
    reply is left for the next hour and never retried inside this call.
    """
    login = st.session_state.get(OWN_LOGIN)
    if not login or not stale:
        return
    tried = st.session_state.get(OWN_TRIED)
    if tried is not None and now - tried < spacetrack.EVERY:
        return
    st.session_state[OWN_TRIED] = now
    try:
        found = spacetrack.fetch(login[0], login[1], stale)
    except spacetrack.LoginRefused:
        st.session_state[OWN_NOTE] = "login refused"
        st.session_state.pop(OWN_LOGIN, None)
        st.session_state.pop(OWN_ROWS, None)
    except (spacetrack.Busy, spacetrack.SpaceTrackError):
        st.session_state[OWN_NOTE] = "busy"
    else:
        rows = st.session_state.setdefault(OWN_ROWS, {})
        for norad, row in found.items():
            held = rows.setdefault(norad, [])
            if row["EPOCH"] not in {old["EPOCH"] for old in held}:
                held.append(row)
        st.session_state[OWN_NOTE] = "ok"


def load(constellation, window_days, params=None):
    """assess_constellation's result for the orbit history data with the CelesTrak rows held, `now` as the current UTC hour.

    params holds only the thresholds moved off their defaults. Raises ValueError as assess_constellation does.
    """
    return _assess(*_asked(constellation, window_days, params))


def dates(constellation, window_days, params=None):
    """(load()'s data_time, the date of its oldest orbit record), as fresh as load() and without its tables, which
    Streamlit copies on every call: for the bar, drawn on every click. Raises as load() does."""
    return _dates(*_asked(constellation, window_days, params))


def _asked(constellation, window_days, params):
    """_assess's arguments: what a result is remembered by."""
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    held_celestrak, held_spacetrack, held_own = celestrak.state["rows"], spacetrack.state["rows"], _own_rows()
    history = _history_newest()
    fitted = fitted_by_norad()
    fresh = {}
    for norad in TRACKED.get(constellation, []):
        rows = _merge_rows(held_celestrak.get(norad, []), held_spacetrack.get(norad, []), held_own.get(norad, []))
        other_ats = []
        history_at = _epoch(history.get(norad)) if norad in history else None
        if history_at is not None:
            other_ats.append(history_at)
        for group in (held_celestrak.get(norad, []), held_spacetrack.get(norad, []), held_own.get(norad, [])):
            _, at = _newest(group)
            if at is not None:
                other_ats.append(at)
        if norad in fitted:
            fitted_row, _ = fitted[norad]
            fitted_at = _epoch(fitted_row.get("EPOCH"))
            if _fitted_rule(fitted_at, other_ats, datetime.now(timezone.utc)):   # the same clock orbit_ages() uses
                rows = _merge_rows(rows, [fitted_row])
        if rows:
            fresh[norad] = rows
    return constellation, window_days, params or {}, now, fresh


def orbit_age_rows(tracked, history_rows_by_satellite, celestrak_rows, spacetrack_rows, now, own_rows=None,
                   fitted_rows=None):
    """Orbit ages from plain rows, oldest first. tracked: [(satellite name, norad), ...]."""
    out = []
    own_rows = _own_rows() if own_rows is None else own_rows
    fitted_rows = fitted_rows or {}
    for satellite, norad in tracked:
        candidates = []
        other_ats = []
        for source, rows in (("Space-Track history", history_rows_by_satellite.get(satellite, [])),
                             ("CelesTrak", celestrak_rows.get(norad, [])),
                             ("Space-Track", spacetrack_rows.get(norad, [])),
                             ("Space-Track (your login)", own_rows.get(norad, []))):
            row, at = _newest(rows)
            if row is not None and at is not None:
                # On ties, keep explicit live sources ahead of orbit history.
                candidates.append({"at": at,
                                   "priority": 2 if source == "CelesTrak" else
                                   1 if source in ("Space-Track", "Space-Track (your login)") else 0,
                                   "source": source, "fit_km": None})
                other_ats.append(at)
        if norad in fitted_rows:
            fitted_row, fit_km = fitted_rows[norad]
            fitted_at = _epoch(fitted_row.get("EPOCH"))
            if _fitted_rule(fitted_at, other_ats, now):
                candidates.append({"at": fitted_at, "priority": 3, "source": "fitted to broadcast",
                                   "fit_km": fit_km})
        if candidates:
            chosen = max(candidates, key=lambda item: (item["at"], item["priority"]))
            at, source, fit_km = chosen["at"], chosen["source"], chosen["fit_km"]
            age_days = (now - at).total_seconds() / 86400
            out.append({"satellite": satellite, "epoch": at, "source": source, "age_days": age_days,
                        "status": _status(age_days), "fit_km": fit_km})
        else:
            out.append({"satellite": satellite, "epoch": None, "source": "", "age_days": None, "status": "idle",
                        "fit_km": None})
    return sorted(out, key=lambda row: (row["age_days"] is None, -(row["age_days"] or 0), row["satellite"]))


def own_note():
    """The section's Space-Track note words when the viewer's own login should speak, else None."""
    if st.session_state.get(OWN_LOGIN):
        return "your login"
    if st.session_state.get(OWN_NOTE) == "login refused":
        return "your login was refused"
    return None


def orbit_ages(constellation, result):
    """Orbit age rows for one constellation from its assessed result and the held live rows."""
    tracked = [(satellite, int(norad)) for satellite, norad in SATELLITES[constellation].items() if norad is not None]
    fitted = fitted_by_norad()
    fitted_at = {name: _epoch(fitted[norad][0].get("EPOCH")) for name, norad in tracked if norad in fitted}
    # Only each satellite's newest row: the history is tens of thousands of rows, read on every run. load() put any
    # fitted record in the history too: leave it out here, so it is named as fitted and not as history.
    history = {}
    for satellite, epochs in (result["history"].groupby("satellite")["EPOCH"] if len(result["history"]) else []):
        top = epochs.nlargest(2).tolist()
        if top and fitted_at.get(str(satellite)) is not None and _epoch(top[0]) == fitted_at[str(satellite)]:
            top = top[1:]
        if top:
            history[str(satellite)] = [{"EPOCH": top[0]}]
    return orbit_age_rows(tracked, history, celestrak.state["rows"], spacetrack.state["rows"],
                          datetime.now(timezone.utc), fitted_rows=fitted)
