"""Each satellite's measures as "is" next to "should be", for the tables on Overview and Station-keeping.

Everything is read from assess_constellation's result and the settings: nothing here works out a score.
A cell is {"now", "should", "status", "note"}; status is a surfaces status, and the words always say it too.
No Streamlit and no clock: the caller passes `today`.
"""
from collections import Counter

import pandas as pd

from config.config import (BEIDOU3_SERVICE_REQUIREMENTS, DEFAULT_PARAMS, NAVIK_SERVICE_REQUIREMENTS,
                           QZSS_SERVICE_REQUIREMENTS)
from analysis.signed import signed
from ui import glossary, limits, surfaces
from ui.glossary_settings import said
from ui.figures.burns import EAST_WEST, NORTH_SOUTH
from ui.figures.slot_rows import as_number

# (technical term, its definition for the shared tooltip) for each column of the Overview table, after the name.
COLUMNS = [   # (heading, its tooltip read at a glance: ui/tooltip.py glance's lead, items, note, figure, picture, foot)
    ("Longitude drift rate", ("Longitude drift rate", [
        ("", "What", f"{said('drift')}, in degrees a day: east +, west −"),
        ("", "Held near 0 by", "east-west station-keeping manoeuvres")], "", None, "", glossary.foot("drift"))),
    ("Inclination", ("Inclination", [
        ("", "What", f"{said('inclination')}; 0° is an equatorial orbit"),
        ("", "Held by", "north-south station-keeping manoeuvres")], "", None, "", glossary.foot("inclination"))),
    ("Mean longitude", ("Mean longitude", [
        ("", "What", "its longitude averaged over the last day"),
        ("", "Against", "its own slot and that slot's longitude deadband")], "")),
    ("Eccentricity", ("Eccentricity", [
        ("", "What", f"{said('eccentricity')}; 0 is a circle"),
        ("", "Effect", "a geosynchronous satellite swings east and west of its mean longitude by about "
                       f"2 × e × {limits.GEO_RADIUS_KM:,.0f} km a day")], "", None, "", glossary.foot("eccentricity"))),
    ("Altitude", ("Altitude", [
        ("", "What", "height above the equator"),
        ("", "Geostationary", f"{limits.NOMINAL_HEIGHT_KM:,.0f} km"),
        ("", "Graveyard orbit", f"from {limits.SET_ASIDE_HEIGHT_KM:,.0f} km")], "")),
    ("Last manoeuvre", ("Last manoeuvre", [
        ("", "What", "the date of the last manoeuvre the score's own detector finds in up to 365 days of element sets, and "
                     "the usual interval between them"),
        ("", "Overdue", f"after {limits.OVERDUE_AFTER:g} times the usual interval"),
        ("", "Station-keeping", "that page dates manoeuvres with another detector, so its dates can differ")], "")),
]
# The Station-keeping table's columns: burns in the window, then the year the score reads.
BURN_COLUMNS = [
    ("East-west", "Manoeuvres that hold the longitude"),
    ("North-south", "Manoeuvres that hold the inclination"),
    ("Days observed", "In the window"),
    ("East-west pattern", "Over the year scored"),
    ("North-south pattern", "Over the year scored"),
]


def cell(now, should="", status="idle", note="", gauge=None):
    """gauge, when given, is surfaces.gauge's {value, low, high} (and optionally floor, tick): the value drawn inside
    its allowed range."""
    out = {"now": now, "should": should, "status": status, "note": note}
    return {**out, "gauge": gauge} if gauge else out


def requirement(name):
    """The service requirements the config holds for a satellite, or {}."""
    for table in (NAVIK_SERVICE_REQUIREMENTS, QZSS_SERVICE_REQUIREMENTS, BEIDOU3_SERVICE_REQUIREMENTS):
        if name in table:
            return table[name]
    return {}


def thresholds(constellation, params):
    """The thresholds assess_constellation used: the defaults with the gear's changes."""
    p = {**DEFAULT_PARAMS, **(params or {})}
    if "inclination_tolerance" not in (params or {}):
        p["inclination_tolerance"] = limits.default_inclination_tolerance(constellation)
    return p


def in_window(history, window_days, today):
    """The history rows in the window: from `window_days` before today to its end."""
    start = pd.Timestamp(today) - pd.Timedelta(days=window_days)
    epoch = pd.to_datetime(history["EPOCH"])
    return history[(epoch >= start) & (epoch <= pd.Timestamp(today) + pd.Timedelta(days=1))]


def orbit_type(tilt, constellation):
    """GEO under 10 degrees of tilt, else QZO for QZSS and IGSO otherwise: the health assessment's rule."""
    return limits.orbit_type(tilt, constellation)


def grouped(types):
    """{orbit type: [satellite, ...]} for {satellite: type}, the known types first in ORBIT_TYPES order."""
    order = list(limits.ORBIT_TYPES)
    groups = {}
    for name, kind in types.items():
        groups.setdefault(kind, []).append(name)
    return dict(sorted(groups.items(), key=lambda g: (order.index(g[0]) if g[0] in order else len(order), g[0])))


def newest(history, name, column):
    """The satellite's newest value of `column` in the history, or None."""
    own = history[history["satellite"] == name]
    if own.empty or column not in own.columns:
        return None
    return as_number(own.loc[pd.to_datetime(own["EPOCH"]).idxmax(), column])


def _lon(lon):
    return f"{abs(lon):.2f}°{'E' if lon >= 0 else 'W'}"


def _outside(should, within):
    return should if within else should + " · outside"


def drift(health, p, spread=None):
    now = as_number(health.get("Current Drift (°/day)"))
    allowed = p["drift_tolerance_gso"] if health.get("Type") == "GEO" else limits.DRIFT_ALLOWED_TILTED
    note = "" if spread is None else f"spread ±{spread:.4f}°/day over the window"
    if now is None:
        return cell("not known", f"±{allowed:g}°/day", note=note)
    way = "drifting east" if now > 0 else "drifting west" if now < 0 else ""
    within = abs(now) <= allowed
    return cell(f"{signed(now, 4)}°/d", _outside(f"±{allowed:g}°/day", within), "ok" if within else "warn",
                " · ".join(filter(None, [way, note])), {"value": now, "low": -allowed, "high": allowed})


def inclination(health, need, p):
    """Against the band when the requirements give one, else the target plus or minus the tolerance (as the score)."""
    now, tol = as_number(health.get("Incl. (°)")), p["inclination_tolerance"]
    allowed = limits.allowed_inclination(need, tol)
    if allowed is None:
        return cell("not known" if now is None else f"{now:.2f}°", "no target set")
    low, high = allowed
    if "inclination_target_deg_range" in need:
        should = f"under {high:g}°" if low <= 0 else f"{low:g} to {high:g}°"
        band = {"low": max(low, 0.0), "high": high, "floor": low <= 0}
    else:
        should, band = f"{(low + high) / 2:g}° ±{tol:g}°", {"low": low, "high": high}
    if now is None:
        return cell("not known", should)
    within = low <= now <= high
    return cell(f"{now:.2f}°", _outside(should, within), "ok" if within else "warn", gauge={"value": now, **band})


def longitude(health):
    slot, now = as_number(health.get("Designated Lon (°)")), as_number(health.get("Current Mean Lon (°)"))
    if slot is None:
        return cell("not known" if now is None else _lon(now), "no slot set")
    allowed = limits.SLOT_ALLOWED.get(health.get("Type"), limits.SLOT_ALLOWED_TILTED)
    should = f"slot {_lon(slot)} ±{allowed:g}°"
    if now is None:
        return cell("not known", should, note="scored without this part")
    off = as_number(health.get("Lon Slot Deviation (°)"))
    within = as_number(health.get("Lon Deviation Score")) == 100
    gauge = None if off is None else {"value": slot + off, "low": slot - allowed, "high": slot + allowed}
    return cell(_lon(now), _outside(should, within), "ok" if within else "warn",
                "" if off is None else f"{signed(off, 2)}° from its slot", gauge)


def eccentricity(now, need, kind=None):
    """Against the requirements' limit; a geostationary satellite is also held to limits.GEO_ECC_MAX, which keeps its
    swing inside its slot. The note gives the swing in km, so the number means something."""
    limit = need.get("ecc_max")
    if kind == "GEO":
        limit = limits.GEO_ECC_MAX if limit is None else min(limit, limits.GEO_ECC_MAX)
    if now is None:
        return cell("not known", "" if limit is None else f"under {limit:g}")
    note = f"swings ±{limits.ecc_swing_km(now):,.0f} km east and west" if kind == "GEO" else ""
    if limit is None:
        return cell(f"{now:.5f}", "no limit set", note=note)
    within = now < limit
    return cell(f"{now:.5f}", _outside(f"under {limit:.5g}" + (f" (±{limits.ecc_swing_km(limit):,.0f} km)" if kind == "GEO" else ""), within),
                "ok" if within else "warn", note, {"value": now, "low": 0.0, "high": limit, "floor": True, "strict": True})


def height(health):
    now = as_number(health.get("Altitude (km)"))
    should = f"under {limits.SET_ASIDE_HEIGHT_KM:,.0f} km (graveyard orbit); {limits.NOMINAL_HEIGHT_KM:,.0f} km nominal"
    if now is None:
        return cell("not known", should)
    gone = now >= limits.SET_ASIDE_HEIGHT_KM
    return cell(f"{now:,.1f} km", should, "bad" if gone else "idle",
                f"{signed(now - limits.NOMINAL_HEIGHT_KM, 1, True)} km from nominal" + (" · graveyard orbit" if gone else ""),
                {"value": now, "low": None, "high": limits.SET_ASIDE_HEIGHT_KM, "tick": limits.NOMINAL_HEIGHT_KM,
                  "strict": True})


def upkeep(health):
    """The rhythm the upkeep part reads: a burn expected every N days, and the date of the last one. The count the score
    uses runs to this satellite's own newest element set, so it is said in the note: a date reads the same on any page."""
    every, since = as_number(health.get("Expected Interval (days)")), as_number(health.get("Days Since Last"))
    last = health.get("_last_maneuver")
    score = as_number(health.get("_maintenance_score"))
    status = "idle" if score is None else surfaces.band(score)
    counts = (f"{health.get('EW Maneuvers', 0)} east-west and {health.get('NS Maneuvers', 0)} north-south manoeuvres in "
              "up to 365 days")
    gauge = (None if every is None or since is None
             else {"value": since, "low": 0.0, "high": every * limits.OVERDUE_AFTER, "floor": True, "tick": every})
    if since is None:
        return cell("none", _every(every, since), status, counts, gauge)
    return cell(f"{last:%-d %b %Y}", _every(every, since), status,
                f"{since:.0f} day{'' if since == 1 else 's'} before its newest element set, the count the score uses · {counts}", gauge)


def _every(every, since):
    """'every 48 d, overdue after 72', 'every 48 d · overdue since day 72' once that has passed, or 'no pattern yet'."""
    if every is None:
        return "no pattern yet"
    due = every * limits.OVERDUE_AFTER
    return f"every {every:.0f} d · overdue since day {due:.0f}" if since is not None and since > due \
        else f"every {every:.0f} d, overdue after {due:.0f}"


def part_words(label, health, constellation, params):
    """A weak score part said with the satellite's measured value and its limit, from the same cell the limits table
    shows: "Inclination 6.98°, outside its limit of 5° ±1°". None when the part has no single measured value or the
    value is not known (the card then says what its score is)."""
    from ui.overview_settings import PART_TERMS, WEAKEST_MEASURED
    p = thresholds(constellation, params)
    # no Longitude: a satellite weak on it is off its slot, and the card's slot sentence already says by how much
    cells = {"Inclination": lambda: inclination(health, requirement(str(health.get("Satellite", ""))), p),
             "Drift": lambda: drift(health, p)}
    if label not in cells:
        return None
    measured = cells[label]()
    if measured["status"] not in ("ok", "warn", "bad"):   # not known, or no limit to say it against
        return None
    term = PART_TERMS.get(label, label.lower())
    should = measured["should"].removesuffix(" · outside")
    return WEAKEST_MEASURED.format(term=term[:1].upper() + term[1:], now=measured["now"], should=should,
                                   where="inside" if measured["status"] == "ok" else "outside")


def outside(rows):
    """(how many of the table's rows have a cell outside its limit, those columns' headings in lower case): the cells
    the table itself marks "outside", by its gauge or, without one, in its words; "to confirm" and no data are idle, so
    neither counts. A Last manoeuvre is coloured by its score, so its colour alone is no limit."""
    def past(cell):
        if cell["status"] == "idle":
            return False
        if cell.get("gauge"):
            return surfaces.gauge(status=cell["status"], **cell["gauge"])[1]
        return cell["should"].endswith("outside")

    over = [{at for at, cell in enumerate(cells) if past(cell)} for _, cells in rows]
    return sum(bool(columns) for columns in over), [heading.lower() for at, (heading, _) in enumerate(COLUMNS)
                                                     if any(at in columns for columns in over)]


def row(health, constellation, params, history, spread=None):
    """The Overview table's cells for one health row, in COLUMNS order."""
    name, p = str(health["Satellite"]), thresholds(constellation, params)
    need = requirement(name)
    return [drift(health, p, spread), inclination(health, need, p), longitude(health),
            eccentricity(newest(history, name, "ECCENTRICITY"), need, health.get("Type")), height(health), upkeep(health)]


def spreads(window_history):
    """{satellite: standard deviation of its longitude drift in the window}."""
    if "LonDrift_deg_per_day" not in window_history.columns:
        return {}
    return {name: as_number(s) for name, s in window_history.groupby("satellite")["LonDrift_deg_per_day"].std().items()}


def status_counts(health_df):
    """[(status word, count), ...] in STATUS_FROM order, from the scores."""
    scores = [as_number(s) for s in health_df["Overall Score"]] if len(health_df) else []
    words = Counter(next(word for word, low in limits.STATUS_FROM if s >= low) for s in scores if s is not None)
    return [(word, words[word]) for word, _ in limits.STATUS_FROM]


def classified(window_history, constellation):
    """One row per satellite in the window: mean tilt, mean height and newest drift, and the type they give."""
    out = []
    for name, own in window_history.sort_values("EPOCH").groupby("satellite", sort=True):
        tilt = as_number(own["INCLINATION"].mean())
        out.append({"satellite": name, "tilt": tilt, "height": as_number(own["altitude_km"].mean()),
                    "drift": as_number(own["LonDrift_deg_per_day"].iloc[-1]) if "LonDrift_deg_per_day" in own else None,
                    "type": orbit_type(tilt, constellation)})
    return out


def _pattern(health, kind):
    every = as_number(health.get(f"{kind} Expected Interval (days)"))
    since = as_number(health.get(f"{kind} Days Since Last"))
    sure = str(health.get(f"{kind} Pattern Confidence") or "None")
    if since is None:
        return cell("no manoeuvres", "no pattern yet")
    if every is None:
        return cell(f"{since:.0f} d ago", "no pattern yet")
    late = since > every * limits.OVERDUE_AFTER
    return cell(f"{since:.0f} d ago", _every(every, since), "warn" if late else "ok", f"confidence {sure.lower()}")


def burn_row(name, burns_in_window, days_observed, health):
    """The Station-keeping table's cells for one satellite, in BURN_COLUMNS order. health may be None (set aside)."""
    own = burns_in_window[burns_in_window["satellite"] == name]
    counts = [cell(str(int((own["kind"] == kind).sum()))) for kind in (EAST_WEST, NORTH_SOUTH)]
    seen = cell("–" if days_observed is None else str(days_observed))
    if health is None:
        return counts + [seen, cell("set aside"), cell("set aside")]
    return counts + [seen, _pattern(health, "EW"), _pattern(health, "NS")]
