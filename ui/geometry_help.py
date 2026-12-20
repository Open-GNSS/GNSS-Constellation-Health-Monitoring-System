"""The Geometry page's "Need help reading this page?" at its foot (ui/reveal.py footer): cards as on Home, each an icon
and a heading, then each point with a picture, its term and short bullets (ui/theme.css .how-*). The words are in
ui/geometry_settings.py HELP; the DOP measures and the quality bands come from the same settings the page uses.
"""
from html import escape

from ui import geometry_settings as gs
from ui import icons
from ui.figures import geometry as gf


def _each_dop():
    """A point per DOP measure: what it measures and what it should be, from the configured bands."""
    return [(key, [("Measures", f"{name}: {meaning}"), ("Should be", gf.should_be(key) or "no set target")], "")
            for key, name, meaning in gs.DOP_MEASURES]


def _picture(name):
    if name == "spread":
        return gf.spread_pictures()
    if name == "bands":
        return gf.band_table()
    return icons.mask(name) if name else ""


def _bullet(words, links=()):
    """A labelled bullet's words, then on a line of their own its sources, each a link that opens in a new tab."""
    named = "; ".join(gf.source_link(*link) for link in links)
    return (f"<span>{escape(words)}</span>"
            + (f'<small>Source{"s" if len(links) > 1 else ""}: {named}</small>' if links else ""))


def _point(term, words, picture="", anchor=""):
    """One point: its icon, its term, then one line or short bullets, a (label, words) bullet led by its label, its
    sources after it. A picture that is a drawing ("spread", "bands") goes under the words, at full width. anchor: the
    id a link on the page can lead to; such a point takes the full width, its bullets side by side."""
    if isinstance(words, str):
        lines = f"<span>{escape(words)}</span>"
    else:
        labelled = ' class="how-labelled"' if all(isinstance(line, tuple) for line in words) else ""
        lines = f"<ul{labelled}>" + "".join(
            f'<li><span class="how-lab">{escape(line[0])}</span> {_bullet(*line[1:])}</li>' if isinstance(line, tuple)
            else f"<li>{escape(line)}</li>" for line in words) + "</ul>"
    drawn = picture in ("spread", "bands")
    side, below = ("", _picture(picture)) if drawn else (_picture(picture), "")
    place = f'class="how-p wide" id="{anchor}"' if anchor else 'class="how-p"'
    return (f'<div {place}><span class="how-pic">{side}</span>'
            f'<div><b>{escape(term)}</b>{lines}{below}</div></div>')


def body():
    """Every card. A card with groups (a plain string among its points) takes the full width, the groups side by side."""
    cards = []
    for icon, title, points in gs.HELP:
        groups = []
        for point in points:
            if isinstance(point, str) or not groups:
                groups.append((point if isinstance(point, str) else "", []))
            if point == "Each DOP":
                groups[-1][1].extend(_each_dop())
            elif not isinstance(point, str):
                groups[-1][1].append(point)
        inner = "".join('<div class="how-g">' + (f"<h4>{escape(name)}</h4>" if name else "")
                        + "".join(_point(*point) for point in group) + "</div>" for name, group in groups)
        cards.append(f'<div class="how well{" wide" if len(groups) > 1 else ""}">'
                     f'<div class="how-h">{icons.mask(icon)}<span>{escape(title)}</span></div>'
                     f'<div class="how-groups">{inner}</div></div>')
    return '<div class="how-grid">' + "".join(cards) + "</div>"
