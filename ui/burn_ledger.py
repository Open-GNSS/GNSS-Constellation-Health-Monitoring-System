"""The burn record as one picture: a 100% bar of what a constellation's burns of the last 365 days were.

The fill says what the burns were, and the key under it says each part in words, each word opening what was tested
(ui/station_settings.py TERMS). Colour is never the only signal: relocations and end-of-life raises are hatched, burns
whose class is uncertain are outlined and empty, and every part has its count. Each satellite's own share is a row of
the Station-keeping page's pattern table (ui/station_story.py patterns), and every burn is a mark on its timeline.
Plain HTML and CSS (ui/theme.css, "burn ledger"): no chart to build on the free host.
"""
from html import escape

from ui import burn_record as record
from ui import station_settings as W
from ui import station_story, tooltip
from ui.burn_groups import ARTEFACT_GROUP, GROUPS


def _swatch(group):
    return f'<i class="lb-sw {group}" aria-hidden="true"></i>'


def _term(group, words, uid):
    lead, items, note = W.TERMS[group]
    return tooltip.tip_html(escape(words), tooltip.glance(lead, [("", name, said) for name, said in items], note,
                                                          foot_html=station_story.foot(group)),
                            key=f"lb-{group}-{uid}")


def key(counts=None, uid=""):
    """The words for each part of the picture, each opening what it means, with its count when `counts` is given: a
    count is never a bare number, it says what it counts ("65 manoeuvres"); the bar's total is said once, at the end.
    uid tells apart two keys on one page (one per constellation)."""
    total = sum(counts[group] for group, _ in GROUPS) if counts is not None else 0
    said = lambda n: f'<span><b class="num">{n}</b> manoeuvre{"" if n == 1 else "s"}</span>'
    parts = "".join(f'<span>{_swatch(group)}{_term(group, words, uid)}'
                    + (said(counts[group]) if counts is not None else "") + "</span>"
                    for group, words in GROUPS if counts is None or counts[group])
    found = f'<span>{total} found in all</span>' if counts is not None else ""
    return f'<div class="lb-key small">{parts}{found}</div>'


def bar(rec, title="Manoeuvre record, last 365 days", detail=""):
    """The constellation's burns in the last 365 days as one 100% bar, the counts written in it, then the key and the
    plain sentence (ui.burn_record.words). "" when there are no burns."""
    if not rec:
        return ""
    shown = [(group, rec[group]) for group, _ in GROUPS if rec[group]]
    total = sum(count for _, count in shown)
    if not total:
        return ""
    said = ", ".join(f"{count} {dict(GROUPS)[group]}" for group, count in shown)
    segments = "".join(f'<span class="lb-seg {group}" style="flex:{count}"><b class="num">{count}</b></span>'
                       for group, count in shown)
    errors = rec[ARTEFACT_GROUP]
    left_out = (f' {errors} step{"" if errors == 1 else "s"} in the records left out as record errors, not manoeuvres.'
                if errors else "")
    sentence = record.words(rec)
    return (f'<div class="lb"><div class="lb-head"><b>{escape(title)}</b>'
            f'<span class="small">{escape(sentence + ".") if sentence else ""}'
            f'{escape(" " + detail) if detail else ""}{escape(left_out)}</span></div>'
            f'<div class="lb-bar" role="img" aria-label="{escape(title)}: {escape(said)}">{segments}</div>'
            f'{key(rec, title)}</div>')
