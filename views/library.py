"""Library: the datasets (ours, offered to everyone; others' that we use, and which source says what about each
satellite and how fresh it is; others who collect and share GNSS data), how we score, how to cite, the glossary, and the contact form, open.
The newest stories and the satellites' lives are on Home.

What each shelf holds is in ui/shelf_settings.py; the cards are built in ui/shelf.py. Details sit in sections
(ui/reveal.py); our datasets open, so the page opens on what we offer.

Another page can send the reader to a shelf: before this page runs it sets st.session_state["library_jump"] to
{"shelf": "datasets" | "cite"}. This page takes it, opens that shelf and scrolls to it. A link can send the reader to
the risk rules: /library?rule=s4 opens them at that rule (ui/risk_rules.py link), ?rule=all at their top; and to a term
in the glossary: /library?term=delta-v (ui/glossary.py link).
"""
from datetime import datetime, timezone
from html import escape

import streamlit as st
import streamlit.components.v1 as components

from data import celestrak
from almanac import snapshot as almanac_snapshot
from ui import glossary, library, master_map_page, nutshell, reveal, risk_rules, satellite_score, shelf, surfaces
from ui.components.citation import citation_frame
from ui.components.copy_buttons import copy_buttons_frame
from ui.pages_data import load_master_map_data, with_live_feed
from ui.session_keys import LIBRARY_JUMP
from ui.shelf_settings import COLLEAGUES, DASHBOARD_CITATION, DATASET_CITATION_NOTE, OTHERS, OURS, OUTSIDE_CITATIONS, SHELVES

JUMP = LIBRARY_JUMP


# ---- a jump from another page: open its section, and scroll to it once the page is drawn ----
jump = st.session_state.pop(JUMP, None) or {}
SHOWN = ("datasets", "cite")   # the shelves on this page; stories and the satellites' lives are on Home
jump_section = SHELVES[jump["shelf"]][2] if jump.get("shelf") in SHOWN else None
jump_entry = risk_rules.jump(st.query_params.pop("rule", None))   # once: the address loses it, so a redraw stays put
if jump_entry is not None:
    jump_section, jump_entry = "library_risk", jump_entry or None
if asked_term := glossary.jump(st.query_params.pop("term", None)):   # a term, the same way
    jump_section, jump_entry = glossary.gs.KEY, asked_term
if jump_section:
    st.session_state.setdefault(reveal.MEMORY, {})[jump_section] = True

files = shelf.published()
states = {key: shelf.item_state(key, files) for key in OURS}   # (bytes, date, problem)

surfaces.show(library.CSS)
surfaces.show(shelf.CSS)

# ---- Datasets: ours first, with how to get, use and cite each; then others', and others who share GNSS data ----
surfaces.show(shelf.shelf_sign("datasets"))


def draw_ours():
    with st.container(key="shelfbody_ours"), st.container(key="shelf_ours"):
        for key in OURS:
            content, day, problem = states[key]
            with st.container(key=f"item_{key}"):
                st.html(shelf.card_html(key, content, day, problem))
                if content is not None:
                    words = shelf.dataset_citations(key, content, accessed="{accessed}")   # filled at the click
                    copy_buttons_frame({"Copy short citation": words["short"], "Copy long citation": words["long"]})
                    name = shelf.file_name(key)
                    st.download_button(f"Download {name}", content, file_name=name, key=f"dl_{key}", on_click="ignore",
                                       mime="text/csv" if name.endswith(".csv") else "application/json",
                                       icon=":material/download:")


reveal.section("library_ours", "Our datasets",
               f"{reveal.count(len(OURS), 'dataset')} we make and offer to everyone, free to reuse under CC BY 4.0", draw_ours,
               open=True)
reveal.section("library_others", "Others' data we use",
               f"{reveal.count(len(OTHERS), 'source')}, each kept by its owner; go to them for it", shelf.others_html(OTHERS))
now = datetime.now(timezone.utc)
reveal.section("library_identity", "Which source says what about each satellite",
               "who it is, its signal ID, its owner and whether it works, the name its orbit is published under: "
               "where each comes from, how often we read it and how fresh it is",
               master_map_page.sources(master_map_page.freshness(with_live_feed(load_master_map_data(), celestrak.state),
                                                                 celestrak.state, now)))
reveal.section("library_people", "Others who collect and share GNSS data",
               f"{reveal.count(sum(len(people) for _, people in COLLEAGUES), 'place')} to follow, by constellation; some of our data starts with them",
               shelf.colleagues_html(COLLEAGUES))

# ---- How we score: the rules behind the scores and the risk words, on their own shelf ----
surfaces.show(shelf.shelf_sign("scores"))
reading = almanac_snapshot.read_for_page()
reveal.section("library_risk", risk_rules.rs.TITLE, risk_rules.summary(reading),
               risk_rules.html(reading, satellite_score.published_loss(risk_rules.rs.EXAMPLE[0])))

# ---- How to cite ----
surfaces.show(shelf.shelf_sign("cite"))


def draw_citations():
    with st.container(key="shelfbody_cite"):
        st.html(f'<p class="small">{escape(DATASET_CITATION_NOTE)}</p>')
        st.html(f'<p class="small"><b>{escape(DASHBOARD_CITATION["title"])}</b> short and long citation</p>')
        citation_frame()
        st.html('<p class="small">Each outside source, as its owner asks</p>')
        for who, words in OUTSIDE_CITATIONS:
            st.html(f'<p class="small"><b>{escape(who)}</b> {escape(words)}</p>')


reveal.section("library_cite", "Citations", f"our data and the dashboard · {reveal.count(len(OUTSIDE_CITATIONS), 'outside source')}",
               draw_citations)

# ---- Glossary: at the end, as in a book ----
nutshell.styles()   # its small pictures are the Overview's
surfaces.show(shelf.sign(glossary.gs.TITLE, "book"))
reveal.section(glossary.gs.KEY, glossary.gs.SECTION_TITLE, glossary.summary(), glossary.html())

if jump_section:
    st.session_state["_library_jumps"] = st.session_state.get("_library_jumps", 0) + 1
    components.html(shelf.scroll_script(jump_section, st.session_state["_library_jumps"], jump_entry), height=0)

# ---- Contact us: its own shelf; the footer leaves its copy out on this page (ui/shell.py footer) ----
from ui import contact  # noqa: E402  (kept down here with the section it draws)

if contact.config():
    surfaces.show(shelf.sign(contact.TITLE, "mail"))
    contact.section("library_contact", "library", open=True)
