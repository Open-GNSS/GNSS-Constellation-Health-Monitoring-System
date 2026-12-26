"""The Station-keeping page's own parts (views/station_keeping.py), as HTML: each chapter's heading and the finding it
declares, the picture of how a manoeuvre is found, the burn timeline's key, and the table of each satellite's pattern.

Pure: no Streamlit and no clock. Every word is in ui/station_settings.py; the numbers come from what the page already
works out (ui/figures/burns.py rhythm, ui/next_step.py satellite_forecast, ui/burn_record.py classified).
"""
import math
from html import escape

import pandas as pd

from analysis.signed import signed
from analysis import burn_class_settings as S
from analysis.burn_classes import DISPOSAL
from analysis.commissioning import SETTLING_DAYS
from ui import glossary, next_step, palette, reveal, surfaces, tooltip
from ui import next_step_settings as N
from ui import station_settings as W
from ui.burn_groups import GROUPS, OFF, OPEN, PLANNED, RESPONSE, ROUTINE, group_of
from ui.figures import burns_settings as B
from ui.figures.slot_belt import text

EAST_WEST, NORTH_SOUTH = "east-west", "north-south"
DASH = '<span></span><span class="muted">–</span>'   # a cell with nothing worked out: no bar, the dash where its number goes


# ---- words ---------------------------------------------------------------------------------------------------------

def listed(names):
    """'A', 'A and B', 'A, B and C'."""
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def count(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def chapter(which, finding, first=False, of=""):
    """A chapter's heading: its number and name, then the finding it declares from today's data. of: whose chapter it
    is, when the page tells the chapters once for each of several constellations."""
    number, name = which
    name = f"{of} · {name}" if of else name
    return (f'<div class="ch{" first" if first else ""}"><span class="ch-n">{number}</span>'
            f'<span class="ch-name">{escape(name)}</span><h2>{escape(finding)}</h2></div>')


def claim(finding):
    """A picture's own heading inside a chapter: what it shows today."""
    return f'<div class="ch-claim">{escape(finding)}</div>'


def line(words_html):
    """The one plain line under a picture."""
    return f'<p class="ch-line">{words_html}</p>'


def help_foot(key):
    """A tooltip's link to the entry of this page's help that has its rule in full (ui/forecast_explainer.py)."""
    return reveal.help_foot(W.HELP_KEY, W.HELP_ID.format(key=key))


def foot(key):
    """The one link of a term's tooltip: its entry in the glossary for a common term, else in the page's help."""
    return glossary.foot(W.IN_GLOSSARY[key]) if key in W.IN_GLOSSARY else help_foot(key)


def term(words, key, uid="", facts=None):
    """`words` as a term that opens what it means (W.TERMS[key]): its name, a small picture, then one or two short lines,
    with `facts` written in (the Δv table's numbers), then its link to the rest."""
    lead, items, note = W.TERMS[key]
    card = tooltip.glance(lead, [("", name, said.format(**facts) if facts else said) for name, said in items], note,
                          picture_html=PICTURES.get(key, ""), foot_html=foot(key))
    return tooltip.tip_html(escape(words), card, key=f"sk-{key}-{uid}")


def _marks(*marks):
    """The timeline's own marks along a line: [(percent, the mark's class)] (ui/theme.css .tm, .tl)."""
    return '<span class="pm">' + "".join(f'<i class="{cls}" style="left:{at:g}%"></i>' for at, cls in marks) + "</span>"


def _band(at, tone, labels):
    return tooltip.picture(surfaces.gauge(at, -1.0, 1.0, tone, tick=0.0)[0], labels)


# The small pictures that lead the terms' tooltips, drawn with the parts the page itself uses: the timeline's marks, the
# outlook's track, the deadband gauge, the cycle bar and the Δv table's bars.
_AHEAD = tooltip.picture(
    '<span class="ol-track"><i class="ol-drift" style="width:82%"></i><em class="ol-ideal" style="left:30%;width:14%"></em>'
    '<s class="ol-last" style="left:66%"></s><u class="ol-edge" style="left:82%"></u></span>',
    [(4, "now"), (37, "expected"), (66, "latest"), (88, "edge")])
_CYCLE = tooltip.picture('<span class="cycle"><em style="left:55%;width:25%"></em><b style="left:66%"></b>'
                         '<i style="width:40%"></i><u style="left:40%"></u></span>',
                         [(4, "last"), (40, "now"), (67, "usual interval")])
_EDGES = [(25, "west edge"), (50, "slot"), (75, "east edge")]
PICTURES = {
    "expected": _AHEAD, "latest": _AHEAD, "this-cycle": _CYCLE, "cycle": _CYCLE,
    "deadband": _band(0.2, "ok", _EDGES), "east-west": _band(0.2, "ok", _EDGES),
    "north-south": _band(-0.3, "ok", [(25, "limit"), (50, "target"), (75, "limit")]),
    RESPONSE: _band(1.6, "warn", [(25, "west edge"), (50, "slot"), (73, "edge"), (91, "off")]),
    ROUTINE: tooltip.picture(_marks(*((at, "tm routine") for at in (11, 37, 63, 89))), [(50, "alike, at even intervals")]),
    PLANNED: tooltip.picture(_marks((22, "tm planned"), (78, "tm planned")), [(22, "leaves"), (50, "drifts"), (78, "stops")]),
    OFF: tooltip.picture('<span class="pb"><i></i><i></i><i></i><i class="off"></i></span>', [(37, "its usual size"), (88, "atypical")]),
    OPEN: tooltip.picture(_marks((78, "tm open")), [(32, "too few before it"), (78, "uncertain")]),
    "commissioning": tooltip.picture(_marks((10, "tm comm"), (25, "tm comm"), (40, "tm comm"), (58, "tl now"), (84, "tm kind")),
                                     [(24, "raised"), (58, "parked"), (84, "its record")]),
    "now": tooltip.picture(_marks((12, "tm kind"), (34, "tm kind"), (54, "tl now"), (80, "tm exp")),
                           [(23, "found"), (54, "now"), (80, "expected")]),
    "interval": tooltip.picture(_marks((10, "tm kind"), (50, "tm kind"), (90, "tm kind")), [(30, "interval"), (70, "interval")]),
    "classes": tooltip.picture(f'<span class="lb-bar"><span class="lb-seg {ROUTINE}" style="flex:4"></span>'
                               f'<span class="lb-seg {RESPONSE}" style="flex:1.4"></span></span>',
                               [(37, "routine"), (87, "correction")]),
    "spent": tooltip.picture('<span class="fu-bar"><i style="width:45%"></i></span>', [(24, "spent"), (91, "full bar")]),
    "left": tooltip.picture('<span class="fu-bar band"><em style="left:35%;width:35%"></em></span>',
                            [(18, "fewest"), (52, "its range"), (86, "most")]),
    "tilt": tooltip.picture('<span class="fu-gauge"><em></em><i style="left:62%"></i></span>',
                            [(50, "target"), (83, "2× tolerance")]),
}


# ---- chapter 1: how a manoeuvre is found, and the timeline's key ---------------------------------------------------

def _step(kind, threshold, unit, holds, word):
    """One panel: element sets in time order as dots, level, then a step of at least the threshold that holds."""
    width, height, low, high = 300, 150, 106, 60
    quantity, symbol = W.DETECT_PANELS[kind]
    xs = [26 + 27.5 * i for i in range(10)]
    mid = (xs[4] + xs[5]) / 2
    out = [f'<rect width="{width}" height="{height}" rx="14" fill="{palette.WELL}"/>',
           text(14, 24, quantity, palette.INK, 13, anchor="start"),
           text(width - 30, 24, f"{word} manoeuvre", palette.MUTED, 12, anchor="end")]
    if kind == EAST_WEST:   # the mark the timeline draws for this kind
        out.append(f'<circle cx="{width - 18}" cy="20" r="5" fill="{palette.INK}"/>')
    else:
        out.append(f'<rect x="{width - 22.5}" y="15.5" width="9" height="9" fill="{palette.INK}" transform="rotate(45 {width - 18} 20)"/>')
    for x0, x1, y in ((14, mid, low), (mid, width - 14, high)):
        out.append(f'<line x1="{x0:.1f}" x2="{x1:.1f}" y1="{y}" y2="{y}" stroke="{palette.TRACK}" stroke-width="1.5"/>')
    out.append(f'<line x1="{mid:.1f}" x2="{mid:.1f}" y1="{low}" y2="{high}" stroke="{palette.ACCENT}" stroke-width="2.5"/>')
    out += [f'<circle cx="{x:.1f}" cy="{low if i < 5 else high}" r="3.5" fill="{palette.MUTED}"/>' for i, x in enumerate(xs)]
    out.append(text(mid + 10, (low + high) / 2 + 9, f"{symbol} ≥ {threshold:g}{unit}", palette.ACCENT, 13, anchor="start"))
    out.append(f'<line x1="{xs[5] - 6:.1f}" x2="{xs[min(5 + holds, 9)] + 6:.1f}" y1="{high - 12}" y2="{high - 12}" stroke="{palette.MUTED}" stroke-width="1.5"/>')
    out.append(text(xs[5] - 6, high - 19, W.DETECT_HOLDS.format(n=holds), palette.MUTED, 12, anchor="start"))
    out.append(text(14, height - 12, "element sets, in time order", palette.MUTED, 12, anchor="start"))
    spoken = escape(f"{quantity} of ten element sets in time order: level, then a step of {threshold:g}{unit} or more "
                    f"that holds for {holds} more element sets: found as one {word} manoeuvre.", quote=True)
    return (f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{spoken}" '
            f'font-family="{escape(palette.FONT, quote=True)}">' + "".join(out) + "</svg>")


def detection(thresholds, words=None):
    """How a manoeuvre is found, drawn, for the page's help (ui/forecast_explainer.py): a step in the semi-major axis
    and a step in the inclination, each with the threshold in use (ui.measures.thresholds), then the one plain line.
    words: what the two kinds are called (a medium orbit's: W.MEDIUM_WORDS)."""
    words, holds = words or {}, int(thresholds["persist_window"])
    panels = "".join(f'<div class="dt-p">{surfaces.picture(_step(kind, thresholds[key], unit, holds, words.get(kind, kind)))}</div>'
                     for kind, key, unit in ((EAST_WEST, "sma_threshold", " km"), (NORTH_SOUTH, "inc_threshold", "°")))
    said = W.DETECT_LINE.format(ew=words.get(EAST_WEST, EAST_WEST), ns=words.get(NORTH_SOUTH, NORTH_SOUTH))
    return f'<div class="dt-row"><div class="dt">{panels}</div>{line(escape(said))}</div>'


def _day(when):
    """'13 Nov', as the look ahead writes a day (ui/next_step.py)."""
    return next_step._day(when)


def _days(first, last):
    """'13 Nov', '2 to 13 Nov' or '28 Oct to 2 Nov'."""
    if first.date() == last.date():
        return _day(last)
    same_month = (first.month, first.year) == (last.month, last.year)
    return f"{first.day} to {_day(last)}" if same_month else f"{_day(first)} to {_day(last)}"


def timeline_key(raised=False):
    """The burn timeline's key, group by group, each word opening what it means. It is HTML, not the chart's own
    legend, so it wraps on a phone and each entry can say what was tested. raised: the timeline also draws a new
    satellite's manoeuvres before it parked, so their mark is in the key."""
    groups = ""
    for heading, entries in W.KEY + [W.COMMISSIONING_KEY] * bool(raised):
        items = "".join(f'<span class="tk-i"><i class="{cls}" aria-hidden="true"></i>{term(words, key, cls)}</span>'
                        for cls, words, key in entries)
        groups += f'<div class="tk-g"><b>{escape(heading)}</b>{items}</div>'
    return f'<div class="tk">{groups}</div>'


def _new(raised):
    """The satellites with manoeuvres before they parked in `raised` (None or empty: none), in the order found."""
    return [] if raised is None else list(dict.fromkeys(raised["satellite"]))


def steps(burns):
    """How many manoeuvres `burns` holds, one step found in both kinds (east-west and north-south) counted once."""
    return len(burns.drop_duplicates(["satellite", "window_end"]))


def dated(table):
    """A classified table (ui.burn_record.classified) with `when` at the end of each window, the page's one date for a
    manoeuvre, so the year's counts are of the manoeuvres the list has; None as it is. The score's own reading of the
    record (burn_record.care_of) keeps the table as it was."""
    return None if table is None else table.assign(when=pd.to_datetime(table["window_end"], utc=True).dt.tz_localize(None))


def range_start(days, today, clock):
    """Where a time range of `days` begins: at midnight, but a range of the year the score reads (S.WINDOW_DAYS) begins
    where that year does, so chapter 1 and chapter 2 count the same manoeuvres."""
    return clock - pd.Timedelta(days=days) if days == S.WINDOW_DAYS else today - pd.Timedelta(days=days)


def aside_lines(names, tables):
    """One line under the timeline for each satellite shown that is set aside: that it is not scored and, where the
    classifier found the raise that took it out of its slot, by how much and when. '' with none."""
    lines = ""
    for name in names:
        said = W.ASIDE
        for table in tables:
            own = table[(table["satellite"] == name) & (table["burn_class"] == DISPOSAL) & (table["kind"] == EAST_WEST)] if table is not None else ()
            if len(own):
                first = own.loc[pd.to_datetime(own["window_end"]).idxmin()]
                a, b = pd.Timestamp(first["window_start"]), pd.Timestamp(first["window_end"])
                same = (a.month, a.year) == (b.month, b.year)
                said = W.ASIDE_RAISED.format(km=first["delta_a_km"], first=str(a.day) if same else f"{a.day} {a:%b %Y}",
                                             last=f"{b.day} {b:%b %Y}")
        lines += f'<div><b>{escape(name)}</b> {escape(said)}</div>'
    return f'<div class="cm-lines small">{lines}</div>' if lines else ""


def found_claim(names, burns, window, raised=None):
    """Chapter 1's finding: how many station-keeping manoeuvres were found in the time range chosen at the top
    (`burns`: those in it; `window`: the range in words, "90 days"), by kind; then, as a second figure, how many more
    raised and parked a new satellite in that range (`raised`: analysis/history_run.commissioning_burns, those in it)."""
    new = _new(raised)
    what = "station-keeping manoeuvre" if new else "manoeuvre"   # said in full once the other kind is counted beside it
    also = W.FOUND_ALSO.format(n=steps(raised), names=listed(new), was="was" if len(new) == 1 else "were") if new else ""
    east_west = int((burns["kind"] == EAST_WEST).sum())
    if not len(burns):
        return W.FOUND_NONE.format(names=listed(names), what=what, window=window) + also
    return W.FOUND.format(names=listed(names), found=count(len(burns), what), window=window, ew=east_west,
                          ns=len(burns) - east_west) + also


def timeline_claim(burns, satellites, window, raised=None, aside=()):
    """The timeline's finding, over the same time range: which satellite manoeuvred most often (every one that ties for
    it), and which not at all (never one being raised and parked in that range: raised_lines says what is true of it;
    nor one set aside, `aside`: aside_lines does)."""
    satellites = [name for name in satellites if name not in aside]
    counts = burns.drop_duplicates(["satellite", "window_end"])["satellite"].value_counts()
    counts = counts[counts.index.isin(satellites)]
    if counts.empty:
        return W.TIMELINE_NONE.format(window=window)
    quiet = [name for name in satellites if name not in counts.index and name not in _new(raised)]
    most = int(counts.max())
    top = listed([name for name in satellites if counts.get(name) == most])
    times = f"{most} times" + (" each" if (counts == most).sum() > 1 else "")
    return ((W.TIMELINE_ONCE if most == 1 else W.TIMELINE_MOST).format(name=top, times=times, window=window)
            + ("; " + W.TIMELINE_QUIET.format(names=listed(quiet)) if quiet else ""))


def raised_lines(raised, burns, now):
    """One line under the timeline for each new satellite with manoeuvres before it parked in the time range: how
    many and over which days, then how many station-keeping manoeuvres since it parked and how long ago that was, or
    that it has not parked yet. raised and burns: those in the range; '' with none."""
    lines = ""
    for name in _new(raised):
        own = raised[raised["satellite"] == name]
        ends, parked = pd.to_datetime(own["window_end"]), pd.to_datetime(own["parked"]).iloc[0]
        said = W.RAISED.format(found=count(steps(own), "manoeuvre"), days=_days(ends.min(), ends.max()))
        if pd.isna(parked):
            said += W.RAISED_ON_WAY
        else:
            since = steps(burns[burns["satellite"] == name])
            said += W.RAISED_PARKED.format(since=count(since, "station-keeping manoeuvre") if since else "no station-keeping manoeuvre",
                                           day=_day(parked), ago=(pd.Timestamp(now) - parked).days)
        lines += f'<div><b>{escape(name)}</b> {escape(said)}</div>'
    return f'<div class="cm-lines small">{lines}</div>' if lines else ""


# ---- chapter 2: each satellite's pattern ---------------------------------------------------------------------------

def class_counts(tables, now):
    """{satellite: {group: burns}} over the last 365 days up to `now`, from the classified tables of the constellations
    shown (ui.burn_record.classified; None for one with no burns). Record errors are left out."""
    out = {}
    for table in tables:
        if table is None or not len(table):
            continue
        window = table[(table["when"] > now - pd.Timedelta(days=S.WINDOW_DAYS)) & (table["when"] <= now)]
        for name, burn_class, counted in zip(window["satellite"], window["burn_class"], window["counted"].astype(bool)):
            group = group_of(burn_class, counted)
            if group in dict(GROUPS):
                counts = out.setdefault(name, dict.fromkeys(dict(GROUPS), 0))
                counts[group] += 1
    return out


def rhythm_claim(names, rows, forecasts):
    """Chapter 2's finding: how many satellites keep a steady east-west rhythm and at what interval, and how many of
    those with a longitude worked out sit inside their deadband."""
    steady = [row["median_days"] for row in rows if row["pattern"] == "regular"]
    if steady:
        low, high = round(min(steady)), round(max(steady))
        said = W.RHYTHM.format(names=listed(names), days=S.WINDOW_DAYS, steady=len(steady), n=len(rows),
                               span=f"{low}" if low == high else f"{low} to {high}")
    else:
        said = W.RHYTHM_NONE.format(names=listed(names), days=S.WINDOW_DAYS)
    known = [f for f in forecasts if f["status"] in ("ok", "weak") and not f["confirm"]]
    inside = sum(not next_step.is_outside(f) for f in known)
    return said + (W.INSIDE.format(inside=inside, known=len(known)) if known else "")


def record_claim(record, counts):
    """The burn record's heading: how many of the classified manoeuvres were routine (the irregular rate's own base)."""
    if not record or not record["decided"]:
        return W.RECORD_NONE
    return W.RECORD.format(routine=record[ROUTINE], decided=record["decided"])


def record_detail(record, counts):
    """The line under the heading: whose burns were irregular (three named, the rest counted), then the burns found
    but not classified, so every part of the bar is accounted for. "" when there is nothing to add."""
    if not record:
        return ""
    said = []
    whose = sorted(((c[RESPONSE] + c[OFF], name) for name, c in counts.items() if c[RESPONSE] + c[OFF]), reverse=True)
    if whose:
        more = sum(n for n, _ in whose[3:])
        said.append(W.RECORD_NOT.format(who=", ".join(f"{name} ({n})" for n, name in whose[:3])
                                        + (W.RECORD_MORE.format(n=more) if more else "")))
    rest = [f"{record[group]} {words}" for group, words in GROUPS if group not in (ROUTINE, RESPONSE, OFF) and record.get(group)]
    if rest:
        said.append(W.RECORD_REST.format(parts=", ".join(rest)))
    return " ".join(said)


def _head(words, key, scale_html=""):
    return f'<span class="fu-h">{term(words, key, "head")}{scale_html}</span>'


def _value(number, card, key):
    """A cell's number, in the number face, opening its card. The face is set on the number alone, so the card it
    opens keeps the page's own."""
    trigger = '<span class="num">' + escape(number) + "</span>"
    return f'<span class="fu-v">{tooltip.tip_html(trigger, card, key=key)}</span>'


def _interval(row, parked=None):
    """The satellite's usual interval and how even it is. parked: for a new satellite (one with manoeuvres before it
    parked), the day it parked, NaT while it is on its way: with no interval yet, its dash opens why."""
    words, tone = W.PATTERN_WORDS[row["pattern"]]
    chip = surfaces.chip(words, tone)
    if row["median_days"] is None and parked is not None:
        said = W.NEW_ON_WAY if pd.isna(parked) else W.NEW_PARKED
        facts = {"days": SETTLING_DAYS} if pd.isna(parked) else {
            "days": SETTLING_DAYS, "day": _day(parked), "scored": _day(parked + pd.Timedelta(days=SETTLING_DAYS))}
        card = tooltip.glance(W.NEW_LEAD.format(name=row["satellite"]), [("", what, line_.format(**facts)) for what, line_ in said],
                              foot_html=help_foot("commissioning"))
        dash = _value("–", card, "iv-" + row["satellite"])
        return f'<span class="ev" data-l="{W.PATTERN_HEADS[0][0]}">{dash}{chip}</span>'
    if row["median_days"] is None:
        return f'<span class="ev" data-l="{W.PATTERN_HEADS[0][0]}"><span class="muted">–</span>{chip}</span>'
    spread = row["iqr_days"] / row["median_days"] if row["median_days"] else 0.0
    found = ("", "Found", f"{count(row['count'], 'east-west manoeuvre')} in the last {S.WINDOW_DAYS} days")
    card = tooltip.glance(f"{row['satellite']} · east-west interval", [found, ("", "Pattern", "none from one interval")] if row["count"] == 2 else [
        found,
        ("", "Middle half", f"{row['q1_days']:.0f} to {row['q3_days']:.0f} d"),
        ("", "Spread", f"{spread:.0%} of the median; steady at {B.BURN_REGULAR_MAX_IQR_SHARE:.0%} or less")],
        figure=("Interval" if row["count"] == 2 else "Median", f"{row['median_days']:.0f} d", "between one and the next", ""))
    number = _value(f"{row['median_days']:.0f} d", card, f"iv-{row['satellite']}")
    return f'<span class="ev" data-l="{W.PATTERN_HEADS[0][0]}">{number}{chip}</span>'


def _cycle(row, scale):
    """Where the satellite is in its cycle, on the scale every row shares: the days since its last east-west manoeuvre
    as a bar ending at now, its usual interval (the middle half of its intervals) shaded, its median a line."""
    label = W.PATTERN_HEADS[1][0]
    if row["since_days"] is None:
        return f'<span class="fu-cell" data-l="{label}">{DASH}</span>'
    at = lambda days: f"{100 * min(days, scale) / scale:.1f}%"
    items, band = [], ""
    figure = ("Last east-west manoeuvre", f"{row['last'].day} {row['last']:%b %Y}", f"{row['since_days']:.0f} d before now",
              "warn" if row["late"] else "")
    if row["median_days"] is not None:
        band = (f'<em style="left:{at(row["q1_days"])};width:{at(row["q3_days"] - row["q1_days"])}"></em>'
                f'<b style="left:{at(row["median_days"])}"></b>')
        where = ("past" if row["late"] else "inside" if round(row["since_days"]) >= round(row["q1_days"]) else "before")   # as shown
        items += [("", "Usual interval", f"{row['median_days']:.0f} d, from one interval" if row["count"] == 2 else
                   f"{row['q1_days']:.0f} to {row['q3_days']:.0f} d, median {row['median_days']:.0f} d"),
                  ("", "Now", f"{where} its usual interval")]
    bar = (f'<span class="cycle{" late" if row["late"] else ""}">{band}<i style="width:{at(row["since_days"])}"></i>'
           f'<u style="left:{at(row["since_days"])}"></u></span>')
    value = _value(f"{row['since_days']:.0f} d", tooltip.glance(f"{row['satellite']} · this cycle", items, figure=figure),
                   f"cy-{row['satellite']}")
    return f'<span class="fu-cell" data-l="{label}">{bar}{value}</span>'


def _deadband(name, f, now):
    """Where the satellite sits in its longitude deadband today: the deadband shaded, its longitude a dot, the scale
    twice the deadband wide. One not worked out says why in its tooltip."""
    label = W.PATTERN_HEADS[2][0]
    if f is None or f["status"] not in ("ok", "weak"):
        why = W.NO_POSITION.get(f["status"] if f else "", "its longitude is not worked out")
        dash = _value("–", tooltip.glance(f"{name} · longitude not read", [("", "Why", why)]), f"db-{name}")
        return f'<span class="fu-cell" data-l="{label}"><span></span>{dash}</span>'
    outside = next_step.is_outside(f)
    tone = "idle" if f["confirm"] else "warn" if outside else "ok"
    gauge = surfaces.gauge(f["pos"], -f["box"], f["box"], tone, tick=0.0)[0]
    edge = next_step._edge_days(f, now)
    card = tooltip.glance(f"{name} · longitude deadband", [
        ("", "Deadband", f"±{f['box']:g}° ({f['orbit_type']}): {'outside it' if outside else 'inside it'}"),
        ("", "Drift", f"{signed(f['v0'], 3)}° a day (east is +)"),
        ("", "Edge reached", f"in {edge} d, if it does not manoeuvre" if edge is not None else "not on this drift")],
        next_step._confirm_words(f),
        ("Longitude now", f"{abs(f['pos']):.2f}°", next_step.from_slot(f["pos"], "its station" if f["confirm"] else "its slot"),
         "" if tone == "ok" else tone),
        next_step.deadband_picture(f, tone))
    value = _value(f"{signed(f['pos'], 2)}°", card, f"db-{name}")
    return f'<span class="fu-cell" data-l="{label}">{gauge}{value}</span>'


def _classes(name, counts, care):
    """What the satellite's manoeuvres of the last 365 days were: its part of the constellation's burn record bar
    (ui/burn_ledger.py bar), in the same colours and words. Thin until the pointer or the keyboard is on it, when it
    opens to show each class's count; its tooltip lists each class with its count and says whether the
    satellite passes. Beside it, how many of its classified burns were routine: the burn card's base."""
    label = W.PATTERN_HEADS[3][0]
    total = sum(counts.values()) if counts else 0
    if not total:
        return f'<span class="fu-cell cl" data-l="{label}">{DASH}</span>'
    classified = counts[ROUTINE] + counts[RESPONSE] + counts[OFF]   # the burn card's base (ui/burn_record.py decided)
    routine = W.CLASSES_ROUTINE.format(routine=counts[ROUTINE], classified=classified) if classified else W.CLASSES_NONE
    shown = [(group, words, counts[group]) for group, words in GROUPS if counts[group]]
    segments = "".join(f'<span class="lb-seg {group}" style="flex:{n}"><b class="num">{n}</b></span>' for group, _, n in shown)
    said = ", ".join(f"{n} {words}" for _, words, n in shown)
    bar = f'<span class="lb-bar" role="img" aria-label="{escape(name, quote=True)}: {escape(said, quote=True)}">{segments}</span>'
    card = tooltip.glance(W.CLASSES_LEAD.format(name=name, found=count(total, "manoeuvre"), days=S.WINDOW_DAYS),
                          [("", words.capitalize(), count(n, "manoeuvre")) for _, words, n in shown],
                          W.CLASSES_NOTE.format(verdict=W.CARE_WORDS[care.get(name)][0]), foot_html=help_foot("classes"))
    return (f'<span class="fu-cell cl" data-l="{label}"><span class="cl-track">{tooltip.tip_html(bar, card, key=f"cl-{name}")}</span>'
            f'<span class="fu-v"><span class="num">{escape(routine)}</span></span></span>')


def classes_key(counts, uid):
    """The one key for the manoeuvre classes column: each class some satellite has, as the bars colour it, its word
    opening what it means. counts: class_counts."""
    present = [(group, words) for group, words in GROUPS if any(c[group] for c in counts.values())]
    marks = "".join(f'<span><i class="lb-sw {group}" aria-hidden="true"></i>{term(words, group, uid)}</span>'
                    for group, words in present)
    return f'<span class="lb-key">{marks}</span>' if present else ""


def patterns(rows, forecasts, counts, care, now, parked=None):
    """One row per satellite, in the timeline's order, its columns parted by grooves: its usual interval between
    east-west manoeuvres and how even it is; where it is in this cycle, every row on one scale of days; where it sits
    in its longitude deadband today; and what its manoeuvres of the last 365 days were, under the column's one key.
    rows: ui.figures.burns.rhythm; forecasts: {satellite: next_step.satellite_forecast}; counts: class_counts; care:
    {satellite: passes} (ui.burn_record.care_of); parked: {new satellite: the day it parked, NaT while on its way}."""
    parked = parked or {}
    longest = max([max(row["since_days"] or 0, row["q3_days"] or 0) for row in rows] + [1])
    scale = 10 * math.ceil(longest * 1.05 / 10)
    days = "".join(f"<span>{d:g}{' d' if d else ''}</span>" for d in (0, scale / 2, scale))
    sides = tooltip.axis([(25, "west"), (50, "slot"), (75, "east")])   # the deadband's two edges, either side of the slot
    heads = ('<div class="rh hd"><span>Satellite</span>' + _head(*W.PATTERN_HEADS[0])
             + _head(*W.PATTERN_HEADS[1], f'<span class="fu-scale">{days}</span>') + _head(*W.PATTERN_HEADS[2], sides)
             + _head(*W.PATTERN_HEADS[3], classes_key(counts, "head")) + "</div>")
    lines = "".join(f'<div class="rh"><b>{escape(row["satellite"])}</b>{_interval(row, parked.get(row["satellite"]))}{_cycle(row, scale)}'
                    f'{_deadband(row["satellite"], forecasts.get(row["satellite"]), now)}'
                    f'{_classes(row["satellite"], counts.get(row["satellite"]), care)}</div>' for row in rows)
    # narrower than a desktop the heads are not drawn, so the column's key stands once over the rows
    narrow = f'<div class="rh-key"><b>{escape(W.PATTERN_HEADS[3][0])}</b>{classes_key(counts, "top")}</div>'
    return f'<div class="rhythm">{narrow}{heads}{lines}</div>'


# ---- chapter 3: what the estimate says -----------------------------------------------------------------------------

def fuel_claim(fuel):
    """The fuel table's finding: the satellite with the fewest years of station-keeping budget left, by the estimate."""
    banded = {name: f["years"] for name, f in fuel.items() if f and f["years"]}
    if not banded:
        return W.FUEL_RATE
    name = min(banded, key=lambda n: banded[n][::-1])
    low, high = banded[name]
    if low >= N.YEARS_CAP:
        return W.FUEL_PLENTY.format(years=N.YEARS_CAP)
    years = f"{low:.0f} to {high:.0f} years" if round(low) != round(high) else f"about {low:.0f} years"
    return W.FUEL_LEAST.format(name=name, years=years)
