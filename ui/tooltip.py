"""The one tooltip: a raised card that opens over a word, a heading or a pill, on every page.

It opens on hover (after a short delay), on keyboard focus, and on a tap (the tap focuses the trigger; a tap
elsewhere takes the focus away and closes it). The trigger points at the card with aria-describedby, so a screen
reader reads the card as the trigger's description. Placement is one rule, in ui/theme.css: under the trigger,
centred on it, slid along to stay inside the screen and flipped above it when there is no room below.

CARD_CSS is the card's look and its open and closed states. ui/theme.py puts it on every page and the two canvas
components (ui/components/master_map.html, orbit_view.html) put it in their own frames, so all three match:
their script adds the class "on" where the page uses hover and focus.

Text passed in is escaped; only parameters whose names end in _html are trusted to be markup already. Keep the
card's markup to spans when the tip sits inside a <p>: a <p>, <div> or <ul> there would end the paragraph early.

A source named in a card (SOURCE_LINKS in evidence/settings.py) becomes a link to it, dotted underlined and solid on
hover. The card stays open while the pointer is on it, so the link can be clicked.
"""
import hashlib
import re
import textwrap
from html import escape

from evidence.settings import SOURCE_LINKS
from ui import dates, icons, palette, type_scale

# A legend swatch may only be a hex colour or one of the theme variables, nothing that could carry other CSS.
_SWATCH = re.compile(r"#[0-9a-fA-F]{3,8}|var\(--[a-z-]+\)")
# A source's name as a whole word (longest names first); a hyphen or letter beside it makes it part of another word.
_SOURCE_NAME = re.compile(r"(?<![\w-])(" + "|".join(re.escape(name) for name in sorted(SOURCE_LINKS, key=len, reverse=True)) + r")(?![\w-])")
_TAG = re.compile(r"(<[^>]*>)")

CARD_CSS = """
.tt-card { display: block; width: max-content; max-width: var(--tt-w); padding: 14px 16px;
  background: var(--surface); color: var(--ink); border: 1px solid var(--edge); border-radius: var(--r);
  box-shadow: var(--raised); font-size: var(--fs-small); line-height: 1.45; font-weight: 400; text-align: left; white-space: normal;
  letter-spacing: normal; text-transform: none; z-index: 1000; pointer-events: none;
  opacity: 0; visibility: hidden; transition: opacity 150ms ease, visibility 0s linear 150ms; }
.tt-card.on, .tt:hover > .tt-card, .tt-trigger:focus + .tt-card, .tt > .tt-card:is(:focus-within, :hover) {
  opacity: 1; visibility: visible; transition: opacity 150ms ease 200ms, visibility 0s linear 200ms; }
/* An open card takes the pointer, however it was opened (hover, a click on its heading, the keyboard), so a link in it
   can be clicked; a card the pointer is on stays open even if the heading has lost its focus (Safari does not focus a
   link it is clicking). Its edge reaches 10px over the gap to the trigger, so crossing the gap does not close it, and it waits
   a quarter of a second before it closes, so a pointer that cuts the corner on its way to the link still gets there. The
   canvases' cards follow the pointer and stay out of its way. */
.tt > .tt-card { pointer-events: auto; transition: opacity 100ms ease 250ms, visibility 0s linear 350ms; }
.tt > .tt-card::before { content: ""; position: absolute; inset: -10px 0; z-index: -1; }
/* A card keeps its own layout wherever it opens: a rule aimed at the spans around it (".key span { display: flex }")
   must not reach inside and set its lines side by side. */
.tt > .tt-card, .tt-card > .tt-lead, .tt-card > .tt-note, .tt-card .tt-num, .tt-card .tt-v { display: block; }
.tt-card > :is(.tt-fig, .tt-items), .tt-card .tt-item { display: grid; }
.tt-card > .tt-items.long > .tt-item { display: block; } .tt-card > .tt-items.long > .tt-item > .tt-v { display: inline; }
.tt-card span:not([class]) { display: inline; }
.tt-card a.tt-src { color: inherit; cursor: pointer; text-decoration: underline dotted; text-decoration-thickness: 1px; text-underline-offset: 3px; }
.tt-card a.tt-src:is(:hover, :focus-visible) { color: var(--accent-ink); text-decoration-style: solid; }
/* The one link a card may end with (foot): to the page's help or the glossary, for what the card no longer explains. Its
   padding gives a finger 24px or more to hit. */
.tt-card .tt-foot { display: block; margin-top: 8px; padding-top: 4px; border-top: 1px solid var(--edge); }
.tt-card .tt-foot a.tt-src { display: inline-block; padding: 4px 0; color: var(--muted); }
.tt-card .tt-foot a.tt-src:is(:hover, :focus-visible) { color: var(--accent-ink); }
/* A card keeps its own text size wherever it opens: the size a page gives the bold text around the trigger (a tile's
   figure, a card's name) stops at the card, so a term in it is never drawn as a heading. */
.tt > .tt-card[role] b { font-size: inherit; line-height: inherit; }
"""
# The card's words are set in the page's typeface even when it opens from a number (set in the numbers typeface).
CARD_CSS += f".tt > .tt-card {{ font-family: {palette.FONT}; }}\n"


def _id(*parts):
    """The same text always gets the same id, so a page's markup does not change between runs."""
    return "tt-" + hashlib.sha1("\0".join(parts).encode("utf-8")).hexdigest()[:10]


def link_sources(body_html):
    """body_html with each source named in its words made a link to that source's page. Only the words between tags
    are touched, and none inside a link already."""
    parts, inside = _TAG.split(body_html), 0
    for at, part in enumerate(parts):
        if at % 2:   # a tag
            inside += 1 if re.match(r"<a[\s>]", part, re.I) else -1 if part[:3].lower() == "</a" else 0
        elif not inside:
            parts[at] = _SOURCE_NAME.sub(lambda found: (
                f'<a class="tt-src" href="{escape(SOURCE_LINKS[found.group(1)], quote=True)}" target="_blank" '
                f'rel="noopener noreferrer">{found.group(1)}</a>'), part)
    return "".join(parts)


def tip_html(trigger_html, body_html, pill=False, key="", row="", label=""):
    """The trigger and the card it opens. Set pill for a stand-alone control (a raised pill with a label);
    without it the trigger is a word or heading with a dotted underline. key tells apart the same tip shown
    more than once on a page, so each card's id is unique. row: the id of a table row on this page; the trigger is then a
    mark that a click follows to that row (ui/reveal.py links), and label is its name, as a mark has no words."""
    card = _id(trigger_html, body_html, key)
    kind = "tt-trigger pill" if pill else "tt-trigger"
    tag, more = "span", 'tabindex="0"'
    if row:
        tag, more = "a", f'href="#{escape(row, quote=True)}" data-row="{escape(row, quote=True)}" aria-label="{escape(label, quote=True)}"'
    return (f'<span class="tt"><{tag} class="{kind}" {more} aria-describedby="{card}">{trigger_html}</{tag}>'
            f'<span class="tt-card" role="tooltip" id="{card}">{link_sources(body_html)}</span></span>')


def tip(trigger, text, pill=False, key=""):
    """A tip from plain words: both are escaped."""
    return tip_html(escape(trigger), escape(text), pill, key)


# A card with more words than this explains rather than lists: its rows run on in one column, or the narrow column of
# values would make the card taller than the screen.
LONG_CARD_CHARS = 450


def foot(words, to, section=""):
    """The one small link that may end a card, to where what it says is explained in full: `to` is an address, opened in a
    new tab (a term in the glossary: ui/glossary.py foot), or, with `section`, the id of an entry in that section of this
    page (its help: ui/reveal.py help_foot)."""
    to = escape(to, quote=True)
    link = (f'<a class="tt-src" href="#{to}" data-open="{escape(section, quote=True)}">' if section else
            f'<a class="tt-src" href="{to}" target="_blank" rel="noopener noreferrer">')
    return f'<span class="tt-foot">{link}{escape(words)}</a></span>'


def glance(lead, items, note="", figure=None, picture_html="", foot_html=""):
    """A card body read at a glance, for tip_html, in the one order every card has: what it is about in bold; the
    figure, large, with its label over it and its few words under it; a small picture; then a row per fact, a hairline
    apart, its name muted on the left and what it says on the right; then a muted note; then its one link (foot).
    items: (icon name (ui/icons.py) or "", name, words). figure: (label, number, words, tone: "ok", "warn", "idle" or
    ""). All text is escaped; picture_html is markup already. Spans only, so it can sit inside a <p>."""
    big = ""
    if figure:
        label, number, words, tone = figure
        big = (f'<span class="tt-fig"><b>{escape(label)}</b> <span class="tt-num num {tone}">{escape(number)}</span> '
               f'<span class="tt-v">{escape(words)}</span></span>')
    rows = "".join(f'<span class="tt-item">{icons.mask(icon) if icon else ""}<b>{escape(name)}</b> '
                   f'<span class="tt-v">{escape(words)}</span></span>' for icon, name, words in items)
    long = " long" if sum(len(words) for _, _, words in items) > LONG_CARD_CHARS else ""
    return (f'<span class="tt-lead">{escape(lead)}</span>{big}{picture_html}'
            + (f'<span class="tt-items{long}">{rows}</span>' if rows else "")
            + (f'<span class="tt-note">{escape(note)}</span>' if note else "") + foot_html)


def axis(labels):
    """Words under a small picture, each centred at its share of the width: [(percent, words)]. Spans only."""
    return '<span class="sk-axis">' + "".join(f'<span style="left:{at:g}%">{escape(words)}</span>' for at, words in labels) + "</span>"


def picture(body_html, labels):
    """A card's small picture: spans only, as the card may sit inside a <p>, over the words of `labels` (axis)."""
    return f'<span class="tt-pic" aria-hidden="true">{body_html}{axis(labels)}</span>'


LEGEND_SHAPES = ("round", "diamond", "square", "ring")   # drawn by .swatch in ui/theme.css


def legend(entries, label="Legend", foot_html=""):
    """A pill that opens a list of colours and what each means. entries: (colour, meaning) pairs, or
    (colour, meaning, shape) where the mark on the page is not round: "diamond", "square" or "ring" (LEGEND_SHAPES),
    so the legend shows the mark as the page draws it."""
    rows = ""
    for colour, text, *shape in entries:
        if not _SWATCH.fullmatch(colour):
            raise ValueError(f"legend colour {colour!r} must be a hex colour or a var(--name)")
        if shape and shape[0] not in LEGEND_SHAPES:
            raise ValueError(f"legend shape {shape[0]!r} must be one of {', '.join(LEGEND_SHAPES)}")
        cls = f"swatch {shape[0]}" if shape else "swatch"
        colour = palette.css(colour)   # one that follows the theme, as its variable
        rows += f'<li><span class="{cls}" style="--c:{colour};background:{colour}"></span>{escape(text)}</li>'
    return tip_html(escape(label), f'<ul class="tt-list">{rows}</ul>{foot_html}', pill=True)


# Plotly draws its own hover labels as SVG, so the card's look reaches them in three parts: PLOTLY_HOVER (every
# figure's layout.hoverlabel) sets the card's colours, typeface and size; plotly_card and plotly_line write the text in
# the card's order; ui/theme.css (".hoverlayer") adds the raised shadow, the padding and the rounded corners.
PLOTLY_HOVER = {"bgcolor": palette.PLATFORM, "bordercolor": palette.PLATFORM, "align": "left",
                "font": {"color": palette.INK, "family": palette.FONT, "size": type_scale.LEVELS["small"][1]}}


# A word drawn over a chart gets the page's surface colour behind it, three-quarters solid: a line passing under the
# word dims instead of cutting through it, and can still be seen and hovered.
_BACKING_ALPHA = 0.75


def plotly_label_backing(prefix=""):
    """The keyword arguments that put the surface colour behind a label drawn over data. prefix "annotation_" gives
    the names add_hline and add_vline take for their label; without it they suit add_annotation."""
    red, green, blue = (int(palette.PLATFORM[i:i + 2], 16) for i in (1, 3, 5))
    return {f"{prefix}bgcolor": f"rgba({red},{green},{blue},{_BACKING_ALPHA})", f"{prefix}borderpad": 3}


# Plotly never wraps a hover and cuts it at the chart's edge, so its lines are broken here, at a length that fits a
# chart on a phone. A number stays on the line of its unit or its month.
_HOVER_CHARS = 40
_AFTER_NUMBER = re.compile(r"(?<=\d) (?=\S)")


def _wrapped(text, first=0):
    """text's lines for a hover; `first`: characters already on the first one. Plotly's own placeholders are filled in
    by the browser, so a line with one is left whole."""
    if "%{" in text:
        return [text]
    lines = textwrap.wrap(_AFTER_NUMBER.sub("\0", text), _HOVER_CHARS, initial_indent=" " * first,
                          break_long_words=False, break_on_hyphens=False) or [text]
    return [line.strip(" ").replace("\0", " ") for line in lines]


def plotly_line(label, value):
    """One "label value" line of a Plotly hover, the label muted. Escaped, as Plotly reads it as markup; Plotly's own
    placeholders (%{y:.2f}) pass through untouched."""
    said = "<br>".join(dates.html(escape(line)) for line in _wrapped(value, len(label) + 2))
    return f'<span style="color:{palette.MUTED}">{escape(label)}</span>  {said}'


def plotly_card(title, *lines):
    """A Plotly hover in the card's order: the title in bold, then one plotly_line per (label, value)."""
    return "<br>".join([f"<b>{'<br>'.join(map(escape, _wrapped(title)))}</b>", *(plotly_line(*line) for line in lines)])


def plotly_template(title, *lines):
    """plotly_card as a trace's hovertemplate, without Plotly's box for the trace's name."""
    return plotly_card(title, *lines) + "<extra></extra>"
