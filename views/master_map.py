"""Master map: every spacecraft under every name, and how each signal ID passed from one spacecraft to another.

The map first, always in view; then every signal ID that changed spacecraft, by constellation and orbit type, the
cases brought forward first and open; the page's help at its foot. Which source says what about each
spacecraft, and how fresh it is, is in the Library.
"""
from datetime import datetime, timezone

from data import celestrak
from evidence.master_map import signal_id_changes
from ui import master_map_page as mm, reveal, signal_id_history as sih, surfaces
from ui.components.master_map import master_map_canvas, master_map_records
from ui.pages_data import load_master_map_data, with_live_feed

def _signal_ids(tables, records, today):
    """Signal IDs that changed spacecraft: the key, then every one by constellation and orbit type, each opening into
    a lane per spacecraft that held it; the ones brought forward first and open."""
    constellations = {r["svn"]: r["constellation"] for r in records}
    names = {r["svn"]: r["name"] for r in records}
    types = {row["svn"]: sih.orbit_type(row.get("block")) for row in tables["satellites"]}
    items = sih.with_notices(signal_id_changes(tables["signal_ids"]))
    featured = sih.featured(items)
    reveal.section("mm_ids", "Signal IDs that changed spacecraft",
                   f"{len(items)} signal IDs, by constellation and orbit type · {len(featured)} brought forward, open · "
                   "tap a row for each spacecraft that held it",
                   f'<div class="sx">{sih.key(items)}{sih.listing(items, names, constellations, types, today, featured)}</div>',
                   open=True)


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
