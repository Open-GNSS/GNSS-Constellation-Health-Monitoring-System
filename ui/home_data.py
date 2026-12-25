"""What Home reads beside the scores (ui/scores.py, the one source of those): each part's look ahead, worked out from the
same result, with the same limits, as on the constellation's own pages, so the two always name the same next manoeuvre.

The archive job still counts every part when the orbit copy changes and publishes it on branch orbit-data
(scripts/home_snapshot.py). No page reads that file any more: a count hours old disagreed with the pages that count live.
published() is what reads it, for its tests.
"""
from datetime import datetime, timezone

import requests
import streamlit as st

from data import celestrak
from ui import data, next_step_data, systems
from ui.home_settings import SNAPSHOT_MAX_AGE, SNAPSHOT_URL

# What Home reads from each part's summary; a published part missing any of them is counted here instead.
NEEDED = {"name", "sats", "healthy", "total", "settling", "checked", "flagged_healthy", "orbit", "station", "clock",
          "score", "score_parts", "flag_agrees", "care", "burn_record"}
# What each satellite in it must carry (ui/system_summary.py summary's sats).
SAT_NEEDED = {"name", "group", "score", "state", "ok", "parts", "orbit", "station", "broadcast", "clock", "clock_steady", "care", "placed"}
PARTS = {name for names in systems.SYSTEMS.values() for name in names}


def keys(gap):
    """What a kept count depends on, as words: the UTC hour, the last orbit fetch, the broadcast check read, and the
    newest real-time broadcast record per constellation."""
    return (datetime.now(timezone.utc).strftime("%Y-%m-%dT%H"), str(celestrak.state.get("fetched")),
            str(((gap or {}).get("checked"), (gap or {}).get("broadcast_newest"))))


@st.cache_data(ttl=600, show_spinner=False)   # the job publishes a new one every few hours
def _snapshot():
    """The published file as it is, or {} when it cannot be read."""
    try:
        payload = requests.get(SNAPSHOT_URL, timeout=8).json()
    except (requests.RequestException, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _fresh(now=None):
    """(the time it was counted, the published payload) while it can stand in, else (None, {})."""
    payload = _snapshot()
    try:
        made = datetime.strptime(payload["made"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (KeyError, TypeError, ValueError):
        return None, {}
    if (now or datetime.now(timezone.utc)) - made > SNAPSHOT_MAX_AGE:
        return None, {}
    return made, payload


def next_step(name, params=None):
    """What should happen next in one part, as its own pages say it, from the same result: (the look ahead's figures for
    its card, (text, tone, as_of) in words). ("", None) when it cannot be worked out: the card stands without it."""
    try:
        result = data.load(name, params)
        return (next_step_data.outlook_html(name, result, params, compact=True),
                next_step_data.constellation_line(name, result, params))
    except Exception:
        return "", None


def slots_to_confirm(name, params=None):
    """The satellites of one part kept steadily off the slot in our table, so that slot is to confirm (ui/next_step.py), as
    its own pages say it; none when the look ahead cannot be worked out."""
    try:
        forecasts = next_step_data.look_ahead(name, data.load(name, params), params).get("forecasts", {})
    except Exception:
        return set()
    return {sat for sat, forecast in forecasts.items() if forecast.get("confirm")}


def published(now=None):
    """(the time it was counted, {part: summary}) from the published file, or (None, {}) when it cannot stand in for
    counting here: missing, or older than SNAPSHOT_MAX_AGE. The file comes from
    outside the server, so a part not in the expected shape is left out and counted here."""
    made, payload = _fresh(now)
    if made is None:
        return None, {}
    parts = payload.get("parts") if isinstance(payload.get("parts"), dict) else {}
    kept = {name: part for name, part in parts.items()
            if name in PARTS and isinstance(part, dict) and NEEDED <= part.keys() and isinstance(part["sats"], list)
            and all(isinstance(sat, dict) and SAT_NEEDED <= sat.keys() for sat in part["sats"])
            # a copy made before the score was weighed by mission has no weights: counted here instead
            and isinstance(part["score_parts"], (list, tuple))
            and all(isinstance(rate, (list, tuple)) and len(rate) == 3 for rate in part["score_parts"])}
    return (made if kept else None), kept
