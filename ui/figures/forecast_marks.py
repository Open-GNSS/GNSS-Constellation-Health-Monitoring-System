"""Now, and the east-west manoeuvres expected after it, on the burn timeline (ui/figures/burns.py burn_timeline), added
after it is made.

Now is a dotted line down every row with its word above it. Right of it, a downward triangle in the accent colour is a
satellite's expected east-west manoeuvre and a thin cross in the warning colour its latest date to manoeuvre (the last
day an east-west manoeuvre still keeps it inside its longitude deadband): shapes no past burn uses, so an expected mark
is never read as one that happened. Each mark's card says the kind, the date, the size and what the date rests on.
They sit past the data's end, so the time axis is lengthened to hold now and the furthest of them. The base figure is
copied, never changed (the timeline is kept between runs).
"""
import pandas as pd
import plotly.graph_objects as go

from ui import next_step_settings as N
from ui import palette
from ui.tooltip import PLOTLY_HOVER, plotly_card
from ui.type_scale import CHART_LABEL_PX

SYMBOL = {"expected": "triangle-down", "latest": "x-thin-open"}
COLOUR = {"expected": palette.ACCENT, "latest": palette.WARN}
NOW = "now"   # the name of the line and of its word (layout.shapes, layout.annotations)


def _when(date):
    return f"{date.day} {date:%b %Y}"


def _card(e):
    """One expected mark: which kind of manoeuvre, when, how large, and what the date rests on."""
    size = f"Δa {e['delta_a_km']:+.2f} km · Δv {e['delta_v_m_s']:.2f} m/s"
    drift = f"its drift, {e['drift_deg_per_day']:+.3f}° a day on {_when(e['as_of'])}"
    if e["kind"] == "expected":
        own = (f"±{e['own_half']:.2f}°, from its own routine manoeuvres" if e["own_known"] else
               f"±{e['own_half']:.2f}° ({N.OWN_BOX_FALLBACK_SHARE:g} of its deadband, assumed)")
        lines = [("Kind", "east-west: it holds the longitude"), ("When", f"about {_when(e['date'])}"), ("Size", size),
                 ("Based on", f"{drift}, reaching the edge of the band it keeps: {own}")]
    else:
        lines = [("Kind", "east-west: it holds the longitude"), ("When", f"by {_when(e['date'])}"),
                 ("Size by then", size),
                 ("Means", f"the last day an east-west manoeuvre still keeps it inside its ±{e['box']:g}° longitude deadband"),
                 ("Based on", f"{drift}, reaching the deadband edge about {_when(e['edge'])}")]
    return plotly_card(f"{e['satellite']} · {N.EXPECTED_WORDS[e['kind']]}", *lines, ("Changes", "if the operator manoeuvres first"))


def add_expected(fig, expected, satellites, end, now=None):
    """A copy of `fig` with now marked and one trace of expected marks per kind. `end` is the data's last day, `now`
    the time the look ahead was worked out at (None: no line). `expected` is next_step.expected_burns's list; only the
    satellites drawn in the timeline's rows are marked."""
    rows = {name: -i for i, name in enumerate(satellites)}
    expected = [e for e in expected if e["satellite"] in rows]
    if not expected and now is None:
        return fig
    out = go.Figure(fig)
    out.update_layout(hoverlabel=PLOTLY_HOVER)
    for kind, symbol in SYMBOL.items():
        mine = [e for e in expected if e["kind"] == kind]
        if not mine:
            continue
        out.add_trace(go.Scatter(
            x=[e["date"] for e in mine], y=[rows[e["satellite"]] for e in mine], mode="markers",
            name=N.EXPECTED_WORDS[kind], cliponaxis=False, hoverinfo="text", hovertext=[_card(e) for e in mine],
            marker={"symbol": symbol, "size": 11, "color": COLOUR[kind], "line": {"color": COLOUR[kind], "width": 2}}))
    last = max([pd.Timestamp(end)] + [pd.Timestamp(e["date"]) for e in expected])
    if now is not None:
        now = pd.Timestamp(now).tz_localize(None)
        last = max(last, now)
        out.add_shape(name=NOW, type="line", xref="x", yref="paper", x0=now, x1=now, y0=0, y1=1, layer="below",
                      line={"color": palette.MUTED, "width": 1.5, "dash": "dot"})
        out.add_annotation(name=NOW, xref="x", x=now, yref="paper", y=1, yanchor="bottom", yshift=2, showarrow=False,
                           text=NOW, font={"color": palette.MUTED, "size": CHART_LABEL_PX})
    out.update_xaxes(range=[out.layout.xaxis.range[0], last + pd.Timedelta(days=2)])
    return out
