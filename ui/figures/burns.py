"""Burns: when each satellite's orbit was corrected, and how steadily.

burn_timeline    one row per satellite on a shared time axis, every row's line the full
                 width; each burn a small mark (east-west a dot, north-south a diamond)
                 whose hover card says what it was and why, when, how much and how long
                 after the one before; under a heading at the rows' end, the days since
                 each satellite's last east-west burn, in the warning colour once that
                 has run past the usual window. Its key is drawn by the page
                 (ui/station_story.py timeline_key), where it can wrap on a phone.
cadence_summary  the rhythm of each satellite and kind as numbers and one word.
rhythm           one line per satellite: how often it burns east-west, how far it is
                 into the current cycle, and when the next burn is due.

`burns` is a table with one row per detected manoeuvre: satellite, kind
("east-west" or "north-south"), window_start and window_end (UTC: the element sets
before and at the detected jump, so the burn is somewhere inside), d_sma_km and
d_inc_deg. One date for one burn on the whole page: the end of its window, as the
list and the score date it; both ends are on its card. burns_from_detections builds it from the detector's output.
No Streamlit and no clock: the caller passes the time span.
"""
import re
from html import escape

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from analysis.signed import signed
from ui.figures import burns_settings
from ui import palette
from ui import station_settings as W
from ui.burn_groups import COLOURS, CONFIDENCE_WORDS, GROUPS, GROUP_SYMBOL, VERDICT, group_of, why
from ui.tooltip import PLOTLY_HOVER, plotly_card
from ui.type_scale import CHART_LABEL_PX

EAST_WEST = "east-west"
NORTH_SOUTH = "north-south"
KINDS = (EAST_WEST, NORTH_SOUTH)
COLUMNS = ["satellite", "kind", "window_start", "window_end", "d_sma_km", "d_inc_deg"]
KIND_LABEL = {EAST_WEST: "East-west", NORTH_SOUTH: "North-south"}
# The burn list on the page draws the same two shapes (ui/theme.css, .mk.ew and .mk.ns).
KIND_SYMBOL = {EAST_WEST: "circle", NORTH_SOUTH: "diamond-open"}
PATTERN_REGULAR, PATTERN_IRREGULAR, PATTERN_TOO_FEW = "regular", "irregular", "too few"

# What burn_timeline needs of the classified burns (ui/burn_record.py classified) to colour a mark by what the burn was.
KIND_COLUMNS = ["satellite", "kind", "window_end", "burn_class", "confidence", "counted", "tests", "note"]

MARK_PX = 9                   # one burn's mark
ROW_PX = 46                   # height of one satellite's row: its name, then its line
NAME_UP_PX = 13               # how far over its line a satellite's name sits
NOTE_DOWN_PX = 10             # how far under its line a note sits (no burn, parked): nearer it than the next row's name
HEAD_PX = 40                  # above the rows: the heading of the column at their end, and "now"
AXIS_PX = 36                  # the date axis under them
END_PX = 78                   # room after a row for the days since its last east-west burn, under their heading
# The names of what is written on the chart (layout.annotations), so each can be told from the others
NAME, SINCE, SINCE_HEAD, NO_BURN, PARKED = "satellite", "since", "since head", "no burn", "parked"
COMMISSIONING_SYMBOL = "triangle-up-open"   # a shape no station-keeping burn and no expected mark takes


def burns_from_detections(detected_by_satellite):
    """Turn detector output into the burns table.

    detected_by_satellite maps a satellite name to the frame returned by
    analysis.maneuver_detection.detect_navik_maneuvers, run on that satellite's
    element sets sorted by EPOCH. A flagged row's window runs from the previous
    row's EPOCH to its own. A row flagged for both kinds gives two burns.
    """
    rows = []
    for name, df in detected_by_satellite.items():
        epoch = pd.to_datetime(df["EPOCH"]).reset_index(drop=True)
        for flag, kind in (("EW_MANEUVER", EAST_WEST), ("NS_MANEUVER", NORTH_SOUTH)):
            for i in np.flatnonzero(df[flag].to_numpy(bool)):
                if i == 0:
                    continue  # no earlier element set, so no window
                rows.append((name, kind, epoch[i - 1], epoch[i], float(df["dSMA"].iloc[i]), float(df["dINC"].iloc[i])))
    return pd.DataFrame(rows, columns=COLUMNS)


def _naive_utc(ts):
    ts = pd.Timestamp(ts)
    return ts.tz_convert("UTC").tz_localize(None) if ts.tzinfo else ts


def _clean(burns):
    """Burns in time order (of the ends of their windows), timestamps as naive UTC."""
    b = burns.reindex(columns=COLUMNS)
    for c in ("window_start", "window_end"):
        b[c] = pd.to_datetime(b[c], utc=True).dt.tz_localize(None)
    return b.sort_values("window_end").reset_index(drop=True)


def _when(ts):
    return f"{ts.day} {ts:%b %Y %H:%M}"


def _when_after(first, ts):
    """ts, leaving out what it shares with first: '04:10', '4 Mar 04:10' or the whole date."""
    if ts.date() == first.date():
        return f"{ts:%H:%M}"
    return f"{ts.day} {ts:%b %H:%M}" if ts.year == first.year else _when(ts)


def _width_words(delta):
    hours = delta.total_seconds() / 3600
    return f"{hours:.0f} hours" if hours < 48 else f"{hours / 24:.1f} days"


def _days(value):
    return f"{value:.0f} d"


def with_classes(b, kinds):
    """`b` with what each burn was (the columns of KIND_COLUMNS, matched on satellite, kind and window_end) and the
    picture's group for it; a burn the table does not hold has no group and is drawn as before."""
    if kinds is None or not len(kinds):
        return b.assign(group=None)
    k = kinds.reindex(columns=KIND_COLUMNS).copy()
    k["window_end"] = pd.to_datetime(k["window_end"], utc=True).dt.tz_localize(None)
    b = b.merge(k.drop_duplicates(["satellite", "kind", "window_end"]), on=["satellite", "kind", "window_end"], how="left")
    b["group"] = [group_of(c, bool(n)) if isinstance(c, str) else None for c, n in zip(b["burn_class"], b["counted"])]
    return b


def _mark_hover(row):
    """One burn: what it was (in its name), why in a line, when (the window it fell in), how much it changed the orbit,
    and the gap since the one before. How it counts, how sure, and the tests behind it are on its row of the list (tests_of)."""
    when = (f"{_when(row.window_start)} – {_when_after(row.window_start, row.window_end)} UTC "
            f"({_width_words(row.window_end - row.window_start)})")
    change = f"semi-major axis {signed(row.d_sma_km, 2)} km" if row.kind == EAST_WEST else f"inclination {signed(row.d_inc_deg, 3)}°"
    gap = "first in view" if pd.isna(row.gap_days) else f"{_days(row.gap_days)} after the one before"
    if not pd.isna(row.usual_days):
        gap += f", usually {_days(row.usual_days)}"
    lines, name = [("When", when), ("Change", change), ("Gap", gap)], f"{row.satellite} · {row.kind} manoeuvre"
    if isinstance(getattr(row, "burn_class", None), str):
        name += f": {dict(GROUPS).get(row.group, row.burn_class)}"
        lines.insert(0, ("Why", why(row.burn_class, bool(row.counted), row.note, short=True)))
    return plotly_card(name, *lines)


def tests_of(burn):
    """What was tested of one classified burn (a row of with_classes): [(label, words)]: what it was, why, how sure, and
    each test (_tested). [] for a burn the classifier did not see."""
    if not isinstance(burn.get("burn_class"), str):
        return []
    return [("What", f"{dict(GROUPS).get(burn['group'], burn['burn_class'])} ({VERDICT.get(burn['group'], '')})"),
            ("Why", why(burn["burn_class"], bool(burn["counted"]), burn["note"])),
            ("Sure", CONFIDENCE_WORDS.get(burn["confidence"], str(burn["confidence"])))] + _tested(
                str(burn["tests"] or ""), "km" if burn["kind"] == EAST_WEST else "°")


# The classifier's own notes of its tests (analysis/burn_classes.py) said in plain words: (its wording, the label, ours).
_WHOSE = {"own": "its own", "peers": "other satellites'"}
_TESTS = [
    (r"T1 interval: (?:pass|fail), (\S+) d (inside|outside) (own|peers) range (\S+)-(\S+) d", "Interval",
     lambda m: f"{m[1]} d, {m[2]} {_WHOSE[m[3]]} usual {m[4]} to {m[5]} d"),
    (r"T1 interval: pass, (\S+) d within \S+ of the model (\S+) d", "Interval", lambda m: f"{m[1]} d; its drift predicts {m[2]} d"),
    (r"(\S+) d against the model (\S+) d", "Interval", lambda m: f"its drift predicts {m[2]} d"),
    (r"T1 interval: no earlier burn", "Interval", lambda m: "no earlier manoeuvre to measure from"),
    (r"T1 interval: no norm to compare with", "Interval", lambda m: "too few to compare with"),
    (r"[TN]2 size: no norm", "Size", lambda m: "too few to compare with"),
    (r"T3 direction: drift before too small to give a direction", "Direction",
     lambda m: "its drift before was too small to give a direction"),
    (r"T3 direction: (?:pass|fail), drift before (\S+) degrees/day, (reverses|does not reverse) it, (.+)", "Direction",
     lambda m: f"it drifted {m[1]}° a day before, and this {m[2]} it, {m[3]}"),
    (r"N1 moves the inclination towards its target: (True|False)", "Direction",
     lambda m: f"{'moves' if m[1] == 'True' else 'does not move'} the inclination towards its target"),
    (r"N3 gap: first", "Interval", lambda m: "the first of its kind in the record"),
    (r"N3 gap (\S+) d", "Interval", lambda m: f"{m[1]} d since the one before"),
    (r"N4 radial move (small|large)", "Semi-major axis",
     lambda m: f"changed {'little' if m[1] == 'small' else 'a lot'} at the same time"),
]
_SIZE = re.compile(r"[TN]2 size: (?:pass|fail), (\S+) is (\S+)x the (own|peers) median (\S+)")


def _tested(tests, unit):
    """One classified burn's tests as [(label, words)], a second line about the same thing joined to the first. The
    size tested is the lasting change (the medians before and after), not the step between two records in its row, so
    it is called that. A note of a kind not listed is shown as it is: never dropped."""
    said, gap = {}, "" if unit == "°" else " "
    for test in filter(None, tests.split("; ")):
        label, words = "Test", test
        if m := _SIZE.fullmatch(test):
            label = "Size"
            words = f"lasting change {m[1]}{gap}{unit}, {m[2]} times {_WHOSE[m[3]]} median of {m[4]}{gap}{unit}"
        else:
            for pattern, name, ours in _TESTS:
                if m := re.fullmatch(pattern, test):
                    label, words = name, ours(m)
                    break
        said[label] = f"{said[label]}; {words}" if label in said else words
    return list(said.items())


def _commissioning(frame, satellites):
    """The manoeuvres that raised a new satellite's orbit and stopped its drift at its slot
    (analysis/history_run.commissioning_burns), for the satellites drawn: in time order, times as naive UTC, with
    the day the satellite parked (NaT while it is on its way). None when there are none."""
    if frame is None or not len(frame):
        return None
    c = frame[frame["satellite"].isin(satellites)].copy()
    for column in ("window_start", "window_end", "parked"):
        c[column] = pd.to_datetime(c[column], utc=True).dt.tz_localize(None)
    return c.sort_values("window_end") if len(c) else None


def _commissioning_hover(row):
    """One of them: when, how much it changed the orbit, and that it came before the satellite parked."""
    when = (f"{_when(row.window_start)} – {_when_after(row.window_start, row.window_end)} UTC "
            f"({_width_words(row.window_end - row.window_start)})")
    before = "it is still on its way to its slot" if pd.isna(row.parked) else f"it parked on {_when(row.parked)} UTC"
    return plotly_card(f"{row.satellite} · {W.COMMISSIONING}", ("What", W.COMMISSIONING_COUNTED), ("When", when),
                       ("Change", f"semi-major axis {signed(row.d_sma_km, 1, True)} km · inclination {signed(row.d_inc_deg, 3)}°"),
                       ("Before", before))


def _since_hover(r):
    """The row's end: days since its last east-west burn, the usual interval, and whether that has run out."""
    if r["since_days"] is None:
        return plotly_card(r["satellite"], ("Last east-west manoeuvre", "none in view"))
    lines = [("Last east-west manoeuvre", f"{_days(r['since_days'])} ago, {_when(r['last'])} UTC")]
    if r["median_days"] is not None:
        lines.append(("Usually", f"every {_days(r['median_days'])} "
                      + ("(one interval)" if r["count"] == 2 else f"({r['q1_days']:.0f} to {_days(r['q3_days'])})")))
    if r["late"]:
        lines.append(("Late", f"past the usual {_days(r['q3_days'])}"))
    return plotly_card(r["satellite"], *lines)


def burn_timeline(burns, satellites, start, end, kinds=None, records=None, commissioning=None):
    """One row per satellite on a shared time axis over [start, end]: each burn from `start` on a small mark (east-west
    a dot, north-south a diamond); `burns` may reach back before `start`, and those earlier ones are not drawn but
    still give each burn its gap and each satellite its current cycle. Every row's line runs the full width of the
    plot at one weight, whatever the axis is lengthened to later (ui/figures/forecast_marks.py), the satellite's name
    written over it, inside the plot, so the plot keeps its width on a phone; a satellite with no burn in view says so
    under its line, with the days looked in (`records`: {satellite: days}; the axis's own span when not given). The stretch from a
    satellite's last east-west burn to the end, its current cycle, is a thicker line, in the warning colour once it has
    run past the usual window (rhythm's late); the days it has run are written at the row's end, right-aligned under
    one heading. Every mark, every end value and the heading open a hover card.
    With `kinds` (the classified burns, KIND_COLUMNS) each mark is filled by what the burn was (ui/burn_groups.py
    COLOURS and GROUP_SYMBOL), and its hover card says what, why (ui/burn_groups.py why), how sure, and the tests.
    With `commissioning` (analysis/history_run.commissioning_burns: the manoeuvres that raised a new satellite's orbit
    and stopped its drift at its slot) each of those is an open triangle on the satellite's row, its card saying it
    is not station-keeping and not scored; the day the satellite parked is ticked and named on its row; and such a
    satellite never says it has no manoeuvre. They carry no size here, so their large steps stretch no scale.
    The figure carries no legend: the page draws the key (ui/station_story.py timeline_key)."""
    start, end = _naive_utc(start), _naive_utc(end)
    satellites = list(satellites)
    b = with_classes(_with_gaps(_clean(burns)), kinds)
    b["usual_days"] = b.groupby(["satellite", "kind"])["gap_days"].transform("median")
    # earlier burns are not drawn; they still count for the gaps and the current cycle. In view: found (its window's
    # end, where it is drawn) from `start` on, as the page counts and lists them
    b = b[b["window_end"] >= start]
    row_of = {name: -i for i, name in enumerate(satellites)}
    fig = go.Figure()
    for kind in KINDS:
        rows = b[(b["kind"] == kind) & b["satellite"].isin(satellites)]
        marker = {"symbol": KIND_SYMBOL[kind], "size": MARK_PX, "color": palette.INK,
                  "line": {"color": palette.INK, "width": 1.5}}
        if kinds is not None:   # shape and fill both say what the burn was (GROUP_SYMBOL, COLOURS)
            shape = KIND_SYMBOL[kind].replace("-open", "")
            ink = [COLOURS.get(g) or palette.INK for g in rows["group"]]
            marker.update(symbol=[shape + GROUP_SYMBOL.get(g, "-open") for g in rows["group"]], color=ink,
                          line={"color": ink, "width": 1.5})
        fig.add_trace(go.Scatter(
            x=rows["window_end"], y=[row_of[s] for s in rows["satellite"]], mode="markers", name=KIND_LABEL[kind],
            cliponaxis=False, hoverinfo="text", hovertext=[_mark_hover(r) for r in rows.itertuples()], marker=marker))
    label = {"showarrow": False, "hoverlabel": {k: v for k, v in PLOTLY_HOVER.items() if k != "align"}}
    at_end = {"xref": "paper", "x": 1, "xshift": END_PX - 10, "xanchor": "right", "align": "right"}
    at_start = {"xref": "paper", "x": 0, "xanchor": "left"}
    with_burns = set(b["satellite"])
    raised = _commissioning(commissioning, satellites)
    if raised is not None:   # what raised and parked a new satellite: its own mark, never one of the station-keeping ones
        rows = raised[raised["window_end"] >= start]
        with_burns |= set(rows["satellite"])   # one with these in view never says "no manoeuvre found": the page says what is true
        fig.add_trace(go.Scatter(
            x=rows["window_end"], y=[row_of[s] for s in rows["satellite"]], mode="markers", name=W.COMMISSIONING,
            cliponaxis=False, hoverinfo="text", hovertext=[_commissioning_hover(r) for r in rows.itertuples()],
            marker={"symbol": COMMISSIONING_SYMBOL, "size": MARK_PX + 1, "color": palette.MUTED,
                    "line": {"color": palette.MUTED, "width": 1.5}}))
        for name, parked in raised.groupby("satellite")["parked"].first().dropna().items():
            if start <= parked <= end:   # the day it parked, on its row
                y = row_of[name]
                fig.add_shape(name=PARKED, type="line", x0=parked, x1=parked, y0=y - 0.2, y1=y + 0.2,
                              line={"color": palette.MUTED, "width": 1.5})
                fig.add_annotation(name=PARKED, x=parked, xanchor="left", xshift=4, yref="y", y=y, yshift=-NOTE_DOWN_PX,
                                   text=W.PARKED.format(day=f"{parked.day} {parked:%b}"),
                                   font={"color": palette.MUTED, "size": CHART_LABEL_PX}, **label)
    for r in rhythm(burns, satellites, end):
        y, late = row_of[r["satellite"]], bool(r["late"])
        # the row's line: across the whole plot (paper), so every row has the same one whatever the dates shown
        fig.add_shape(type="line", xref="paper", x0=0, x1=1, y0=y, y1=y, line={"color": palette.TRACK, "width": 1}, layer="below")
        if r["last"] is not None:
            fig.add_shape(type="line", x0=r["last"], x1=end, y0=y, y1=y, layer="below",
                          line={"color": palette.WARN if late else palette.FILL, "width": 3})
        # its name over its line, inside the plot: on a phone a column of names beside the plot would leave no plot
        fig.add_annotation(name=NAME, yref="y", y=y, yshift=NAME_UP_PX, text=escape(r["satellite"]),
                           font={"color": palette.INK, "size": CHART_LABEL_PX}, **at_start, **label)
        if r["satellite"] not in with_burns:
            days = (records or {}).get(r["satellite"], (end - start).days)
            fig.add_annotation(name=NO_BURN, yref="y", y=y, yshift=-NOTE_DOWN_PX, text=W.NO_BURN.format(days=days),
                               font={"color": palette.MUTED, "size": CHART_LABEL_PX}, **at_start, **label)
        fig.add_annotation(name=SINCE, yref="y", y=y, text="–" if r["since_days"] is None else _days(r["since_days"]),
                           font={"color": palette.WARN if late else palette.MUTED, "family": palette.FONT,
                                 "size": CHART_LABEL_PX}, hovertext=_since_hover(r), **at_end, **label)
    hover = plotly_card(W.SINCE_MEANS)
    fig.add_annotation(name=SINCE_HEAD, yref="paper", y=1, yanchor="bottom", yshift=4, text=W.SINCE_HEAD,
                       font={"color": palette.MUTED, "size": CHART_LABEL_PX}, hovertext=hover, **at_end, **label)
    axis = {"fixedrange": True, "zeroline": False, "automargin": True}
    fig.update_layout(
        height=ROW_PX * max(len(satellites), 1) + HEAD_PX + AXIS_PX, margin={"l": 8, "r": END_PX, "t": HEAD_PX, "b": 8},
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", font={"color": palette.INK, "family": palette.FONT},
        dragmode=False, hoverlabel=PLOTLY_HOVER, showlegend=False,
        xaxis={"type": "date", "range": [start, end], "showgrid": False, "linecolor": palette.TRACK,
               "tickcolor": palette.TRACK, "tickfont": {"color": palette.MUTED, "size": CHART_LABEL_PX}, **axis},
        yaxis={"range": [-len(satellites) + 0.5, 0.5], "tickvals": list(row_of.values()),
               "ticktext": [escape(s) for s in satellites], "showticklabels": False,   # the names are written in the plot
               "showgrid": False, "showline": False, "ticks": "", **axis})
    return fig


def _with_gaps(b):
    """The burns plus days since the previous burn of the same satellite and kind (blank for the first)."""
    b = b.copy()
    b["gap_days"] = b.groupby(["satellite", "kind"])["window_end"].diff().dt.total_seconds() / 86400
    return b


def cadence_summary(burns, satellites):
    """One dict per satellite and kind: count, median_days, q1_days, q3_days, iqr_days, longest_gap_days,
    pattern, and last (the end of the latest burn's window, or None).

    Intervals are days between the ends of successive windows of the same kind.
    The interval numbers are None when there are fewer than two burns. The pattern is
    "too few" under BURN_MIN_FOR_PATTERN burns, "regular" when the IQR is at most
    BURN_REGULAR_MAX_IQR_SHARE of the median, else "irregular".
    """
    b = _with_gaps(_clean(burns))
    out = []
    for name in satellites:
        for kind in KINDS:
            mine = b[(b["satellite"] == name) & (b["kind"] == kind)]
            gaps = mine["gap_days"].dropna().to_numpy()
            row = {"satellite": name, "kind": kind, "count": len(mine), "median_days": None, "q1_days": None,
                   "q3_days": None, "iqr_days": None, "longest_gap_days": None, "pattern": PATTERN_TOO_FEW,
                   "last": mine["window_end"].max() if len(mine) else None}
            if len(gaps):
                q1, med, q3 = np.percentile(gaps, [25, 50, 75])
                row.update(median_days=float(med), q1_days=float(q1), q3_days=float(q3), iqr_days=float(q3 - q1),
                           longest_gap_days=float(gaps.max()))
                if len(mine) >= burns_settings.BURN_MIN_FOR_PATTERN:
                    regular = q3 - q1 <= burns_settings.BURN_REGULAR_MAX_IQR_SHARE * med
                    row["pattern"] = PATTERN_REGULAR if regular else PATTERN_IRREGULAR
            out.append(row)
    return out


def rhythm(burns, satellites, as_of):
    """One dict per satellite, in the order given, for its east-west burns (the ones that keep it in its slot):
    cadence_summary's numbers, plus since_days (days from the latest burn to as_of, the end of the data),
    due_in_days (the median interval less since_days: below zero once the usual time has passed),
    late (True once since_days passes the upper quartile, the end of the usual window) and ns_count.

    Without a median interval since_days may still be known, and due_in_days and late are None.
    """
    as_of = _naive_utc(as_of)
    rows = {(r["satellite"], r["kind"]): r for r in cadence_summary(burns, satellites)}
    out = []
    for name in satellites:
        row = dict(rows[(name, EAST_WEST)], ns_count=rows[(name, NORTH_SOUTH)]["count"])
        since = (as_of - row["last"]).total_seconds() / 86400 if row["last"] is not None else None
        known = row["median_days"] is not None and since is not None
        row.update(since_days=since, due_in_days=row["median_days"] - since if known else None,
                   late=since > row["q3_days"] if known else None)
        out.append(row)
    return out
