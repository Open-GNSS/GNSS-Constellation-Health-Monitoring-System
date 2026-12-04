"""Master map: every spacecraft under every name, and how each signal ID passed from one spacecraft to another.

The map first, always in view; then the signal IDs that changed spacecraft (the cases brought forward, then every
one), each in a section of which one opens at a time; the page's help at its foot. Which source says what about each
spacecraft, and how fresh it is, is in the Library.
"""
from datetime import datetime, timezone

from data import celestrak
from evidence.master_map import signal_id_changes
from ui import master_map_page as mm, reveal, signal_id_history as sih, surfaces
from ui.components.master_map import master_map_canvas, master_map_records
from ui.pages_data import load_master_map_data, with_live_feed

GROUP = "master_map"   # the sections under the map open one at a time


def _signal_ids(tables, records, today):
    """Signal IDs that changed spacecraft: the cases brought forward as cards, the full width each, then every one."""
    constellations = {r["svn"]: r["constellation"] for r in records}
    names = {r["svn"]: r["name"] for r in records}
    items = sih.with_notices(signal_id_changes(tables["signal_ids"]))
    featured = sih.featured(items)
    cards = "".join(sih.card(item, why, names, constellations, today) for item, why in featured)
    reveal.section("mm_cases", "Signal IDs that changed spacecraft",
                   f"{len(featured)} cases brought forward · tap a bar for who held it, a round mark for why it passed on",
                   f'<div class="sx">{sih.key(items)}<div class="sx-cards">{cards}</div></div>', open=True, group=GROUP)
    reveal.section("mm_ids", "Every signal ID that changed spacecraft",
                   f"{len(items)} timelines, by constellation, each change marked",
                   f'<div class="sx">{sih.listing(items, names, constellations, today)}</div>', group=GROUP)


def page():
    tables = with_live_feed(load_master_map_data(), celestrak.state)
    records = master_map_records(tables)
    surfaces.show(surfaces.group_head(
        "Every spacecraft under every name",
        "drag to move, pinch or Ctrl and scroll to zoom, tap a card for its signal IDs over time"))
    master_map_canvas(tables, None, records)
    _signal_ids(tables, records, datetime.now(timezone.utc).date())
    reveal.footer("mm_how", "what is shown, how, what is left out, what comes next", mm.how())


page()
