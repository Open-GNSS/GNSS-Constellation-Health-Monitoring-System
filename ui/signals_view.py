"""The signals on each Overview tile and in the page's signals section: every signal and service its operator declares
for the satellite's design (block), and for each signal what the day's IGS observation files show: tracked, not
tracked where a receiver should have tracked it, or no data (no station had it in view, or none of the stations tracks
that signal). Which station tracked each signal is in the tooltip.

The declared list is registry/signals_declared.csv (kept by hand, each row with the operator document it comes from);
what was tracked comes from scripts/signals_heard.py (published to the orbit-checks branch, read by ui/data.py). The
words are in ui/signal_settings.py.
"""
from collections import Counter
from html import escape

from evidence.registry_settings import REGISTRY_SIGNALS_DECLARED_FILE
from evidence.registry_tables import dashboard_registry_rows, read_table
from ui import data as dashboard_data
from ui import icons, reveal, surfaces, tooltip
from ui.orbit_age import _day_words
from ui.signal_settings import SIGNAL_KEY, SIGNAL_MEANING, SIGNAL_STATES, SIGNAL_STEPS, SIGNAL_TITLE, STATIONS

MEANING = SIGNAL_MEANING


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
    """[(signal, state, why)] for one satellite's day: each declared signal as heard (tracked), missing (a station
    that recorded this satellite tracks the signal from others, yet not from it: likely not transmitted), closed (an
    encrypted signal public receivers cannot track), unseen (no station recorded the satellite at all) or untracked
    (no station that tracks the signal had it in view); then any signal tracked that is not declared, as extra. place(station) is how a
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
            out.append((name, "heard", "tracked by " + named(signals[name])))
        elif d.get("access") == "authorized":
            out.append((name, "closed", "encrypted, not public: it needs special access, so public receivers cannot track it and its absence from the files says nothing"))
        elif not signals:
            out.append((name, "unseen", "no station tracked this satellite that day"))
        elif not able:
            out.append((name, "untracked", f"none of the stations read tracks {name} from any satellite of this constellation"))
        elif saw & able:
            out.append((name, "missing", f"{named(saw & able)} tracked this satellite, and tracks {name} from "
                                         "others, but not from it: likely not transmitted"))
        else:
            out.append((name, "untracked", f"the stations that track {name} ({named(able)}) did not have it in view"))
    known = {d["name"] for d in signals_declared}
    out += [(name, "extra", "tracked by " + named(stations))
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
            + "<br>Tap a signal for every satellite's signals, and why.")
    return '<div class="tr-sig">' + tooltip.tip_html(f'<span class="sig-row">{chips}</span>', body, key=f"sig_{name}") + "</div>"


def _read(constellation):
    """(payload, {satellite: day's row}, can, {satellite: declared rows for its design}) for one constellation."""
    payload = dashboard_data.signals_heard()
    by_name = {row["satellite"]: row for row in payload.get("satellites", []) if isinstance(row, dict) and "satellite" in row}
    blocks = {name: found.get("block", "") for name, found in dashboard_registry_rows(constellation).items()}
    table = read_table(REGISTRY_SIGNALS_DECLARED_FILE)
    declared = {name: [d for d in table if d["block"] and d["block"] == block] for name, block in blocks.items()}
    return payload, by_name, receivers(payload), declared


def _segment(constellation, signal, square, sats, at):
    """One part of a signal's bar: the satellites in one state, as wide as their count, the count on it; its tooltip
    names them, grouped by why."""
    word = next(short for sq, short, _ in SIGNAL_KEY if sq == square)
    by_why = {}
    for name, why in sats:
        by_why.setdefault(why if square != "ok" else "", []).append(name)
    items = [("", ", ".join(names), why) for why, names in by_why.items()]
    body = tooltip.glance(f"{signal}: {word} on {reveal.count(len(sats), 'satellite')}", items)
    trigger = f'<span class="sv-seg {square}"><b class="num">{len(sats)}</b></span>'
    return (f'<span class="sv-part" style="flex:{len(sats)}">'
            f'{tooltip.tip_html(trigger, body, key=f"sv_{constellation}_{signal}_{at}")}</span>')


def _signal_row(constellation, signal, band, cells, first, most):
    """One declared signal: its carrier (said once per carrier), its name, a bar of the satellites that declare it
    cut by state, and the counts in words. cells: [(satellite, state, why)]. most: the most satellites any signal
    here has, so one satellite is as wide in every row and a signal fewer satellites declare has a shorter bar."""
    squares = {}
    for name, state, why in cells:
        squares.setdefault(SIGNAL_STATES[state][1], []).append((name, why))
    order = [square for square, _, _ in SIGNAL_KEY if square in squares]
    bar = "".join(_segment(constellation, signal, square, squares[square], at) for at, square in enumerate(order))
    said = " · ".join(f'<b class="num">{len(squares[square])}</b> {escape(short)}'
                      for square, short, _ in SIGNAL_KEY if square in squares)
    carrier = f'<b class="num">{float(band):,.2f}</b> MHz' if band and first else ""
    return (f'<div class="sv-c">{carrier}</div><div class="sv-n">{escape(signal)}</div>'
            f'<div class="sv-bar" role="img" aria-label="{escape(signal)}: {escape(_plain(said))}">'
            f'<div style="width:{100 * len(cells) / most:.1f}%">{bar}</div></div>'
            f'<div class="sv-w small">{said}</div>')


def _plain(html):
    return html.replace('<b class="num">', "").replace("</b>", "")


def _steps(payload, documents, day):
    """How a signal comes to count as tracked: the three steps as a chain, the stations read named under the second."""
    read = [s for s in payload.get("stations", []) if isinstance(s, dict) and s.get("read")]
    known = {short: (place, why) for short, place, why in STATIONS.values()}
    chips = "".join(tooltip.tip_html(surfaces.chip(s.get("name", ""), "idle"), tooltip.glance(
        f'{s.get("name", "")}: {s.get("place") or known.get(s.get("name"), ("",))[0]}',
        [("", "Why this one", known[s["name"]][1])] if s.get("name") in known else []), key=f"sv_station_{s.get('name')}")
        for s in read)
    values = {"documents": reveal.count(len(documents), "document"), "stations": reveal.count(len(read), "IGS ground station"), "day": day}
    steps = "".join(
        f'<li>{icons.mask(icon)}<b>{escape(step)}</b><span>{escape(words.format(**values))}</span>'
        + (f'<span class="sv-stations">{chips}</span>' if step == "Tracked" else "") + "</li>"
        for icon, step, words in SIGNAL_STEPS)
    return f'<ol class="sv-steps">{steps}</ol>'


def section(constellation):
    """The signals section: how a signal comes to count as tracked (three steps), then a row per signal the operator
    declares for any of the constellation's designs, in order of carrier frequency: a bar of the satellites that
    declare it, cut into tracked, not tracked where it should be, no data and encrypted, each part's tooltip naming
    its satellites and why; then the key, the services declared (not measured here) and the documents."""
    payload, by_name, can, declared = _read(constellation)
    names = [n for n in dashboard_data.SATELLITES[constellation] if (by_name.get(n) or {}).get("signal_id") and declared.get(n)]
    if not names:
        return
    places = {s.get("name"): s.get("place") for s in payload.get("stations", []) if isinstance(s, dict)}
    place = lambda station: f"{station} ({places[station]})" if places.get(station) else station   # noqa: E731
    found = {n: compare([d for d in declared[n] if d["kind"] == "signal"], by_name[n], can, place) for n in names}
    bands = {d["name"]: d.get("band_mhz", "") for n in names for d in declared[n] if d["kind"] == "signal"}
    cells = {}   # {signal: [(satellite, state, why)]}
    for n in names:
        for signal, state, why in found[n]:
            cells.setdefault(signal, []).append((n, state, why))

    def carrier(signal):   # declared signals by carrier frequency; one tracked but not declared goes last
        try:
            return float(bands.get(signal) or "inf")
        except ValueError:
            return float("inf")

    signals = sorted(cells, key=lambda signal: (carrier(signal), list(cells).index(signal)))
    rows, before, most = "", None, max(len(found_cells) for found_cells in cells.values())
    for signal in signals:
        rows += _signal_row(constellation, signal, bands.get(signal, ""), cells[signal], bands.get(signal) != before, most)
        before = bands.get(signal)
    key = "".join(f'<li><i class="sv-seg {square}"></i><span><b>{escape(short)}</b> {escape(words)}</span></li>'
                  for square, short, words in SIGNAL_KEY if any(SIGNAL_STATES[state][1] == square
                                                               for found_cells in cells.values() for _, state, _ in found_cells))
    services = {}
    for n in names:
        for d in declared[n]:
            if d["kind"] == "service":
                services.setdefault((d["name"], d.get("note", "")), []).append(n)
    served = "".join(
        tooltip.tip_html(surfaces.chip(service, "idle"), tooltip.glance(
            service, ([("", "What", note)] if note else []) + [("", "On", ", ".join(who))]), key=f"svc_{constellation}_{i}")
        for i, ((service, note), who) in enumerate(services.items()))
    documents = sorted({(d["declared_by"], d["source_link"]) for n in names for d in declared[n] if d.get("declared_by")})
    cited = "; ".join(f'<a href="{escape(link, quote=True)}" target="_blank" rel="noopener noreferrer">{escape(doc)}</a>'
                      for doc, link in documents)
    day = _day_words(payload.get("day")) or "the latest day"
    # each signal by the most telling state among its satellites: not tracked where it should be, then tracked, ...
    told = Counter(next(state for state in ("missing", "heard", "extra", "closed", "unseen", "untracked")
                        if any(s == state for _, s, _ in found_cells)) for found_cells in cells.values())
    parts = [(told["heard"], "tracked"), (told["missing"], "not tracked where a station should have"),
             (told["unseen"] + told["untracked"], "with no station data"), (told["closed"], "encrypted, not public"),
             (told["extra"], "tracked but not declared")]
    summary = (f"{reveal.count(len(signals) - told['extra'], 'signal')} declared · on {day}: "
               + ", ".join(f"{n} {words}" for n, words in parts if n))
    body = (_steps(payload, documents, day)
            + '<div class="sv" role="table" aria-label="Declared signals by carrier frequency"><div class="sv-h">Carrier</div>'
              f'<div class="sv-h">Signal</div><div class="sv-h">Satellites that declare it, on {escape(day)}</div><div class="sv-h"></div>'
            + rows + "</div>" + f'<ul class="sv-key">{key}</ul>'
            + (f'<div class="sv-services"><span class="small muted">Services declared on these signals (not measured here)</span>'
               f'{served}</div>' if served else "")
            + f'<p class="small">Declared in: {cited}.</p>')
    reveal.section(section_key(constellation), SIGNAL_TITLE, summary, body, group=reveal.OVERVIEW)


def tile_tags(constellation):
    """{satellite: a mark for its tile}: each signal its operator declares for its design, as tracked, not tracked where
    it should be, or no data, with why in the tooltip; where no declared list is kept for its design, the signals
    tracked that day ("L5 · S tracked") with the stations that tracked each. A satellite the day's file does not list gets none.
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
        words = f"{' · '.join(sorted(signals))} tracked" if signals else "not tracked"
        heard = "".join(f"<br>{escape(signal)}: {escape(', '.join(map(place, stations)))}"
                        for signal, stations in sorted(signals.items()))
        body = (f"<b>{escape(name)}</b> ({escape(row['signal_id'])}) on {escape(day)}: "
                + (f"tracked by{heard}" if signals else f"not tracked by any of the {read} IGS stations read")
                + f"<br><br>{escape(MEANING)}")
        tags[name] = ('<div class="tr-sig">' + tooltip.tip_html(
            f'<span class="sig-tag{"" if signals else " off"}">{escape(words)}</span>', body, key=f"sig_{name}") + "</div>")
    return tags


def tile_pips(constellation):
    """{satellite: [signal data]} for calm tiles.

    Each item keeps the signal name and state from compare(), plus the reveal-section key so a pip can open the
    signals section in the same way as today's signal chips.
    """
    payload = dashboard_data.signals_heard()
    by_name = {row["satellite"]: row for row in payload.get("satellites", []) if isinstance(row, dict) and "satellite" in row}
    can = receivers(payload)
    blocks = {name: found.get("block", "") for name, found in dashboard_registry_rows(constellation).items()}
    table = read_table(REGISTRY_SIGNALS_DECLARED_FILE)
    key = reveal.anchor(section_key(constellation))
    day = _day_words(payload.get("day"))
    places = {s.get("name"): s.get("place") for s in payload.get("stations", []) if isinstance(s, dict)}
    place = lambda station: f"{station} ({places[station]})" if places.get(station) else station   # noqa: E731
    out = {}
    for name in dashboard_data.SATELLITES[constellation]:
        row = by_name.get(name)
        if not row or not row.get("signal_id"):
            continue
        declared = [d for d in table if d["block"] and d["block"] == blocks.get(name)]
        if declared:
            states = compare([d for d in declared if d["kind"] == "signal"], row, can)
            out[name] = [{"name": signal, "state": state, "words": SIGNAL_STATES[state][2], "key": key, "day": day}
                         for signal, state, _ in states]
            continue
        heard = sorted((row.get("signals") or {}).keys())
        stations = row.get("signals") or {}
        out[name] = ([{"name": signal, "state": "heard", "key": key, "day": day,
                       "words": f"{SIGNAL_STATES['heard'][2]}, by {', '.join(map(place, stations[signal]))}"}
                      for signal in heard]
                     or [{"name": "signals", "state": "unseen", "words": SIGNAL_STATES["unseen"][2], "key": key, "day": day}])
    return out
