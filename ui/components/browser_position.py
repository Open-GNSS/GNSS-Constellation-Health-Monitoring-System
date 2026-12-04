"""Asks the browser where the reader is, once a session, for the Geometry page's "Your place".

The page is ui/components/browser_position/index.html (plain JavaScript, a two-way component: no build step, no
network). It draws nothing. The browser shows its own permission prompt; the frame answers with the position rounded
to a tenth of a degree (about 11 km) before it leaves the browser, or with a refusal: when the reader says no, the
browser has no position, or nothing comes within about 8 seconds.

Privacy: the answer is kept in st.session_state only, for this session. It is never written to the URL, a log or
a file, and never sent to any outside service. Once answered, the frame is not drawn again, so the browser is not
asked twice in a session.
"""
from pathlib import Path

import streamlit as st
from streamlit.components.v1 import declare_component

_ask = declare_component("browser_position", path=str(Path(__file__).with_name("browser_position")))
KEY = "viewer_position"   # session_state: (latitude, longitude) to 0.1°, or None once refused; absent until answered


def read(answer):
    """(latitude, longitude) to a tenth of a degree from the frame's answer; None for a refusal, and for anything
    that is not a place on the Earth (the answer comes from a browser, so it is checked)."""
    try:
        ok, lat, lon = answer["ok"], float(answer["lat"]), float(answer["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    return (round(lat, 1), round(lon, 1)) if ok is True and abs(lat) <= 90 and abs(lon) <= 180 else None


def browser_position():
    """The reader's position if the browser gave one this session, else None (refused, none to give, or not answered
    yet: the answer, when it comes, draws the page again). Draw it where a frame of no height does no harm."""
    if KEY not in st.session_state:
        answer = _ask(key=f"{KEY}_ask", default=None)
        if answer is None:
            return None
        st.session_state[KEY] = read(answer)
    return st.session_state[KEY]
