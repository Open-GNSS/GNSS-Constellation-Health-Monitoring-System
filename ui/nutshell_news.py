"""Overview's News card: the constellation's stories of the last 90 days, a dot each, in a row by what it changes.

The stories are the News page's own: the latest-news file (ui/news.py load_news), its filter (filter_items), grouped
into stories (evidence/news_stories.py stories), its days the reader's own. The file keeps a constellation's newest items
only: when they do not reach back 90 days, the card says how far back they do and its picture starts there. A story's row comes from placed(), the one call that decides it: today
the word rules (impact()), later a model (planned pull request), without changing the card.
"""
from datetime import datetime, timedelta
from html import escape

from evidence import news_stories
from evidence.news_settings import IMPACT_CHECK_ORDER, IMPACT_OF_AN_ID, NEWS_ITEMS_PER_SYSTEM
from ui import news, nutshell, palette, shell, systems, tooltip
from ui import nutshell_settings as ns

ROWS = [row for row, *_ in ns.NEWS_ROWS]
# "fits two rows: the higher wins" is said only when it is true: when the rules check the rows from the top down.
HIGHER_WINS = tuple(IMPACT_CHECK_ORDER) == tuple(ROWS[:len(IMPACT_CHECK_ORDER)])
X0 = 34 if HIGHER_WINS else 12  # the time axis, in viewBox units: its start (after the arrow, when drawn; else a dot's room)...
X1 = 392                        # ...to today
ROW_Y, ROW_STEP = 34, 38     # the top row's line, and the step to the next


def placed(story):
    """(row, [the words that placed it]) for one story: the one place a story's row is decided. Today the word rules
    (evidence/news_stories.py impact()) on each of its reports, which also grouped it; a model replaces them later."""
    said = {}
    for item in story["items"]:
        word = news_stories.impact(item)[1]
        if word:
            said.setdefault(word.casefold(), word)
    return story["impact"], list(said.values())


def dots(items, system, now):
    """One dict per story about `system` in the last NEWS_DAYS days, newest first: row, headline, date (its first
    report), outlets (how many said it), best source grade, the words that placed it."""
    shown = news.filter_items(items, system, set(news.NEWS_IMPACTS), set(news.GRADE_STANDINGS),
                              f"{ns.NEWS_DAYS} days", False, None, now)
    found = []
    for story in news.told(shown):
        row, words = placed(story)
        reports = story["items"]   # best grade first (evidence/news_stories.py)
        found.append({"row": row, "headline": story["headline"], "date": min(item["_published"] for item in reports),
                      "outlets": len({item.get("outlet") or item.get("source_id", "") for item in reports}),
                      "grade": reports[0].get("grade", ""), "words": words})
    return sorted(found, key=lambda dot: dot["date"], reverse=True)


def _day(moment):
    return f"{moment.day} {moment:%b}"


def _x(moment, now, since=None):
    """Where a moment stands on the axis, from `since` (NEWS_DAYS ago when None) to now, where one dated ahead stands."""
    span = now - since if since else timedelta(days=ns.NEWS_DAYS)
    return X1 - (X1 - X0) * (now - min(moment, now)) / max(span, timedelta(hours=1))   # an hour at least: never a division by 0


def _radius(outlets):
    return min(3 + 1.6 * outlets, 11)


def _facts(dot):
    grade = {"": ns.NEWS_UNGRADED, "F": ns.NEWS_TOO_LITTLE}.get(dot["grade"], f"best source grade {dot['grade']}")
    return f"{_day(dot['date'])} · {dot['outlets']} outlet{'s' if dot['outlets'] != 1 else ''} · {grade}"


def _tip(dot):
    placed_by = (ns.NEWS_PLACED.format(words=", ".join(f"“{word}”" for word in dot["words"])) if dot["words"]
                 else ns.NEWS_UNPLACED)
    return f'<b>{escape(dot["headline"])}</b><br><span>{escape(_facts(dot))}</span><br><span>{escape(placed_by)}</span>'


def picture(found, name, now, since=None, back_to=""):
    """The rows, from `since` (NEWS_DAYS ago when None) up to a Today line, a dot per story; each dot a mark that opens
    its story. back_to: the day of `since`, in words."""
    el = nutshell.el
    body, marks = [], []
    month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    while (x := _x(month, now, since)) >= X0:
        body.append(el("line", {"x1": x, "x2": x, "y1": 14, "y2": 160, "stroke": palette.TRACK, "stroke_dasharray": "2 4"}))
        if x + 26 < X1:   # leave the Today line's end clear
            body.append(el("text", {"x": x + 3, "y": 174, "fill": palette.MUTED, "font_size": 10}, f"{month:%b}"))
        month = (month - timedelta(days=1)).replace(day=1)
    body.append(el("line", {"x1": X1, "x2": X1, "y1": 10, "y2": 164, "stroke": palette.ACCENT, "stroke_width": 2.5}))
    body.append(el("text", {"x": X1, "y": 190, "fill": palette.ACCENT, "font_size": 10.5, "font_weight": 600,
                            "text_anchor": "end"}, ns.NEWS_TODAY.format(date=_day(now))))
    if since:
        body.append(el("text", {"x": X0, "y": 190, "fill": palette.MUTED, "font_size": 10},
                       ns.NEWS_FROM.format(date=_day(since.astimezone(now.tzinfo)))))
    if HIGHER_WINS:
        body.append(el("line", {"x1": 10, "x2": 10, "y1": 156, "y2": 22, "stroke": palette.MUTED, "stroke_width": 1.5}))
        body.append(el("path", {"d": "M5 26 L10 16 L15 26 z", "fill": palette.MUTED}))
        body.append(el("text", {"transform": f"translate(24 {ROW_Y + 1.5 * ROW_STEP}) rotate(-90)", "fill": palette.MUTED,
                                "font_size": 9, "text_anchor": "middle"}, ns.NEWS_AXIS))
    for i, (row, label, _, tone) in enumerate(ns.NEWS_ROWS):
        y, colour = ROW_Y + i * ROW_STEP, getattr(palette, tone.upper())
        body.append(el("text", {"x": X0, "y": y - 12, "fill": colour, "font_size": 10.5, "font_weight": 600}, label))
        body.append(el("line", {"x1": X0, "x2": X1, "y1": y, "y2": y, "stroke": palette.TRACK}))
        for dot in sorted((d for d in found if d["row"] == row), key=lambda d: -d["outlets"]):   # small dots on top
            x = _x(dot["date"], now, since)
            body.append(el("circle", {"cx": f"{x:.1f}", "cy": y, "r": f"{_radius(dot['outlets']):.1f}", "fill": colour,
                                      "fill_opacity": 0.85}))
            trigger = f'<span class="nut-news-dot" role="img" aria-label="{escape(dot["headline"], quote=True)}"></span>'
            marks.append((x, y, tooltip.tip_html(trigger, _tip(dot), key=f"nut_news_{row}_{dot['date']:%Y%m%d%H%M}")))
    span = ns.NEWS_SPAN_CUT.format(date=back_to) if back_to else ns.NEWS_SPAN.format(days=ns.NEWS_DAYS)
    return nutshell.svg("0 0 400 196", body, ns.NEWS_PICTURE.format(name=name, span=span), marks)


def title(found, name, back_to=""):
    """The finding: how many stories are sorted under signals or service, in NEWS_DAYS or, when the file stops short of
    that, back to the day it starts."""
    period = ns.NEWS_PERIOD_CUT.format(date=back_to) if back_to else ns.NEWS_PERIOD.format(days=ns.NEWS_DAYS)
    n = sum(1 for dot in found if dot["row"] == ROWS[0])
    words = ns.NEWS_NUMBER_WORDS[n] if n < len(ns.NEWS_NUMBER_WORDS) else str(n)
    return ns.NEWS_TITLE[1 if n == 1 else "other"].format(n=words, period=period, name=name)


def method_words():
    """How a story gets its row, with the rows' own labels in the order the rules check them."""
    label = {row: words for row, words, *_ in ns.NEWS_ROWS}
    first, second, third = (label[row] for row in IMPACT_CHECK_ORDER)
    return ns.NEWS_METHOD.format(first=first, second=second, third=third, of_an_id=label[IMPACT_OF_AN_ID], rest=label["background"])


def card(name, result, params, rank):
    """The News card's html, or None when the news file cannot be read or the constellation has no story in NEWS_DAYS."""
    data, problem = news.load_news()
    if problem:
        return None
    system = systems.system_of(name)   # news is filed by constellation: BeiDou-3 MEO reads BeiDou-3's
    now = datetime.now(shell.viewer_zone())
    found = [{**dot, "date": dot["date"].astimezone(now.tzinfo)} for dot in dots(data["items"], system, now)]
    if not found:
        return None
    since = news.cut_at([item for item in data["items"] if system in item["constellations"]], f"{ns.NEWS_DAYS} days", now)
    date = news.day_words(since, now.tzinfo) if since else ""
    unit = ns.NEWS_COUNT_UNIT + (ns.NEWS_COUNT_CUT.format(n=NEWS_ITEMS_PER_SYSTEM) if since else "")
    service = [dot for dot in found if dot["row"] == ROWS[0]]
    count = (f'<div class="nut-hl"><span class="nut-num {"bad" if service else "ok"}">{len(service)}</span>'
             f'<span class="nut-unit">{"story" if len(service) == 1 else "stories"} {escape(unit)}</span></div>')
    newest = (f'<div class="nut-news-say"><b>{escape(ns.NEWS_NEWEST)}</b> {escape(service[0]["headline"])} · '
              f'{escape(_facts(service[0]))}{nutshell.q("grade")}</div>') if service else ""
    key = "".join(f'<div><b class="{tone}">{escape(label)}</b><span>{what.format(name=escape(system))}</span></div>'
                  for _, label, what, tone in ns.NEWS_ROWS)
    why = f'{count}{newest}<div>{ns.NEWS_KEY_LEAD}</div><div class="nut-news-key">{key}</div>'
    return nutshell.card(rank, title(found, system, date), "News", picture(found, system, now, since, date), why,
                         nutshell.method([escape(method_words())]))
