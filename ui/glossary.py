"""The glossary on the Library: every technical term the dashboard uses, A to Z, each defined once
(ui/glossary_settings.py). A term has an address of its own, /library?term=delta-v (link()), which opens the glossary at
it, as /library?rule=s4 does for the risk rules."""
from html import escape
from pathlib import Path

from ui import tooltip
from ui import glossary_settings as gs


def anchor(term):
    return gs.ANCHOR.format(term=term)


def link(term):
    """Where a link to this term goes. A term the glossary does not hold is a mistake in the code, so it raises."""
    if term not in gs.TERMS:
        raise KeyError(f"no glossary term {term!r}")
    return gs.LINK.format(term=term)


def foot(term):
    """A tooltip's foot (ui/tooltip.py foot): a link to this term."""
    return tooltip.foot(gs.IN_GLOSSARY.format(term=gs.TERMS[term]["term"]), link(term))


def words_link(term):
    """The same link outside a tooltip, dotted under like a source."""
    return (f'<a class="tt-src" href="{link(term)}" target="_blank" rel="noopener noreferrer">'
            f'{escape(gs.IN_GLOSSARY.format(term=gs.TERMS[term]["term"]))}</a>')


def jump(asked):
    """The anchor a ?term= asks for, or None when it names no term."""
    asked = asked.lower() if isinstance(asked, str) else None
    return anchor(asked) if asked in gs.TERMS else None


def summary():
    return gs.SUMMARY.format(count=len(gs.TERMS))


def pages():
    """{a page's title: its address}, from the shell's own list of pages."""
    from ui.shell import HOME, PAGES
    return {title: "/" if title == HOME else f"/{Path(path).stem}" for title, path in PAGES}


def _links(named):
    return " · ".join(f'<a class="tt-src" href="{escape(href, quote=True)}" target="_blank" rel="noopener noreferrer">'
                      f'{escape(words)}</a>' for words, href in named)


def _picture(key):
    from ui import nutshell   # which takes its tooltips' feet from here
    return nutshell.term_picture(key) if key else ""


def _row(term, entry, addresses):
    """One entry: its name over its symbol and unit; its definition over where it is used and its source; its picture."""
    marks = " · ".join(filter(None, [entry["symbol"], entry["unit"]]))
    used = [(title, addresses[title]) for title in addresses if title in entry["pages"]]
    return (f'<div class="gl-row" id="{anchor(term)}"><dt><b>{escape(entry["term"])}</b>'
            + (f'<span class="num">{escape(marks)}</span>' if marks else "")
            + f'</dt><dd><span class="gl-means">{escape(" ".join(filter(None, [entry["means"], entry["more"]])))}</span>'
              f'<span class="gl-from">{gs.USED_ON} {_links(used)}</span>'
              f'<span class="gl-from">{gs.SOURCE} {_links(entry["sources"])}</span></dd>{_picture(entry["picture"])}</div>')


def html():
    addresses = pages()
    rows = sorted(gs.TERMS.items(), key=lambda item: item[1]["az"].lower())
    return '<dl class="gl">' + "".join(_row(term, entry, addresses) for term, entry in rows) + "</dl>"
