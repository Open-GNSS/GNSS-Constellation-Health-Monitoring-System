"""The Geometry page's pictures and grids: position quality (DOP), the sky, ground tracks, orbit trends and
orbit plane spacing.

Figure builders return Plotly figures; grid builders return HTML strings for ui.surfaces.show. Names come from
outside files, so they are escaped. No Streamlit and no clock: the numbers come from ui/geometry_data.py.
"""
import json
import math
from datetime import timedelta, timezone
from functools import cache
from html import escape

import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from analysis.signed import signed
from analysis.dop_calculations import assess_dop_quality
from ui import geometry_data as gd
from ui import geometry_settings as gs
from ui import count_up, glossary, palette, reveal, surfaces, type_scale
from ui.figures.orbits_3d import LAND_FILE
from ui.orbit_age import _day_words as _day, broadcast_when
from ui import uere_settings as us
from ui.tooltip import PLOTLY_HOVER, glance, tip_html, plotly_label_backing, plotly_line, plotly_template

CLEAR = "rgba(0,0,0,0)"
AXIS = {"linecolor": palette.TRACK, "tickcolor": palette.TRACK, "gridcolor": palette.WELL, "zeroline": False}
DOP_LINES = {"GDOP": (palette.ACCENT, "solid", 3), "PDOP": (palette.INK, "solid", 1.5),
             "HDOP": (palette.MUTED, "solid", 1.5), "VDOP": (palette.MUTED, "dot", 1.5)}
BAND_LINES = [("Excellent", palette.OK, "dot"), ("Good", palette.WARN, "dot"), ("Moderate", palette.BAD, "dot"), ("Fair", palette.BAD, "dash")]
LINE_CSS = {"dot": "dotted", "dash": "dashed"}
TREND_ROW_PX = 150      # each measure's strip in a satellite's trends
TREND_PAD_PX = 110       # a trend picture's height beyond its strips: the line's room, the time axis, the margins
TREND_FORMAT = {"altitude_km": ",.1f"}   # hover numbers: km to a tenth, the rest to three places
MAP_PAD_DEG = 12
MAP_MIN_WIDE = 1.6     # the map is at least this many times as wide as it is tall
MAP_ASPECT = 2.0       # the city map's width over its height: the whole world fits it exactly (360 by 180 degrees)
# The ground map's room for its degrees, fixed (Plotly would otherwise widen it as it sees fit), so the card's height can
# be worked out from its width (map_shape_style); the rest is the map itself.
PHONE_MAP_PX = 260      # the ground map's land on the narrowest phone: names clear of each other there are clear anywhere
MAP_MARGIN = {"l": 44, "r": 8, "t": 6, "b": 38, "autoexpand": False}
LANE_PX = 50            # each satellite's lane in the timeline: its name, and under it a bar tall enough to read and to touch
LANE_BAR = 0.5          # the share of a lane its bar takes, under the name
BAND_PX = 30            # each plane's band in the in-view share...
BAND_LABEL_PX = 24      # ...and the line above it: its name in full and how many are in view now
TIME_AXIS_PX = 46       # the times above the bands and above the lanes: two lines, the hour and the date
TIME_SIDES = {"l": 24, "r": 24}  # both pictures' side margins, the same so their times line up: half a time's width, for
                                 # the first and the last time on the axis. Names sit above a band or bar, never beside it
SKETCH_PX = 60          # the spread sketches: pixels to one unit of range


def _layout(fig, height, **extra):
    fig.update_layout(**({"height": height} if height else {}), paper_bgcolor=CLEAR, plot_bgcolor=CLEAR, font={"color": palette.INK},
                      hoverlabel=PLOTLY_HOVER, **extra)
    return fig


def colour(orbit):
    """An orbit type's colour (GEO, IGSO, QZO), or a medium-orbit plane's ('MEO · plane B': palette.PLANE_COLOURS in
    gs.PLANE_ORDER, so a plane has the same colour on the map, in the sky and in the bands)."""
    if orbit in gs.ORBIT_COLOURS:
        return gs.ORBIT_COLOURS[orbit]
    plane = orbit[len(gs.PLANE_PREFIX):] if orbit.startswith(gs.PLANE_PREFIX) else None
    if plane in gs.PLANE_ORDER:
        return palette.PLANE_COLOURS[gs.PLANE_ORDER.index(plane) % len(palette.PLANE_COLOURS)]
    return gs.ORBIT_COLOURS[gs.OTHER_ORBIT]


def symbol(orbit):
    """An orbit type's mark (GEO a circle, inclined orbits a diamond); a medium-orbit plane's satellites are circles."""
    if orbit.startswith(gs.PLANE_PREFIX):
        return "circle"
    return gs.ORBIT_SYMBOLS.get(orbit, gs.ORBIT_SYMBOLS[gs.OTHER_ORBIT])


def short(name):
    """'QZS-2' for 'QZS-2 (Michibiki-2)': the label drawn beside a mark; the hover keeps the full name."""
    return name.split(" (")[0]


def by_orbit(names, types):
    """The names grouped by orbit type, GEO first, each group in the order given: [(type, [name, ...]), ...]."""
    groups = {}
    for name in names:
        groups.setdefault(types.get(name, gs.OTHER_ORBIT), []).append(name)
    return sorted(groups.items(), key=lambda item: (item[0] != "GEO", item[0]))


# ---- position quality ----

def quality(key, value, seen=0):
    """(band word, status) for one DOP value. Without a value: 'no fix' with fewer than 4 satellites in view,
    'unusable' with 4 or more (the layout is too poor to work a position out). A measure without bands: ('', 'idle')."""
    if value is None:
        return ("no fix" if seen < 4 else "unusable"), "bad"
    if key not in gs.DOP_BANDS:
        return "", "idle"
    word = assess_dop_quality(key, value)
    return word.lower(), gs.QUALITY_STATUS[word]


def should_be(key):
    """'below 5 (2 excellent)' from the configured bands, or '' for a measure without bands of its own."""
    bands = gs.DOP_BANDS.get(key)
    if not bands:
        return ""
    return f"below {bands['Good'][1]:g}, {bands['Excellent'][1]:g} excellent"


def error_tip(words, key=""):
    """words, dotted, opening what every metre figure on the page is: an approximation from this constellation alone
    (gs.POSITION_ERROR). Said once, behind the words, never as a paragraph on the page."""
    longest = max(metres for _, metres, _ in gs.POSITION_ERROR_CHECK)
    checked = "".join(f'<span>{said}</span><i class="{cls}" style="width:{100 * metres / longest:.0f}%"></i><b class="num">{metres:g} m</b>'
                      for said, metres, cls in gs.POSITION_ERROR_CHECK)
    return tip_html(escape(words), glance(gs.POSITION_ERROR_LEAD, [("", label, text) for label, text in gs.POSITION_ERROR_TIP],
                                         picture_html=f'<span class="tt-pic"><span class="pr">{checked}</span></span>',
                                         foot_html=reveal.help_foot(gs.HELP_KEY, gs.POSITION_HELP_ID)),
                    key=key)


def dop_tip(key, tag=""):
    """A DOP measure's short name, dotted, opening a card: its name in full, what it measures and what it should be
    (the configured bands). tag tells apart the same measure shown more than once on the page."""
    name, meaning = next((name, meaning) for k, name, meaning in gs.DOP_MEASURES if k == key)
    should = should_be(key)
    return tip_html(key, glance(f"{key}: {name.lower()} dilution of precision",
                                [("", "Measures", meaning)] + ([("", "Should be", should)] if should else []),
                                foot_html=glossary.foot("pdop" if key == "PDOP" else "dop")), key=tag)


def _cell(key, value, seen):
    word, status = quality(key, value, seen)
    number = "&ndash;" if value is None else f"{value:.2f}"
    return f'<span class="gc {status}"><b class="num">{number}</b><small>{escape(word) or "&nbsp;"}</small></span>'


def dop_grid(rows):
    """One line per place: satellites in view, then each DOP value with its band word."""
    head = "".join(f'<span>{dop_tip(key, "grid")}<small>{escape(should_be(key)) or "&nbsp;"}</small></span>'
                   for key, _, _ in gs.DOP_MEASURES)
    seen = tip_html("In view", glance("Satellites in view", [("", term, words) for term, words in gs.SEEN_POINTS]), key="grid")
    lines = [f'<div class="gr hd"><span>Place</span><span>{seen}<small>4 or more</small></span>{head}</div>']
    for row in rows:
        seen = "ok" if row["seen"] >= 4 else "bad"
        lines.append(f'<div class="gr"><span class="gp">{escape(row["place"])}</span>'
                     f'<span class="gc {seen}"><b class="num">{row["seen"]}</b></span>'
                     + "".join(_cell(key, row[key], row["seen"]) for key, _, _ in gs.DOP_MEASURES) + "</div>")
    return surfaces.raised(f'<div class="geo-grid" style="--n:{len(gs.DOP_MEASURES) + 1}">{"".join(lines)}</div>')


def metre_steps():
    """[(words, low, high, colour)] of the position-error scale (gs.METRE_SCALE): "under 1 m", "1-2 m", ... "25 m
    and over"."""
    out, low = [], 0.0
    for high, colour in gs.METRE_SCALE:
        words = (f"under {high:g} m" if low == 0 else f"{low:g} m and over" if high == float("inf")
                 else f"{low:g}–{high:g} m")
        out.append((words, low, high, colour))
        low = high
    return out


def metre_step(metres):
    """(words, colour) of a position error's step, or ("no position", gs.METRE_NONE) without one."""
    if metres is None:
        return "no position", gs.METRE_NONE
    words, _, _, colour = next(s for s in metre_steps() if metres < s[2])
    return words, colour


def metre_swatch(metres):
    """A small square in the step's colour, set before a number in metres; the number stays in the text colour, so it
    reads on either theme."""
    return (f'<i aria-hidden="true" style="display:inline-block;width:.7em;height:.7em;border-radius:2px;'
            f'margin-right:.3em;vertical-align:baseline;background:{metre_step(metres)[1]}"></i>')


def metres_words(metres):
    """'12 m', '6.5 m' (a tenth below 10 m), or 'no position' without one."""
    if metres is None:
        return "no position"
    return f"{metres:.1f} m" if metres < 10 else f"{metres:,.0f} m"


def _metres_figure(metres, key, waited):
    """metres_words' "6.5 m" as markup, its number counting up when it comes while the reader waits (ui/count_up.py)."""
    number, unit = metres_words(metres).rsplit(" ", 1)
    return f'{count_up.figure(number, key, waited)} {unit}'


def error_words(row):
    """A place's position error in words: its metres; 'no position' without a PDOP, or where the errors' quarter hour has none
    (window_gap); 'no data' when the daily file gives no metres for now (row["error_note"] says why)."""
    if row.get("metres") is not None:
        return metres_words(row["metres"])
    return "no position" if row["PDOP"] is None or row.get("no_position") else "no data"


def band_rows():
    """[(band word, its PDOP range)] from the configured PDOP bands."""
    return [(band, f"{low:g} to {high:g}" if high != float("inf") else f"over {low:g}")
            for band, (low, high) in gs.DOP_BANDS["PDOP"].items()]


def band_table():
    """The quality bands: band and PDOP."""
    lines = "".join(f'<div class="br"><b>{escape(band)}</b><span class="num">{dop}</span></div>' for band, dop in band_rows())
    return f'<div class="geo-bands"><div class="br hd"><span>Band</span><span>PDOP</span></div>{lines}</div>'


def _error_class(row):
    return quality("PDOP", row["PDOP"], row["seen"])


def _case_label(case, constellation):
    """(the satellites used, the frequency): the row's heading in two parts."""
    used, frequency = next((used, frequency) for kind, used, frequency in gs.CASE_ROW_LABELS if kind == case["kind"])
    return used.format(constellation=constellation), frequency


def _day_words(day):
    """'17 Dec' from '2026-12-17'; '' without one (ui/orbit_age.py)."""
    return _day(day) or ""


def _share_words(metres):
    """A term's share of the position error: '0.84 m' (hundredths below 10 m), '35 m' above."""
    return f"{metres:.2f} m" if metres < 10 else f"{metres:,.0f} m"


def source_link(href, words, spoken="", cls=""):
    """A source, as a link that opens in a new tab with a dotted underline (the dashboard's tt-src). spoken: what a
    screen reader says where the words alone do not name the source; never a hover box (the founder, 20 Dec)."""
    return (f'<a class="tt-src{" " + cls if cls else ""}" href="{escape(href, quote=True)}" target="_blank" '
            f'rel="noopener noreferrer"{f" aria-label={chr(34)}{escape(spoken, quote=True)}{chr(34)}" if spoken else ""}>'
            f'{escape(words)}</a>')


def _kind(term, dual, read, letter, guessed):
    """(kind, the kind as a tag linked to its source) for one term's row."""
    if term == "iono" and guessed:
        return "assumed", f'<span class="geo-tip-kind k-assumed">assumed</span>'
    kind, href, name = gs.CASE_KIND[term][(read.get("sis_source") or "published") if term == "sis" else dual]
    sources = read.get("sources") or {}
    if term == "sis" and href is None:   # the published paper of this constellation, or each one's for several
        papers = [gs.CASE_SIS_PAPERS[x] for x in ([letter] if letter else (read.get("models") or {})) if x in gs.CASE_SIS_PAPERS]
        href, name = papers[0][0], "; ".join(dict.fromkeys(p[1] for p in papers)) or name
    if term == "iono" and href is None:
        found = sources.get("ionosphere") or {}
        href = us.ionex_url(found.get("name"), found.get("day")) if found.get("name") and found.get("day") else None
        name = f'{us.map_name(found.get("name", ""), found.get("day"))}, {_day_words(found.get("day"))}, {name}'
    if not href:
        return kind, f'<span class="geo-tip-kind k-{kind}">{escape(kind)}</span>'
    return kind, source_link(href, kind, f"{kind}: {name}", f"geo-tip-kind k-{kind}")


# The foot of a card: a link that opens the page's help at what the errors and tags mean.
_TIP_FOOT = reveal.help_foot(gs.HELP_KEY, gs.CASE_HELP_ID)


def _tip_metres(metres):
    """A card's metres, alone on top, large and bold."""
    return f'<span class="geo-tip-num num">≈ {escape(metres_words(metres))}</span>'


def _case_tip(case, constellation):
    """One case row's card, read at a glance: on top, large, its metres and the error that weighs most now; a table of
    each error's share of the position error, its kind (measured, modelled, broadcast or
    assumed) a coloured tag linked to its source, the largest row marked; then a few short facts, every source named a
    link; definitions only in the page's help, which the foot opens. No hover box of its own inside the card."""
    dual, multi, read = case["kind"].endswith("dual"), case["kind"].startswith("multi"), case.get("read") or {}
    title = f'<span class="tt-lead">{escape(" · ".join(_case_label(case, constellation)))}</span>'
    words = _case_words(case)
    share = {t: v for t, v in (case.get("share") or {}).items() if v is not None}
    if words or not share:   # no number, or a file made before the shares: the metres alone
        why = (f'<span class="geo-tip-top"><span class="geo-tip-say">{escape(words[0])}</span></span>'
               f'<span class="geo-tip-facts"><span class="geo-tip-fact">{escape(words[1])}</span></span>'
               if words else f'<span class="geo-tip-top">{_tip_metres(case["metres"])}</span>')
        return f'<span class="geo-tip">{title}{why}{_TIP_FOOT}</span>'
    top = max(share, key=share.get)
    what = next(w for t, _, _, w in gs.CASE_TERM_ROWS if t == top)
    guessed = bool(not dual and case.get("seen") and case.get("no_map", 0) >= case["seen"])   # every one off the map
    shared = gs.CASE_TOP_SHARED if (top == "tropo" or (top == "iono" and not dual and not guessed)) else ""
    lead = gs.CASE_TOP.format(what=what, share=_share_words(share[top]), shared=shared)
    letter = None if multi else read.get("letter")
    rows = ""
    for term, label, _, _ in gs.CASE_TERM_ROWS:
        if term not in share:
            continue
        _, tag = _kind(term, dual, read, letter, guessed)
        rows += (f'<span class="geo-tip-row{" top" if term == top else ""}">'
                 f'<span class="geo-tip-name">{escape(label)}</span>'
                 f'<span class="num">{_share_words(share[term])}</span>{tag}</span>')
    sources = read.get("sources") or {}
    facts = [escape(gs.CASE_FACT_SATELLITES.format(seen=case["seen"], used=case["used"],
                                                   constellations=case["constellations"]))]
    if file_words(read):
        facts.append(escape(_counted_then(case)))
    found = sources.get("ionosphere") or {}
    if not dual and found.get("name") and not guessed:   # no satellite on the map: it gave this case nothing
        where = us.ionex_url(found["name"], found.get("day")) if found.get("day") else None
        shown = us.map_name(found["name"], found.get("day"))
        name = source_link(where, shown) if where else escape(shown)
        facts.append(escape(gs.CASE_FACT_MAP).replace("{map_name}", name).replace(
            "{map_day}", escape(_day_words(found.get("day")))))
    galileo = (read.get("models") or {}).get("E") or {}
    if not dual and (multi or letter == "E") and galileo.get("iono_model") not in (None, us.IONO_MODEL["E"]):
        facts.append(escape(gs.CASE_FACT_GALILEO))
    if read.get("km"):
        facts.append(escape(gs.CASE_FACT_NEAREST.format(km=read["km"])))
    if not dual and case.get("no_map"):
        facts.append(escape(gs.CASE_FACT_NO_MAP.format(n=case["no_map"])))
    if case.get("sis_assumed"):
        facts.append(escape(gs.CASE_FACT_SIS_ASSUMED.format(n=case["sis_assumed"])))
    if case.get("flagged"):
        facts.append(escape(gs.CASE_FACT_FLAGGED.format(names=", ".join(case["flagged"]))))
    if multi and case.get("missing"):
        facts.append(escape(gs.CASE_MISSING.format(parts=case["missing"])))
    if dual:
        facts.append(escape(gs.CASE_FACT_BANDS.format(qualified=case["used"], counted=case["counted"], day=case["day"])))
    facts.append(escape(gs.CASE_FACT_CHECK).replace("{what}", gs.CASE_CHECKED[multi]).replace(
        "{station}", source_link(*gs.CASE_CHECK_LINK)))
    return (f'<span class="geo-tip">{title}<span class="geo-tip-top">{_tip_metres(case["metres"])}'
            f'<span class="geo-tip-say">{escape(lead)}</span></span>'
            f'<span class="geo-tip-table">{rows}</span><span class="geo-tip-facts">'
            + "".join(f'<span class="geo-tip-fact">{fact}</span>' for fact in facts)
            + f'</span>{_TIP_FOOT}</span>')


def file_words(read):
    """(word, reason) when the daily position-error file gives no number for now (gs.CASE_NO_FILE); None when it does."""
    if read.get("status") not in gs.CASE_NO_FILE:
        return None
    word, why = gs.CASE_NO_FILE[read["status"]]
    return word, why.format(day=_day_words(read.get("day")), mask=read.get("mask", 0), differ=read.get("differ", ""))


def error_note(read, row):
    """Why a place has no metres from the daily file now, or None: the file itself (file_words), nothing left to count,
    or the errors' quarter hour without a position where the page has one now (window_note)."""
    said, alone = file_words(read), read["cases"].get("own_single", {})
    if said:
        return said[1]
    if window_gap(read, row):
        return window_note(alone.get("seen", 0), read["at"])
    return gs.CASE_NO_DATA_NONE_LEFT[1] if row["PDOP"] is not None and alone.get("no_data") else None


def window_gap(read, row):
    """Whether the quarter hour the errors are worked out for has no position where the page has one now."""
    alone = read["cases"].get("own_single", {})
    return (not file_words(read) and row["PDOP"] is not None and not alone.get("no_data") and alone.get("metres") is None)


def window_note(seen, at):
    """Why the errors' quarter hour, `at`, gives no position where the page has one now: too few counted, or a layout too poor."""
    why = (gs.CASE_NO_POSITION_FEW[1].format(seen=seen, needed=gs.MIN_FOR_FIX).replace("in view", "counted")
           if seen < gs.MIN_FOR_FIX else gs.CASE_NO_POSITION_LAYOUT[1])
    return gs.CASE_WINDOW_NO_POSITION.format(at=at, why=why)


def _case_words(case):
    """(the word in the number's place, the reason under it) where a case has no number; None where it has one."""
    read = case.get("read") or {}
    if file_words(read) and case.get("metres") is None:
        return file_words(read)
    if case.get("no_data") == "unreadable":
        return gs.CASE_NO_DATA_UNREADABLE
    if case.get("no_data"):
        if not case["kind"].endswith("dual"):
            return gs.CASE_NO_DATA_NONE_LEFT
        word, why = gs.CASE_NO_DATA_NO_DUAL
        return word, why.format(day=case["day"])
    if case.get("metres") is not None:
        return None
    seen = case["seen"] if case.get("live_seen") is None else case["live_seen"]   # the page's, where it has no position
    if case["kind"].startswith("multi"):
        word, why = gs.CASE_NO_POSITION_MULTI
        return word, why.format(seen=seen)
    if seen < gs.MIN_FOR_FIX:
        word, why = gs.CASE_NO_POSITION_FEW
        return word, why.format(seen=seen, needed=gs.MIN_FOR_FIX)
    return gs.CASE_NO_POSITION_LAYOUT


def _counted_then(case):
    """The time a multi-constellation error is for and when it was worked out, where this constellation's satellites have changed since."""
    return gs.CASE_COUNTED_THEN.format(at=case["read"].get("at"), made=broadcast_when(case["read"].get("made")))


def case_rows(cases, constellation, card_label, waited=False):
    """The four position-error cases under a place card's big number, between hairlines: each a heading in two parts
    (the satellites used, stronger; the frequency, quieter), whose card defines the terms and names the sources; then
    on the right its metres after a square in its step's colour (metre_step), or "no data" / "no position" in grey in the
    same place, with the reason on a small line under it."""
    lines = ""
    for case in cases:
        used, frequency = _case_label(case, constellation)
        figure = f"geo {constellation} {card_label} {case['kind']}"
        heading = tip_html(f'<b>{escape(used)}</b><span>{escape(frequency)}</span>', _case_tip(case, constellation),
                           key=f"{card_label}_{case['kind']}")
        words = _case_words(case)
        file_level = file_words(case.get("read") or {})   # said once, under the card's big number; here in the card
        if words:
            why = "" if file_level else f'<small>{escape(words[1])}</small>'
            value = (f'<span class="geo-case-value"><span class="geo-case-num num idle">{escape(words[0])}</span>'
                     f'{why}</span>')
        else:
            value = (f'<span class="geo-case-value"><span>{metre_swatch(case["metres"])}<span class="geo-case-num num">'
                     f'&asymp; {_metres_figure(case["metres"], figure, waited)}</span></span>'   # one line: square, number
                     + (f'<small>{escape(_counted_then(case))}</small>' if file_level else "") + '</span>')
        lines += f'<div class="geo-case"><span class="geo-case-head">{heading}</span>{value}</div>'
    return f'<div class="geo-cases">{lines}</div>'


def place_card(label, row, cases=None, constellation="", waited=False):
    """One place's card: its name and where it is, the position error in metres (with the four cases under it, when
    given: case_rows), and the satellites in view."""
    word, status = _error_class(row)
    metres = error_words(row)
    note = f'<small>{escape(row["error_note"])}</small>' if row.get("metres") is None and row.get("error_note") else (
        f'<small>{escape(gs.CASE_NEAREST.format(km=row["read_km"]))}</small>' if row.get("read_km") else "")
    fix = "no position: fewer than 4 in view" if row["PDOP"] is None and row["seen"] < 4 else (
        "no position: layout too poor" if row["PDOP"] is None else f"{word}")
    case_block = case_rows(cases, constellation, label, waited) if cases else ""
    figure = f"geo {constellation} {label}"
    return (f'<div class="geo-place {status}"><small>{escape(label)}</small><b class="gp">{escape(row["place"])}</b>'
            f'<small>{latlon_words(row["lat"], row["lon"])}</small>'
            f'<span>{metre_swatch(row["metres"]) if row.get("metres") is not None else ""}'   # one line: square, number
            f'<span class="geo-metres num{" idle" if metres == "no data" or row.get("no_position") else ""}">'   # no verdict on now: grey
            f'{"&asymp; " + _metres_figure(row["metres"], figure, waited) if row.get("metres") is not None else escape(metres)}</span></span>'
            f'{note}<small>{error_tip("expected position error", key=label)}</small>'
            f'{case_block}'
            f'<span>{count_up.figure(row["seen"], f"{figure} seen", waited)} satellite{"" if row["seen"] == 1 else "s"} in view {surfaces.chip(fix, status)}</span>'
            f'{_served_test(row["PDOP"])}</div>')


def _served_test(pdop):
    """The PDOP against the limit a place needs to count as served on Overview; '' with no position."""
    if pdop is None:
        return ""
    from ui.nutshell_settings import GEO_MAX_PDOP
    side = "within" if pdop <= GEO_MAX_PDOP else "over"
    return f'<small>{escape(gs.SERVED_TEST.format(pdop=pdop, side=side, limit=GEO_MAX_PDOP))}</small>'


def dop_summary(rows):
    """The DOP table's line: places without a position, and those whose PDOP is over the served limit."""
    from ui.nutshell_settings import GEO_MAX_PDOP
    unfixed = sum(row["PDOP"] is None for row in rows)
    over = sum(row["PDOP"] is not None and row["PDOP"] > GEO_MAX_PDOP for row in rows)
    said = [f"{unfixed} without a position" if unfixed else "a position at every place now"]
    if over:
        said.append(gs.DOP_SUMMARY_OVER.format(limit=GEO_MAX_PDOP, n=over))
    return " · ".join(said)


def compare_words(you, other):
    """One line: how the two places' position error compare, in plain words."""
    a, b = you.get("metres"), other.get("metres")
    if you["PDOP"] is None or other["PDOP"] is None:
        return "At least one of the two places has no position now, so they cannot be compared."
    if a is None or b is None:
        return "No position error for now to compare the two places by."
    if max(a, b) <= gs.SAME_RATIO * min(a, b):   # multiplied, so a zero error never divides
        return f"{you['place']} and {other['place']} are about equally well pinned down."
    better, worse = (you, other) if a < b else (other, you)
    if not better["metres"]:
        return f"{better['place']} is pinned down more tightly than {worse['place']}."
    return (f"{better['place']} is pinned down about {worse['metres'] / better['metres']:.1f} times more tightly "
            f"than {worse['place']}.")


def later(words):
    """Words still to come: their usual ones, unseen, keep the room (.later in ui/theme.css)."""
    return f'<span class="later" aria-hidden="true">{escape(words)}</span>'


def waiting_card(label, place, at, constellation, known=True):
    """place_card's own layout while its numbers are worked out: a 00 for each, and what is known already. place, at: the
    place and its (latitude, longitude); with known False, only a likely one, whose name is not shown."""
    from ui.nutshell_settings import GEO_MAX_PDOP
    said = escape if known else later
    swatch = '<i aria-hidden="true" style="display:inline-block;width:.7em;height:.7em;border-radius:2px;margin-right:.3em;background:var(--well)"></i>'
    metres = f'{swatch}<span class="{{}} num idle">&asymp; {count_up.TO_COME} m</span>'
    cases = "".join(f'<div class="geo-case"><span class="geo-case-head"><span class="tt"><span class="tt-trigger"><b>{escape(used)}</b>'
                    f'<span>{escape(frequency)}</span></span></span></span><span class="geo-case-value"><span>{metres.format("geo-case-num")}</span></span></div>'
                    for used, frequency in (_case_label({"kind": kind}, constellation) for kind, *_ in gs.CASE_ROW_LABELS))
    listed = place in gs.CITIES   # the file has its own point for each of these; for another place, the nearest one's distance is said
    return (f'<div class="geo-place idle" aria-busy="true"><small>{escape(label)}</small><b class="gp">{said(place)}</b>'
            f'<small>{said(latlon_words(*at))}</small><span>{metres.format("geo-metres")}</span>'
            f'{"" if listed else f"<small>{later(gs.CASE_NEAREST.format(km=100))}</small>"}'
            f'<small>{error_tip("expected position error", key=label)}</small><div class="geo-cases">{cases}</div>'
            f'<span>{count_up.TO_COME} satellites in view <span class="chip idle">{later("good")}</span></span>'
            f'<small>{later(gs.SERVED_TEST.format(pdop=1.5, side="within", limit=GEO_MAX_PDOP))}</small></div>')


def waiting_cards(you, other, constellation):
    """place_cards' layout before its numbers. you, other: waiting_card's (place, at, known)."""
    cards = (waiting_card(gs.YOU_LABEL, *you[:2], constellation, you[2]) + waiting_card(gs.COMPARE_LABEL, *other[:2], constellation, other[2]))
    line = f"{other[0]} is pinned down about 1.5 times more tightly than {you[0]}."
    return f'<div class="geo-places">{cards}</div><p class="geo-say">{later(line)}</p>'


def waiting_picker(label):
    """The place wheel's own outline (ui/components/reel), until the place it stands at is known."""
    return f'<div class="geo-pick-later"><small>{escape(label)}</small><i class="later" aria-hidden="true"></i></div>'


WAITING_MAP = '<div class="geo-map-later later" aria-hidden="true"></div>'


def place_cards(you, other, cases=None, constellation="", waited=False):
    """The two places side by side (one under the other on a phone), and the line that compares them. cases:
    {place: [the four cases]}, as views/geometry.py builds them; None for none. waited: their numbers count up."""
    cases = cases or {}
    cards = (place_card(gs.YOU_LABEL, you, cases.get(you["place"]), constellation, waited)
             + place_card(gs.COMPARE_LABEL, other, cases.get(other["place"]), constellation, waited))
    return f'<div class="geo-places">{cards}</div><p class="geo-say">{escape(compare_words(you, other))}</p>'


def quality_legend():
    """[(status, symbol, words)]: what each dot's colour and shape say: its PDOP's band, as the DOP table colours it."""
    bands = gs.DOP_BANDS["PDOP"]
    ok, warn = bands["Good"][1], bands["Moderate"][1]
    return [("ok", "circle", f"PDOP under {ok:g}"), ("warn", "diamond", f"{ok:g} to {warn:g}"),
            ("bad", "square", f"over {warn:g}, or no position")]


def quality_map(rows, you, other, ranges):
    """The land, each city a dot coloured (and shaped) by its position error now, and the two chosen places ringed and
    named beside the ring on a backing, towards the nearer edge so they stay off the dots. rows: gd.dop_rows for the
    cities shown. ranges: (x_range, y_range) from map_ranges, in the card's shape (MAP_ASPECT), so land fills the plot."""
    land_x, land_y = _land()
    fig = go.Figure(go.Scatter(x=land_x, y=land_y, mode="lines", fill="toself", fillcolor=palette.FILL, opacity=0.6,
                               line={"color": palette.TRACK, "width": 0.5}, hoverinfo="skip", showlegend=False))
    for status, symbol, words in quality_legend():
        mine = [r for r in rows if _error_class(r)[1] == status]
        fig.add_trace(go.Scatter(
            x=[r["lon"] for r in mine], y=[r["lat"] for r in mine], mode="markers", name=words, showlegend=False,
            marker={"symbol": symbol, "size": 11, "color": {"ok": palette.OK, "warn": palette.WARN, "bad": palette.BAD}[status],
                    "line": {"color": palette.PLATFORM, "width": 1}},
            customdata=[[escape(r["place"]), r["seen"], error_words(r), _error_class(r)[0]] for r in mine],
            hovertemplate=plotly_template("%{customdata[0]}", ("In view", "%{customdata[1]} satellites"),
                                          ("Expected error", "%{customdata[2]}"), ("Quality", "%{customdata[3]}"))))
    middle = [(ranges[0][0] + ranges[0][1]) / 2, (ranges[1][0] + ranges[1][1]) / 2]
    for label, row, line in ((gs.YOU_LABEL, you, palette.ACCENT), (gs.COMPARE_LABEL, other, palette.INK)):
        fig.add_trace(go.Scatter(x=[row["lon"]], y=[row["lat"]], mode="markers", name=label, hoverinfo="skip",
                                 showlegend=False, marker={"symbol": "circle-open", "size": 22, "color": line, "line": {"width": 3}}))
        left, up = row["lon"] < middle[0], row["lat"] >= middle[1]   # the label goes outwards, away from the middle
        fig.add_annotation(x=row["lon"], y=row["lat"], text=f"<b>{escape(gs.city_short(row['place']))}</b>", showarrow=False,
                           xanchor="right" if left else "left", yanchor="bottom" if up else "top",
                           xshift=-16 if left else 16, yshift=10 if up else -10,
                           font={"color": line, "size": type_scale.LEVELS["small"][1]}, **plotly_label_backing())
    fig.update_xaxes(range=ranges[0], ticksuffix="°", showgrid=True, constrain="domain", **AXIS)
    fig.update_yaxes(range=ranges[1], ticksuffix="°", showgrid=True, scaleanchor="x", constrain="domain", **AXIS)
    return _layout(fig, None, margin={"l": 40, "r": 4, "t": 4, "b": 24}, hovermode="closest", dragmode=False, showlegend=False)


def quality_legend_html():
    """What the map's marks mean, in a row above it that wraps on a phone: each mark as the map draws it, with its words."""
    marks = [(palette.css({"ok": palette.OK, "warn": palette.WARN, "bad": palette.BAD}[status]), words, symbol)
             for status, symbol, words in quality_legend()]
    marks += [(palette.css(palette.ACCENT), gs.YOU_LABEL, "ring"), (palette.css(palette.INK), gs.COMPARE_LABEL, "ring")]
    shape = {"circle": "swatch", "diamond": "swatch diamond", "square": "swatch square", "ring": "swatch ring"}
    items = "".join(f'<li><span class="{shape[mark]}" style="--c:{colour};background:{colour}"></span>{escape(words)}</li>'
                    for colour, words, mark in marks)
    lead = f'<li class="lead">{dop_tip("PDOP", "legend")} now</li>'
    return f'<ul class="geo-legend" aria-label="Map key">{lead}{items}</ul>'


def map_ranges(key_points, picks):
    """(x_range, y_range) for the map: wide enough for the key places and the picks with a margin, and exactly
    MAP_ASPECT times as wide as tall, so with equal degrees on both axes the land fills the plot to its edges. The
    whole world when the places spread over more than half of it. Kept inside -180 to 180 and -90 to 90."""
    lats = [lat for lat, _ in [*key_points, *picks]]
    lons = [lon for _, lon in [*key_points, *picks]]
    pad = gs.MAP_REGION_PAD_DEG
    width = max(max(lons) - min(lons) + 2 * pad, (max(lats) - min(lats) + 2 * pad) * MAP_ASPECT, gs.MAP_MIN_SPAN_DEG)
    if width >= 360 * 0.6:
        return [-180, 180], [-90, 90]
    height = width / MAP_ASPECT
    def fit(low, high, span, limit):
        start = (low + high) / 2 - span / 2
        start = max(-limit, min(limit - span, start))
        return [start, start + span]
    return fit(min(lons), max(lons), width, 180), fit(min(lats), max(lats), height, 90)


def _satellite(angle, size):
    return size * math.cos(math.radians(angle)), size * math.sin(math.radians(angle))


def _crossing(first, second, r1, r2):
    """The point nearer the origin where the circle of radius r1 about `first` meets the one of radius r2 about `second`."""
    (x1, y1), (x2, y2) = first, second
    d = math.hypot(x2 - x1, y2 - y1)
    a = (r1 ** 2 - r2 ** 2 + d ** 2) / (2 * d)
    h = math.sqrt(max(r1 ** 2 - a ** 2, 0))
    mid_x, mid_y = x1 + a * (x2 - x1) / d, y1 + a * (y2 - y1) / d
    points = [(mid_x + h * (y2 - y1) / d, mid_y - h * (x2 - x1) / d), (mid_x - h * (y2 - y1) / d, mid_y + h * (x2 - x1) / d)]
    return min(points, key=lambda p: math.hypot(*p))


def where_you_could_be(angles, size=2.0, spread_m=0.16):
    """The patch where the receiver could be: the four corners where the edges of two satellites' distance rings
    (each `spread_m` either side of its distance, `size`) cross, in order round the patch."""
    first, second = (_satellite(angle, size) for angle in angles)
    return [_crossing(first, second, size + one, size + other) for one, other in
            ((spread_m, spread_m), (spread_m, -spread_m), (-spread_m, -spread_m), (-spread_m, spread_m))]


def overlap_area(angles):
    """The patch's area, by the shoelace formula: smaller is a tighter position."""
    corners = where_you_could_be(angles)
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(corners, corners[1:] + corners[:1]))) / 2


def _ring(angle, size, spread_m, steps=60):
    """One satellite's ring of distance as a polygon: the arc of radius size - spread_m to size + spread_m about it,
    for 60 degrees either side of the direction to the receiver."""
    cx, cy = _satellite(angle, size)
    turns = [math.radians(angle + 180 + 60 * (2 * i / steps - 1)) for i in range(steps + 1)]
    outer = [(cx + (size + spread_m) * math.cos(t), cy + (size + spread_m) * math.sin(t)) for t in turns]
    inner = [(cx + (size - spread_m) * math.cos(t), cy + (size - spread_m) * math.sin(t)) for t in reversed(turns)]
    return outer + inner + outer[:1]


def spread_svg(angles, title, size=2.0, spread_m=0.16):
    """Two satellites at these angles above the horizon, each with its ring of range (the range error as the ring's
    width), the receiver on the ground line, and the lit patch where the rings cross: where the receiver could be. An
    SVG for surfaces.picture (the page's st.html drops inline SVG), in palette colours so the light copy swaps them."""
    left, top, bottom = -size * 1.7, size * 1.25, -size * 0.35

    def xy(x, y):
        return f"{(x - left) * SKETCH_PX:.1f},{(top - y) * SKETCH_PX:.1f}"

    def shape(points, fill, extra=""):
        return f'<polygon points="{" ".join(xy(x, y) for x, y in points)}" fill="{fill}"{extra}/>'

    def text(x, y, words, anchor="middle"):
        return (f'<text x="{(x - left) * SKETCH_PX:.1f}" y="{(top - y) * SKETCH_PX:.1f}" text-anchor="{anchor}" '
                f'font-size="13" fill="{palette.INK}">{escape(words)}</text>')

    width, height = 2 * -left * SKETCH_PX, (top - bottom) * SKETCH_PX
    parts = [shape(_ring(angle, size, spread_m), palette.TRACK) for angle in angles]
    parts.append(shape(where_you_could_be(angles, size, spread_m), palette.WARN, f' stroke="{palette.WARN}" stroke-width="2"'))
    (x0, y0), (x1, y1) = (xy(left, 0).split(","), xy(-left, 0).split(","))
    parts.append(f'<line x1="{x0}" y1="{y0}" x2="{x1}" y2="{y1}" stroke="{palette.MUTED}"/>')
    for n, angle in enumerate(angles, 1):
        x, y = _satellite(angle, size)
        (ax, ay), (bx, by) = xy(0, 0).split(","), xy(x, y).split(",")
        parts.append(f'<line x1="{ax}" y1="{ay}" x2="{bx}" y2="{by}" stroke="{palette.MUTED}" stroke-dasharray="2 4"/>')
        corner = 0.09
        parts.append(shape([(x, y + corner), (x + corner, y), (x, y - corner), (x - corner, y)], palette.ACCENT))
        parts.append(text(x + (0.12 if x >= 0 else -0.12), y + 0.1, f"satellite {n}", "start" if x >= 0 else "end"))
    cx, cy = xy(0, 0).split(",")
    parts.append(f'<circle cx="{cx}" cy="{cy}" r="5" fill="{palette.INK}"/>')
    parts.append(text(0, -0.5, "receiver"))
    times = overlap_area(angles) / overlap_area(gs.SPREAD_ANGLES)
    label = f"{title}: the patch where the receiver could be is {times:.0f} times the spread one's area"
    return (f'<svg viewBox="0 0 {width:.0f} {height:.0f}" font-family="{escape(palette.FONT, quote=True)}" role="img" '
            f'aria-label="{escape(label, quote=True)}">{"".join(parts)}</svg>')


def spread_pictures():
    """The two sketches side by side, each under its title: spread across the sky, then bunched together."""
    cells = "".join(f'<figure class="geo-sketch"><figcaption>{escape(title)}</figcaption>'
                    f'{surfaces.picture(spread_svg(angles, title))}</figure>'
                    for title, angles in zip(gs.SPREAD_TITLES, (gs.SPREAD_ANGLES, gs.BUNCHED_ANGLES)))
    return f'<div class="geo-sketches">{cells}</div>'


def too_few_line(constellation, names, choice, more=False):
    """When the satellites counted number fewer than the 4 a position needs, one line saying so for the whole
    constellation, the count's names in a tooltip. '' with 4 or more. choice: gs.SATELLITE_CHOICES' word; more: satellites are set aside that All would add."""
    if len(names) >= gs.MIN_FOR_FIX:
        return ""
    count = f"{len(names)} satellite{'' if len(names) == 1 else 's'}"
    kind = "in service" if choice == gs.SATELLITE_CHOICES[0] else "counted"
    listed = tip_html(escape(count), glance(f"{constellation}: {count} {kind} now", [("", n, "") for n in names]),
                      key=constellation)
    hint = f" {gs.CHOOSE_ALL}" if more and choice == gs.SATELLITE_CHOICES[0] else ""
    return (f'<p class="geo-say">{escape(constellation)} has {listed} {kind} now, and a position needs {gs.MIN_FOR_FIX}, '
            f'so no place gets a position from {escape(constellation)} alone today.{escape(hint)}</p>')


def place_line(row, now=True):
    """One place's state in a line, as markup: satellites in view, the error in metres (its words opening what that
    figure is) and its band. At another moment than now: its PDOP, worked out from the satellites the sky then shows."""
    word, _ = _error_class(row)
    start = f"{escape(row['place'])}: {row['seen']} in view{' now' if now else ''}, "
    if row["PDOP"] is None:
        return start + ("fewer than the 4 a position needs." if row["seen"] < 4 else "but spread too poorly for a position.")
    if not now:
        return start + f"PDOP {row['PDOP']:.2f} ({word})."
    if row.get("metres") is None:
        why = f" ({escape(row['error_note'])})" if row.get("error_note") else ""
        return start + f"PDOP {row['PDOP']:.1f} ({word}); {error_tip('position error', key=row['place'])}: {error_words(row)}{why}."
    nearest = f", {escape(gs.CASE_NEAREST.format(km=row['read_km']))}" if row.get("read_km") else ""
    return start + f"{error_tip('position error', key=row['place'])} about {metres_words(row['metres'])}{nearest} ({word})."


def gdop_summary(series):
    """Best, worst and average GDOP over the series, with their band words, as tiles; '' when there is none."""
    values = series["GDOP"].dropna()
    if values.empty:
        return ""
    tiles = []
    for label, value in (("Best", values.min()), ("Worst", values.max()), ("Average", values.mean())):
        word, status = quality("GDOP", value)
        tiles.append(f'<div class="tile {status}"><div class="n">{label} {dop_tip("GDOP", label)}</div>'
                     f'<div class="s num {status}">{value:.2f}</div>{surfaces.chip(word, status)}</div>')
    return f'<div class="tiles geo-three">{"".join(tiles)}</div>'


def band_key():
    """What the lines across the DOP chart are, in a row above it that wraps on a phone, as the maps' keys."""
    items = "".join(f'<li><span aria-hidden="true" style="width:18px;border-top:2px {LINE_CSS[dash]} {palette.css(colour)}"></span>'
                    f'{escape(band.lower())} below {gs.DOP_BANDS["GDOP"][band][1]:g}</li>' for band, colour, dash in BAND_LINES)
    return f'<ul class="geo-legend" aria-label="Chart key"><li class="lead">GDOP</li>{items}</ul>'


def dop_trend(series, place):
    """GDOP, PDOP, HDOP and VDOP at one place over time, the band edges marked, and satellites in view under it."""
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.72, 0.28], vertical_spacing=0.06)
    for key, (colour, dash, width) in DOP_LINES.items():
        fig.add_trace(go.Scatter(x=series["time"], y=series[key], name=key, mode="lines",
                                 line={"color": colour, "dash": dash, "width": width},
                                 hovertemplate=plotly_line(key, "%{y:.2f}") + "<extra></extra>"), row=1, col=1)
    for band, colour, dash in BAND_LINES:   # named in band_key: on the lines, high values pushed the names into each other
        edge = gs.DOP_BANDS["GDOP"][band][1]
        fig.add_hline(y=edge, row=1, col=1, line={"color": colour, "width": 1, "dash": dash}, opacity=0.7, layer="above")
    fig.add_trace(go.Bar(x=series["time"], y=series["seen"], name="In view", marker={"color": palette.FILL},
                         hovertemplate=plotly_line("In view", "%{y}") + "<extra></extra>", showlegend=False), row=2, col=1)
    fig.update_xaxes(type="date", showgrid=False, hoverformat="<b>%d %b %Y %H:%M UTC</b>",
                     **{k: v for k, v in AXIS.items() if k != "gridcolor"})
    fig.update_yaxes(rangemode="tozero", showgrid=True, **AXIS)
    fig.update_yaxes(title_text=f"DOP at {place}", row=1, col=1)
    fig.update_yaxes(title_text="in view", row=2, col=1, dtick=2)
    fig.update_xaxes(title_text="UTC", row=2, col=1)
    return _layout(fig, 460, margin={"l": 60, "r": 16, "t": 40, "b": 30}, hovermode="x unified",
                   legend={"orientation": "h", "x": 0, "y": 1.1, "bgcolor": CLEAR})


# ---- sky view (drawn by ui/components/sky_view.py) ----

def gdop_words(gdop):
    """'GDOP 2.10, excellent', or 'no position' without one."""
    return "no position" if gdop is None else f"GDOP {gdop:.2f}, {quality('GDOP', gdop)[0]}"


# ---- when each satellite is next in view ----

def latlon_words(lat, lon, places=2):
    """'28.61° N, 77.21° E': a place in words, for headings and hovers."""
    lat, lon = round(lat, places) + 0.0, round(lon, places) + 0.0   # + 0.0: no "0.0° S" for a hair south
    return f"{abs(lat):.{places}f}° {'N' if lat >= 0 else 'S'}, {abs(lon):.{places}f}° {'E' if lon >= 0 else 'W'}"


def clock_words(when, zone):
    """'20 Oct 14:20 IST · 08:50 UTC': the viewer's time and UTC (UTC alone for a viewer on UTC)."""
    local = when.astimezone(zone)
    if not local.utcoffset():
        return f"{when.day} {when:%b %H:%M} UTC"
    utc = f"{when:%H:%M} UTC" if local.date() == when.date() else f"{when.day} {when:%b %H:%M} UTC"
    return f"{local.day} {local:%b %H:%M} {local.tzname()} · {utc}"


def next_summary(rows, now, zone):
    """The timeline's one line: how many are in view now, how many never set in the span, and the next to come into view."""
    seen = sum(r["in_view"] for r in rows)
    always = sum(bool(r.get("throughout")) for r in rows)
    rising = sorted(((rise, r) for r in rows if not r["in_view"] for rise in [gd.next_rise(r, now)] if rise),
                    key=lambda pair: pair[0])
    soonest = f" · next: {short(rising[0][1]['satellite'])} {clock_words(rising[0][0], zone)}" if rising else ""
    return f"{seen} of {len(rows)} in view now" + (f" · {always} {gs.IN_VIEW_THROUGHOUT}" if always else "") + soonest


def nothing_rises_or_sets(rows):
    """True when no satellite rises or sets in the span: each is above the elevation mask throughout it or below the
    mask throughout it (and there is at least one). Then there is nothing for the in-view pictures to draw."""
    return bool(rows) and all(row.get("throughout") or not row["windows"] for row in rows)


def steady_view_line(constellation, rows, mask, place, choice):
    """(words, status): the one line that stands in for the in-view pictures when nothing_rises_or_sets (a regional
    constellation seen from inside its service area: all in view, all the time). How many stay above the elevation
    mask for the whole span, with the mask used and the span in hours, and which stay below it. choice:
    gs.SATELLITE_CHOICES' word."""
    kind = " in service" if choice == gs.SATELLITE_CHOICES[0] else ""
    below = [short(row["satellite"]) for row in rows if not row["windows"]]
    up, total = len(rows) - len(below), len(rows)
    span = f"the whole {2 * gs.SHARE_HOURS} hours ({gs.SHARE_HOURS} h back, {gs.SHARE_HOURS} h ahead)"
    at = f"the {mask:g}° elevation mask at {place}"
    if not up:
        none = f"None of the {total} {constellation} satellites" if total > 1 else f"The one {constellation} satellite"
        return f"{none}{kind} {'rises' if total > 1 else 'never rises'} above {at} in {span}.", "idle"
    if below:
        stay = "stays" if len(below) == 1 else "stay"
        return (f"{up} of {total} {constellation} satellites{kind} stay{'s' if up == 1 else ''} above {at} for {span}; "
                f"{', '.join(below)} {stay} below it. None rises or sets."), "idle"
    who = f"All {total} {constellation} satellites{kind} stay" if total > 1 else f"The one {constellation} satellite{kind} stays"
    return f"{who} above {at} for {span}: none rises or sets.", "ok"


def _wall(when, zone):
    """The clock time in the viewer's zone as a plain datetime: Plotly's axis shows its numbers as written."""
    return when.astimezone(zone).replace(tzinfo=None)


def _utc(when):
    """A moment on the timeline's axis: UTC without a zone, so every bar's start and length agree across a clock change
    in the reader's zone (only the axis labels are written in that zone)."""
    return when.astimezone(timezone.utc).replace(tzinfo=None)


def _tick_hours(span):
    """A time under the axis every 6 hours over a day, every 12 over longer, so a phone's width holds them."""
    return 6 if span <= 24 else 12


def _time_axis(now, zone, hours, before_hours):
    """The in-view pictures' time axis: (tick values, tick words), a tick every _tick_hours counted from now, so one
    falls on now, in the reader's clock. That one reads "now" in the accent colour over its time: the word is at the
    top of the axis, on the line for now, where no other picture can reach it."""
    step = _tick_hours(before_hours + hours)
    whens = [now + timedelta(hours=h) for h in range(-(before_hours // step) * step, hours + 1, step)]
    words = [f"{_wall(t, zone):%H:%M<br>%d %b}" for t in whens]
    words[before_hours // step] = f"<span style='color:var(--accent-ink)'><b>now</b><br>{_wall(now, zone):%H:%M}</span>"
    return [_utc(t) for t in whens], words


def _now_line(fig, now):
    """The line for now, down the whole picture: the accent colour on a wider edge of the surface colour, so it shows
    on a band or a bar of any colour (a geostationary one is the accent colour itself)."""
    for tint, width in ((palette.PLATFORM, 6), (palette.ACCENT, 2)):
        fig.add_shape(type="line", x0=_utc(now), x1=_utc(now), y0=0, y1=1, yref="paper", line={"color": tint, "width": width})


def _lane_names(rows):
    names = [short(r["satellite"]) for r in rows]
    return [r["satellite"] if names.count(n) > 1 else n for r, n in zip(rows, names)]


def view_timeline(rows, types, now, zone, hours=gs.NEXT_HOURS, before_hours=0):
    """One lane per satellite from `before_hours` before now to `hours` after it: its name and its orbit type or plane
    in full above, and under them a bar for each stretch above the elevation mask. A bar carries one time, said for
    what it is: "rises 20:38" at its start, or "sets 04:10" at its end when the satellite was already in view as the
    picture starts. The bar under way now is drawn in two parts that meet at the line for now, its rise before the line
    and its set after it, so the line never runs through a time. A time that does not fit its bar is left to the
    hover. A satellite that never sets in the span has no bar, only the words "in view throughout". Lanes grouped by
    orbit type or plane (by_orbit), in
    gd.timeline_order within each: in view now first, then the next rise. Each lane is LANE_PX tall, so the picture
    grows with the number of satellites and the page scrolls. The side margins are share_bands' own, so the two
    pictures' times line up."""
    rows = gd.timeline_order(rows, now)
    groups = [group for group, _ in by_orbit([row["satellite"] for row in rows], types)]
    rows = sorted(rows, key=lambda row: groups.index(types.get(row["satellite"], gs.OTHER_ORBIT)))   # by plane, kept in order
    names = _lane_names(rows)
    lanes = [f"{name} · {gs.group_short(types.get(row['satellite'], gs.OTHER_ORBIT))}" for row, name in zip(rows, names)]
    first, last = now - timedelta(hours=before_hours), now + timedelta(hours=hours)
    small = type_scale.LEVELS["small"][1]
    fig = go.Figure()
    # a rise time is written at its bar's start, a set time at its bar's end: a trace for each
    bars = {anchor: {"y": [], "base": [], "x": [], "text": [], "colour": [], "hover": []} for anchor in ("start", "end")}
    for at, (row, lane, name) in enumerate(zip(rows, lanes, names)):
        orbit = types.get(row["satellite"], gs.OTHER_ORBIT)
        state = gs.IN_VIEW_THROUGHOUT if row["windows"] else gs.BELOW_THROUGHOUT   # until a bar is drawn
        for rise, set_ in row["windows"]:
            began, still = rise <= first, set_ >= last   # in view as the picture starts; still in view as it ends
            if began and still:
                continue   # it neither rises nor sets: the lane says so in words
            a, b = _wall(rise, zone), _wall(set_, zone)
            state = ""
            for start, end in ([(rise, now), (now, set_)] if rise < now < set_ else [(rise, set_)]):
                rises, sets = start == rise and not began, end == set_ and not still   # what this part's two ends are
                bar = bars["start" if rises or not sets else "end"]
                bar["y"].append(lane)
                bar["base"].append(_utc(start))   # placed in UTC; the words on it are the reader's clock
                # elapsed time (right across a clock change), never under one step, so a pass seen once still shows
                bar["x"].append(max((end - start).total_seconds(), gs.NEXT_STEP_MINUTES * 60) * 1000)
                bar["text"].append(f"{gs.RISES} {a:%H:%M}" if rises else f"{gs.SETS} {b:%H:%M}" if sets else "")
                bar["colour"].append(colour(orbit))
                bar["hover"].append([escape(row["satellite"]), gs.group_words(orbit),
                                     f"before {a:%d %b %H:%M}" if began else f"{a:%d %b %H:%M}",
                                     f"after {b:%d %b %H:%M}" if still else f"{b:%d %b %H:%M}"])
        words = f"<b>{escape(name)}</b> · {escape(gs.group_words(orbit))}"
        if state:
            words += f"<br><span style='color:{palette.MUTED}'>{state}</span>"
        # an annotation, so the line for now dims behind the words instead of cutting through them; placed by the
        # lane's number, which holds for a lane without a bar too
        fig.add_annotation(text=words, xref="paper", x=0, y=at, xanchor="left", yanchor="middle" if state else "bottom",
                           align="left", showarrow=False, font={"color": palette.INK, "size": small}, **plotly_label_backing())
    for anchor, bar in bars.items():
        fig.add_trace(go.Bar(
            orientation="h", y=bar["y"], base=bar["base"], x=bar["x"], text=bar["text"], customdata=bar["hover"],
            offset=0, width=LANE_BAR, marker={"color": bar["colour"], "line": {"width": 0}}, textposition="inside",
            insidetextanchor=anchor, textangle=0, textfont={"color": palette.PLATFORM, "size": small}, showlegend=False,
            hovertemplate=plotly_template("%{customdata[0]}", ("Orbit", "%{customdata[1]}"), ("Rises", "%{customdata[2]}"),
                                          ("Sets", "%{customdata[3]}"))))
    _now_line(fig, now)
    ticks, tick_words = _time_axis(now, zone, hours, before_hours)
    # one step past the end, so a pass first seen at the last step still draws inside the axis
    fig.update_xaxes(type="date", range=[_utc(first), _utc(last) + timedelta(minutes=gs.NEXT_STEP_MINUTES)], side="top",
                     tickvals=ticks, ticktext=tick_words, fixedrange=True, showgrid=True, **AXIS)
    fig.update_yaxes(type="category", range=[max(len(lanes), 1) - 0.5, -0.5], categoryorder="array", categoryarray=lanes, fixedrange=True,
                     showgrid=False, showticklabels=False, ticks="", **{k: v for k, v in AXIS.items() if k != "gridcolor"})
    # a time shows on its bar only at full size: one that would have to shrink to fit is hidden, and the hover has it
    return _layout(fig, LANE_PX * len(rows) + TIME_AXIS_PX + 8, dragmode=False, hovermode="closest",
                   uniformtext={"minsize": small, "mode": "hide"},
                   margin={**TIME_SIDES, "t": TIME_AXIS_PX, "b": 8, "autoexpand": False})


# ---- ground tracks ----

@cache
def _land():
    """Land outlines as one x, y pair of lists, rings parted by None."""
    xs, ys = [], []
    for flat in json.loads(LAND_FILE.read_text())["rings"]:
        xs += flat[0::2] + [None]
        ys += flat[1::2] + [None]
    return xs, ys


def _unwrapped(*columns, lon_at=1):
    """The track's columns with a break (None) wherever it crosses the 180° line, so no line runs across the map.
    lon_at: which column is the longitude."""
    lons = columns[lon_at]
    out = [[] for _ in columns]
    for i in range(len(lons)):
        if i and abs(lons[i] - lons[i - 1]) > 180:
            for column in out:
                column.append(None)
        for column, values in zip(out, columns):
            column.append(values[i])
    return out


def _ranges(lats, lons):
    y_range = [max(-90, min(lats) - MAP_PAD_DEG), min(90, max(lats) + MAP_PAD_DEG)] if lats else [-90, 90]
    half = max((max(lons) - min(lons)) / 2 + MAP_PAD_DEG, (y_range[1] - y_range[0]) * MAP_MIN_WIDE / 2) if lons else 180
    middle = (max(lons) + min(lons)) / 2 if lons else 0
    return [max(-180, middle - half), min(180, middle + half)], y_range


def click_cells(x_range, y_range, step=gs.CLICK_GRID_DEG):
    """Squares `step` degrees a side covering the map: [(west edge, south edge), ...]."""
    wests = range(math.floor(x_range[0] / step) * step, math.ceil(x_range[1]), step)
    souths = range(math.floor(y_range[0] / step) * step, math.ceil(y_range[1]), step)
    return [(w, s) for w in wests for s in souths]


def _name_sides(marks, px_per_degree):
    """Where each satellite's name goes beside its mark: above, else the first side where it runs into no other mark and
    no name already placed (two satellites that cross). The upper of two chooses first, so its name goes up and the
    lower one's down. marks: [(longitude, latitude, name)]."""
    text = type_scale.CHART_LABEL_PX
    taken, sides = [(lon * px_per_degree, lat * px_per_degree, 6) for lon, lat, _ in marks], {}
    for i in sorted(range(len(marks)), key=lambda i: -marks[i][1]):
        (x, y, _), half = taken[i], len(marks[i][2]) * text * 0.3
        at = {"top center": (x, y + text + 2), "bottom center": (x, y - text - 2),
              "middle right": (x + half + 9, y), "middle left": (x - half - 9, y)}
        sides[i] = next((side for side, (cx, cy) in at.items()
                         if all(abs(cx - px) >= half + other or abs(cy - py) >= text + 2 for px, py, other in taken)), "top center")
        taken.append((*at[sides[i]], half))
    return [sides[i] for i in range(len(marks))]


def ground_map(tracks, here, types, places, chosen=None, marked=(), labels=True, over="Now over"):
    """Each satellite's ground track, where it is now, the key places, and the chosen place (name, lat, lon).

    marked: [(label, lat, lon)], other places the reader chose, ringed and named on the map. Tracks and marks are
    coloured by orbit type or plane (colour()); what each means is in ground_map_key, a row above the map. labels:
    names beside the marks; without them (many satellites) a name shows on hover only, so none overlap. over: what the
    point under a satellite is called: the marks can stand at another moment than now. places: {} draws no key places. No height is set: the map's card takes the shape of the degrees drawn (map_shape_style), so
    with equal degrees on both axes the land fills it at any width.

    Hovering a track says which satellite, when, the point on the ground under it and its height. A click anywhere
    on the map picks that point, to the nearest square of CLICK_GRID_DEG (Plotly reports clicks on drawn things only)."""
    land_x, land_y = _land()
    fig = go.Figure(go.Scatter(x=land_x, y=land_y, mode="lines", fill="toself", fillcolor=palette.FILL,
                               line={"color": palette.TRACK, "width": 0.5}, hoverinfo="skip", showlegend=False, opacity=0.5))
    hidden = {"marker": {"opacity": 0}}
    shown = set()
    order = [name for _, group in by_orbit(list(tracks), types) for name in group]   # the legend in plane order
    for name, track in ((name, tracks[name]) for name in order):
        orbit = types.get(name, gs.OTHER_ORBIT)
        words = [[f"{t:%d %b %H:%M} UTC", latlon_words(lat, lon, 1), h]
                 for t, lat, lon, h in zip(track["time"], track["lat"], track["lon"], track["height"])]
        lats, lons, info = _unwrapped(track["lat"], track["lon"], words)
        # big invisible markers: a hover near the line finds the track before the click grid under it
        fig.add_trace(go.Scatter(x=lons, y=lats, customdata=info, mode="lines+markers", opacity=0.8,
                                 line={"color": colour(orbit), "width": 2}, marker={"size": 16, "opacity": 0},
                                 selected=hidden, unselected=hidden, name=gs.group_words(orbit), legendgroup=orbit,
                                 showlegend=orbit not in shown,
                                 hovertemplate=plotly_template(name, ("When", "%{customdata[0]}"), ("Over", "%{customdata[1]}"),
                                                               ("Altitude", "%{customdata[2]:,.0f} km"))))
        shown.add(orbit)
    now = [(n, *here[n]) for n in tracks if n in here]
    picked = ([chosen[1:]] if chosen else []) + [(lat, lon) for _, lat, lon in marked]
    lons = [x for t in tracks.values() for x in t["lon"]] + [lon for _, lon in [*places.values(), *picked]]
    lats = [y for t in tracks.values() for y in t["lat"]] + [lat for lat, _ in [*places.values(), *picked]]
    x_range, y_range = _ranges(lats, lons)
    keep = {"marker": {"opacity": 1}}
    fig.add_trace(go.Scatter(
        x=[lon for _, _, lon in now], y=[lat for _, lat, _ in now], text=[escape(short(n)) for n, _, _ in now],
        customdata=[[escape(n), latlon_words(lat, lon, 1), gs.group_words(types.get(n, gs.OTHER_ORBIT))] for n, lat, lon in now],
        mode="markers+text" if labels else "markers",
        textposition=_name_sides([(lon, lat, short(n)) for n, lat, lon in now], PHONE_MAP_PX / (x_range[1] - x_range[0])), textfont={"color": palette.INK, "size": type_scale.CHART_LABEL_PX},
        showlegend=False, name="now",
        marker={"size": 10, "color": [colour(types.get(n, gs.OTHER_ORBIT)) for n, _, _ in now],
                "symbol": [symbol(types.get(n, gs.OTHER_ORBIT)) for n, _, _ in now], "line": {"color": palette.PLATFORM, "width": 1}},
        selected=keep, unselected=keep,
        hovertemplate=plotly_template("%{customdata[0]}", ("Orbit", "%{customdata[2]}"), (over, "%{customdata[1]}"))))
    if places:
        fig.add_trace(go.Scatter(x=[lon for lat, lon in places.values()], y=[lat for lat, lon in places.values()],
                                 text=[escape(p) for p in places], mode="markers", name="key places", selected=keep,
                                 unselected=keep, hovertemplate=plotly_template("%{text}", ("Click", "to see its sky")),
                                 marker={"symbol": "x-thin", "size": 10, "color": palette.MUTED,
                                         "line": {"color": palette.MUTED, "width": 2}}))
    # Invisible squares under everything: a click on one picks its middle. Plotly ranks the inside of a bar behind
    # any point within the hover distance, so a track's hover still wins near the track.
    cells, half = click_cells(x_range, y_range), gs.CLICK_GRID_DEG / 2
    fig.add_trace(go.Bar(x=[w + half for w, _ in cells], y=[gs.CLICK_GRID_DEG] * len(cells), base=[s for _, s in cells],
                         width=gs.CLICK_GRID_DEG, customdata=[[s + half, w + half] for w, s in cells], name="click",
                         marker={"opacity": 0, "line": {"width": 0}}, selected=hidden, unselected=hidden,
                         hoverinfo="none", showlegend=False))
    if marked:
        fig.add_trace(go.Scatter(x=[lon for _, _, lon in marked], y=[lat for _, lat, _ in marked], mode="markers+text",
                                 name="your places", hoverinfo="skip", text=[escape(label) for label, _, _ in marked],
                                 textposition="bottom center", textfont={"color": palette.INK, "size": type_scale.CHART_LABEL_PX},
                                 marker={"symbol": "circle-open", "size": 16, "color": palette.INK, "line": {"width": 2}},
                                 selected=keep, unselected=keep, showlegend=False))
    if chosen:
        fig.add_trace(go.Scatter(x=[chosen[2]], y=[chosen[1]], mode="markers", name="chosen place", hoverinfo="skip",
                                 marker={"symbol": "circle-open", "size": 18, "color": palette.ACCENT, "line": {"width": 3}},
                                 selected=keep, unselected=keep))
    fig.update_xaxes(range=x_range, ticksuffix="°", showgrid=True, constrain="domain", **AXIS)
    fig.update_yaxes(range=y_range, ticksuffix="°", showgrid=True, scaleanchor="x", constrain="domain", **AXIS)
    return _layout(fig, None, margin=MAP_MARGIN, hovermode="closest", hoverdistance=16, showlegend=False)


def ground_map_key(names, types, places=True, marked=True):
    """What the ground map's marks mean, in a row above it that wraps on a phone (as the city map's key): each orbit
    type or plane drawn, in its colour and shape, then the key places, the place whose sky is shown and the reader's
    two places. names: the satellites drawn."""
    marks = [(palette.css(colour(orbit)), gs.group_words(orbit), "swatch diamond" if symbol(orbit) == "diamond" else "swatch")
             for orbit, _ in by_orbit(names, types)]
    marks += [(palette.css(palette.ACCENT), gs.MAP_KEY["chosen"], "swatch ring")]
    marks += [(palette.css(palette.INK), gs.MAP_KEY["marked"], "swatch ring")] if marked else []
    items = "".join(f'<li><span class="{shape}" style="--c:{tint};background:{tint}"></span>{escape(words)}</li>'
                    for tint, words, shape in marks)
    cross = f'<li><span class="geo-cross" aria-hidden="true">×</span>{escape(gs.MAP_KEY["places"])}</li>' if places else ""
    return f'<ul class="geo-legend" aria-label="Map key">{items}{cross}</ul>'


def map_shape_style(fig, key):
    """A <style> that gives the ground map's card (st.container(key=key)) the shape of the degrees it draws: its width
    over its height is the longitude span over the latitude span, once the margins are taken off (ui/geometry.css
    works the height out from the card's width). So nothing is left empty above or below the land on any screen."""
    (west, east), (south, north) = fig.layout.xaxis.range, fig.layout.yaxis.range
    margin = fig.layout.margin
    return (f"<style>.st-key-{key}{{--map-wide:{(east - west) / (north - south):.4f};"
            f"--map-sides:{margin.l + margin.r}px;--map-ends:{margin.t + margin.b}px}}</style>")


# ---- orbit trends ----

def _band(fig, x0, x1, low, high, yaxis):
    """What the measure should be, drawn quietly: a pressed-in band (a dashed line when it is one value). Drawn as a
    trace, so the axis always takes it in; its words are in the measure's own hover."""
    if low == high:
        fig.add_trace(go.Scatter(x=[x0, x1], y=[low, low], mode="lines", line={"color": palette.TRACK, "dash": "dash", "width": 1},
                                 hoverinfo="skip", showlegend=False, yaxis=yaxis))
        return
    fig.add_trace(go.Scatter(x=[x0, x1, x1, x0, x0], y=[low, low, high, high, low], mode="lines", fill="toself",
                             fillcolor=palette.WELL, line={"width": 0}, showlegend=False, hoverinfo="skip", yaxis=yaxis))


def _num(value, spec):
    """A number as the page writes it: with a true minus."""
    return f"{value:{spec}}".replace("-", "−")


def _should(band):
    if band is None:
        return ""
    low, high = (_num(edge, "g") for edge in band)
    return f" (should be {low})" if low == high else f" (should be {low} to {high})"


def _axis_decimals(values, band):
    """Decimals for a kilometre axis of three ticks, so no two of them read the same: GPS altitudes hold within 0.1 km."""
    span = max([*values, *(band or [])]) - min([*values, *(band or [])])
    return next((decimals for decimals, least in ((0, 4), (1, 0.4)) if span >= least), 2 if span else 0)


def outside(values, band):
    """True for each value outside its band. A band of one value has no tolerance set, so nothing is outside it."""
    if band is None or band[0] == band[1]:
        return values != values   # all False (NaN aside)
    return (values < band[0]) | (values > band[1])


def satellite_trends(series, name, bands, start, end, measures=gs.TRENDS):
    """One satellite's measures (TRENDS), one strip each over one shared time axis, to be read at a glance: the line
    in ink, what it should be as a quiet pressed-in band, readings outside the band marked in the bad colour, and the
    latest reading written at the right of its name (in the bad colour, and named above the strips, when outside). Each
    strip's name and unit sit above it. Hovering any strip reads all of them at that time, with a line down through
    every strip. Fixed side margins keep every satellite's strips on the same time scale, one under another.

    series: {history column: table with satellite, EPOCH and that column}. bands: {column: (low, high)}. measures: the
    strips drawn (gs.MEO_TRENDS for a MEO system)."""
    fig = go.Figure()
    count, gap = len(measures), 0.1
    tall = (1 - gap * (count - 1)) / count
    small = {"size": type_scale.LEVELS["small"][1], "color": palette.MUTED}
    now_outside = []
    for i, (column, label, unit, _) in enumerate(measures):
        yaxis = "y" if i == 0 else f"y{i + 1}"
        top = 1 - i * (tall + gap)
        fig.update_layout({f"yaxis{'' if i == 0 else i + 1}": {
            "domain": [max(0, top - tall), top], "showgrid": False, "nticks": 3, "tickfont": small,
            **AXIS}})
        fig.add_annotation(text=f"{escape(label)}  <span style='color:{palette.MUTED}'>{escape(unit)}</span>",
                           xref="paper", yref="paper", x=0, y=top, xanchor="left", yanchor="bottom", showarrow=False,
                           font={**small, "color": palette.INK})
        band = bands.get(column)
        if band is not None:
            _band(fig, start, end, *band, yaxis)
        table = series.get(column)
        own = table[table["satellite"] == name] if table is not None else None
        if own is None or own.empty:
            continue
        number = TREND_FORMAT.get(column, ".3f")
        if column == "altitude_km":
            fig.update_layout({f"yaxis{'' if i == 0 else i + 1}_tickformat": f",.{_axis_decimals(own[column], band)}f"})
        fig.add_trace(go.Scatter(x=own["EPOCH"], y=own[column], name=label, yaxis=yaxis,
                                 mode="lines+markers" if len(own) < 30 else "lines",
                                 line={"color": palette.INK, "width": 1.5}, marker={"size": 4}, showlegend=False,
                                 hovertemplate=plotly_line(label, f"%{{y:{number}}}{_should(band)}") + "<extra></extra>"))
        off = own[outside(own[column], band)]
        if not off.empty:
            fig.add_trace(go.Scatter(x=off["EPOCH"], y=off[column], name=f"{label} outside", yaxis=yaxis, mode="markers",
                                     marker={"size": 6, "color": palette.BAD}, hoverinfo="skip", showlegend=False))
        last = own.sort_values("EPOCH").iloc[-1]
        late_out = bool(outside(last[column], band))
        if late_out:
            now_outside.append(label)
        fig.add_annotation(text=f"now {_num(last[column], number)}", xref="paper", x=1, yref="paper", y=top, xanchor="right",
                           yanchor="bottom", showarrow=False,
                           font={"family": palette.FONT, "size": small["size"],
                                 "color": palette.BAD if late_out else palette.INK})
    fig.update_xaxes(type="date", range=[start, end], anchor=f"y{count}", showgrid=False, tickfont=small, nticks=4,
                     hoverformat="<b>%d %b %Y %H:%M UTC</b>", showspikes=True, spikemode="across", spikesnap="cursor",
                     spikecolor=palette.MUTED, spikethickness=1, spikedash="solid",
                     linecolor=palette.TRACK, tickcolor=palette.TRACK)
    if now_outside:   # a line of its own, right under the card's own line
        fig.add_annotation(text=f"now outside: {escape(', '.join(now_outside))}", xref="paper", yref="paper", x=0, y=1,
                           xanchor="left", yanchor="bottom", yshift=26, showarrow=False, font={**small, "color": palette.BAD})
    # the card's height is the same for every satellite of a constellation (room for the line is always kept), the
    # strips take the rest, and the side margins are slim so a phone gives the lines nearly its whole width
    return _layout(fig, TREND_ROW_PX * count + TREND_PAD_PX, hovermode="x unified", hoversubplots="axis", spikedistance=-1,
                   margin={"l": 78, "r": 12, "t": 56, "b": 30, "autoexpand": False})


def _clause(column, own, band):
    """One measure in words: steady within its span, or rising or falling by so much over the readings' days; 'now outside its
    range' when the latest reading is. '' with no readings."""
    word, unit, steady, decimals = gs.TREND_WORDS[column]
    own = own.sort_values("EPOCH")
    values = own[column].dropna()
    if values.empty:
        return ""
    span = values.max() - values.min()
    held = f"{word} steady within {max(span, 10 ** -decimals):,.{decimals}f}{unit}"   # never "within 0.0 km"
    if len(values) < 2:
        text = f"{word} {_num(values.iloc[-1], f',.{decimals}f')}{unit}"
    elif span <= steady:
        text = held
    else:
        epochs = own.loc[values.index, "EPOCH"]
        days_apart = (epochs - epochs.iloc[0]).dt.total_seconds() / 86400
        days = max(round(days_apart.iloc[-1]), 1)
        change = np.polyfit(days_apart, values, 1)[0] * days_apart.iloc[-1]   # the fitted line's own rise or fall
        if abs(change) < steady:
            text = held
        else:
            text = f"{word} {'rising' if change > 0 else 'falling'} {abs(change):,.{decimals}f}{unit} over {days} days"
    return text + (", now outside its range" if outside(values.iloc[-1], band) else "")


def trend_line(series, name, bands, days, measures=gs.TRENDS):
    """What a satellite's trends say right now, in one line: 'Over the last 90 days: height steady within 1.2 km; tilt
    falling 0.12° over 90 days.' series and bands as for satellite_trends. '' when there are no readings."""
    clauses = []
    for column, *_ in measures:
        table = series.get(column)
        if table is not None:
            clause = _clause(column, table[table["satellite"] == name], bands.get(column))
            if clause:
                clauses.append(clause)
    return f"Over the last {days} days: " + "; ".join(clauses) + "." if clauses else ""


def share_bands(times, groups, now, zone):
    """In view by plane: a band per plane (or orbit type) over gd.share_in_view's steps, shaded up to the share of its
    satellites above the elevation mask at each step; above each band its name in full and how many are in view now,
    never beside it, where a long name was cut off and a phone lost half its width. One time axis over them all, a
    line for now. Hovering reads every band at one time. groups: gd.share_in_view's. Each band BAND_PX tall under
    BAND_LABEL_PX of words."""
    count, pitch = max(len(groups), 1), BAND_LABEL_PX + BAND_PX
    small = type_scale.LEVELS["small"][1]
    fig = go.Figure()
    x = [_utc(t) for t in times]
    at_now = min(range(len(times)), key=lambda i: abs(times[i] - now))
    for i, group in enumerate(groups):
        axis = "" if i == 0 else str(i + 1)
        name, tint, size = gs.group_words(group["group"]), colour(group["group"]), len(group["names"])
        seen = [round(share * size) for share in group["share"]]
        top = 1 - (i * pitch + BAND_LABEL_PX) / (count * pitch)
        fig.update_layout({f"yaxis{axis}": {"domain": [1 - (i + 1) / count, top], "range": [0, 100], "showgrid": False,
                                            "zeroline": False, "fixedrange": True, "showticklabels": False, "ticks": ""}})
        red, green, blue = (int(tint[at:at + 2], 16) for at in (1, 3, 5))
        fig.add_trace(go.Scatter(x=x, y=[share * 100 for share in group["share"]], mode="lines", line={"color": tint, "width": 1.5},
                                 fill="tozeroy", fillcolor=f"rgba({red},{green},{blue},0.45)", showlegend=False,
                                 name=name, yaxis=f"y{axis}", customdata=seen,
                                 hovertemplate=plotly_line(name, f"%{{customdata}} of {size} (%{{y:.0f}}%)") + "<extra></extra>"))
        fig.add_annotation(text=f"<b>{escape(name)}</b>  {seen[at_now]} of {size} in view now", xref="paper", yref="paper",
                           x=0, y=top, xanchor="left", yanchor="bottom", showarrow=False,
                           font={"color": palette.INK, "size": small}, **plotly_label_backing())
    ticks, tick_words = _time_axis(now, zone, gs.SHARE_HOURS, gs.SHARE_HOURS)
    # the axis is placed in UTC and the times written on it are the reader's clock, so the hover names its zone
    fig.update_xaxes(type="date", range=[x[0], x[-1]], anchor="free", position=1, side="top", tickvals=ticks,
                     ticktext=tick_words, fixedrange=True, showgrid=True, gridcolor=palette.TRACK, zeroline=False,
                     hoverformat="<b>%d %b %H:%M UTC</b>", showspikes=True, spikemode="across", spikesnap="cursor",
                     spikecolor=palette.MUTED, spikethickness=1, spikedash="solid")
    _now_line(fig, now)
    # each band a pressed-in well, so an empty stretch still reads as a band
    return _layout(fig, pitch * count + TIME_AXIS_PX + 8, dragmode=False, hovermode="x unified", hoversubplots="axis",
                   spikedistance=-1, margin={**TIME_SIDES, "t": TIME_AXIS_PX, "b": 8, "autoexpand": False}
                   ).update_layout(plot_bgcolor=palette.WELL)


def trends_key(series, name, bands, measures=gs.TRENDS):
    """A trend card's key, as a tooltip card's body (spans only): a lead line, then each strip drawn in a short line:
    what the measure is, this satellite's latest reading (the number at the right of the strip) and, where a target is
    set for it, the range it should stay in. series, name, bands and measures as for satellite_trends."""
    items = []
    for column, label, unit, meaning in measures:
        table = series.get(column)
        own = table[table["satellite"] == name].sort_values("EPOCH") if table is not None else []
        now = f"; now {_num(own.iloc[-1][column], TREND_FORMAT.get(column, '.3f'))} {unit}" if len(own) else ""
        low, high = bands.get(column) or (None, None)
        target = "" if low is None else f"; target {_num(low, ',.6g')}" + ("" if low == high else f" to {_num(high, ',.6g')}") + f" {unit}"
        items.append(("", label, meaning + now + target))
    return glance(gs.TREND_KEY_LEAD, items, gs.TREND_KEY_NOTE)


# ---- orbit plane spacing ----

def spacing_card(group):
    """One group of satellites sharing a ground track: what the spacing should be and how far it is off."""
    status = gs.SPACING_STATUS.get(group["status"], "idle")
    facts = (f'<div class="geo-facts"><span><small>Should be</small><b class="num">{group["ideal_spacing_deg"]:g}° apart</b></span>'
             f'<span><small>Largest miss</small><b class="num">{group["max_deviation_deg"]:.2f}°</b></span>'
             f'<span><small>Typical miss</small><b class="num">{group["rms_deviation_deg"]:.2f}°</b></span>'
             f'<span><small>Verdict</small>{surfaces.chip(group["status"].lower(), status)}</span></div>')
    return surfaces.raised(facts, spacing_title(group))


def plane_card(row):
    """One plane of a medium-orbit system: how far its node is from the pattern of planes `spacing_deg` apart."""
    # the worse of its two misses decides: the node off the pattern, and the widest gap between neighbours along it
    misses = [abs(row["offset"]) / row["offset_limit"]]
    gap_limit = row.get("gap_limit") or None   # none set, or zero: the miss is shown without a verdict of its own
    if row["gap"] is not None and gap_limit:
        misses.append(abs(row["gap"]) / gap_limit)
    worst = max(misses)
    status = "ok" if worst <= 1 else "warn" if worst <= 3 else "bad"
    gap = ("–" if row["gap"] is None else f'{row["gap"]:.2f}°' + (f' (allowed ±{gap_limit:g}°)' if gap_limit else ""))
    facts = (f'<div class="geo-facts"><span><small>Planes should be</small><b class="num">{row["spacing_deg"]:g}° apart</b></span>'
             f'<span><small>Node off the pattern</small><b class="num">{signed(row["offset"], 2)}°</b></span>'
             f'<span><small>Allowed</small><b class="num">±{row["offset_limit"]:g}°</b></span>'
             f'<span><small>Worst spacing miss in it</small><b class="num">{gap}</b></span>'
             f'<span><small>Verdict</small>{surfaces.chip("within limit" if status == "ok" else "past limit", status)}</span></div>')
    return surfaces.raised(facts, f'Plane {escape(str(row["plane"]))} · {row["count"]} satellites')


def spacing_title(group):
    return f'{group["satellite_count"]} satellites around {group["central_longitude_deg"]:.1f}° east'


def spacing_table(group):
    """Each satellite of the group: where its node is, the next one along, the gap to it and how far that is off even."""
    rows = "".join(
        f'<div class="sr"><b>{escape(s["name"])}</b><span class="num">{s["raan_deg"]:.2f}°</span>'
        f'<span>{escape(s["next_neighbor"])}</span><span class="num">{s["gap_to_next_deg"]:.2f}°</span>'
        f'<span class="num">{signed(s["deviation_from_ideal_deg"], 2)}°</span></div>' for s in group["satellites"])
    head = ('<div class="sr hd"><span>Satellite</span><span>Node at</span><span>Next along</span>'
            '<span>Gap to next</span><span>Off even</span></div>')
    return f'<div class="spacing">{head}{rows}</div>'


def spacing_wheel(group):
    """The group's nodes on a circle (looking down on the equator from the north), and hollow rings where even
    spacing would put them, starting from the first."""
    sats = group["satellites"]
    even = [(sats[0]["raan_deg"] + k * group["ideal_spacing_deg"]) % 360 for k in range(len(sats))]
    fig = go.Figure()
    for s in sats:
        fig.add_trace(go.Scatterpolar(r=[0, 1], theta=[s["raan_deg"]] * 2, mode="lines", hoverinfo="skip",
                                      line={"color": palette.TRACK, "width": 1}, showlegend=False))
    fig.add_trace(go.Scatterpolar(r=[1] * len(even), theta=even, mode="markers", name="even spacing",
                                  marker={"size": 16, "color": CLEAR, "line": {"color": palette.MUTED, "width": 2}},
                                  hovertemplate=plotly_template("Even spacing", ("Node at", "%{theta:.1f}°"))))
    fig.add_trace(go.Scatterpolar(r=[1] * len(sats), theta=[s["raan_deg"] for s in sats], mode="markers+text",
                                  text=[escape(short(s["name"])) for s in sats], textposition="top center", name="node",
                                  textfont={"color": palette.INK, "size": type_scale.CHART_LABEL_PX}, marker={"size": 10, "color": palette.ACCENT},
                                  hovertemplate=plotly_template("%{text}", ("Node at", "%{theta:.2f}°"))))
    return _layout(fig, 340, margin={"l": 40, "r": 40, "t": 30, "b": 30},
                   legend={"orientation": "h", "x": 0, "y": -0.05, "bgcolor": CLEAR},
                   polar={"bgcolor": palette.WELL, "radialaxis": {"visible": False, "range": [0, 1.15]},
                          "angularaxis": {"direction": "counterclockwise", "rotation": 0, "ticksuffix": "°",
                                          "gridcolor": palette.TRACK, "linecolor": palette.TRACK,
                                          "tickfont": {"color": palette.MUTED, "size": type_scale.CHART_LABEL_PX}}})
