"""A number with its sign, rounded: one that rounds to nothing has no sign, so a page never shows "-0.00", and a minus is
the minus sign, as wide as the plus, so signed numbers line up."""


def signed(value, places, thousands=False):
    """+1.25, −0.40, and 0.00 for -0.004."""
    said = f"{value:+{',' if thousands else ''}.{places}f}"
    return said.replace("-", "−") if float(said.replace(",", "")) else said[1:]
