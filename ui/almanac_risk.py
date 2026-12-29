"""Risk card on a constellation Overview: reads the page snapshot and risk.card data."""
import math
from datetime import date, datetime, timezone
from html import escape

from almanac import risk, settings
from evidence.registry_tables import _membership, constellation_names, judged_by_plane, registry_name
from ui import almanac_status, calm, planned_launches, systems
from ui.overview_settings import RISK_SCORE_CLAUSE, WITHIN_SAYS
from ui.risk_rules_settings import ALL as RULES_ALL, CARD_LINK, LINK as RULES_LINK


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
    card = risk.card(snapshot, entity)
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


def _score_clause(word, read):
    """"It is 30.0% likely to leave service within 12 months, and no other satellite can cover for it, so its dependability is
    70.0% and its score 66.0." for a high or moderate satellite whose dependability is known: what its risk does to the
    tile's score, so the two never read as a contradiction. A satellite with no score (no health, as with no plane in the
    registry) has nothing to say it about."""
    if word not in ("High risk", "Moderate risk") or not read or read.get("score") is None \
            or read.get("dependability") is None or not read.get("likely"):
        return ""
    return RISK_SCORE_CLAUSE.format(likely=read["likely"], score=read["score"], dependability=read["dependability"])


LIFE_KEY = [("ok", "within design life"), ("late", "in its last fifth"), ("drop", "past design life"),
            ("bad", "out of service"), ("idle", "no design life held")]   # a square's class (ui/theme.css .sg-sq), what it says


def _life(card):
    """One satellite's square: which part of its design life it is in, or that it is out of service, whatever its age."""
    if card.get("word") == "Out of service":
        return "bad"
    used = (card.get("inputs") or {}).get("used_fraction")
    return "idle" if used is None else "drop" if used >= 1 else "late" if used >= settings.RISK_LATE_LIFE else "ok"


def _past(card):
    return ((card.get("inputs") or {}).get("used_fraction") or 0) >= 1


def finding(cards, launches):
    """(the finding, its smaller line) for a page's satellites, {label: its risk.card}: how many are past their design
    life, what is planned, and whether the old ones still work. launches: planned_launches.line."""
    past = {label: card for label, card in cards.items() if _past(card)}
    late = sum(_life(card) == "late" for card in cards.values())
    held = [card for card in cards.values() if (card.get("inputs") or {}).get("used_fraction") is not None]
    if not held:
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
        first, oldest = min(past.items(), key=lambda pair: pair[1]["inputs"]["design_life_date"])
        reached = date.fromisoformat(oldest["inputs"]["design_life_date"])
        small = (f"{who} {known} in service. " if working else "") + f"{first} reached its design life first, in {reached:%B %Y}."
    return ". ".join(filter(None, [says, launches])), small


def _first_says(card):
    findings = card.get("findings") or []
    return findings[0]["says"] if findings else ""


def _plane_face(card, cards, own_word):
    """A plane in the row under the finding: a square per satellite, the oldest first, and how many are past their design
    life. own_word: its risk word, said only where the planes differ."""
    order = {"drop": 0, "late": 1, "ok": 2, "idle": 3, "bad": 4}
    kinds = sorted((_life(sat) for sat in cards.values()), key=order.get)
    past, late = sum(map(_past, cards.values())), kinds.count("late")
    gone = kinds.count("bad")
    says = (f"{past} of {len(cards)} past design life" if past else f"{late} of {len(cards)} in the last fifth" if late else
            f"{gone} of {len(cards)} out of service" if gone else "no design life held" if set(kinds) == {"idle"} else
            "none past design life")
    word = ""
    if own_word:
        tone, filled, dashed = _tone(own_word)
        word = f'<span class="risk-plane-word">{calm.value(own_word, tone, filled=filled, dashed=dashed)}</span>'
    return (f'<div class="risk-plane-face"><b>{escape(card.get("name") or "")}</b>{word}<span class="risk-squares" aria-hidden="true">'
            + "".join(f'<i class="sg-sq {kind}"></i>' for kind in kinds) + f'</span><span class="risk-plane-says">{escape(says)}</span></div>')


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


def _where_rows(snapshot, card):
    """Where the numbers come from, in words: a satellite's own sources, a plane's from its satellites."""
    used = card.get("inputs") or {}
    satellites = [used] if used.get("launch") or used.get("design_life") else \
        [_card(snapshot, svn).get("inputs") or {} for svn in used.get("members") or used.get("assigned") or []]
    rows = []
    launch = _launch_line([(s.get("launch") or {}).get("check") or "" for s in satellites if s.get("launch")])
    if launch:
        rows.append(launch)
    rows.extend(dict.fromkeys(line for line in (_life_line(s.get("design_life")) for s in satellites) if line))
    if used.get("plane_checks"):
        rows.append("Plane membership from the registry; a satellite with no slot counts once its measured orbit "
                    "plane agrees.")
    if not rows:
        rows.append("Each plane's own panel names its launch dates and design lives.")
    return [calm.row("", row) for row in rows]


def _detail(title, card, snapshot, *, up_the_chain, scored=None, counts=""):
    """counts: what the constellation's word counts (_high_line), under its reasons."""
    findings = card.get("findings") or []
    why = [calm.row("", '<ul class="risk-why">' + "".join(f"<li>{escape(finding['says'])}</li>" for finding in findings)
                    + "</ul>", value_html=True)] if findings else []
    if counts:
        why.append(calm.row("", f'<span class="risk-counts">{escape(counts)}</span>', value_html=True))
    seen = set()
    how = []
    for finding in findings:
        rule = finding.get("rule")
        if rule in seen:
            continue
        seen.add(rule)
        how.append(calm.row("", finding.get("how", "")))
    rule = (findings[0].get("rule") if findings else "") or RULES_ALL
    rule = rule.lower() if rule.lower() in {r.lower() for r in settings.RISK_FINDING_RULES} else RULES_ALL
    how.append(calm.row("", f'<a class="tt-src" href="{escape(RULES_LINK.format(rule=rule), quote=True)}" target="_blank" '
                            f'rel="noopener noreferrer">{escape(CARD_LINK)}</a>', value_html=True))
    sections = [calm.section("Why", why or [calm.row("", "No finding is recorded.")])]
    own = (card.get("inputs") or {}).get("assigned") or []
    if own:   # a plane: each of its satellites, with its own word and why (v1 shows satellites here)
        prn = {row.get("svn"): row.get("prn") for row in (snapshot or {}).get("satellites") or []}
        lines = []
        for svn in own:
            sat = _card(snapshot, svn)
            label = prn.get(svn) or svn
            word = sat.get("word") or "No data"
            lines.append(calm.row(label, " ".join(filter(None, [f"{word}.", _first_says(sat),
                                                                 _score_clause(word, (scored or {}).get(svn))]))))
        sections.append(calm.section("Its satellites", lines))
    sections += [
        calm.section("How we decide", how or [calm.row("", "No rule explanation is recorded.")]),
        calm.section("Where the numbers come from", _where_rows(snapshot, card)),
        calm.section("Up the chain", [calm.row("", up_the_chain)]),
    ]
    return (f'<i class="calm-scrim" aria-hidden="true"></i>'
            f'<div class="calm-detail">{calm.detail_head(title)}{calm.list_html(sections)}</div>')


def _focus_card(title, face_html, detail_html, row_class=""):
    classes = f"calm-card {row_class}".strip()
    return f'<div class="{classes}" tabindex="0">{face_html}{detail_html}</div>'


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
    const_face = f'<div class="risk-word {tone}">{word_html}</div>'

    const_word = constellation.get("word")
    if snapshot is not None and const_word:
        held = {row["svn"]: row for row in snapshot.get("satellites") or []}
        names = {row["svn"]: name for name, row in almanac_status.dashboard_registry_rows(view_name).items()}
        tracked = list(names)
        counts = _high_line([card for _, card in plane_cards], {svn: (held.get(svn) or {}).get("slot") for svn in tracked})
        const_detail = _detail(system_name, constellation, snapshot, up_the_chain="Each plane is decided from its own satellites.",
                               counts=counts)
        summary = _focus_card(system_name, const_face, const_detail, "risk-summary")
        named = lambda svns: {(held.get(svn) or {}).get("prn") or svn: _card(snapshot, svn) for svn in svns}   # noqa: E731
        launches = planned_launches.plans(view_name)
        # in the page's own names: the letter and number where it draws planes, the satellite's name where it draws tiles
        shown_as = named(tracked) if judged_by_plane(view_name) else {names[svn]: _card(snapshot, svn) for svn in tracked}
        says, small = finding(shown_as, planned_launches.line(launches))
        words = {card.get("word") for _, card in plane_cards}
        if len(words) > 1:   # the planes differ: the worst one gives the page its word, so it says why
            _, worst = next(pair for pair in plane_cards if pair[1].get("word") == const_word) if const_word in words else (None, {})
            small = f"{const_word} because of {worst.get('name')}: {_first_says(worst)}" if worst else small
        plane_bits, kinds = [], set()
        for plane_id, card in plane_cards:
            sats = named((card.get("inputs") or {}).get("assigned") or [])
            kinds |= {_life(sat) for sat in sats.values()}
            chain = (f"{system_name} takes its worst plane, so it is {const_word} too." if whole is None else
                     f"This page takes its worst plane, so it is {const_word}; {system_name} as a whole is {whole}.")
            plane_bits.append(_focus_card(card.get("name") or plane_id,
                                          _plane_face(card, sats, (card.get("word") or "No data") if len(words) > 1 else ""),
                                          _detail(card.get("name") or plane_id, card, snapshot, up_the_chain=chain, scored=scored),
                                          "risk-plane"))
        key = "".join(f'<li><i class="sg-sq {kind}"></i>{escape(meaning)}</li>' for kind, meaning in LIFE_KEY if kind in kinds)
        body = (f'<div class="risk-head">{head}</div>{summary}<h3 class="risk-says">{escape(says)}</h3>'
                + (f'<div class="risk-sub">{escape(small)}</div>' if small else "")
                + (f'<div class="risk-planes">{"".join(plane_bits)}</div><ul class="sg-key">{key}</ul>' if plane_bits else "")
                + planned_launches.html(view_name, datetime.now(timezone.utc).date()))
        return f'<section class="risk-card" aria-label="Risk">{body}</section>'

    return (f'<section class="risk-card" aria-label="Risk">'
            f'<div class="risk-head">{head}</div>{const_face}</section>')