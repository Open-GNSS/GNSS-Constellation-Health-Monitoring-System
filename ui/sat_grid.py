"""A heat map of satellites: one column per satellite, one row per check, each square coloured by how that satellite
fares at that check. The same column is the same satellite in every row, so the rows compare at a glance; hover or
tap a square for the satellite and why (the shared tooltip, ui/tooltip.py). Styles: .sg in ui/theme.css."""
from html import escape

from ui import tooltip

STATES = ("ok", "drop", "idle", "out")   # passes; fails at this check; not judged; out at an earlier check


def grid(columns, rows, key, legend=()):
    """columns: satellite names, in the order the columns run. rows: [(label, [(state, words)] one per column)];
    a label may be (name html, count html), set in two columns of their own so every row's count lines up.
    key tells this grid's tooltip ids apart from another grid's. legend: [(state, words)], drawn under the grid."""
    body, counted = [], any(isinstance(label, tuple) for label, _ in rows)
    for r, (label, cells) in enumerate(rows):
        label, count = label if isinstance(label, tuple) else (label, "")
        assert len(cells) == len(columns), (label, len(cells), len(columns))
        squares = "".join(
            tooltip.tip_html(f'<i class="sg-sq {state}"></i>', f"<b>{escape(name)}</b><br>{escape(words)}",
                             key=f"{key}_{r}_{c}")
            for c, (name, (state, words)) in enumerate(zip(columns, cells)))
        body.append(f'<div class="sg-l">{label}</div>' + (f'<div class="sg-n">{count}</div>' if counted else "")
                    + f'<div class="sg-row" style="--n:{len(columns)}">{squares}</div>')
    keys = "".join(f'<li><i class="sg-sq {state}"></i>{escape(words)}</li>' for state, words in legend)
    return f'<div class="sg{" counted" if counted else ""}">{"".join(body)}</div>' + (f'<ul class="sg-key">{keys}</ul>' if keys else "")
