"""Master map: every spacecraft under every name, and how each signal ID passed from one spacecraft to another.

The map first, always in view; then the signal ID reassignments, a section per constellation (which the map's filters
show and hide), in each the signal IDs by orbit type, the cases brought forward first and open; the page's help at
its foot. Which source says what about each
spacecraft, and how fresh it is, is in the Library.
"""
from datetime import datetime, timezone

from data import celestrak
from evidence.master_map import signal_id_changes
from ui import master_map_page as mm, reveal, signal_id_history as sih, surfaces
from ui.components.master_map import master_map_canvas, master_map_records
from ui.pages_data import load_master_map_data, with_live_feed

TITLE = "Signal ID reassignments: one PRN or slot number, several spacecraft over time"


def _groups(tables, records, today):
    """(every reassigned signal ID, [(constellation, its items, html)]) for the sections under the map."""
    constellations = {r["svn"]: r["constellation"] for r in records}
    names = {r["svn"]: r["name"] for r in records}
    types = {row["svn"]: sih.orbit_type(row.get("block")) for row in tables["satellites"]}
    items = sih.with_notices(signal_id_changes(tables["signal_ids"]))
    return items, sih.by_constellation(items, names, constellations, types, today, sih.featured(items))


def page():
    tables = with_live_feed(load_master_map_data(), celestrak.state)
    records = master_map_records(tables)
    items, groups = _groups(tables, records, datetime.now(timezone.utc).date())
    keys = {constellation: reveal.anchor(f"mm_ids_{constellation}") for constellation, _, _ in groups}
    surfaces.show(surfaces.group_head(
        "Every spacecraft under every name",
        "drag to move, pinch or Ctrl and scroll to zoom, tap a card for its signal IDs over time"))
    # the map's Constellation and Country filters also show and hide the sections under it
    master_map_canvas(tables, None, records, sections={name: f"st-key-rv_{key}" for name, key in keys.items()})
    surfaces.show(surfaces.group_head(TITLE, "a section per constellation, tap one to open it · the map's filters apply here too")
                  + f'<div class="sx">{sih.key(items)}</div>')
    for constellation, mine, html in groups:
        reveal.section(keys[constellation], constellation, sih.summary(mine), html)
    # shown by the map (ui/components/master_map.html sections) when its filters leave no section above
    surfaces.show('<p class="small mm-none">No signal ID of the constellations the map is filtered to has passed from one '
                  'spacecraft to another.</p>')
    reveal.footer("mm_how", "what is shown, how, what is left out, what comes next", mm.how())


page()
