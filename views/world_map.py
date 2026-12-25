"""World map: every tracked satellite of all six constellations on one map, coloured by broadcast health (work in progress)."""
from datetime import datetime, timezone

import streamlit as st

from data import celestrak
from ui import data, surfaces
from ui.components.world_view import world_view
from ui.world_data import by_constellation, load

st.session_state.setdefault("params", {})
params = tuple(sorted(st.session_state["params"].items()))
hour_key = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H")
entries, notices, now = load(hour_key, str(celestrak.state.get("fetched")), params)

surfaces.show(surfaces.notice("Work in progress", "idle"))
for notice in notices:
    surfaces.show(surfaces.notice(notice, "idle"))
world_view(by_constellation(entries), data.orbit_gap(), now)
