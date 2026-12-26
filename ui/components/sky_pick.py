"""Overview's coverage graph hands the moment clicked on it to Geometry: the sky above that square at that time.

The page is ui/components/sky_pick/index.html (plain JavaScript, a two-way component, as browser_position: no build
step, no network). It draws nothing; the graph and its button are the coverage card's (ui/nutshell_geometry.py).
"""
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import streamlit as st
from streamlit.components.v1 import declare_component

from ui import geometry_settings as gs

_ask = declare_component("sky_pick", path=str(Path(__file__).with_name("sky_pick")))
KEY = "sky_pick"


def read(answer, now):
    """(latitude, longitude, the moment in UTC) from the frame's answer; None for anything that is not a place on the
    Earth and a moment within gs.MOMENT_DAYS of `now` (the answer comes from a browser, so it is checked)."""
    try:
        lat, lon = float(answer["lat"]), float(answer["lon"])
        when = datetime.fromisoformat(answer["at"].replace("Z", "+00:00")).astimezone(timezone.utc)
    except (AttributeError, KeyError, OverflowError, TypeError, ValueError):
        return None
    on_earth = math.isfinite(lat) and math.isfinite(lon) and abs(lat) <= 90 and abs(lon) <= 180
    return (lat, lon, when) if on_earth and abs(when - now) <= timedelta(days=gs.MOMENT_DAYS) else None


def sky_pick(go):
    """Draw the frame; go(latitude, longitude, moment) runs when the reader asks for a moment's sky."""
    def picked():
        if asked := read(st.session_state.get(KEY), datetime.now(timezone.utc)):
            go(*asked)

    with st.container(key="cov_ask"):   # no room on the page (ui/nutshell.css)
        _ask(key=KEY, default=None, on_change=picked)
