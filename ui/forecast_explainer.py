"""Station-keeping's "Need help reading this page?": the method behind each chapter, as cards in the design of Home's
help (views/home.py _how, ui/theme.css .how-*), an icon and a heading, then a term and one short line per point. The
rule a manoeuvre is found by comes first, with the thresholds in use. Which other cards are drawn follows the
constellations shown: slot-keeping ones get the Δv card and how the next manoeuvre is dated; medium-orbit ones what
applies to them instead.
"""
from html import escape

from analysis.forecast_settings import (
    EOL_RAISE_M_S, FUEL_PRIOR_M_S_PER_YEAR, FUEL_PRIOR_RESERVE, NS_DV_PER_DEG, PLANNING_LEAD_DAYS,
)
from ui import icons, palette
from ui import next_step_settings as N
from ui import station_settings as W
from ui.burn_groups import OFF, OPEN, PLANNED, RESPONSE, ROUTINE
from ui.figures.slot_belt import text

_YEARLY = FUEL_PRIOR_M_S_PER_YEAR * FUEL_PRIOR_RESERVE   # the yearly budget assumed for the class, m/s
# (term, words): what the Δv, years left and inclination columns measure. {operator}: how many satellites shown have
# their operator's own budget.
FUEL = [
    ("Δv (delta-v)", "the change in speed a manoeuvre gives, in metres per second (m/s); the fuel burned grows with it"),
    ("Station-keeping budget", "the Δv a satellite carries to hold its slot over its life"),
    ("East-west manoeuvre", "changes the semi-major axis, and with it how fast the satellite drifts in longitude, to hold "
                            "the longitude inside its deadband: a few m/s or less each"),
    ("North-south manoeuvre", "changes the inclination, the orbit's tilt to the equator, to hold it near its target: "
                              f"about {NS_DV_PER_DEG:.0f} m/s per degree, the costliest kind"),
    ("Δv spent a year", "its station-keeping manoeuvres found in the last 365 days, east-west and north-south; not "
                        "relocations, end of life or record errors"),
    ("Its full bar", f"{_YEARLY:g} m/s a year, the yearly station-keeping budget assumed for this class of satellite "
                     f"({FUEL_PRIOR_M_S_PER_YEAR:g} m/s + {FUEL_PRIOR_RESERVE - 1:.0%} reserve): a typical budget's share "
                     "for one year of design life. Not this satellite's own figure, which operators do not publish. "
                     "Amber: over it"),
    ("Years left", f"({N.DESIGN_LIFE_YEARS}-year design life × {_YEARLY:g} m/s = {N.DESIGN_LIFE_YEARS * _YEARLY:g} m/s, "
                   "±35%) − Δv spent since launch at this year's rate − the end-of-life raise "
                   f"({'–'.join(f'{v:g}' for v in EOL_RAISE_M_S)} m/s), ÷ this year's rate. An estimate, not a measurement"),
    ("Operator's own budget", "used instead for a satellite whose operator publishes one, and said on its row: "
                              "{operator}"),
    ("Inclination gauge", "its inclination now against its target. Middle: the target; green: within its tolerance; "
                          "ends: twice the tolerance off"),
]

# (term, words): what applies to a medium-orbit constellation instead
MEDIUM = [
    ("No slot to hold", "a medium-orbit satellite circles the Earth about twice a day, so it keeps no longitude: "
                        "no east-west or north-south station-keeping"),
    ("Along-track manoeuvre", "a rare, small burn that changes the semi-major axis to keep its place along its plane; "
                              "found as a step in the element sets from CelesTrak and Space-Track"),
    ("Plane drift", "each plane's node (RAAN) drifts under the Earth's flattening, the Moon and the Sun; drawn "
                    "against its limit with the years to reach it"),
]

# (term, formula or rule): how the next east-west manoeuvre is dated, under the picture
POINTS = [
    ("Longitude acceleration", "λ̈ ≈ −0.0017 sin 2(λ − 75.1°) °/d²: J₂₂ has stable points at 75° E and 105° W (Soop)"),
    ("Drift parabola", "λ = λ₀ + λ̇t + ½λ̈t²; one manoeuvre per cycle, Δλ̇ ≈ 4√(|λ̈|·h) for half-width h"),
    (N.LATEST_TERM, f"{N.LATEST_MEANS}: the day the deadband edge is reached − {PLANNING_LEAD_DAYS} d planning; past "
                    "the edge the correction Δv grows with drift and distance"),
    ("Inputs", "mean longitudes of element sets since the last manoeuvre, λ̈ removed"),
    ("Own deadband", "from its routine E-W manoeuvres (≥ 3 in a year); otherwise 0.8 × ours, and the row says so"),
    ("Not knowable", "the operator's Δv budget and plans: an early manoeuvre or a relocation moves every date"),
]
CONSTANTS = "The constants are ours, for the team to confirm."


# The terms whose rules each wide card gives in full (W.RULES)
CHART_RULES = ("deadband", "interval", "this-cycle", "cycle", "now", "expected", "latest", "commissioning")
CLASS_RULES = (ROUTINE, PLANNED, RESPONSE, OFF, OPEN, "classes")


def diagram():
    """The cycle drawn: three routine cycles inside its own box, then the path if no burn is made, out to our box edge."""
    width, top, bottom, own_t, own_b = 600, 30, 176, 92, 112   # the box it keeps is a fifth of ours, as NVS-01's is
    left, cycle, size = 20, 112, 13

    def parabola(start, steps=24, last=1.0):
        pts = []
        for i in range(steps + 1):
            u = last * i / steps
            pts.append((left + cycle * (start + u), own_t + (own_b - own_t) * (2 * u - 1) ** 2))
        return " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)

    # past the last cycle's end the same curve carries on down: no burn, so it falls on to our box edge
    edge_u = (1 + ((bottom - own_t) / (own_b - own_t)) ** 0.5) / 2
    # the picture is an <img>, which cannot follow the theme: it carries its own dark ground, so its colours read on both
    out = [f'<rect width="{width}" height="{bottom + 34}" rx="14" fill="{palette.WELL}"/>']
    for y, label in ((top, "deadband +0.5°"), (bottom, "deadband −0.5°")):
        out.append(f'<line x1="{left}" x2="{width - 6}" y1="{y}" y2="{y}" stroke="{palette.WARN}" stroke-width="1.5" stroke-dasharray="6 5"/>')
        out.append(text(width - 6, y - 6, label, palette.WARN, size, anchor="end"))
    for y in (own_t, own_b):
        out.append(f'<line x1="{left}" x2="{width - 6}" y1="{y}" y2="{y}" stroke="{palette.TRACK}" stroke-width="1.5"/>')
    out.append(text(width - 6, own_t - 6, "own deadband", palette.MUTED, size, anchor="end"))
    for start in range(3):
        out.append(f'<polyline points="{parabola(start)}" fill="none" stroke="{palette.ACCENT}" stroke-width="2.5"/>')
        out.append(f'<circle cx="{left + cycle * start:.1f}" cy="{own_b}" r="6" fill="none" stroke="{palette.INK}" stroke-width="2"/>')
    x_last = left + cycle * 3
    out.append(f'<circle cx="{x_last:.1f}" cy="{own_b}" r="6" fill="none" stroke="{palette.INK}" stroke-width="2"/>')
    # the way on with no burn: u beyond 1, the same parabola
    pts = " ".join(f"{left + cycle * (2 + u):.1f},{own_t + (own_b - own_t) * (2 * u - 1) ** 2:.1f}"
                   for u in [1 + k * 0.01 for k in range(0, int((edge_u - 1) * 100) + 1)] if own_t + (own_b - own_t) * (2 * u - 1) ** 2 <= bottom)
    out.append(f'<polyline points="{pts}" fill="none" stroke="{palette.MUTED}" stroke-width="2.5" stroke-dasharray="3 5"/>')
    out.append(text(left, (top + own_t) / 2 + 5, "routine cycle: manoeuvre, drift, turn back", palette.MUTED, size, anchor="start"))
    out.append(text(x_last - 8, own_b + 22, "expected east-west manoeuvre", palette.INK, size, anchor="middle"))
    out.append(text(width - 6, bottom + 18, "no manoeuvre: the deadband edge is reached", palette.MUTED, size, anchor="end"))
    spoken = escape("A satellite's longitude over time: it cycles between the two edges of its own deadband, each cycle a "
                    "parabola started by an east-west manoeuvre. Uncorrected, it drifts out to the edge of our deadband.", quote=True)
    return (f'<svg viewBox="0 0 {width} {bottom + 34}" role="img" aria-label="{spoken}" '
            f'font-family="{escape(palette.FONT, quote=True)}">' + "".join(out) + "</svg>")


SOURCES = ("Soop, Handbook of Geostationary Orbits (longitude acceleration, manoeuvre sizes); Wertz, Space Mission "
           "Analysis and Design (north-south station-keeping). " + CONSTANTS)


def _points(points):
    return "".join(f'<div class="how-p bare"><div><b>{escape(term)}</b>'
                   f'<span>{escape(words)}</span></div></div>' for term, words in points)


def _card(icon, title, points, picture=""):
    """One help card as Home draws its own: an icon and a heading, a picture across it if any, then a term and its words
    per point."""
    return (f'<div class="how well"><div class="how-h">{icons.mask(icon)}<span>{escape(title)}</span></div>{picture}'
            f'<div class="how-groups"><div class="how-g">{_points(points)}</div></div></div>')


def _rules(icon, title, keys):
    """A card as wide as the page: the rule behind each term, in full (W.RULES), a group per term, side by side."""
    groups = ""
    for lead, items, note in (W.RULES[key] for key in keys):
        groups += (f'<div class="how-g"><h4>{escape(lead)}</h4>{_points(items)}'
                   + (f'<p class="small">{escape(note)}</p>' if note else "") + "</div>")
    return (f'<div class="how well wide"><div class="how-h">{icons.mask(icon)}<span>{escape(title)}</span></div>'
            f'<div class="how-groups">{groups}</div></div>')


def body(slot=True, medium=False, thresholds=None, words=None, operator=0):
    """The page's help cards: how a manoeuvre is found, drawn as a step in the orbit records (ui/station_story.py
    detection) and then as its rule, with the `thresholds` in use (ui.measures.thresholds; left out when not given;
    words: what the two kinds are called, a medium orbit's when only such are shown); for slot-keeping constellations
    what each manoeuvre class and each part of the timeline and the table is, what the Δv columns measure (operator: how
    many satellites shown have their operator's own budget) and how the next manoeuvre is dated (the picture, then its
    rules and sources); for medium-orbit ones what applies to them."""
    from ui import station_story, surfaces

    cards = []
    if thresholds:
        p = {"sma": thresholds["sma_threshold"], "inc": thresholds["inc_threshold"], "z": thresholds["z_threshold"],
             "n": int(thresholds["persist_window"])}
        cards.append(_card("radar", "How a manoeuvre is found", [(term, rule.format(**p)) for term, rule in W.DETECT_RULE],
                           station_story.detection(thresholds, words)))
    if medium:
        cards.append(_card("planet", "Medium-orbit constellations", MEDIUM))
    if slot:
        cards.append(_card("calculator", "Δv, budget and years left",
                           [(term, said.format(operator=f"{operator} here" if operator else "none yet")) for term, said in FUEL]))
        cards.append(_card("hourglass", "How the next manoeuvre is dated", POINTS + [("Sources", SOURCES)],
                           f'<div class="fx-pic">{surfaces.picture(diagram())}</div>'))
        cards.append(_rules("hourglass", "The timeline and the table", CHART_RULES))
        cards.append(_rules("radar", "What each manoeuvre was", CLASS_RULES))
    return '<div class="how-grid">' + "".join(cards) + "</div>"
