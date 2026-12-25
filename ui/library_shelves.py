"""The newest stories and "Satellites and their lives": drawn on Home (views/home.py) and on Library's shelves
(views/library.py), from one copy of the code. `key` starts every section's key, so each page keeps its own open and
closed state; Library's jumps name its sections by these keys ("library_systems", "library_lifecycles", ...)."""
from datetime import datetime, timezone

import streamlit as st

from almanac import facts, snapshot as almanac_snapshot
from almanac.settings import DESIGN_LIFE_KIND, LAUNCH_KIND
from evidence import news_stories
from evidence.confidence import read_source_grades
from evidence.library_settings import (LIBRARY_COUNTS_FILE, LIBRARY_FIGURES_FILE, LIBRARY_MATCHING_FILE,
                                       LIFECYCLE_EVENTS_FILE)
from evidence.registry_settings import (REGISTRY_CATALOGUE_FILE, REGISTRY_DASHBOARD_SATELLITES_FILE,
                                        REGISTRY_SATELLITES_FILE, REGISTRY_SIGNAL_IDS_FILE)
from evidence.registry_tables import read_table
from ui import library, reveal, shelf, surfaces
from ui.components import lifecycle
from ui.shelf_settings import STORIES_SHOWN


@st.cache_data(show_spinner=False)
def load():
    """(counts, figures, matched, lifecycle rows, satellites, signal IDs, catalogue, tracked): the tables both shelves read."""
    return [read_table(name) for name in (LIBRARY_COUNTS_FILE, LIBRARY_FIGURES_FILE, LIBRARY_MATCHING_FILE, LIFECYCLE_EVENTS_FILE,
                                          REGISTRY_SATELLITES_FILE, REGISTRY_SIGNAL_IDS_FILE, REGISTRY_CATALOGUE_FILE,
                                          REGISTRY_DASHBOARD_SATELLITES_FILE)]


@st.cache_data(show_spinner=False)
def _stories(items):
    """The news items grouped into stories, newest first: kept, since grouping compares every pair of items."""
    return sorted(news_stories.stories(list(items)),
                  key=lambda story: max(item.get("published_at") or item.get("fetched_at") or "" for item in story["items"]),
                  reverse=True)


def newest(news_file, news_problem, parts=frozenset()):
    """The stories, newest first; only those about one of `parts` when it is given (ui/systems.py parts)."""
    told = _stories(tuple(news_file.get("items", []))) if not news_problem else []
    if parts:
        told = [story for story in told if any(parts & set(item.get("constellations", [])) for item in story["items"])]
    return told


def stories(key, told, news_problem, scope=""):
    """The shelf of the newest stories, open; or why the stories cannot be read."""
    surfaces.show(shelf.shelf_sign("stories"))
    if news_problem:
        surfaces.show(surfaces.notice(f"The stories cannot be read right now: {news_problem}.", "warn", inline=True))
        return

    def draw():
        # container keys as ui/shelf.py's styles name them: one page never draws two shelves of stories
        with st.container(key="shelfbody_stories"), st.container(key="shelf_stories"):
            for n, story in enumerate(told[:STORIES_SHOWN]):
                with st.container(key=f"item_story_{n}"):
                    st.html(shelf.story_html(story))

    shown = min(len(told), STORIES_SHOWN)
    reveal.section(f"{key}_stories", "Newest stories",
                   f"newest {shown} of {len(told)} stories{scope} · {shelf.job_words(('archive.yml', 'news'))}",
                   draw, open=True)


def lives(key, tables, lifecycle_constellation=None):
    """Satellites and their lives: four questions each answered by a picture, and every satellite's lifecycle."""
    counts, figures, matched, lifecycle_rows, satellites, signal_ids, catalogue, tracked = tables
    registry = {"satellites": satellites, "signal_ids": signal_ids, "catalogue": catalogue, "tracked": tracked}
    held = almanac_snapshot.read_for_page()["snapshot"]
    registry |= {"launches": facts.held(LAUNCH_KIND, held), "lives": facts.held(DESIGN_LIFE_KIND, held)}
    grades = {row["source_id"]: row["reliability"] for row in read_source_grades()}
    surfaces.show(shelf.shelf_sign("satellites"))
    reveal.section(f"{key}_systems", "Who maintains their constellation best?", library.upkeep_answer(counts),
                   library.upkeep(counts), group=f"{key}_lives")
    reveal.section(f"{key}_experience", "Who has done this longest, and how well?", library.experience_answer(counts),
                   library.experience(counts), group=f"{key}_lives")
    detailed = sorted({row["satellite"] for row in lifecycle_rows})
    reveal.section(f"{key}_lifecycles", "Lifecycles", "every satellite in the IGS satellite metadata file, from launch "
                   f"to end of service · {' · '.join(detailed)} step by step",
                   lambda: lifecycle.lifecycle_frame(lifecycle_rows, datetime.now(timezone.utc), registry, lifecycle_constellation), group=f"{key}_lives",
                   lazy=True)   # a large frame: drawn only while open
    reveal.section(f"{key}_generations", "Did one design generation keep failing?", library.generations_answer(counts),
                   library.generations(counts), group=f"{key}_lives")
    reveal.section(f"{key}_money", "What do public sources say each constellation cost?", library.costs_answer(figures),
                   library.costs(figures, grades), group=f"{key}_lives")
    surfaces.show(surfaces.notice(library.matching(matched), "idle"))
    lag = library.registry_lag_note(matched, satellites)
    if lag:
        surfaces.show(surfaces.notice(lag, "warn"))
