"""Signal ID reassignments, as pictures: one timeline per signal ID (a PRN or slot number), a bar for each stretch a
spacecraft held it, in the constellation's colour, and a mark where it passed on, which opens the shared tooltip with
why.

Reads evidence/master_map.py signal_id_changes; the reason is what the IGS satellite metadata file shows, or a notice
in ui/changes.py where ui/master_map_settings.py ID_NOTICES names one. Every builder returns HTML.
"""
import json
import re
from collections import Counter
from datetime import date
from html import escape

from ui import glossary, palette, reveal, tooltip
from ui.limits import ORBIT_TYPES
from ui.changes import CHANGES
from ui.master_map_page import _day
from ui.master_map_settings import CHANGE_KINDS, FEATURED_MAX, ID_NOTICES, KIND_PLURALS, ORBIT_TYPE_OF_BLOCK

_NOTICES = {change.id: change for change in CHANGES}


def with_notices(items):
    """items with each change's notices (ui/changes.py Change) under "notices", and its kind set by a notice that gives
    one. A new list; items is not changed."""
    out = []
    for item in items:
        changes = []
        for change in item["changes"]:
            found = [(key, rule) for key, rule in ID_NOTICES.items() if change["on"][:7] == rule["month"] and (
                item["signal_id"] in rule.get("signal_ids", ()) or {change["from"], change["to"]} & set(rule.get("svns", ())))]
            kind = next((rule["kind"] for _, rule in found if "kind" in rule), change["kind"])
            changes.append({**change, "kind": kind, "notices": [_NOTICES[key] for key, _ in found if key in _NOTICES]})
        out.append({**item, "changes": changes})
    return out


def _holders(item):
    return list(dict.fromkeys(p["svn"] for p in item["periods"]))


def featured(items):
    """[(item, why it is brought forward)], at most FEATURED_MAX: the signal ID most spacecraft held, the first swap,
    the first change each notice bears on, then the most-held signal ID of each constellation not yet shown. A swap
    shows once, not again under the other signal ID of the pair."""
    most = sorted(items, key=lambda i: (-len(_holders(i)), -len(i["changes"]), i["signal_id"]))
    picked, seen = [], set()

    def take(item, why):
        if item and item["signal_id"] not in seen and len(picked) < FEATURED_MAX:
            picked.append((item, why))
            seen.add(item["signal_id"])
            seen.update(c["then"] for c in item["changes"] if c["kind"] == "swap")   # its pair

    if most:
        take(most[0], f"{len(_holders(most[0]))} spacecraft")
    take(next((i for i in items if any(c["kind"] == "swap" for c in i["changes"])), None), "swap")
    for key in ID_NOTICES:
        take(next((i for i in items if any(n.id == key for c in i["changes"] for n in c["notices"])), None), "notice")
    shown = {i["signal_id"][0] for i, _ in picked}
    for item in most:
        if item["signal_id"][0] not in shown:
            take(item, f"{len(_holders(item))} spacecraft")
            shown.add(item["signal_id"][0])
    return picked


def _axis(start, today):
    """(x(day) -> percent along the track, the tick marks' HTML) for start .. today."""
    start = start or f"{today.year - 1}-01-01"   # a row with no start date: draw the last year, never fail the page
    t0, t1 = date.fromisoformat(start).toordinal(), today.toordinal()
    span = max(1, t1 - t0)
    x = lambda day: (date.fromisoformat(day).toordinal() - t0) / span * 100 if day else 100.0
    years = today.year - date.fromisoformat(start).year
    step = 2 if years <= 12 else 5 if years <= 30 else 10
    ticks = [f'<span style="left:{x(f"{year}-01-01"):.2f}%">{year}</span>'
             for year in range(date.fromisoformat(start).year + 1, today.year + 1) if year % step == 0
             and 4 < x(f"{year}-01-01") < 85]   # clear of the ends' labels
    return x, f'<div class="sx-axis">{"".join(ticks)}<span class="end">now</span></div>'


def _bar(period, x, name, colour, alt, where="row"):
    left, right = x(period["start"]), x(period["end"])
    held = f"{_day(period['start'])} to {_day(period['end']) if period['end'] else 'now'}"
    lines = [("", "Held", f"{period['label']}, {held}")]
    if period["note"]:
        lines.append(("", "IGS note", period["note"]))
    body = tooltip.glance(f"{period['svn']} · {name}", lines)
    trigger = f'<span class="sr">{escape(period["svn"])}, {escape(held)}</span>'
    return (f'<span class="sx-at sx-bar{" alt" if alt else ""}{" now" if period["current"] else ""}" '
            f'style="left:{left:.2f}%;width:max(5px,{right - left:.2f}%);--c:{colour}">'
            f'{tooltip.tip_html(trigger, body, key=period["label"] + period["start"] + where)}</span>')


def _says(item, change):
    """What the table shows about one change, in a few words; "" when only a notice speaks."""
    old, new, then, kind = change["from"], change["to"], change["then"], change["kind"]
    if kind == "swap":
        return f"{old} took {then} from {new}; {new} took {item['signal_id']}"
    if kind == "replaced":
        return f"{old} has no signal ID after {_day(change['ended'])}"
    if kind == "reassigned":
        return f"{old} moved to {then}" if then else ""
    if then == item["signal_id"]:
        return f"{old} held {then} again later"
    return f"{old} took {then} more than a month later" if then else ""


def _mark(item, change, x, names, where="row"):
    glyph, words, meaning = CHANGE_KINDS[change["kind"]]
    lines = [("", "When", _day(change["on"])),
             ("", "Passed", f"{change['from']} {names.get(change['from'], '')} → {change['to']} {names.get(change['to'], '')}")]
    if _says(item, change):
        lines.append(("", "Shows", _says(item, change)))
    lines += [("", "Notice", f"{n.headline} Source: {n.source}") for n in change["notices"]]
    body = tooltip.glance(f"{glyph} {words}", lines, meaning)
    trigger = (f'<span class="sx-g" aria-hidden="true">{glyph}</span>'
               f'<span class="sr">{escape(item["signal_id"])} {escape(words)}, {escape(_day(change["on"]))}</span>')
    return (f'<span class="sx-at sx-mk {change["kind"]}" style="left:{x(change["on"]):.2f}%">'
            f'{tooltip.tip_html(trigger, body, key=item["signal_id"] + change["on"] + where)}</span>')


def _colour(constellation):
    return palette.css(palette.CONSTELLATION_COLOURS.get(constellation, palette.FILL))


def orbit_type(block):
    """The orbit type of a satellite design (ORBIT_TYPE_OF_BLOCK)."""
    return next(kind for pattern, kind in ORBIT_TYPE_OF_BLOCK if re.match(pattern, block or ""))


def _lanes(item, x, names, colour):
    """Under a signal ID's row, opened: a lane per spacecraft that held it, each change marked in the new holder's lane."""
    lanes = ""
    for svn in _holders(item):
        bars = "".join(_bar(p, x, names.get(svn, svn), colour, False, "lane") for p in item["periods"] if p["svn"] == svn)
        marks_html = "".join(_mark(item, c, x, names, "lane") for c in item["changes"] if c["to"] == svn)
        lanes += (f'<div class="sx-lane"><span class="sx-who"><b class="num">{escape(svn)}</b>'
                  f'<span class="small muted">{escape(names.get(svn, ""))}</span></span>'
                  f'<div class="sx-track">{bars}{marks_html}</div></div>')
    return lanes


def _row(item, x, names, colour, why=""):
    """One signal ID: all its holders on one track, neighbours told apart by shade; it opens into a lane per holder.
    A signal ID brought forward (featured) says why and starts open."""
    order = {svn: i for i, svn in enumerate(_holders(item))}
    bars = "".join(_bar(p, x, names.get(p["svn"], p["svn"]), colour, order[p["svn"]] % 2) for p in item["periods"])
    marks_html = "".join(_mark(item, c, x, names) for c in item["changes"])
    kinds = Counter(c["kind"] for c in item["changes"])
    tally = "".join(f'<span class="sx-tally {kind}"><span class="sx-g" aria-hidden="true">{CHANGE_KINDS[kind][0]}</span>'
                    f'<b class="num">{n}</b> {escape(CHANGE_KINDS[kind][1])}</span>' for kind, n in kinds.items())
    flag = f'<span class="chip accent">{escape(why)}</span>' if why else ""
    return (f'<details class="sx-item"{" open" if why else ""}><summary class="sx-lane"><span class="sx-who">'
            f'<b class="num">{escape(item["signal_id"])}</b><span class="small muted">{len(order)} spacecraft</span></span>'
            f'<div class="sx-track">{bars}{marks_html}</div></summary>'
            f'<div class="sx-open"><div class="sx-tallies">{flag}{tally}</div>{_lanes(item, x, names, colour)}</div></details>')


def by_constellation(items, names, constellations, types, today, featured=()):
    """Every reassigned signal ID, a part per constellation: [(constellation, its items, html)]. In each, the signal
    IDs by orbit type (a side heading over a faint groove), each orbit type on one time axis; the ones brought forward
    (featured: [(item, why)]) first in their group, open. types: {svn: orbit type}."""
    why = {item["signal_id"]: words for item, words in featured}
    groups = {}
    for item in sorted(items, key=lambda item: item["signal_id"] not in why):
        first = item["periods"][0]["svn"]
        groups.setdefault(constellations.get(first, ""), {}).setdefault(types.get(first, "MEO"), []).append(item)
    out = []
    for constellation, kinds in groups.items():
        parts = ""
        for kind in [k for k in ORBIT_TYPES if k in kinds]:
            group = kinds[kind]
            x, axis = _axis(min(p["start"] for i in group for p in i["periods"]), today)
            rows = "".join(_row(item, x, names, _colour(constellation), why.get(item["signal_id"], "")) for item in group)
            words = tooltip.tip_html(kind, escape(ORBIT_TYPES[kind]) + glossary.foot(kind.lower()), key=f"sx_{constellation}_{kind}")
            parts += (f'<div class="sx-type"><h5 class="sx-th">{words}<span class="muted small">{reveal.count(len(group), "signal ID")}'
                      f'</span></h5><div class="sx-rows">{rows}<div class="sx-lane sx-axisrow"><span></span>{axis}</div></div></div>')
        mine = [item for group in kinds.values() for item in group]
        out.append((constellation, mine, f'<div class="sx"><div class="sx-list"><div class="sx-group">{parts}</div></div></div>'))
    return out


def summary(items):
    """One constellation's reassignments in a line: how many signal IDs, each kind of change counted, and the signal ID
    most spacecraft have held."""
    kinds = Counter(c["kind"] for item in items for c in item["changes"])
    most = max(items, key=lambda item: len(_holders(item)))
    counted = " · ".join(f"{n} {KIND_PLURALS.get(kind, CHANGE_KINDS[kind][1]) if n != 1 else CHANGE_KINDS[kind][1]}"
                         for kind, n in kinds.most_common())
    return (f"{reveal.count(len(items), 'signal ID')} · {counted} · most holders: {most['signal_id']}, "
            f"{len(_holders(most))} spacecraft")


def key(items, constellations=None):
    """The count of signal IDs and of each kind of change, each kind with its mark: the picture's legend. Each number
    carries its count per constellation (data-mm, read by the map: ui/components/master_map.html sections), so the map's
    filters can make it the count for the constellations shown. constellations: {svn: constellation}."""
    constellations = constellations or {}
    of = lambda item: constellations.get(item["periods"][0]["svn"], "")   # noqa: E731
    ids = Counter(of(item) for item in items)
    kinds = {kind: Counter() for kind in CHANGE_KINDS}
    for item in items:
        for change in item["changes"]:
            kinds[change["kind"]][of(item)] += 1

    def number(counts, cls="num"):
        return (f'<b class="{cls}" data-mm="{escape(json.dumps(dict(counts)), quote=True)}">'
                f'{sum(counts.values())}</b>')

    tiles = "".join(
        f'<div class="sx-k {kind}">' + tooltip.tip_html(
            f'<span class="sx-g" aria-hidden="true">{glyph}</span>{number(kinds[kind])}'
            f'<span class="small">{escape(KIND_PLURALS.get(kind, words))}</span>', escape(meaning), key="key" + kind) + '</div>'
        for kind, (glyph, words, meaning) in CHANGE_KINDS.items())
    return (f'<div class="sx-key"><div class="sx-k total">{number(ids, "big num")}'
            f'<span class="small">signal IDs held by more than one spacecraft</span></div>{tiles}</div>')
