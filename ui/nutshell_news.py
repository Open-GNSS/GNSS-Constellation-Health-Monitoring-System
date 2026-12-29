"""Overview's News card: how much of the news about a constellation's signals is jamming and spoofing, a square a story,
and the three stories most reported.

The stories are the News page's own: the latest-news file (ui/news.py load_news), its filter (filter_items), grouped
into stories (evidence/news_stories.py stories), its days the reader's own. The file keeps a constellation's newest items
only: when they do not reach back 90 days, the card says how far back they do and counts from there. What a story changes comes from placed(), the one call that decides it: impact(),
which gives AI's answer or our keyword rules'.
"""
import re
from datetime import datetime
from html import escape

from evidence import news_stories
from evidence.news_settings import IMPACT_CHECK_ORDER, IMPACT_OF_AN_ID, NEWS_ITEMS_PER_SYSTEM
from ui import news, nutshell, shell, systems, tooltip
from ui import nutshell_settings as ns

SERVICE = ns.NEWS_ROWS[0][0]   # the impact the card counts
_JAMMING = re.compile(ns.NEWS_JAMMING, re.I)


def placed(story):
    """(row, [the words that placed it]) for one story: the one place a story's row is decided. It is
    evidence/news_stories.py impact() on each of its reports, which also grouped it."""
    said = {}
    for item in story["items"]:
        word = news_stories.impact(item)[1]
        if word:
            said.setdefault(word.casefold(), word)
    return story["impact"], list(said.values())


def told(items, system, now):
    """One dict per story about `system` in the last NEWS_DAYS days, newest first: row, headline, date (its first
    report), outlets (how many said it), best source grade, the words that placed it, whether it is about jamming or
    spoofing, and its best source's link."""
    shown = news.filter_items(items, system, set(news.NEWS_IMPACTS), set(news.GRADE_STANDINGS),
                              f"{ns.NEWS_DAYS} days", False, None, now)
    found = []
    for story in news.told(shown):
        row, words = placed(story)
        reports = story["items"]   # best grade first (evidence/news_stories.py)
        found.append({"row": row, "headline": story["headline"], "date": min(item["_published"] for item in reports),
                      "outlets": len({item.get("outlet") or item.get("source_id", "") for item in reports}),
                      "grade": reports[0].get("grade", ""), "words": words, "outlet": reports[0].get("outlet") or reports[0]["source_id"],
                      "jamming": any(_JAMMING.search(item["title"]) for item in reports),
                      "link": news._safe_link(reports[0]["address"])})
    return sorted(found, key=lambda story: story["date"], reverse=True)


def _day(moment):
    return f"{moment.day} {moment:%b}"


def _facts(story):
    grade = {"": ns.NEWS_UNGRADED, "F": ns.NEWS_TOO_LITTLE}.get(story["grade"], f"best source grade {story['grade']}")
    return f"{_day(story['date'])} · {story['outlets']} outlet{'s' if story['outlets'] != 1 else ''} · {grade}"


def _tip(story):
    placed_by = (ns.NEWS_PLACED.format(words=", ".join(f"“{word}”" for word in story["words"])) if story["words"]
                 else ns.NEWS_UNPLACED)
    return f'<b>{escape(story["headline"])}</b><br><span>{escape(_facts(story))}</span><br><span>{escape(placed_by)}</span>'


def squares(shown, key):
    """A square a story, jamming and spoofing first, each opening its story."""
    return '<div class="nut-squares">' + "".join(tooltip.tip_html(
        f'<i class="sg-sq {"bad" if story["jamming"] else "idle"}" role="img" aria-label="{escape(story["headline"], quote=True)}"></i>',
        _tip(story), key=f"nut_news_{key}_{i}") for i, story in enumerate(sorted(shown, key=lambda s: not s["jamming"]))) + "</div>"


def _same_news(one, other):
    """Whether two headlines tell the same news: enough longer words in common, or one large number (2,355 and "more
    than 2,300" flights)."""
    longer, large = ([set(re.findall(pattern, story["headline"].casefold())) for story in (one, other)]
                     for pattern in (r"\b[^\W\d]{4,}\b", r"\b\d{1,3}(?:,\d{3})+\b"))
    a, b = ([int(number.replace(",", "")) for number in found] for found in large)
    return len(longer[0] & longer[1]) >= ns.NEWS_ALIKE or any(abs(x - y) <= 0.05 * max(x, y) for x in a for y in b)


def lines(shown):
    """The stories most reported, the newest first among equals, without a second telling of the same news. A headline that
    is only a notice's number, or is not in English, comes after the others."""
    listed = []
    for story in sorted(shown, key=lambda s: (s["headline"].isupper() or any(c.isalpha() and ord(c) > 127 for c in s["headline"]),
                                              -s["outlets"])):
        if len(listed) < ns.NEWS_LINES and not any(_same_news(story, other) for other in listed):
            listed.append(story)
    return listed


def _line(story):
    outlets = f" and {story['outlets'] - 1} more" if story["outlets"] > 1 else ""
    head = escape(story["headline"])
    if story["link"]:
        head = f'<a class="tt-src" href="{escape(story["link"], quote=True)}" target="_blank" rel="noopener noreferrer">{head}</a>'
    return f'<li><span>{head}</span><small>{escape(story["outlet"] + outlets)} · {_day(story["date"])}</small></li>'


def period(back_to=""):
    return ns.NEWS_PERIOD_CUT.format(date=back_to) if back_to else ns.NEWS_PERIOD.format(days=ns.NEWS_DAYS)


def title(found, name, back_to=""):
    """The finding: whether the news about its signals is mostly jamming and spoofing, else how much of it there is, in
    NEWS_DAYS or, when the file stops short of that, back to the day it starts."""
    service = [story for story in found if story["row"] == SERVICE]
    n, jamming = len(service), sum(story["jamming"] for story in service)
    if 2 * jamming > n > 1:
        return ns.NEWS_TITLE_MOST.format(name=name)
    words = ns.NEWS_NUMBER_WORDS[n] if n < len(ns.NEWS_NUMBER_WORDS) else str(n)
    return (ns.NEWS_TITLE[1 if n == 1 else "other"].format(n=words, period=period(back_to), name=name)
            + (ns.NEWS_TITLE_NONE if n and not jamming else ""))


def method_words():
    """How a story gets its row, with the rows' own labels in the order the rules check them."""
    label = dict(ns.NEWS_ROWS)
    first, second, third = (label[row] for row in IMPACT_CHECK_ORDER)
    return ns.NEWS_METHOD.format(first=first, second=second, third=third, of_an_id=label[IMPACT_OF_AN_ID], rest=label["background"])


def card(name, result, params, rank):
    """The News card's html, or None when the news file cannot be read or the constellation has no story in NEWS_DAYS."""
    data, problem = news.load_news()
    if problem:
        return None
    system = systems.system_of(name)   # news is filed by constellation: BeiDou-3 MEO reads BeiDou-3's
    now = datetime.now(shell.viewer_zone())
    found = [{**story, "date": story["date"].astimezone(now.tzinfo)} for story in told(data["items"], system, now)]
    if not found:
        return None
    since = news.cut_at([item for item in data["items"] if system in item["constellations"]], f"{ns.NEWS_DAYS} days", now)
    back_to = news.day_words(since, now.tzinfo) if since else ""
    service = [story for story in found if story["row"] == SERVICE]
    jamming = sum(story["jamming"] for story in service)
    kind = "jamming" if jamming else "service" if service else "none"
    count = f"{jamming} of {len(service)}" if jamming else str(len(service))
    unit = ns.NEWS_COUNT[kind].format(period=period(back_to), n=len(found))
    if kind == "service":
        unit = unit.rstrip(",")   # the period may end in one, for words after it
        unit = ("story " if len(service) == 1 else "stories ") + unit
    elif kind == "none":
        unit = "stories " + unit
    states = [("bad", ns.NEWS_KEY["jamming"])] * bool(jamming) + [("idle", ns.NEWS_KEY["other" if service else "none"])] * (jamming < len(service or found))
    key = "".join(f'<li><i class="sg-sq {state}"></i>{escape(words)}</li>' for state, words in states)
    face = (f'<div class="nut-hl"><span class="nut-num{" bad" if jamming else ""}">{count}</span><span class="nut-unit">{escape(unit)}</span></div>'
            f'{squares(service or found, system)}<ul class="sg-key">{key}</ul>'
            + (f'<div class="nut-small">{escape(ns.NEWS_COUNT_CUT.format(n=NEWS_ITEMS_PER_SYSTEM))}</div>' if since else ""))
    why = f'<div class="nut-news-lines"><b>{ns.NEWS_LINES_LEAD}</b><ul>{"".join(map(_line, lines(service or found)))}</ul></div>'
    return nutshell.card(rank, title(found, system, back_to), "News", face, why,
                         nutshell.method([escape(ns.NEWS_METHOD_JAMMING), escape(method_words()) + nutshell.q("grade")]))
