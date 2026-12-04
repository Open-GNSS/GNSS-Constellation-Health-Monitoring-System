"""The signals heard on each Overview tile (on the day of the newest files read): which signals IGS receivers recorded
from the satellite, and which station heard each, in the tag's tooltip.

The numbers come from scripts/signals_heard.py (published to the orbit-checks branch, read by ui/data.py); the
names of the signals and the stations are in ui/signal_settings.py.
"""
from html import escape

from ui import data as dashboard_data
from ui import tooltip
from ui.orbit_age import _day_words

MEANING = ("A signal counts as heard when at least one station's receiver recorded a code range or carrier phase for it "
           "from that satellite during the day. It says the satellite was sending that signal, not how good it was.")


def tile_tags(constellation):
    """{satellite: a short mark for its tile}: the signals heard that day ("L5 · S heard"), or not heard by any station,
    with which station heard each signal, the day and what heard means in its tooltip. A satellite the file does not
    list gets none. {} when the published file cannot be read."""
    payload = dashboard_data.signals_heard()
    by_name = {row["satellite"]: row for row in payload.get("satellites", []) if isinstance(row, dict) and "satellite" in row}
    read = sum(bool(s.get("read")) for s in payload.get("stations", []))
    day = _day_words(payload.get("day")) or "the latest day"
    places = {s.get("name"): s.get("place") for s in payload.get("stations", []) if isinstance(s, dict)}
    tags = {}
    for name in dashboard_data.SATELLITES[constellation]:
        row = by_name.get(name)
        if not row or not row.get("signal_id"):
            continue
        signals = row.get("signals") or {}
        words = f"{' · '.join(sorted(signals))} heard" if signals else "not heard"
        where = lambda station: f"{station} ({places[station]})" if places.get(station) else station   # noqa: E731
        heard = "".join(f"<br>{escape(signal)}: {escape(', '.join(map(where, stations)))}"
                        for signal, stations in sorted(signals.items()))
        body = (f"<b>{escape(name)}</b> ({escape(row['signal_id'])}) on {escape(day)}: "
                + (f"heard by{heard}" if signals else f"not heard by any of the {read} IGS stations read")
                + f"<br><br>{escape(MEANING)}")
        tags[name] = tooltip.tip_html(f'<span class="sig-tag{"" if signals else " off"}">{escape(words)}</span>', body,
                                      key=f"sig_{name}")
    return tags
