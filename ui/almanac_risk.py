"""Risk card on a constellation Overview: reads the page snapshot and risk.card data."""
import math
import re
from datetime import date, datetime, timezone
from html import escape

from almanac import risk, settings
from evidence.registry_tables import _membership, constellation_names, judged_by_plane, registry_name
from ui import almanac_status, calm, nutshell, planned_launches, satellite_score, systems, tooltip
from ui.overview_settings import CHANCE_LEAST, WITHIN_SAYS
from ui.risk_rules_settings import ALL as RULES_ALL, CARD_LINK, CHANCE_FROM, LINK as RULES_LINK


def _letter(view_name):
    held = registry_name(view_name)
    return next(letter for letter, name in constellation_names().items() if name == held)


def _plane_ids(view_name, snapshot):
    member, registry = _membership(view_name)
    planes = {f"{svn[0]}/{row['plane']}" for svn, row in registry.items() if member(svn) and row.get("plane")}
    order = {row["id"]: index for index, row in enumerate((snapshot or {}).get("planes") or [])}
    return sorted(planes, key=lambda plane: (order.get(plane, 10_000), plane))


def _as_of_line(published_at):
    if not published_at:
        return "as of unknown"
    try:
        when = datetime.strptime(published_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return "as of unknown"
    return f"as of {when.day} {risk.month(when)}"


def _tone(word):
    """(edge class, filled, dashed) for a displayed risk word."""
    if word is None:
        return "idle", False, False
    if word == "Low risk":
        return "ok", True, False
    if word == "Moderate risk":
        return "warn", True, False
    if word == "High risk":
        return "bad", True, False
    if word == "Out of service":
        return "bad", False, False
    return "idle", False, True


def _card(snapshot, entity):
    """risk.card with a satellite's no-rule-raised finding saying how much of its design life it has used (WITHIN_SAYS)."""
    card = {**risk.card(snapshot, entity), "entity": entity}
    used = card.get("inputs") or {}
    years = (used.get("design_life") or {}).get("years")
    if used.get("used_fraction") is None or not years:
        return card
    within = WITHIN_SAYS.format(name=card.get("name"), used=math.floor(100 * used["used_fraction"]), years=years)
    return {**card, "findings": [{**finding, "says": within} if finding.get("rule") == "S0" else finding
                                 for finding in card.get("findings") or []]}


def ages(view_name, snapshot, today):
    """{satellite: (years since its launch, its design life in years or None)} for a page's satellites, from the launch
    date and design life its risk was worked out with."""
    found = {}
    for name, svn in (almanac_status.svns(view_name, snapshot).items() if snapshot else ()):
        used = risk.card(snapshot, svn).get("inputs") or {}
        launched = (used.get("launch") or {}).get("date")
        if launched:
            found[name] = (today - date.fromisoformat(launched)).days / 365.25, (used.get("design_life") or {}).get("years")
    return found


# How much of its design life a satellite has used: (up to this share, its dot's class (ui/theme.css .life-dot), in words)
LIFE_BANDS = ((settings.RISK_LATE_LIFE, "ok", f"under {settings.RISK_LATE_LIFE:.0%}"), (1, "late", f"{settings.RISK_LATE_LIFE:.0%} to 100%"),
              (2, "drop", "100% to 200%"), (math.inf, "old", "200% or more"))
LIFE_KEY = [(kind, words) for _, kind, words in LIFE_BANDS] + [("bad", "out of service")]


def _used(card):
    """The share of its design life a satellite has used, 1.0 all of it, or None when no design life is held."""
    return (card.get("inputs") or {}).get("used_fraction")


def _life(card):
    """One satellite's dot: how much of its design life it has used, or that it is out of service, whatever its age."""
    if card.get("word") == "Out of service":
        return "bad"
    used = _used(card)
    return "idle" if used is None else next(kind for limit, kind, _ in LIFE_BANDS if used < limit)


def _first_says(card):
    findings = card.get("findings") or []
    return findings[0]["says"] if findings else ""


def _past(card):
    return (_used(card) or 0) >= 1


def finding(cards, launches):
    """(the finding, its smaller line) for a page's satellites, {label: its risk.card}: how many are past their design
    life, what is planned, and whether the old ones still work. launches: planned_launches.line."""
    past = {label: card for label, card in cards.items() if _past(card)}
    late = sum(_life(card) == "late" for card in cards.values())
    if all(_used(card) is None for card in cards.values()):
        return "No design life is held for these satellites", ""
    if past:
        says = f"{len(past)} of {len(cards)} satellites {'is' if len(past) == 1 else 'are'} past {'its' if len(past) == 1 else 'their'} design life"
    else:
        says = "No satellite is past its design life" + (f"; {late} of {len(cards)} {'is' if late == 1 else 'are'} in the last fifth of it" if late else "")
    small = ""
    if past:
        states = [((card["inputs"].get("operating_status") or {}).get("value")) for card in past.values()]
        working, n = states.count("in service"), len(states)
        known = "known to be" if "unknown" in states or None in states else "still"   # not known is never "not in service"
        who = ("It is" if n == 1 else f"All {n} are") if working == n else f"{working} of the {n} {'is' if working == 1 else 'are'}"
        name, most = max(past.items(), key=lambda pair: _used(pair[1]))
        reached = date.fromisoformat(most["inputs"]["design_life_date"])
        small = (f"{who} {known} in service. " if working else "") + (
            f"{name} has used the most of its design life, {_percent(_used(most))}, and reached it in {reached:%B %Y}.")
    return ". ".join(filter(None, [says, launches])), small


def _percent(used):
    return f"{math.floor(100 * used)}%"   # never rounded up: 99.7% has not reached it


def _axis(cards):
    """(the end of the page's one scale in percent, its marks): one scale for every plane, so two planes compare."""
    most = 100 * max([_used(card) or 0 for card in cards], default=0)
    step = 50 if most <= 200 else 100
    end = max(150, step * math.ceil(most / step))
    return end, range(0, end + 1, step)


def _lines(axis):
    end, marks = axis
    return "".join(f'<i class="life-line{" full" if mark == 100 else ""}" style="left:{100 * mark / end:.1f}%"></i>' for mark in marks)


ONE_OPEN = 'name="risk-open"'   # the browser keeps one open of those with a name: one plane, one "How this is decided" at a time
DOT_GAP = 4   # percent of the scale's width: dots nearer than this go one above the other, and never cover each other


def _row_id(card):
    return "risk-" + re.sub(r"\W", "-", card.get("entity") or "")


def _score(card, scored):
    score = (scored.get(card.get("entity")) or {}).get("score")
    return "no data" if score is None else f"{score:.1f}"


def _dots(cards, axis, scored):
    """A plane's satellites on the scale, a dot each, those of the same age stacked. A dot says which satellite it is, and
    a click on it opens the plane at that satellite's row (_satellites). cards, scored: as _satellites takes them."""
    ends, dots = [], ""
    for label, card in sorted(((label, card) for label, card in cards.items() if _used(card) is not None), key=lambda pair: _used(pair[1])):
        at = 100 * 100 * _used(card) / axis[0]
        row = next((i for i, last in enumerate(ends) if at - last >= DOT_GAP), len(ends))
        ends[row:row + 1] = [at]
        used, reaches = _percent(_used(card)), (card.get("inputs") or {}).get("design_life_date")
        when = f"{'reached' if _past(card) else 'reaches'} it in {date.fromisoformat(reaches):%b %Y}" if reaches else ""
        body = tooltip.glance(" ".join(filter(None, [label, card.get("name")])), [("", "Risk", card.get("word") or "No data"), ("", "Score", _score(card, scored))],
                              figure=("Design life used", used, when, ""))
        dots += (f'<span class="life-at" style="left:{at:.1f}%;--row:{row}">'
                 + tooltip.tip_html(f'<i class="life-dot {_life(card)}"></i>', body, key=_row_id(card), row=_row_id(card),
                                    label=f"{label}, {used} of its design life used") + "</span>")
    return f'<span class="life-track" style="--rows:{max(len(ends), 1)}">{_lines(axis)}{dots}</span>'


def _plane_face(card, cards, own_word, axis, scored):
    """A plane's row: its name, its satellites by how much of their design life they have used, and the count past it.
    own_word: its risk word, said only where the planes differ."""
    kinds = [_life(sat) for sat in cards.values()]
    past, gone, unheld = sum(map(_past, cards.values())), kinds.count("bad"), sum(_used(sat) is None for sat in cards.values())
    says = [f"{past} of {len(cards)} past design life"] + [f"{gone} out of service"] * bool(gone) + [f"{unheld} with no design life held"] * bool(unheld)
    word = ""
    if own_word:
        tone, filled, dashed = _tone(own_word)
        word = f'<span class="risk-plane-word">{calm.value(own_word, tone, filled=filled, dashed=dashed)}</span>'
    return (f'<summary class="risk-plane-face"><span><b>{escape(card.get("name") or "")}</b>{word}</span>{_dots(cards, axis, scored)}'
            f'<span class="risk-plane-says">{escape(" · ".join(says))}</span></summary>')


def _leaves(view_name, card, snapshot):
    """"20.4%": how likely it is to leave service within 12 months, from its constellation's own record, or "no data"."""
    chance = satellite_score.chance_of(view_name, card, snapshot)
    return "no data" if chance is None else f"{100 * chance:.1f}%" if chance >= 0.0005 else CHANCE_LEAST


SAT_COLUMNS = ("Satellite", "Design life used", "Reaches design life", "Likely to leave service within 12 months", "Score")


def _satellites(view_name, cards, snapshot, scored, axis):
    """A plane's satellites as a table, the one that has used most of its design life first. cards: {its signal ID: its
    risk.card}. scored: {its SVN: its reading (ui/satellite_score.py)}."""
    lines = ""
    for label, card in sorted(cards.items(), key=lambda pair: -(_used(pair[1]) or 0)):
        used, kind, word = _used(card), _life(card), card.get("word") or "No data"
        tone, filled, dashed = _tone(card.get("word"))
        # its age is in the columns; what is said of its status, or that no design life is held, is not
        said = [finding["says"] for finding in card.get("findings") or [] if finding.get("rule") in ("S1", "S2", "S3")]
        bar = "no data" if used is None else (f'<span class="life-bar" aria-hidden="true">{_lines(axis)}'
                                              f'<i class="life-fill {kind}" style="width:{100 * 100 * used / axis[0]:.1f}%"></i></span><b>{_percent(used)}</b>')
        reaches = (card.get("inputs") or {}).get("design_life_date")
        cells = (f'<b>{escape(label)}</b> {escape(card.get("name") or "")}<span class="life-word">{calm.value(word, tone, filled=filled, dashed=dashed)}</span>'
                 + "".join(f"<small>{escape(says)}</small>" for says in said), bar,
                 f"{date.fromisoformat(reaches):%b %Y}" if reaches else "no data", "out already" if kind == "bad" else _leaves(view_name, card, snapshot),
                 _score(card, scored))
        lines += f'<tr id="{_row_id(card)}">' + "".join(f'<td data-label="{escape(column)}">{cell}</td>' for column, cell in zip(SAT_COLUMNS, cells)) + "</tr>"
    return ('<table class="life-table"><thead><tr>' + "".join(f"<th>{escape(column)}</th>" for column in SAT_COLUMNS)
            + f"</tr></thead><tbody>{lines}</tbody></table>")


def _high_line(plane_cards, tracked=None):
    """How many planes and satellites are high risk, then how many of the page's `tracked` satellites ({SVN: its slot or
    None}) no plane counts. A medium-orbit one without a slot can still be placed by its orbit (almanac/risk.py)."""
    high = sum(1 for row in plane_cards if row.get("word") == "High risk")
    total = len(plane_cards)
    if not total:
        return ""
    if not high:
        plane_part = "No plane is high risk"
    else:
        plane_part = (
            f"{high} of {total} plane{'s' if total != 1 else ''} "
            f"{'is' if high == 1 else 'are'} high risk"
        )
    satellites = {}
    for card in plane_cards:
        for svn, row in ((card.get("inputs") or {}).get("satellites") or {}).items():
            satellites.setdefault(svn, row.get("word"))
    n = len(satellites)
    raised = sum(1 for word in satellites.values() if word in ("high", "out of service"))
    if raised:
        sat_part = (
            f"{raised} of {n} satellite{'s' if n != 1 else ''} "
            f"{'is' if raised == 1 else 'are'} high risk or out of service"
        )
        plane_part += f" · {sat_part}"
    left = [slot for svn, slot in (tracked or {}).items() if svn not in satellites]
    if left:
        who = "more" if raised else "satellite" if len(left) == 1 else "satellites"
        lacks = "" if any(left) else "has no slot listed and " if len(left) == 1 else "have no slot listed and "
        plane_part += f". {len(left)} {who} {lacks}{'is' if len(left) == 1 else 'are'} in no plane here"
    return f"{plane_part}."


def _life_line(life):
    """"BDS-3M-CAST: 10 years (source); 12 years in other source" for one satellite's design life, or None."""
    if not life or not life.get("years"):
        return None
    block = life.get("block") or {}
    line = f"{block.get('block') or 'Its block'}: {life['years']:g} years ({life.get('source') or 'the design-life table'})"
    others = [(block.get("years"), block.get("source"))] if life.get("file") == "registry/bus_budgets.csv" else []
    others.append((block.get("other_years"), block.get("other_source")))   # an operator's own figure sets the table's aside
    for years, source in others:
        if years and source:
            line += f"; {years} years in {source}"
    return f"{line}."


def _launch_line(checks):
    """One sentence on where the launch dates come from and how many SATCAT confirmed."""
    if not checks:
        return None
    line = "Launch dates from the IGS satellite metadata file"
    agreed = sum(1 for check in checks if check == "checked against SATCAT")
    differ = sum(1 for check in checks if check == "launch date sources disagree")
    if agreed == len(checks):
        return f"{line}, checked against SATCAT."
    unlisted = sum(1 for check in checks if check == "not checked: no registry launch date")
    if not agreed and not differ and not unlisted:
        return f"{line}; SATCAT gave none of them to check."
    parts = [f"{agreed} of {len(checks)} checked against SATCAT"]
    if differ:
        parts.append(f"{differ} disagree with SATCAT")
    if unlisted:
        parts.append(f"{unlisted} with no registry launch date")
    return f"{line}; {', '.join(parts)}."


def _where(snapshot, card):
    """Where the numbers come from: [(what, [a sentence each])]. A satellite's own sources, a plane's from its satellites."""
    used = card.get("inputs") or {}
    satellites = [used] if used.get("launch") or used.get("design_life") else \
        [_card(snapshot, svn).get("inputs") or {} for svn in used.get("members") or used.get("assigned") or []]
    said = [("Launch dates", [_launch_line([(s.get("launch") or {}).get("check") or "" for s in satellites if s.get("launch")])]),
            ("Design lives", list(dict.fromkeys(_life_line(s.get("design_life")) for s in satellites))),
            ("Which plane", ["Plane membership from the registry; a satellite with no slot counts once its measured orbit plane agrees."]
             if used.get("plane_checks") else [])]
    said = [(what, lines) for what, lines in ((what, list(filter(None, lines))) for what, lines in said) if lines]
    return said or [("Launch dates and design lives", ["Each plane's own row names its launch dates and design lives."])]


def _more(card, snapshot, *, up_the_chain, counts="", table=""):
    """What a plane's row, or the page's risk word, opens to in place: why, and a plane's satellites (table). Its button
    turns that over to how it was decided and where the numbers come from, and Back, as the cards below do (nutshell.card).
    counts: what the constellation's word counts (_high_line)."""
    findings = card.get("findings") or []
    why = "".join(f"<li>{escape(finding['says'])}</li>" for finding in findings) or "<li>No finding is recorded.</li>"
    rule = (findings[0].get("rule") if findings else "") or RULES_ALL
    rule = rule.lower() if rule.lower() in {r.lower() for r in settings.RISK_FINDING_RULES} else RULES_ALL
    link = (f'<div><a class="tt-src" href="{escape(RULES_LINK.format(rule=rule), quote=True)}" target="_blank" '
            f'rel="noopener noreferrer">{escape(CARD_LINK)}</a></div>')
    told = [("How we decide", [says for says in dict.fromkeys(finding.get("how", "") for finding in findings) if says], link)]
    told += [(what, lines, "") for what, lines in _where(snapshot, card)] + [(SAT_COLUMNS[3], [f"{CHANCE_FROM[0].upper()}{CHANCE_FROM[1:]}."], "")] * bool(table)
    steps = [f"<b>{escape(what)}</b>" + "".join(f"<div>{escape(line)}</div>" for line in lines) + more for what, lines, more in told]
    return ('<div class="risk-more">' + nutshell.turn("turn-" + _row_id(card), "How this is decided", "· and where the numbers come from")   # first: it hides what follows
            + f'<div class="risk-front"><ul class="risk-why">{why}<li>{escape(up_the_chain)}</li></ul>'
            + (f'<p class="risk-counts">{escape(counts)}</p>' if counts else "") + table + "</div>"
            + f'<div class="nut-back">{nutshell.method(steps)}</div></div>')


def _shown_line(card):
    if card.get("word") is None:
        return escape(card.get("says") or "Risk not read"), "idle", False, False, True
    word = card.get("word") or "No data"
    tone, filled, dashed = _tone(word)
    if word == "No data":
        reason = _first_says(card) or card.get("says") or "Risk has not been reported yet."
        text = f"{word}: {reason}" if reason else word
        return escape(text), tone, filled, dashed, True
    return escape(word), tone, filled, dashed, False


_VALUE = {word: value for value, word in settings.RISK_WORDS.items() if value != "unknown"}


def _page_card(constellation, plane_cards, system_name):
    """A page that shows only some of a constellation's planes takes its word from those planes; the panel says what
    the whole constellation is."""
    word = settings.RISK_WORDS[risk.worst(_VALUE.get(card.get("word"), "no data") for _, card in plane_cards)]
    whole = constellation.get("word") or "No data"
    findings = [{"word": card.get("word"), "says": f"{card.get('name') or plane_id}: {card.get('word') or 'No data'}.",
                 "rule": "page", "how": "This page takes its worst plane."}
                for plane_id, card in sorted(plane_cards, reverse=True,   # worst first: the first reason sets the word
                                             key=lambda pair: settings.RISK_SEVERITY.index(_VALUE.get(pair[1].get("word"), "no data")))]
    findings.append({"word": whole, "says": f"{system_name} as a whole, across all its planes: {whole}.",
                     "rule": "whole", "how": "The constellation takes its worst plane across all its pages."})
    return {**constellation, "word": word, "findings": findings, "inputs": {}}


def card_html(view_name, reading, readings=None):
    """One calm risk card for an Overview page. readings: satellite_score.readings, for what a raised satellite's risk
    does to its tile's score."""
    snapshot = reading.get("snapshot") if reading else None
    readings = readings or {}
    scored = {svn: readings[name] for name, svn in almanac_status.svns(view_name, snapshot).items() if name in readings}
    letter = _letter(view_name)
    system_name = systems.system_of(view_name)
    constellation = _card(snapshot, letter)
    assessed = {row["entity"] for row in (snapshot or {}).get("decisions") or [] if row.get("kind") == settings.RISK_KIND}
    plane_cards = [(plane_id, _card(snapshot, plane_id)) for plane_id in _plane_ids(view_name, snapshot)
                   if plane_id in assessed]   # a plane with no tracked satellite is not assessed, so not shown
    on_every_page = set((constellation.get("inputs") or {}).get("planes") or {})
    if plane_cards and on_every_page and {plane_id for plane_id, _ in plane_cards} != on_every_page:
        whole = constellation.get("word") or "No data"
        constellation = _page_card(constellation, plane_cards, system_name)   # BeiDou's MEO, or IGSO & GEO, page
    else:
        whole = None

    as_of = _as_of_line(constellation.get("as_of")) if snapshot is not None else ""
    head = escape(f"Risk · {systems.full_name(view_name) if whole else system_name}" + (f" · {as_of}" if as_of else ""))

    shown, tone, filled, dashed, dotted = _shown_line(constellation)
    word_html = shown if constellation.get("word") is None else calm.value(shown, tone, filled=filled, dashed=dashed, html=True)
    const_face = f'<span class="risk-word {tone}">{word_html}</span>'

    const_word = constellation.get("word")
    if snapshot is not None and const_word:
        held = {row["svn"]: row for row in snapshot.get("satellites") or []}
        names = {row["svn"]: name for name, row in almanac_status.dashboard_registry_rows(view_name).items()}
        tracked = list(names)
        counts = _high_line([card for _, card in plane_cards], {svn: (held.get(svn) or {}).get("slot") for svn in tracked})
        summary = (f'<details class="opens risk-summary" {ONE_OPEN}><summary>{const_face}</summary>'
                   + _more(constellation, snapshot, up_the_chain="Each plane is decided from its own satellites.", counts=counts) + "</details>")
        named = lambda svns: {(held.get(svn) or {}).get("prn") or svn: _card(snapshot, svn) for svn in svns}   # noqa: E731
        launches = planned_launches.plans(view_name)
        # in the page's own names: the letter and number where it draws planes, the satellite's name where it draws tiles
        shown_as = named(tracked) if judged_by_plane(view_name) else {names[svn]: _card(snapshot, svn) for svn in tracked}
        says, small = finding(shown_as, planned_launches.line(launches))
        words = {card.get("word") for _, card in plane_cards}
        if len(words) > 1:   # the planes differ: the worst one gives the page its word, so it says why
            _, worst = next(pair for pair in plane_cards if pair[1].get("word") == const_word) if const_word in words else (None, {})
            small = f"{const_word} because of {worst.get('name')}: {_first_says(worst)}" if worst else small
        planes = [(plane_id, card, named((card.get("inputs") or {}).get("assigned") or [])) for plane_id, card in plane_cards]
        drawn = [sat for _, _, sats in planes for sat in sats.values()]
        axis, kinds = _axis(drawn), {_life(sat) for sat in drawn}
        plane_bits = ""
        for plane_id, card, sats in planes:
            chain = (f"{system_name} takes its worst plane, so it is {const_word}{' too' * (card.get('word') == const_word)}." if whole is None else
                     f"This page takes its worst plane, so it is {const_word}; {system_name} as a whole is {whole}.")
            plane_bits += (f'<details class="opens risk-plane" {ONE_OPEN}>{_plane_face(card, sats, (card.get("word") or "No data") if len(words) > 1 else "", axis, scored)}'
                           + _more(card, snapshot, up_the_chain=chain, table=_satellites(view_name, sats, snapshot, scored, axis) if sats else "")
                           + "</details>")
        key = "".join(f'<li><i class="life-dot {kind}"></i>{escape(meaning)}</li>' for kind, meaning in LIFE_KEY if kind in kinds)
        marks = "".join(f'<span style="left:{100 * mark / axis[0]:.1f}%">{mark}%</span>' for mark in axis[1])
        body = (f'<div class="risk-head">{head}</div>{summary}<h3 class="risk-says">{escape(says)}</h3>'
                + (f'<div class="risk-sub">{escape(small)}</div>' if small else "")
                + (f'<div class="risk-planes"><div class="life-head"><span>Design life used</span><div class="life-axis" aria-hidden="true">{marks}</div></div>'
                   f'{plane_bits}</div><ul class="sg-key">{key}</ul>' if plane_bits else "")
                + planned_launches.html(view_name, datetime.now(timezone.utc).date()))
        return f'<section class="risk-card" aria-label="Risk">{body}</section>'

    return (f'<section class="risk-card" aria-label="Risk">'
            f'<div class="risk-head">{head}</div>{const_face}</section>')