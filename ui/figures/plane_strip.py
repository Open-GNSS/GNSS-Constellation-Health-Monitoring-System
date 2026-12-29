"""One orbital plane drawn flat: its slots as rings and its satellites as dots, by argument of latitude.

The line is the plane opened out, 360 degrees along the orbit. It is opened in the middle of the widest stretch with
no satellite and no slot, not at the ascending node: opened at a fixed point, a satellite just past it and its slot just
before it are drawn at opposite ends, with an empty ring between (C30 in BeiDou-3 MEO plane A, 8 Nov 2026). The line
carries no degree scale, so where it opens shows nowhere else. Each satellite is tied to ITS OWN slot (the registry's),
never the nearest. A dot is its tile's colour, so the two views agree: filled, hollow for silent or not usable, dashed with no
score. Colour is never the only signal: a tooltip spot over each dot (ui/tooltip.py, as the GEO slot belt) gives its
status and its score, and the picture has a spoken description.
"""
from html import escape

from ui import palette, tooltip
from ui.figures.slot_belt import centred_labels, text

WIDTH, LEFT, RIGHT = 420, 12, 408   # two planes stand side by side on a wide screen
TONE_COLOURS = {"ok": palette.OK, "warn": palette.WARN, "bad": palette.BAD, "idle": palette.IDLE}
LINE_Y, ROW_PX = 26, 15


def opening(angles):
    """Where to open the circle: the middle of the widest stretch between neighbouring angles (degrees)."""
    points = sorted(a % 360 for a in angles)
    if not points:
        return 0.0
    gaps = [((points[(i + 1) % len(points)] - a) % 360 or 360, a) for i, a in enumerate(points)]
    width, after = max(gaps)
    return (after + width / 2) % 360


def plane_strip(satellites):
    """HTML with one SVG and a tooltip spot over each dot. satellites: [{name, label, u, slot_at (or None), tone (ok,
    warn, bad or idle), filled, dashed, status ("silent", "not usable", "retired" or ""), score (in words), orbit (its slot
    state in words), title}]."""
    start = opening([sat["u"] for sat in satellites] + [sat["slot_at"] for sat in satellites if sat["slot_at"] is not None])

    def _x(u):
        return LEFT + (u - start) % 360 / 360 * (RIGHT - LEFT)

    out = [f'<line x1="{LEFT}" y1="{LINE_Y}" x2="{RIGHT}" y2="{LINE_Y}" stroke="{palette.TRACK}" stroke-width="2"/>']
    for sat in satellites:
        if sat["slot_at"] is not None:
            out.append(f'<circle cx="{_x(sat["slot_at"]):.1f}" cy="{LINE_Y}" r="9" fill="none" '
                       f'stroke="{palette.ACCENT}" stroke-width="2"/>')
    spots = []
    for sat in satellites:
        colour = TONE_COLOURS[sat["tone"]]
        look = (f'fill="{colour}"' if sat["filled"] else
                f'fill="none" stroke="{colour}" stroke-width="2"' + (' stroke-dasharray="3 2"' if sat["dashed"] else ""))
        out.append(f'<circle cx="{_x(sat["u"]):.1f}" cy="{LINE_Y}" r="5.5" {look}>'
                   f'<title>{escape(sat["title"])}</title></circle>')
        spots.append((_x(sat["u"]), sat["label"], tooltip.glance(
            f'{sat["name"]} ({sat["label"]})', [("", "Status", sat["status"])] * bool(sat["status"])
            + [("", "Score", sat["score"]), ("", "Orbit", sat["orbit"])])))
    labels, rows = centred_labels([(_x(sat["u"]), sat["label"]) for sat in satellites], WIDTH)
    out += [text(x, LINE_Y + 26 + ROW_PX * row, label, palette.MUTED) for x, row, label in labels]
    spoken = escape("Along the plane: " + "; ".join(sat["title"] for sat in satellites), quote=True)
    height = LINE_Y + 20 + ROW_PX * max(rows, 1)
    svg = (f'<svg viewBox="0 0 {WIDTH} {height}" role="img" aria-label="{spoken}" '
           f'font-family="{escape(palette.FONT, quote=True)}">' + "".join(out) + "</svg>")
    marks = "".join(f'<span class="sbelt-spot" style="left:{100 * x / WIDTH:.2f}%;top:{100 * LINE_Y / height:.2f}%">'
                    f'{tooltip.tip_html("<i></i>", body, key=f"plane-{label}")}</span>' for x, label, body in spots)
    return f'<figure class="sbelt plane-strip">{svg}{marks}</figure>'   # the slot belt's spots
