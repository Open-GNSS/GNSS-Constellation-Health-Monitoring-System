"""The signals on each Overview tile: every signal and service its operator declares for the satellite's design (block),
and for each signal what the day's IGS observation files show: heard, not heard where a receiver should have heard
it, or no data (no station had it in view, or none of the stations records that signal). Which station heard each
signal is in the tooltip.

The declared list is registry/signals_declared.csv (kept by hand, each row with the operator document it comes from);
what was heard comes from scripts/signals_heard.py (published to the orbit-checks branch, read by ui/data.py). The
words are in ui/signal_settings.py.
"""
from collections import Counter
from html import escape

from evidence.registry_settings import REGISTRY_SIGNALS_DECLARED_FILE
from evidence.registry_tables import dashboard_registry_rows, read_table
from ui import data as dashboard_data
from ui import reveal, sat_grid, tooltip
from ui.orbit_age import _day_words
from ui.signal_settings import NOT_DECLARED, SIGNAL_KEY, SIGNAL_STATES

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
    out += [(name, "extra", "heard by " + named(stations))
            for name, stations in sorted(signals.items()) if name not in known]
    return out


def section_key(constellation):
    """The signals section's key (ui/reveal.py section), which a tile's band links to."""
    return f"signals_{constellation}"


def _declared_tag(constellation, name, row, rows, can):
    """The tile's mark when the operator's declared list is known: a chip per declared signal in its state's colour,
    each a link to the constellation's signals section; the tooltip counts them, the section says why."""
    states = compare([d for d in rows if d["kind"] == "signal"], row, can)
    key = reveal.anchor(section_key(constellation))
    chips = "".join(f'<a class="chip {SIGNAL_STATES[state][0]} sig-link" href="#{key}" data-open="{key}">{escape(signal)}</a>'
                    for signal, state, _ in states)
    counted = Counter(SIGNAL_STATES[state][2].split(":")[0] for _, state, _ in states)
    body = (f"<b>{escape(name)}</b>: " + escape(" · ".join(f"{n} {words}" for words, n in counted.items()))
            + "<br>Tap a band for every satellite's signals, and why.")
    return '<div class="tr-sig">' + tooltip.tip_html(f'<span class="sig-row">{chips}</span>', body, key=f"sig_{name}") + "</div>"


def _read(constellation):
    """(payload, {satellite: day's row}, can, {satellite: declared rows for its design}) for one constellation."""
    payload = dashboard_data.signals_heard()
    by_name = {row["satellite"]: row for row in payload.get("satellites", []) if isinstance(row, dict) and "satellite" in row}
    blocks = {name: found.get("block", "") for name, found in dashboard_registry_rows(constellation).items()}
    table = read_table(REGISTRY_SIGNALS_DECLARED_FILE)
    declared = {name: [d for d in table if d["block"] and d["block"] == block] for name, block in blocks.items()}
    return payload, by_name, receivers(payload), declared


def section(constellation):
    """Signals: declared and heard. A heat map, a column per satellite and a row per signal its operator declares for
    any of its designs, each square heard, not heard where it should be, no data, authorized or not declared, its
    tooltip saying why; then the services declared (not measured here) and the documents they are declared in."""
    payload, by_name, can, declared = _read(constellation)
    names = [n for n in dashboard_data.SATELLITES[constellation] if (by_name.get(n) or {}).get("signal_id") and declared.get(n)]
    if not names:
        return
    places = {s.get("name"): s.get("place") for s in payload.get("stations", []) if isinstance(s, dict)}
    place = lambda station: f"{station} ({places[station]})" if places.get(station) else station   # noqa: E731
    found = {n: {signal: (state, why) for signal, state, why in compare(
        [d for d in declared[n] if d["kind"] == "signal"], by_name[n], can, place)} for n in names}
    signals = list(dict.fromkeys(signal for n in names for signal in found[n]))
    rows = [(escape(signal), [(SIGNAL_STATES[found[n][signal][0]][1], f"{signal}: {SIGNAL_STATES[found[n][signal][0]][2]}. "
                                                                    f"{found[n][signal][1]}")
                              if signal in found[n] else (NOT_DECLARED[0], f"{signal}: {NOT_DECLARED[1]}") for n in names])
            for signal in signals]
    grid = sat_grid.grid(names, rows, f"sig_{constellation}", SIGNAL_KEY)
    services = {}
    for n in names:
        for d in declared[n]:
            if d["kind"] == "service":
                services.setdefault((d["name"], d.get("note", "")), []).append(n)
    served = "".join(f'<li>{tooltip.tip_html(escape(service), escape(note or service), key=f"svc_{constellation}_{i}")}'
                     f' <span class="muted">{escape(", ".join(who))}</span></li>'
                     for i, ((service, note), who) in enumerate(services.items()))
    documents = {(d["declared_by"], d["source_link"]) for n in names for d in declared[n] if d.get("declared_by")}
    cited = "; ".join(f'<a href="{escape(link, quote=True)}" target="_blank" rel="noopener noreferrer">{escape(doc)}</a>'
                      for doc, link in sorted(documents))
    day = _day_words(payload.get("day")) or "the latest day"
    missing = sum(state == "missing" for n in names for state, _ in found[n].values())
    summary = (f"{len(signals)} signals declared across {len(names)} satellites · heard on {day}"
               + (f" · {missing} not heard where they should be" if missing else ""))
    body = (grid + (f'<h4 class="sig-h">Services declared (not measured here)</h4><ul class="sig-services">{served}</ul>'
                    if served else "")
            + f'<p class="small">Declared in: {cited}. Heard: the day\'s IGS observation files. {escape(MEANING)}</p>')
    reveal.section(section_key(constellation), "Signals: declared and heard", summary, body)
    reveal.links()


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
            tags[name] = _declared_tag(constellation, name, row, rows, can)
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
