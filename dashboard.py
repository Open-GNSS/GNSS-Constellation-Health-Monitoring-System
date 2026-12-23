"""The dashboard: `streamlit run dashboard.py`. A top bar, then the page chosen in it. No side panel.

While a page is being drawn, the outline of what is still to come stands under what is already there
(ui/surfaces.py skeleton). The page's notices gather in the inbox (ui/notices.py), drawn after the page so it holds all
of them; the foot (credits and the contact form) is fixed to the bottom of the window.
"""
from pathlib import Path

import streamlit as st

from ui import notices, shell, surfaces
from ui.theme import apply_theme

# The tab icon: the OpenGNSS logo on the dashboard's own surface (ui/opengnss_tab_icon.svg, drawn to PNG with
# rsvg-convert -w 128 so every browser shows it).
st.set_page_config(page_title="GNSS Health Monitor", page_icon=str(Path(__file__).parent / "ui" / "opengnss_tab_icon.png"),
                   layout="wide", initial_sidebar_state="collapsed")
apply_theme()
page = st.navigation(shell.pages(), position="hidden")
notices.clear()
shell.top_bar(page)
body = st.container()
loading = st.empty()
loading.html(surfaces.skeleton(4))   # under what is drawn so far: the outline of the part of the page still to come
try:
    with body:
        page.run()
except shell.PageEnd:   # the page had nothing more to draw
    pass
finally:   # also when the page fails: the outline goes, and the foot and the inbox are still drawn
    loading.empty()
    shell.footer(page)
    notices.inbox()
