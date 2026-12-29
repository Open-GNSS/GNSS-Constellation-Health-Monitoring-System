"""The 3D orbit view, drawn on a canvas: hover a satellite, its orbit or its chip, and it stands out while the rest dim.

It shows the satellites the page counts in service (ui/almanac_status.py names_in_service) or
all of the constellation's, switched in the page. Those scored on the constellation's other page
(BeiDou-3's medium orbits) are drawn from CelesTrak's elements and say so. One the dashboard
leaves out is not drawn: the bell says why (registry/left_out.csv).

The page is ui/components/orbit_view.html (plain JavaScript, no network). Python works out
the orbits (ui/figures/orbits_3d.py); the page only turns, projects and draws them. Names
reach the page as JSON escaped by embed() and are put in with textContent, so they are
never read as markup. Each satellite also has a real button below the picture, so the
keyboard reaches every one.
"""
from pathlib import Path

import pandas as pd

from data import celestrak
from config.config import PLANE_KINDS
from ui import palette, surfaces, systems
from ui.components.frame import fill
from ui.data import GENERATION, SATELLITES
from ui.figures.fleet import OTHER_GROUP, fleet_rows
from ui.figures.orbits_3d import latest_elements, orbit_scene
from ui.figures.slot_belt import longitude_facts
from ui.figures.slot_rows import as_number, slot_words
from ui.overview_settings import SLOT_CONFIRM
from ui.pages_data import load_master_map_data
from ui.slot_status import CHIP_STATUS
from ui.theme import root_block
from ui.tooltip import CARD_CSS

PAGE_FILE = Path(__file__).with_name("orbit_view.html")
SCORED_ELSEWHERE = "scored on the {part} page"


def hover_cards(rows, health_df):
    """One card's facts per row, in row order: name, orbit type, position in words, its slot and longitude where it has
    them, overall score and its band."""
    health = {str(h["Satellite"]): h for h in health_df.to_dict("records")} if health_df is not None else {}
    cards = []
    for row in rows:
        found = health.get(row["name"], {})
        score = as_number(found.get("Overall Score"))
        cards.append({"name": row["name"], "orbit": str(found.get("Type") or row["note"]), "slot": slot_words(row), "where": longitude_facts(row),
                      "status": CHIP_STATUS[row["state"]], "score": score,
                      "band": None if score is None else surfaces.band(score)})
    return cards


def _newest_elements(held, names):
    """{name: elements} from the newest CelesTrak row held for each {norad: name}; names must not repeat."""
    rows = [{**row, "satellite": name} for norad, name in names.items() for row in held.get(norad, [])]
    if not rows:
        return {}
    frame = pd.DataFrame(rows)
    frame["EPOCH"] = pd.to_datetime(frame["EPOCH"])
    return latest_elements(frame)


def _listing_note(listed, norad):
    """"not listed by CelesTrak" for one it leaves out, else ""."""
    return "" if listed is None or norad in listed else "not listed by CelesTrak"


def orbit_view_payload(rows, history, health_df, fleet=(), live=None, in_service=(), elsewhere=None):
    """The scene with each satellite's card facts merged in: one entry per row, then one per satellite scored on the
    constellation's other page that CelesTrak gave elements for.

    fleet is ui.figures.fleet.fleet_rows() for the constellation; live is data.celestrak.state (rows and listed);
    elsewhere is {satellite: the words for where it is scored}; in_service the names the page counts in service.
    Each entry says whether it is tracked (scored here), in service, its chip group, and a note on its listing. notes says
    plainly what each view lacks.
    """
    held, listed = (live or {}).get("rows", {}), (live or {}).get("listed")
    by_name = {entry["name"]: entry for entry in fleet}   # for the tracked rows only: two others can share a name
    others = [entry for entry in fleet if entry["name"] in (elsewhere or {})]
    extra = [entry for entry in others if entry["norad"] in held]
    extra.sort(key=lambda entry: entry["group"] == OTHER_GROUP)   # so the page's plane chips end with Other
    elements = latest_elements(history) if history is not None else {}
    elements |= _newest_elements(held, {entry["norad"]: str(entry["norad"]) for entry in extra})   # by number: names repeat
    unscored = [{"name": e["name"], "orbit": e["orbit"], "slot": elsewhere[e["name"]], "where": [], "status": "muted", "score": None, "band": None}
                for e in extra]
    scene = orbit_scene([*rows, *({"name": str(e["norad"]), "slot_lon": None, "state": elsewhere[e["name"]]} for e in extra)], elements)
    satellites = []
    entries = [*(by_name.get(row["name"]) for row in rows), *extra]
    for card, drawn, entry in zip([*hover_cards(rows, health_df), *unscored], scene["satellites"], entries):
        tracked = len(satellites) < len(rows)
        norad = entry["norad"] if entry else None
        # one of an earlier generation (BeiDou-2's) is not in the fleet: its orbit type is its group
        group = entry["group"] if entry else card["orbit"] if card["orbit"] in PLANE_KINDS.values() else OTHER_GROUP
        service = card["name"] in in_service
        satellites.append({**card, **drawn, "tracked": tracked, "group": group, "service": service, "said": "in service" if service else "not counted in service" if tracked else "",
                           "note": _listing_note(listed, norad) if entry else ""})
    status = surfaces.statuses_out(health_df)
    for sat, row in zip(satellites, rows):
        if words := row.get("words"):   # judged by plane: in step or off its plane, as its tile says, never "in slot"
            sat.update(slot=words, state=words.split(", ")[0])
        # judged by plane, its place not judged: what is missing, and why in the note
        if row.get("unjudged"):
            sat["state"] = sat["slot"] = row["unjudged"][0]
            sat["note"] = " · ".join(filter(None, [row["unjudged"][1].partition(": ")[2], sat["note"]]))
        if row.get("confirm") and row["state"] == palette.SLOT_OFF:   # as the flat view and its card say it
            sat.update(state=SLOT_CONFIRM, slot=SLOT_CONFIRM, status="idle")
        if out := status.get(row["name"]):   # said, and coloured, whatever its place: silent or not usable in red, no data in grey; its number grey
            sat.update(state=out, said=out, status="idle" if out == "no data" else "bad", band=sat["band"] and "idle")
    drawn = sum(s["loop"] is not None for s in satellites)
    scene["satellites"] = satellites
    whole = len(rows) + len(others)
    scene["notes"] = {"service": "", "all": f"Orbits known for {drawn} of {whole}." if drawn < whole else ""}
    return scene


def orbit_view_html(rows, history, health_df, fleet=(), live=None, in_service=(), elsewhere=None):
    """The finished page: colours and fonts first, the data last so it is never searched for placeholders."""
    return fill(
        PAGE_FILE.read_text(encoding="utf-8"),
        orbit_view_payload(rows, history, health_df, fleet, live, in_service, elsewhere),
        __ROOT__=root_block(),
        __FONT__=palette.FONT,
        __TIP__=CARD_CSS,
    )


def scored_elsewhere(constellation):
    """{satellite: "scored on the MEO page"} for the satellites the constellation's other parts score (ui/systems.py)."""
    others = [part for part in systems.SYSTEMS[systems.system_of(constellation)] if part != constellation]
    return {name: SCORED_ELSEWHERE.format(part=systems.part_name(part)) for part in others for name in SATELLITES[part]}


def orbit_view(rows, history, health_df, constellation, in_service=(), height=680):
    """Show the view. rows from slot_rows, history and health_df from the constellation's result.

    680 px: on a 900 px laptop screen (about 780 px of window under the browser's bars) the whole view, its chips
    and key fit on screen at once, with the Flat | 3D switch above it. Phones cap it at 72% of the screen (ui/theme.css).
    """
    from streamlit.components.v1 import html

    fleet = fleet_rows(GENERATION[constellation], load_master_map_data())
    html(orbit_view_html(rows, history, health_df, fleet, celestrak.state, in_service, scored_elsewhere(constellation)),
         height=height, scrolling=False)
