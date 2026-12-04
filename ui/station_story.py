"""The Station-keeping page's own parts (views/station_keeping.py), as HTML: each chapter's heading and the finding it
declares, the picture of how a manoeuvre is found, the burn timeline's key, and the table of each satellite's pattern.

Pure: no Streamlit and no clock. Every word is in ui/station_settings.py; the numbers come from what the page already
works out (ui/figures/burns.py rhythm, ui/next_step.py satellite_forecast, ui/burn_record.py classified).
"""
import math
from html import escape

import pandas as pd

from analysis import burn_class_settings as S
from ui import next_step, palette, surfaces, tooltip
from ui import next_step_settings as N
from ui import station_settings as W
from ui.burn_groups import GROUPS, OFF, RESPONSE, ROUTINE, group_of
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


def chapter(which, finding, first=False):
    """A chapter's heading: its number and name, then the finding it declares from today's data."""
    number, name = which
    return (f'<div class="ch{" first" if first else ""}"><span class="ch-n">{number}</span>'
            f'<span class="ch-name">{escape(name)}</span><h2>{escape(finding)}</h2></div>')


def claim(finding):
    """A picture's own heading inside a chapter: what it shows today."""
    return f'<div class="ch-claim">{escape(finding)}</div>'


def line(words_html):
    """The one plain line under a picture."""
    return f'<p class="ch-line">{words_html}</p>'


def term(words, key, uid=""):
    """`words` as a term that opens what it means (W.TERMS[key]): a bold lead, short lines, a small picture where one helps."""
    lead, items, note = W.TERMS[key]
    card = tooltip.glance(lead, [("", name, said) for name, said in items], note) + _PICTURES.get(key, "")
    return tooltip.tip_html(escape(words), card, key=f"sk-{key}-{uid}")


def _axis(labels):
    """Words under a small picture, each centred at its share of the width: [(percent, words)]. Spans only."""
    return '<span class="sk-axis">' + "".join(f'<span style="left:{at:g}%">{escape(words)}</span>' for at, words in labels) + "</span>"


def _picture(body_html, labels):
    return f'<span class="tt-pic">{body_html}{_axis(labels)}</span>'


# The small pictures in the terms' tooltips, drawn with the parts the page itself uses (spans only: a tooltip may sit
# inside a paragraph): the outlook's track, the deadband gauge and the cycle bar.
_TRACK = ('<span class="ol-track"><i class="ol-drift" style="width:82%"></i><em class="ol-ideal" style="left:30%;width:14%"></em>'
          '<s class="ol-last" style="left:66%"></s><u class="ol-edge" style="left:82%"></u></span>')
_AHEAD = _picture(_TRACK, [(4, "now"), (37, "expected"), (66, "latest"), (88, "edge")])
_PICTURES = {
    "expected": _AHEAD, "latest": _AHEAD,
    "deadband": _picture(surfaces.gauge(0.2, -1.0, 1.0, "ok", tick=0.0)[0], [(25, "west edge"), (50, "slot"), (75, "east edge")]),
    "this-cycle": _picture('<span class="cycle"><em style="left:55%;width:25%"></em><b style="left:66%"></b>'
                           '<i style="width:40%"></i><u style="left:40%"></u></span>',
                           [(4, "last"), (40, "now"), (67, "usual interval")]),
}
_PICTURES["interval"] = _PICTURES["cycle"] = _PICTURES["this-cycle"]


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
    """How a manoeuvre is found, drawn: a step in the semi-major axis and a step in the inclination, each with the
    threshold in use (ui.measures.thresholds), then the one plain line. words: what the two kinds are called (a medium
    orbit's: W.MEDIUM_WORDS). The rule itself is in the page's help (ui/forecast_explainer.py)."""
    words, holds = words or {}, int(thresholds["persist_window"])
    panels = "".join(f'<div class="dt-p">{surfaces.picture(_step(kind, thresholds[key], unit, holds, words.get(kind, kind)))}</div>'
                     for kind, key, unit in ((EAST_WEST, "sma_threshold", " km"), (NORTH_SOUTH, "inc_threshold", "°")))
    said = W.DETECT_LINE.format(ew=words.get(EAST_WEST, EAST_WEST), ns=words.get(NORTH_SOUTH, NORTH_SOUTH))
    return f'{claim(W.DETECT_TITLE)}<div class="dt-row"><div class="dt">{panels}</div>{line(escape(said))}</div>'


def timeline_key():
    """The burn timeline's key, group by group, each word opening what it means. It is HTML, not the chart's own
    legend, so it wraps on a phone and each entry can say what was tested."""
    groups = ""
    for heading, entries in W.KEY:
        items = "".join(f'<span class="tk-i"><i class="{cls}" aria-hidden="true"></i>{term(words, key, cls)}</span>'
                        for cls, words, key in entries)
        groups += f'<div class="tk-g"><b>{escape(heading)}</b>{items}</div>'
    return f'<div class="tk">{groups}</div>'


def found_claim(names, burns, days):
    """Chapter 1's finding: how many manoeuvres were found in how many days of records, by kind."""
    east_west = int((burns["kind"] == EAST_WEST).sum())
    if not len(burns):
        return W.FOUND_NONE.format(names=listed(names), days=days)
    return W.FOUND.format(names=listed(names), found=count(len(burns), "manoeuvre"), days=days, ew=east_west,
                          ns=len(burns) - east_west)


def timeline_claim(burns, satellites, days):
    """The timeline's finding: which satellite manoeuvred most often, and which not at all."""
    counts = burns["satellite"].value_counts()
    counts = counts[counts.index.isin(satellites)]
    if counts.empty:
        return W.TIMELINE_NONE
    quiet = [name for name in satellites if name not in counts.index]
    return (W.TIMELINE_MOST.format(name=counts.idxmax(), n=int(counts.max()), days=days)
            + ("; " + W.TIMELINE_QUIET.format(names=listed(quiet)) if quiet else ""))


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
        said = W.RHYTHM.format(names=listed(names), steady=len(steady), n=len(rows),
                               span=f"{low}" if low == high else f"{low} to {high}")
    else:
        said = W.RHYTHM_NONE.format(names=listed(names))
    known = [f for f in forecasts if f["status"] in ("ok", "weak") and not f["confirm"]]
    inside = sum(abs(f["pos"]) <= f["box"] for f in known)
    return said + (W.INSIDE.format(inside=inside, known=len(known)) if known else "")


def record_claim(record, counts):
    """The burn record's finding: how many of the manoeuvres counted were routine, and whose the others were."""
    if not record or not record["decided"]:
        return W.RECORD_NONE
    said = W.RECORD.format(routine=record[ROUTINE], decided=record["decided"])
    whose = sorted(((c[RESPONSE] + c[OFF], name) for name, c in counts.items() if c[RESPONSE] + c[OFF]), reverse=True)
    if whose:
        said += W.RECORD_NOT.format(n=record["irregular"], who=", ".join(f"{name} ({n})" for n, name in whose[:3]))
    return said


def _head(words, key, scale_html=""):
    return f'<span class="fu-h">{term(words, key, "head")}{scale_html}</span>'


def _value(number, card, key):
    """A cell's number, in the number face, opening its card. The face is set on the number alone, so the card it
    opens keeps the page's own."""
    trigger = '<span class="num">' + escape(number) + "</span>"
    return f'<span class="fu-v">{tooltip.tip_html(trigger, card, key=key)}</span>'


def _interval(row):
    words, tone = W.PATTERN_WORDS[row["pattern"]]
    chip = surfaces.chip(words, tone)
    if row["median_days"] is None:
        return f'<span class="ev" data-l="{W.PATTERN_HEADS[0][0]}"><span class="muted">–</span>{chip}</span>'
    spread = row["iqr_days"] / row["median_days"] if row["median_days"] else 0.0
    card = tooltip.glance(f"{row['satellite']} · east-west interval", [
        ("", "Found", f"{count(row['count'], 'east-west manoeuvre')} in the record"),
        ("", "Median", f"{row['median_days']:.0f} d between one and the next"),
        ("", "Middle half", f"{row['q1_days']:.0f} to {row['q3_days']:.0f} d"),
        ("", "Spread", f"{spread:.0%} of the median; steady at {B.BURN_REGULAR_MAX_IQR_SHARE:.0%} or less")])
    number = _value(f"{row['median_days']:.0f} d", card, f"iv-{row['satellite']}")
    return f'<span class="ev" data-l="{W.PATTERN_HEADS[0][0]}">{number}{chip}</span>'


def _cycle(row, scale):
    """Where the satellite is in its cycle, on the scale every row shares: the days since its last east-west manoeuvre
    as a bar ending at now, its usual interval (the middle half of its intervals) shaded, its median a line."""
    label = W.PATTERN_HEADS[1][0]
    if row["since_days"] is None:
        return f'<span class="fu-cell" data-l="{label}">{DASH}</span>'
    at = lambda days: f"{100 * min(days, scale) / scale:.1f}%"
    items = [("", "Last east-west manoeuvre", f"{row['last'].day} {row['last']:%b %Y}, {row['since_days']:.0f} d before now")]
    band = ""
    if row["median_days"] is not None:
        band = (f'<em style="left:{at(row["q1_days"])};width:{at(row["q3_days"] - row["q1_days"])}"></em>'
                f'<b style="left:{at(row["median_days"])}"></b>')
        where = ("past" if row["late"] else "inside" if row["since_days"] >= row["q1_days"] else "before")
        items += [("", "Usual interval", f"{row['q1_days']:.0f} to {row['q3_days']:.0f} d, median {row['median_days']:.0f} d"),
                  ("", "Now", f"{where} its usual interval")]
    bar = (f'<span class="cycle{" late" if row["late"] else ""}">{band}<i style="width:{at(row["since_days"])}"></i>'
           f'<u style="left:{at(row["since_days"])}"></u></span>')
    value = _value(f"{row['since_days']:.0f} d", tooltip.glance(f"{row['satellite']} · this cycle", items),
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
    outside = not f["confirm"] and abs(f["pos"]) > f["box"]
    tone = "idle" if f["confirm"] else "warn" if outside else "ok"
    gauge = surfaces.gauge(f["pos"], -f["box"], f["box"], tone, tick=0.0)[0]
    edge = next_step._edge_days(f, now)
    card = tooltip.glance(f"{name} · longitude deadband", [
        ("", "Longitude now", f"{abs(f['pos']):.2f}° {next_step._side(f['pos'])} of its {'station' if f['confirm'] else 'slot'}"),
        ("", "Deadband", f"±{f['box']:g}° ({f['orbit_type']}): {'outside it' if outside else 'inside it'}"),
        ("", "Drift", f"{f['v0']:+.3f}° a day (east is +)"),
        ("", N.EDGE_TERM, f"in {edge} d, if it does not manoeuvre" if edge is not None else "not on this drift")],
        next_step._confirm_words(f)) + _picture(gauge, [(25, f"−{f['box']:g}°"), (50, "slot"), (75, f"+{f['box']:g}°")])
    value = _value(f"{f['pos']:+.2f}°", card, f"db-{name}")
    return f'<span class="fu-cell" data-l="{label}">{gauge}{value}</span>'


def _classes(name, counts, care):
    """What the satellite's manoeuvres of the last 365 days were: a bar cut by class, and how many of those counted
    were routine; its tooltip gives each class's count and whether the satellite passes."""
    label = W.PATTERN_HEADS[3][0]
    if not counts or not sum(counts.values()):
        return f'<span class="fu-cell cl" data-l="{label}">{DASH}</span>'
    segments = "".join(f'<span class="lb-seg {group}" style="flex:{n}"></span>' for group, n in counts.items() if n)
    decided = counts[ROUTINE] + counts[RESPONSE] + counts[OFF]
    verdict, _ = W.CARE_WORDS[care.get(name)]
    card = tooltip.glance(f"{name} · manoeuvres, last {S.WINDOW_DAYS} days",
                          [("", words.capitalize(), str(counts[group])) for group, words in GROUPS if counts[group]],
                          f"Burn record: {verdict}.")
    value = _value(f"{counts[ROUTINE]} of {decided} routine", card, f"cl-{name}")
    return f'<span class="fu-cell cl" data-l="{label}"><span class="lb-bar">{segments}</span>{value}</span>'


def patterns(rows, forecasts, counts, care, now):
    """One row per satellite, in the timeline's order: its usual interval between east-west manoeuvres and how even it
    is; where it is in this cycle, every row on one scale of days; where it sits in its longitude deadband today; and
    what its manoeuvres of the last 365 days were. rows: ui.figures.burns.rhythm; forecasts: {satellite:
    next_step.satellite_forecast}; counts: class_counts; care: {satellite: passes} (ui.burn_record.care_of)."""
    longest = max([max(row["since_days"] or 0, row["q3_days"] or 0) for row in rows] + [1])
    scale = 10 * math.ceil(longest * 1.05 / 10)
    days = "".join(f"<span>{d:g}{' d' if d else ''}</span>" for d in (0, scale / 2, scale))
    sides = _axis([(25, "west"), (50, "slot"), (75, "east")])   # the deadband's two edges, either side of the slot
    heads = ('<div class="rh hd"><span>Satellite</span>' + _head(*W.PATTERN_HEADS[0])
             + _head(*W.PATTERN_HEADS[1], f'<span class="fu-scale">{days}</span>') + _head(*W.PATTERN_HEADS[2], sides)
             + _head(*W.PATTERN_HEADS[3]) + "</div>")
    lines = "".join(f'<div class="rh"><b>{escape(row["satellite"])}</b>{_interval(row)}{_cycle(row, scale)}'
                    f'{_deadband(row["satellite"], forecasts.get(row["satellite"]), now)}'
                    f'{_classes(row["satellite"], counts.get(row["satellite"]), care)}</div>' for row in rows)
    return f'<div class="rhythm">{heads}{lines}</div>'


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
