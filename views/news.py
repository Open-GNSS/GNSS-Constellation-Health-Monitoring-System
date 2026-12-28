"""News by constellation, from the latest-news file."""
from datetime import datetime, timezone
from html import escape

import streamlit as st
import streamlit.components.v1 as components

from ui import news, reveal, shell, surfaces, tooltip

st.html(f"<style>{news.CSS}</style>")
data, problem = news.load_news()
if problem:
    surfaces.show(surfaces.notice(f"No news to show just now: {problem}. The rest of the dashboard works as usual; "
                                  f"we collect news every {news.NEWS_CYCLE_HOURS} hours.", "warn", inline=True))
else:
    now = datetime.now(timezone.utc)
    scope = st.session_state.get("scope", shell.CONSTELLATIONS[0])
    zone = shell.viewer_zone()
    as_of = news.as_of_line(data.get("generated_at", ""), now, zone)
    surfaces.show(as_of)
    surfaces.notice(news.x_closed_words(), "idle")   # to the notices inbox, as the other news notices
    if data.get("invalid_items", 0):
        surfaces.show(surfaces.notice(
            f'{data["invalid_items"]} news items could not be read and are not shown', "idle"))

    def keep(key, default):
        """A single-choice filter always keeps one choice: clicking the chosen pill puts it back."""
        if st.session_state[key] is None:
            st.session_state[key] = st.session_state.get(f"_{key}_was", default)
        st.session_state[f"_{key}_was"] = st.session_state[key]

    impacts = list(news.NEWS_IMPACTS)
    seen_at = news.cookie_seen()
    system = shell.systems.system_of(scope)
    held = [item for item in data["items"] if system in item["constellations"]]
    ranges = news.date_ranges(held, now)
    # What the reader chose is kept as it was chosen: a constellation whose news stops sooner shows its nearest range.
    st.session_state["news_date"] = news.nearest_range(st.session_state.get("_news_date_was", "90 days"), ranges)
    st.session_state.setdefault("news_show", st.session_state.get("_news_show_was", "all"))
    # One band: each filter's heading on the same line as its choices, the groups side by side (ui/news.py CSS).
    with st.container(key="news_filters"):
        news.screen_reader_heading("Impact")
        picked_impacts = st.pills("Impact", impacts, default=impacts, selection_mode="multi", key="news_impact",
                                  format_func=news.IMPACT_LABELS.get)
        news.screen_reader_heading("Source grade")
        standings = st.pills("Source grade", news.GRADE_STANDINGS, default=news.GRADE_STANDINGS,
                             selection_mode="multi", key="news_grade", format_func=str.capitalize)
        news.screen_reader_heading("Published within")
        window = st.pills("Published within", ranges, selection_mode="single", key="news_date",
                          on_change=keep, args=("news_date", "90 days"))
        news.screen_reader_heading("Show")
        show = st.pills("Show", news.SHOW_FILTERS, selection_mode="single", key="news_show", format_func=str.capitalize,
                        on_change=keep, args=("news_show", "all"))
    only_new = show == "new only"

    impact_filter, grade_filter = set(picked_impacts or []), set(standings or [])
    if not impact_filter:
        surfaces.show(surfaces.notice("Choose at least one impact", "idle", inline=True))
    if not grade_filter:
        surfaces.show(surfaces.notice("Choose at least one grade", "idle", inline=True))
    window = window or st.session_state.get("_news_date_was", ranges[-1])
    shown = news.filter_items(data["items"], system, set(impacts), grade_filter, window, only_new, seen_at, now)
    # Grouped before the impact filter, so no impact's count moves when another is switched off.
    told = [story for story in news.told(shown) if story["impact"] in impact_filter]
    filtered = [item for item in shown if item["_impact"] in impact_filter]
    new_count = sum(1 for item in filtered if item["_new"])
    new_words = tooltip.tip_html(f'<span class="num">{new_count}</span> new', escape(news.seen_note(seen_at)))
    told_all = len(told)
    cut = news.cut_words(held, window, now, zone)
    surfaces.show(f'<p class="news-topline"><span class="num">{len(filtered)}</span> news item{"" if len(filtered) == 1 else "s"} in '
                  f'<span class="num">{told_all}</span> {"story" if told_all == 1 else "stories"} for {escape(system)} · '
                  f'{f"{cut} · " if cut else ""}'
                  f'{new_words}</p>')
    surfaces.show(news.impact_tiles_html(told))

    opened = False
    for impact in impacts:
        rows = [item for item in filtered if item["_impact"] == impact]
        if not rows:
            continue
        new_rows = sum(1 for item in rows if item["_new"])
        stories = [story for story in told if story["impact"] == impact]
        reveal.section(f"news_{scope}_{impact}", news.IMPACT_LABELS[impact],
                       f"{len(stories)} {'story' if len(stories) == 1 else 'stories'} from {reveal.count(len(rows), 'item')}"
                       f" · {new_rows} new",
                       news.impact_body_html(rows, data.get("sources", {}), zone, stories), open=not opened)
        opened = True
    ledger = news.ledger(data["items"])
    quoted = [row for row in ledger if row["stories"]]
    reveal.section("news_agencies", "State news agencies",
                   f"{len(quoted)} of {len(ledger)} quoted in the news file · every constellation",
                   news.ledger_html(ledger))
    reveal.footer("news_rules", f"How items are sorted: {'AI reading, ' if news.READER_ON else ''}our keyword rules, stories, and grade standing",
                  news.sorting_rules_html())

    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    components.html(
        f"<script>document.cookie = \"gnss_news_seen={stamp}; path=/; max-age=31536000; SameSite=Lax\";</script>",
        height=0,
        width=0,
    )
