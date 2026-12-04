"""Library: the newest stories, the satellites and their lives (four comparisons, each a question answered by a
picture (ui/library.py), and the lifecycles), the datasets (ours, offered to everyone; others' that we use; and
others who collect and share GNSS data), and how to cite. A tile per shelf opens that shelf and brings it into view.

What each shelf holds is in ui/shelf_settings.py; the cards are built in ui/shelf.py. Details sit in sections
(ui/reveal.py), all closed but the first shelf's, so the page opens on the tiles and the stories.

Another page can send the reader to a shelf: before this page runs it sets st.session_state["library_jump"] to
{"shelf": "stories" | "satellites" | "datasets" | "cite", "constellation": a key of ui.systems.SYSTEMS or None}.
This page takes it, opens that shelf (for "satellites" with a constellation, the lifecycles with it chosen; for
"stories", that constellation's stories) and scrolls to it.
"""
from html import escape

import streamlit as st
import streamlit.components.v1 as components

from evidence.registry_tables import registry_name
from ui import library, library_shelves, reveal, shelf, surfaces, systems
from ui.components.citation import citation_frame
from ui.components.copy_buttons import copy_buttons_frame
from ui.session_keys import LIBRARY_JUMP
from ui.shelf_settings import COLLEAGUES, DASHBOARD_CITATION, DATASET_CITATION_NOTE, OTHERS, OURS, OUTSIDE_CITATIONS, SHELVES

JUMP = LIBRARY_JUMP


def jump_to(shelf_key):
    st.session_state[JUMP] = {"shelf": shelf_key, "constellation": None}


# ---- a jump, from a tile here or from another page: open its section, and scroll to it once the page is drawn ----
jump = st.session_state.pop(JUMP, None) or {}
jump_shelf = jump.get("shelf") if jump.get("shelf") in SHELVES else None
jump_constellation = jump.get("constellation") if jump.get("constellation") in systems.SYSTEMS else None
jump_section = None
if jump_shelf:
    jump_section = "library_lifecycles" if jump_shelf == "satellites" and jump_constellation else SHELVES[jump_shelf][2]
    st.session_state.setdefault(reveal.MEMORY, {})[jump_section] = True

tables = library_shelves.load()
constellations = library.system_rows(tables[0])

files = shelf.published()
states = {key: shelf.item_state(key, files) for key in OURS}   # (bytes, date, problem)
news_file, news_problem = files["news"]
story_parts = set(systems.SYSTEMS.get(jump_constellation, ())) if jump_shelf == "stories" else set()
told = library_shelves.newest(news_file, news_problem, story_parts)

surfaces.show(library.CSS)
surfaces.show(shelf.CSS)

# ---- the shelves at a glance: each tile opens its shelf and goes to it ----
tiles = {"stories": (len(told), "Stories"), "satellites": (sum(r["launched"] for r in constellations), "Satellites launched"),
         "datasets": (len(OURS), "Our datasets"), "cite": (1 + len(OUTSIDE_CITATIONS), "How to cite")}
with st.container(key="shop_map"):
    for key, (number, words) in tiles.items():
        st.button(f"**{number}**\n\n{words}", key=f"tile_{key}", on_click=jump_to, args=(key,), use_container_width=True)

# ---- Stories, then satellites and their lives (ui/library_shelves.py; Home draws them too) ----
library_shelves.stories("library", told, news_problem, f" about {jump_constellation}" if story_parts else "")
library_shelves.lives("library", tables,
                      registry_name(jump_constellation) if jump_section == "library_lifecycles" else None)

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
               f"{reveal.count(len(OURS), 'dataset')} we make and offer to everyone, free to reuse under CC BY 4.0", draw_ours)
reveal.section("library_others", "Others' data we use",
               f"{reveal.count(len(OTHERS), 'source')}, each kept by its owner; go to them for it", shelf.others_html(OTHERS))
reveal.section("library_people", "Others who collect and share GNSS data",
               f"{reveal.count(sum(len(people) for _, people in COLLEAGUES), 'place')} to follow, by constellation; some of our data starts with them",
               shelf.colleagues_html(COLLEAGUES))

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

if jump_section:
    st.session_state["_library_jumps"] = st.session_state.get("_library_jumps", 0) + 1
    components.html(shelf.scroll_script(jump_section, st.session_state["_library_jumps"]), height=0)

# ---- Contact us: its own shelf; the footer leaves its copy out on this page (ui/shell.py footer) ----
from ui import contact  # noqa: E402  (kept down here with the section it draws)

if contact.config():
    surfaces.show(shelf.sign(contact.TITLE, "mail"))
    contact.section("library_contact", "library")
