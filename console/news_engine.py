"""News engine: which model reads the news, how well, how fast and for how much, and the items a person should look at.

Read from the news engine's own record in the Almanac (evidence/news_engine.py). A correction is written there as a person's
reading: it outranks the model's from the next news run on, and the model's answer stays, so the two can be compared.
"""
from html import escape

import streamlit as st

from almanac import client
from console import common, pages
from evidence import news_engine, news_reader
from evidence import news_reader_settings as rs
from evidence.news_settings import IMPACT_LABELS, SYSTEM_WORDS
from evidence.registry_tables import page_name
from ui import console, news

PAGE = pages.NEWS_ENGINE
SPANS = {"7 days": 7, "30 days": 30, "All": None}
SHOWN = 40   # items to look at, listed at once; the form below the list offers every one
WEEKS = 12   # lines in the week by week table
NAMES = {**IMPACT_LABELS, rs.NOT_NAVIGATION: "Not about satellite navigation"}
CONSTELLATIONS = sorted(rs.ANSWERED_CONSTELLATIONS, key=lambda name: name == "none")   # "none" last

rows, trouble = common.news_record()
now = common.now()
body, actions = common.layout(PAGE.path, "Which model reads the news, how well, how fast and for how much. Times in UTC.")


def money(dollars):
    return "–" if dollars is None else f"${dollars:.4f}"


def share(count, of):
    return f"{count} of {of} ({count / of:.0%})" if of else "none yet"


@st.cache_data(ttl=news_engine.READ_EVERY_SECONDS, show_spinner=False)
def titles():
    """{address: headline} of the items on the News page; the record holds addresses only."""
    data, _ = news.load_news()
    return {item.get("address", ""): item.get("title", "") for item in (data or {}).get("items", [])}


def headline(row):
    """Its headline, or its address when it is not on the News page: both ends of a long one, as the end tells notices apart."""
    address = row["item_address"].removeprefix("https://")
    return titles().get(row["item_address"]) or (address if len(address) <= 80 else f"{address[:38]}…{address[-38:]}")


def answer(row):
    return f"{', '.join(news_reader.listed_under(row))} · {row['kind']} · {NAMES[row['news_group']]}"


with body:
    if said := st.session_state.pop("news_engine_saved", None):
        st.html(console.notice(said[1], said[0]))
    if trouble:
        st.html(console.notice(trouble, "warn"))
    if rows:
        days = SPANS[st.segmented_control("Span", list(SPANS), default="30 days", key="news_engine_span", label_visibility="collapsed") or "30 days"]
        models = news_engine.performance(news_engine.since(rows, days, now), rows)
        waiting = news_engine.to_look_at(rows)
        held = sum(row["outcome"] == "held" for row in waiting)
        today = news_engine.limits(rows, now)
        if models:
            newest = models[0]
            st.html(console.hero(newest["model"], f"reads the news; last on {console.when(newest['last'])}", "info"))
            st.html(console.tiles([
                console.tile("info", "Items read", "", str(newest["answered"]), "in this span, by this model and prompt",
                             console.stack([(newest["passed"], "s-2", "passed our checks"), (newest["turned down"], "s-1", "turned down: keyword rules"),
                                            (newest["held"], "s-3", "held for a person"), (newest["failed"], "g-none", "no answer")], "Outcomes")),
                console.tile("warn" if newest["wrong"] else "ok", "Marked wrong", "", share(newest["wrong"], newest["checked"]),
                             "of the answers a person has checked"),
                console.tile("info", "Cost", "", money(newest["cost"]), f"{money(newest['per_100'])} for each 100 items"),
                console.tile("info", "Time for one item", "", f"{newest['usual_ms'] / 1000:.1f} s", f"usual; the slowest {newest['slowest_ms'] / 1000:.1f} s")], columns=2))
        st.html(console.section("Today's limits", console.list_view(
            ["What", "Today", "Limit", ""], [[escape(what), escape(figure), escape(limit), console.status(tone, words)]
                                             for what, figure, limit, tone, words in today]), right="set in evidence/news_reader_settings.py", flush=True))
        st.html(console.section("Each model and prompt", console.list_view(
            ["Model", "Prompt", "Read", "Passed", "Marked wrong", "No answer", "Time: usual, slowest", "Cost: all, 100 items", "Last"],
            [[escape(one["model"]), escape(one["version"]), str(one["answered"]), share(one["passed"], one["answered"]), share(one["wrong"], one["checked"]),
              str(one["failed"]), f"{one['usual_ms'] / 1000:.1f} s, {one['slowest_ms'] / 1000:.1f} s", f"{money(one['cost'])}, {money(one['per_100'])}",
              escape(console.when(one["last"]))] for one in models],
            numeric=("Read", "No answer")) if models else console.notice("Nothing was read in this span.", "info"),
            flush=bool(models)))
        if weeks := news_engine.weekly(rows)[:WEEKS]:
            st.html(console.section("Week by week", console.list_view(
                ["Week from", "Model", "Prompt", "Read", "Turned down", "Marked wrong", "Usual time", "Cost", "100 items"],
                [[f"{monday:%d %b %Y}", escape(one["model"]), escape(one["version"]), str(one["answered"]), share(one["turned down"], one["answered"]),
                  share(one["wrong"], one["checked"]), f"{one['usual_ms'] / 1000:.1f} s", money(one["cost"]), money(one["per_100"])] for monday, one in weeks],
                numeric=("Read", "Cost", "100 items")), right="Monday to Sunday, UTC, whatever the span above", flush=True))
        st.html(console.section("Items to look at", console.list_view(
            ["Item", "The model said", "Our keyword rules say"],
            [[common.link(row["item_address"], headline(row)), escape(answer(row)),
              console.status("warn", "held off the page") + f"<br>{escape(row['why'])}" if row["outcome"] == "held" else escape(row["why"])] for row in waiting[:SHOWN]])
            if waiting else console.notice("None: no item is held, and the model and our keyword rules agree on every other.", "info"),
            right=f"{held} held; {len(waiting) - held} where the model and our keyword rules differ" + (f"; the newest {SHOWN} shown" if len(waiting) > SHOWN else ""),
            flush=bool(waiting)))
        if waiting:
            with st.expander("Read one yourself", expanded=False):
                picks = {row["id"]: row for row in waiting}
                # The reading's number keeps every label different: Streamlit takes the last of two options with one label.
                row = picks[st.selectbox("Item", list(picks), format_func=lambda n: f"{headline(picks[n])} · reading {n}", key="news_engine_item")]
                at = row["id"]   # a new item starts from the model's answer
                constellation = st.selectbox("Constellation it is mainly about", CONSTELLATIONS, index=CONSTELLATIONS.index(row["constellation"]), key=f"news_engine_c_{at}")
                others = [name for name in SYSTEM_WORDS if name != constellation.partition("-")[0]]
                also = st.multiselect("Also listed under", others, default=[name for name in others if page_name(name) in news_reader.listed_under(row)[1:]],
                                      disabled=constellation == "none", key=f"news_engine_also_{at}_{constellation}")
                kind = st.selectbox("Kind", rs.KINDS, index=rs.KINDS.index(row["kind"]), key=f"news_engine_k_{at}")
                group = st.selectbox("Group on the News page", rs.GROUPS, format_func=NAMES.get, disabled=constellation == "none",
                                     index=rs.GROUPS.index(row["news_group"]) if row["news_group"] in rs.GROUPS else 0, key=f"news_engine_g_{at}")
                st.caption("“none” takes the item off the News page. Your answer replaces the model's from the next news run, within three hours.")
                # The click names the item that was on screen: if it has left the list since, the box above has gone back to its first item.
                if st.button("Save my reading", key="news_engine_save", type="primary", on_click=st.session_state.__setitem__, args=("news_engine_clicked", at)):
                    if st.session_state["news_engine_clicked"] != at:
                        st.session_state["news_engine_saved"] = ("bad", "Nothing was saved: the list has changed since you picked the item. Pick it again.")
                        st.rerun()
                    who = st.user.get("name") or st.user.get("email")
                    try:
                        news_engine.save(news_engine.person_reading(row, constellation, kind, group, who, now, also), common.news_token())
                        common.news_rows.clear()
                        st.session_state["news_engine_saved"] = ("ok", "Saved.")
                    except (client.AlmanacRefused, client.AlmanacUnavailable):
                        st.session_state["news_engine_saved"] = ("bad", "The Almanac did not confirm it. Press Refresh: if the item is still listed, save it again.")
                    st.rerun()
    elif not trouble:
        st.html(console.notice("The record is empty: nothing has been read yet.", "info"))

with actions:
    if st.button("Refresh", key="news_engine_refresh", icon=":material/refresh:", help="Read the record again from the Almanac"):
        common.news_rows.clear()
        st.rerun()
    st.html('<p class="c-actions-sub">Go to</p>')
    pages.page_link(pages.COSTS.path)
    st.caption(f"Price read on {rs.PRICE_READ_ON}: \\${rs.PRICE_PER_MILLION['in']:.2f} in and \\${rs.PRICE_PER_MILLION['out']:.2f} out for a million tokens at peak hours, half at others.")
