"""Live pipeline: what is running now, what happens next, and proof links for each stage."""
from html import escape

import streamlit as st
from streamlit.components.v1 import html as component_html

from console import common, pages
from evidence import pipeline
from evidence.console_settings import (ARCHIVE_ALL_LOG, JOBS, PIPELINE_FEED_EVENTS, PIPELINE_LOOK_AHEAD_HOURS,
                                       PIPELINE_READ_EVERY_SECONDS)
from evidence.pipeline_words import PLAIN_STATES, STAGES
from ui import console
from ui.components.live_pipeline import (
    _CHAIN,
    _COLLECT,
    live_pipeline_html,
    overview_frame_height,
    panel_frame_height,
    payload as pipeline_payload,
)

PAGE = pages.PIPELINE
# The run-log names of the stages the overview draws (archive groups and the registry job), to their stage keys.
_EVENT_STAGE_KEY = {job.log_name: job.key for job in JOBS if job.log_name and job.key in (*_COLLECT, *_CHAIN)}
_EVENT_STAGE_KEY[ARCHIVE_ALL_LOG] = "archive"


def _proof_link_words(event):
    return (event.get("link_words") or "").strip()


def _plain_state(words):
    return PLAIN_STATES.get(words, words)


def _plain_name(stage):
    return STAGES.get(stage.get("key"), {}).get("plain_name", stage["name"])


def _stage_cell(stage):
    plain, technical = _plain_name(stage), stage["name"]
    if plain == technical:
        return escape(plain)
    return (f'<div title="{escape(technical, quote=True)}"><b>{escape(plain)}</b>'
            f'<div class="muted">{escape(technical)}</div></div>')


def _stage_what(stage):
    return STAGES.get(stage.get("key"), {}).get("what_happens", [stage["what"]])[0]


def _event_stage_key(words):
    lowered = words.lower()
    for prefix, key in _EVENT_STAGE_KEY.items():
        if lowered.startswith(prefix):
            return key
    if lowered.startswith("tests on main"):
        return "dashboard"
    if lowered.startswith("pull request #") and " merged" in lowered:
        return "merged_main"
    if lowered.startswith("pull request #") and " decided " in lowered:
        return "decision_made"
    if lowered.startswith("pull request #") and " opened" in lowered:
        return "decision_waiting"
    return None


def _event_words(event, stage_by_key):
    key = _event_stage_key(event["words"])
    if key is None or key not in STAGES:
        return escape(event["words"])
    technical = stage_by_key.get(key, {}).get("name", "technical stage")
    plain = STAGES[key]["plain_name"]
    return (f'<div title="{escape(technical, quote=True)}"><b>{escape(plain)}</b>'
            f'<div class="muted">{escape(event["words"])}</div></div>')


def _snapshot():
    seen = common.read_page(PAGE.path)
    now = common.now()
    stages = pipeline.stages(seen["workflows"], seen["runs"], seen["log"], seen["decision_prs"], now,
                             seen.get("archive_commits", {}))
    upcoming = pipeline.what_next(stages, now, hours=PIPELINE_LOOK_AHEAD_HOURS)
    running = [stage for stage in stages if stage["state"] == "running now"]
    feed = pipeline.proof_feed(seen["runs"], seen["log"], seen["decision_prs"], limit=PIPELINE_FEED_EVENTS)
    stage_by_key = {stage["key"]: stage for stage in stages}
    next_key, next_at = ((upcoming[0]["key"], upcoming[0]["at"]) if upcoming else (None, None))
    return seen, stages, upcoming, running, feed, stage_by_key, next_key, next_at


@st.fragment(run_every=PIPELINE_READ_EVERY_SECONDS)
def _live_status_fragment():
    seen, stages, upcoming, running, feed, stage_by_key, _, _ = _snapshot()
    st.caption(f"Read from GitHub {seen['read_at']:%H:%M} UTC")

    left, right = st.columns(2)
    with left:
        st.html(console.section("Running now", console.list_view(
            ["Stage", "State", "Started"],
            [[_stage_cell(stage), console.status(console.PIPELINE_STATE_TONES[stage["state"]], _plain_state(stage["state"])),
              escape(console.when(stage.get("running_start") or (stage["last"] or {}).get("start")))] for stage in running], numeric=())
            if running else console.notice("No stage is running now.", "info"), flush=bool(running)))
    with right:
        st.html(console.section("Next up", console.list_view(
            ["Stage", "When (UTC)", "What it does"],
            [[_stage_cell(next(stage for stage in stages if stage["key"] == item["key"])),
              escape(console.when(item["at"])),
              escape(_stage_what(next(stage for stage in stages if stage["key"] == item["key"])))]
             for item in upcoming], numeric=())
            if upcoming else console.notice(f"No scheduled runs in the next {PIPELINE_LOOK_AHEAD_HOURS} hours.", "info"),
            right="soonest first", flush=bool(upcoming)))

    st.html(console.section("Proof of work", console.list_view(
        ["Time (UTC)", "Event", "Link"],
        [[escape(console.when(event["time"])), _event_words(event, stage_by_key),
          common.link(event.get("link"), _proof_link_words(event))]
         for event in feed], numeric=()) if feed else console.notice("No proof events yet.", "info"),
        right=f"newest {PIPELINE_FEED_EVENTS}", flush=bool(feed)))


def live_page():
    body, actions = common.layout(
        PAGE.path,
        "The pipeline from archive runs to approvals and dashboard, with what is running now, what happens next, and proof links.",
    )
    seen, stages, _, _, _, _, next_key, next_at = _snapshot()
    component_data = pipeline_payload(stages, next_key, next_at)

    with body:
        for problem in seen["problems"]:
            st.html(console.notice(problem, "warn"))
        tokens = console.token_css(st.session_state.get(common.CONSOLE_SCHEME_KEY, common.CONSOLE_SCHEME_DEFAULT))
        component_html(
            live_pipeline_html(tokens, console.FONT, component_data, mode="overview"),
            height=overview_frame_height(),
            scrolling=False,
        )
        component_html(
            live_pipeline_html(tokens, console.FONT, component_data, mode="panel"),
            height=panel_frame_height(component_data),
            scrolling=False,
        )
        _live_status_fragment()
    with actions:
        common.refresh_action()
        st.html('<p class="c-actions-sub">Go to</p>')
        pages.page_link(pages.JOBS.path)
        pages.page_link(pages.APPROVALS.path)


live_page()
