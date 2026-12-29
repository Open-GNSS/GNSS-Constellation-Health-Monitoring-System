"""Overview's cards: one per section, under today's satellite cards, each a finding with its number and a picture.

A card is a heading that states the finding, then one panel holding the picture and its plain line side by side.
"Show the method" turns that panel over. Cards stack full width, each with a button down its right side to the section it sums up. What-ifs are CSS radio buttons over panels drawn in advance: no rerun to try one.

The cards' words and the tooltips' text are in ui/nutshell_settings.py; each card's numbers come from its own module
(ui/nutshell_health.py, nutshell_geometry.py, nutshell_station.py, nutshell_news.py). This module only lays them out.
"""
import itertools
import re
from math import cos, radians, sin
from html import escape
from pathlib import Path

import streamlit as st

from ui import nutshell_settings as ns
from ui import glossary, icons, palette, shell, surfaces, tooltip

CSS = Path(__file__).with_name("nutshell.css")
_ATTR = re.compile(r"^[a-z][a-z0-9-]*$")
_TIP_IDS = itertools.count()


def el(tag, attrs=None, text=None):
    """One SVG element as a string. Attribute names are checked, values and text escaped; `text` may be None."""
    parts = []
    for name, value in (attrs or {}).items():
        name = name.rstrip("_").replace("_", "-")   # class_ -> class, font_weight -> font-weight
        assert _ATTR.match(name), name
        parts.append(f'{name}="{escape(str(value), quote=True)}"')
    head = f"<{tag}{' ' if parts else ''}{' '.join(parts)}"
    return f"{head}/>" if text is None else f"{head}>{escape(str(text))}</{tag}>"


def svg(viewbox, body, label, marks=()):
    """A picture that scales with its card; `label` is read aloud in place of its parts.

    st.html drops inline svg, so it becomes a themed image (ui/surfaces.py picture): draw with ui/palette's dark
    colours, which the light copy swaps. An image takes no hover, so anything to hover or tap (a dot that opens its
    story, a ?) is a mark laid over it: [(x, y, html)] in the viewBox's units, placed by percentage."""
    _, _, width, height = (float(v) for v in viewbox.split())
    picture = surfaces.picture(f'<svg viewBox="{viewbox}" font-family="{escape(palette.FONT, quote=True)}" role="img" '
                               f'aria-label="{escape(label, quote=True)}">{"".join(body)}</svg>')
    over = "".join(f'<span class="nut-mark" style="left:{100 * x / width:.2f}%;top:{100 * y / height:.2f}%">{html}</span>'
                   for x, y, html in marks)
    return f'<div class="nut-svg" style="--aspect:{width / height:.3f}">{picture}{over}</div>'


# A small picture for a term's tooltip, drawn in CSS from spans (ui/nutshell.css .tp): the card may sit inside a
# line of text, and st.html drops inline svg. {key: (class, the parts, the caption's words left to right)}
PICTURES = {
    "deadband": ("tp-db", "<i></i><b></b><u></u>", ("west edge", "slot", "east edge")),
    "inclination": ("tp-inc", "<i></i>", ("equator", "orbit, tilted by its inclination")),
    "pdop": ("tp-pdop", "<i></i><b></b>", ("1.5 spread", "6 limit", "bunched")),
    "dv": ("tp-dv", "<i></i>", ("Δv spent", "left in the tank")),
}


def _raan_picture():
    """The Earth and its equator, one orbit crossing it, and the angle to where it crosses going north: drawn as a view
    from 24° above the equator, the near half of each circle solid."""
    colour, tall, start, node, tilt = palette.ACCENT, sin(radians(24)), -165, -48, radians(56)

    def at(x, y, z):
        return 172 + x, 82 - (z * cos(radians(24)) + y * tall)

    def equator(degrees, r=82):
        return r * cos(radians(degrees)), r * sin(radians(degrees)), 0

    def orbit(degrees, r=82):
        along, up, n = r * cos(radians(degrees)), r * sin(radians(degrees)), radians(node)
        return along * cos(n) - up * cos(tilt) * sin(n), along * sin(n) + up * cos(tilt) * cos(n), up * sin(tilt)

    def line(points, **look):
        return el("polyline", {"points": " ".join(f"{x:.1f},{y:.1f}" for x, y in (at(*p) for p in points)), "fill": "none", **look})

    def halves(circle, stroke, width):
        points = [circle(d) for d in range(0, 361, 4)]
        near = [i for i, (_, y, _) in enumerate(points) if y <= 0]
        runs, run = [], []
        for i in range(len(points)):   # the near half in one stroke or two, where it starts part of the way round
            if i in near:
                run.append(points[i])
            elif run:
                runs, run = [*runs, run], []
        return line(points, stroke=stroke, stroke_width=width, opacity=.35), "".join(
            line(part, stroke=stroke, stroke_width=width) for part in [*runs, run] if len(part) > 1)

    far_equator, near_equator = halves(equator, palette.MUTED, 1.5)
    far_orbit, near_orbit = halves(orbit, colour, 2)
    (cx, cy), (sx, sy), (nx, ny) = at(0, 0, 0), at(*equator(start)), at(*equator(node))
    label = {"font_size": 12, "fill": palette.INK}
    body = [far_equator, far_orbit, el("circle", {"cx": cx, "cy": cy, "r": 30, "fill": palette.TRACK}), near_equator, near_orbit,
            el("line", {"x1": cx, "y1": cy, "x2": sx, "y2": sy, "stroke": palette.MUTED, "stroke_dasharray": "3 3"}),
            el("line", {"x1": cx, "y1": cy, "x2": nx, "y2": ny, "stroke": palette.MUTED, "stroke_dasharray": "3 3"}),
            line([equator(d, 54) for d in range(start, node + 1, 3)], stroke=palette.WARN, stroke_width=4),
            el("circle", {"cx": nx, "cy": ny, "r": 5, "fill": palette.INK}),
            el("text", {**label, "x": 146, "y": 132, "fill": palette.WARN, "font_weight": 600, "text_anchor": "middle"}, "RAAN"),
            el("text", {**label, "x": nx + 11, "y": ny + 14}, "crosses going north"),
            el("text", {**label, "x": 2, "y": sy - 5}, "fixed direction"), el("text", {**label, "x": 2, "y": sy + 9}, "in space")]
    return surfaces.picture(f'<svg viewBox="0 0 350 164" font-family="{escape(palette.FONT, quote=True)}" role="img" '
                            f'aria-label="An orbit crossing the equator">{"".join(body)}</svg>')


def term_picture(key):
    """A term's small picture in its frame, as its tooltip and the glossary (ui/glossary.py) draw it."""
    if key == "raan":   # an angle in space: the one that spans cannot draw
        return f'<span class="tt-pic" aria-hidden="true">{_raan_picture()}</span>'
    cls, parts, caption = PICTURES[key]
    return (f'<span class="tt-pic" aria-hidden="true"><span class="tp {cls}">{parts}</span><span class="tt-cap">'
            + "".join(f"<span>{escape(words)}</span>" for words in caption) + "</span></span>")


def q(key, **more):
    """A ? beside a term: the shared tooltip with the term explained in short lines with its numbers and, where one
    helps, a picture. more: the numbers only its card knows. Each ? gets its own tooltip id, so the same term may have a ? in more than one card."""
    from ui import limits   # the deadband's numbers

    lead, items, note, picture, term = ns.TIPS[key]
    values = {"geo": limits.SLOT_ALLOWED["GEO"], "tilted": limits.SLOT_ALLOWED_TILTED,
              "geo_km": round(limits.SLOT_ALLOWED["GEO"] * ns.BELT_KM_PER_DEGREE, -1), **more}
    body = tooltip.glance(lead, [("", about, words.format(**values)) for about, words in items], note,
                          picture_html=term_picture(picture) if picture else "", foot_html=glossary.foot(term))
    return tooltip.tip_html('<span class="nut-q" aria-label="What does this mean?">?</span>', body,
                            key=f"nut_q_{key}_{next(_TIP_IDS)}")


def what_if(key, options):
    """A row of what-if buttons over panels drawn in advance: [(button label, panel html)], the first chosen.

    CSS radio buttons, so trying one needs no rerun; the panels share one grid cell, so the card keeps its height."""
    if len(options) == 1:   # nothing to switch to: the panel as it is (no hidden panel waiting for a choice)
        return f"<div>{options[0][1]}</div>"
    buttons = "".join(
        f'<input type="radio" name="{key}" id="{key}_{i}"{" checked" if i == 0 else ""}>'
        f'<label for="{key}_{i}">{escape(label)}</label>' for i, (label, _) in enumerate(options))
    panels = "".join(f"<div>{panel}</div>" for _, panel in options)
    return f'<div class="nut-wi" role="group" aria-label="What if">{buttons}<div class="nut-panels">{panels}</div></div>'


def split(picture_html, words_html):
    """A panel with the picture left and its words right, for a card whose words switch with its what-ifs."""
    return f'<div class="nut-split"><div class="nut-pic">{picture_html}</div><div class="nut-why">{words_html}</div></div>'


def method(steps):
    """The method's steps as numbered tiles, for card(): each step is html."""
    tiles = "".join(f'<div class="nut-step"><span class="nut-n">{i}</span><div>{step}</div></div>'
                    for i, step in enumerate(steps, 1))
    return f'<div class="nut-steps">{tiles}</div>'


def turn(key, show, hint):
    """The button that turns a card over to what is behind it (.nut-back) and, turned, says Back. key: its own id."""
    return (f'<input type="checkbox" class="nut-flip" id="{key}">'
            f'<label class="nut-turn" for="{key}"><span class="nut-arrow">{icons.mask("arrow-right-01")}</span><span class="nut-show">{escape(show)} '
            f'<span class="nut-hint">{escape(hint)}</span></span>'
            f'<span class="nut-shut">{escape(ns.METHOD_BACK)}</span></label>')


def card(rank, title, chip, pic_html, why_html, method_html):
    """One card's html: heading (the finding), then the panel with the picture and its words beside it (headline
    numbers first), which "Show the method" turns over to the method. A card whose words switch with a what-if puts
    them inside its panels (nutshell.split) and passes no why_html. A CSS checkbox, so turning needs no rerun; the card is as tall as the side shown. `rank` is unused: the page orders them."""
    button = turn(f"nut_flip_{next(_TIP_IDS)}", ns.METHOD_BUTTON, ns.METHOD_HINT) if method_html else ""
    return (f'<section class="nut raised"><div class="nut-head"><h3>{escape(title)}</h3>'
            f'<span class="nut-chip">{escape(chip)}</span></div>{button}'
            f'<div class="nut-face"><div class="nut-pic">{pic_html}</div>'
            + (f'<div class="nut-why">{why_html}</div>' if why_html else "") + '</div>'
            f'<div class="nut-back">{method_html}</div></section>')


def styles():
    """The cards' style rules, put on the page once before anything that uses them."""
    st.html(f"<style>{CSS.read_text(encoding='utf-8')}</style>")


def row(cards):
    """What the constellation means for users: the section cards stacked full width, [(key, page title, card html)],
    each with a button to its page down its right side. A card that could not be made is None and is left out; its
    page says why."""
    for key, page, html in [c for c in cards if c[2]]:
        with st.container(key=f"nut_card_{key}"):
            card_col, button_col = st.columns([1, 0.04], gap="small")
            card_col.html(html)
            if button_col.button(ns.OPEN, key=f"nut_open_{key}", help=f"Open the {page} page", width="stretch"):
                st.switch_page(next(p for p in shell.pages() if p.title == page))


def attempt(make, *args):
    """A card's html, or None when its data cannot be read: a card is extra, so the page stands without it."""
    try:
        return make(*args)
    except Exception:   # noqa: BLE001 - the section's own page shows the error
        return None
