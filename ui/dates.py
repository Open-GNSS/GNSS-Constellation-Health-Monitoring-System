"""How a day of the month is written on every page: with its ordinal ("16th December"), the letters raised and small
where the page takes markup ("16<sup>th</sup> December").

Dates are written all over the pages by many small formatters as "16 Dec" or "4–5 Dec 2026". Instead of changing each,
the ordinal is added where the words leave for the page: ui/theme.py passes every st.html body through html(), and
plain labels (ui/reveal.py label) and Plotly's hover lines (ui/tooltip.py) through plain() or html().
"""
import re

_MONTH = ("Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|"
          "Nov(?:ember)?|Dec(?:ember)?")
# A day number, or a range of two ("4–5"), standing before a month's name. Not part of a longer number or a time.
_DAY = re.compile(rf"(?<![\d.:,/\-–])(\d{{1,2}})(?:([–-])(\d{{1,2}}))?(?= (?:{_MONTH})\b)")
_TAG = re.compile(r"(<[^>]*>)")
_RAW = re.compile(r"<(style|script)\b.*?</\1>", re.DOTALL | re.IGNORECASE)   # never words for a reader


def suffix(day):
    """'st', 'nd', 'rd' or 'th' for a day of the month."""
    return "th" if 10 < day % 100 < 14 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")


def _with(mark):
    def said(found):
        first, dash, last = found.group(1), found.group(2), found.group(3)
        if not 1 <= int(first) <= 31 or (last and not 1 <= int(last) <= 31):
            return found.group(0)
        out = first + mark(suffix(int(first)))
        return out + dash + last + mark(suffix(int(last))) if last else out
    return said


def plain(text):
    """text with each day of the month given its ordinal in plain letters: for a label that takes no markup."""
    return _DAY.sub(_with(lambda letters: letters), text)


def html(markup):
    """markup with each day of the month in its words given its ordinal, raised. Tags, their attributes, and style and
    script blocks are left as they are."""
    if not _DAY.search(markup):
        return markup
    kept = []

    def keep(found):
        kept.append(found.group(0))
        return f"<raw-{len(kept) - 1}>"

    parts = _TAG.split(_RAW.sub(keep, markup))
    raised = _with(lambda letters: f"<sup>{letters}</sup>")
    out = "".join(part if at % 2 else _DAY.sub(raised, part) for at, part in enumerate(parts))
    return re.sub(r"<raw-(\d+)>", lambda found: kept[int(found.group(1))], out)
