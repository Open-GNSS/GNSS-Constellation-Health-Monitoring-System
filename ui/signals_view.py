"""The signals on each Overview tile: every signal and service its operator declares for the satellite's design (block),
and for each signal what the day's IGS observation files show: heard, not heard where a receiver should have heard
it, or no data (no station had it in view, or none of the stations records that signal). Which station heard each
signal is in the tooltip.

The declared list is registry/signals_declared.csv (kept by hand, each row with the operator document it comes from);
what was heard comes from scripts/signals_heard.py (published to the orbit-checks branch, read by ui/data.py). The
words are in ui/signal_settings.py.
"""
from html import escape

from evidence.registry_settings import REGISTRY_SIGNALS_DECLARED_FILE
from evidence.registry_tables import dashboard_registry_rows, read_table
from ui import data as dashboard_data
from ui import tooltip
from ui.orbit_age import _day_words
from ui.signal_settings import SIGNAL_STATES

MEANING = ("A signal counts as heard when at least one station's receiver recorded a code range or carrier phase for it "
           "from that satellite during the day. It says the satellite was sending that signal, not how good it was.")


def receivers(payload):
    """{(system letter, signal): stations that recorded that signal from any satellite of the system that day}: which
    station can record which signal, read from what it recorded."""
    can = {}
    for row in payload.get("satellites", []):
        letter = (row.get("signal_id") or "")[:1]
        for signal, stations in (row.get("signals") or {}).items():
            can.setdefault((letter, signal), set()).update(stations)
    return can


def compare(signals_declared, row, can, place=str):
    """[(signal, state, why)] for one satellite's day: each declared signal as heard, missing (a station that recorded
    this satellite records the signal from others, yet not from it: likely not sent), closed (an authorized signal
    public receivers do not record), unseen (no station recorded the satellite at all) or untracked (no station that
    records the signal had it in view); then any signal heard that is not declared, as extra. place(station) is how a
    station is named in the words (its place added, say)."""
    def named(stations):
        return ", ".join(place(station) for station in sorted(stations))

    signals = row.get("signals") or {}
    letter = (row.get("signal_id") or "")[:1]
    saw = {station for stations in signals.values() for station in stations}
    out = []
    for d in signals_declared:
        name, able = d["name"], can.get((letter, d["name"]), set())
        if name in signals:
            out.append((name, "heard", "heard by " + named(signals[name])))
        elif d.get("access") == "authorized":
            out.append((name, "closed", "an authorized signal: public receivers do not record it, so not hearing it says nothing"))
        elif not signals:
            out.append((name, "unseen", "no station recorded anything from this satellite that day"))
        elif not able:
            out.append((name, "untracked", f"none of the stations read records {name} from any satellite of this constellation"))
        elif saw & able:
            out.append((name, "missing", f"{named(saw & able)} recorded this satellite, and records {name} from "
                                         "others, but not from it: likely not sent"))
        else:
            out.append((name, "untracked", f"the stations that record {name} ({named(able)}) did not have it in view"))
    known = {d["name"] for d in signals_declared}
    out += [(name, "extra", "heard by " + named(stations) + "; not in the operator's declared list")
            for name, stations in sorted(signals.items()) if name not in known]
    return out


def _declared_tag(name, row, rows, can, day, place):
    """The tile's mark when the operator's declared list is known: a chip per declared signal in its state's colour,
    and the tooltip with each signal's state and why, the services declared (not measured here) and the documents."""
    signals = [d for d in rows if d["kind"] == "signal"]
    states = compare(signals, row, can, place)
    chips = "".join(f'<span class="sig-chip {SIGNAL_STATES[state][0]}">{escape(signal)}</span>' for signal, state, _ in states)
    lines = "".join(f'<span class="tt-item"><i class="sig-dot {SIGNAL_STATES[state][0]}"></i><span><b>{escape(signal)}</b> '
                    f'{escape(SIGNAL_STATES[state][1])}<br><span class="muted">{escape(why)}</span></span></span>'
                    for signal, state, why in states)
    services = [d for d in rows if d["kind"] == "service"]
    served = ("<br><b>Services declared</b> (not measured here): "
              + "; ".join(escape(d["name"] + (f" ({d['note']})" if d.get("note") else "")) for d in services)) if services else ""
    documents = ", ".join(sorted({d["declared_by"] for d in rows if d.get("declared_by")}))
    body = (f'<span class="tt-lead">{escape(name)} ({escape(row["signal_id"])}) on {escape(day)}: the signals its operator '
            f'declares, against what IGS stations recorded</span><span class="tt-items">{lines}</span>'
            f'<span class="tt-note">{served}<br>Declared in: {escape(documents)}.<br>{escape(MEANING)}</span>')
    return ('<div class="tr-sig">' + tooltip.tip_html(f'<span class="sig-row" aria-label="signals declared and heard">'
                                                      f'{chips}</span>', body, key=f"sig_{name}") + "</div>")


def tile_tags(constellation):
    """{satellite: a mark for its tile}: each signal its operator declares for its design, as heard, not heard where it
    should be, or no data, with why in the tooltip; where no declared list is kept for its design, the signals heard
    that day ("L5 · S heard") with the stations that heard each. A satellite the day's file does not list gets none.
    {} when the published file cannot be read."""
    payload = dashboard_data.signals_heard()
    by_name = {row["satellite"]: row for row in payload.get("satellites", []) if isinstance(row, dict) and "satellite" in row}
    read = sum(bool(s.get("read")) for s in payload.get("stations", []))
    day = _day_words(payload.get("day")) or "the latest day"
    places = {s.get("name"): s.get("place") for s in payload.get("stations", []) if isinstance(s, dict)}
    can = receivers(payload)
    blocks = {name: found.get("block", "") for name, found in dashboard_registry_rows(constellation).items()}
    table = read_table(REGISTRY_SIGNALS_DECLARED_FILE)

    def place(station):   # a station's short name with its place
        return f"{station} ({places[station]})" if places.get(station) else station

    tags = {}
    for name in dashboard_data.SATELLITES[constellation]:
        row = by_name.get(name)
        if not row or not row.get("signal_id"):
            continue
        rows = [d for d in table if d["block"] and d["block"] == blocks.get(name)]
        if rows:
            tags[name] = _declared_tag(name, row, rows, can, day, place)
            continue
        signals = row.get("signals") or {}
        words = f"{' · '.join(sorted(signals))} heard" if signals else "not heard"
        heard = "".join(f"<br>{escape(signal)}: {escape(', '.join(map(place, stations)))}"
                        for signal, stations in sorted(signals.items()))
        body = (f"<b>{escape(name)}</b> ({escape(row['signal_id'])}) on {escape(day)}: "
                + (f"heard by{heard}" if signals else f"not heard by any of the {read} IGS stations read")
                + f"<br><br>{escape(MEANING)}")
        tags[name] = ('<div class="tr-sig">' + tooltip.tip_html(
            f'<span class="sig-tag{"" if signals else " off"}">{escape(words)}</span>', body, key=f"sig_{name}") + "</div>")
    return tags
