"""Risk card on a constellation Overview: reads the page snapshot and risk.card data."""
from datetime import datetime, timezone
from html import escape

from almanac import risk, settings
from evidence.settings import SOURCE_LINKS
from evidence.registry_tables import _membership, constellation_names, registry_name
from almanac import snapshot as almanac_snapshot
from ui import almanac_status, calm, systems
from ui.official_status_settings import OFFICIAL_STATUS_URLS
from ui.overview_settings import (OPERATOR_NOT_USABLE_WORDS, OPERATOR_SOURCE_WORDS, RISK_ENGINE_SOURCE, RISK_LEGEND,
                                  RISK_SCORE_FACTORS)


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


def risk_tone(word):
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


def first_says(card):
    findings = card.get("findings") or []
    return findings[0]["says"] if findings else ""


def _high_line(plane_cards):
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
        return f"{plane_part} · {sat_part}."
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
        return f"{line}; SATCAT has none of them to check."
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
        [risk.card(snapshot, svn).get("inputs") or {} for svn in used.get("members") or used.get("assigned") or []]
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


def _detail(title, card, snapshot, *, up_the_chain):
    findings = card.get("findings") or []
    why = [calm.row("", '<ol class="risk-why">' + "".join(f"<li>{escape(finding['says'])}</li>" for finding in findings)
                    + "</ol>", value_html=True)] if findings else []
    seen = set()
    how = []
    for finding in findings:
        rule = finding.get("rule")
        if rule in seen:
            continue
        seen.add(rule)
        how.append(calm.row("", finding.get("how", "")))
    sections = [calm.section("Why", why or [calm.row("", "No finding is recorded.")])]
    own = (card.get("inputs") or {}).get("assigned") or []
    if own:   # a plane: each of its satellites, with its own word and why (v1 shows satellites here)
        prn = {row.get("svn"): row.get("prn") for row in (snapshot or {}).get("satellites") or []}
        lines = []
        for svn in own:
            sat = risk.card(snapshot, svn)
            label = prn.get(svn) or svn
            lines.append(calm.row(label, f"{sat.get('word') or 'No data'}. {first_says(sat)}".strip()))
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
    tone, filled, dashed = risk_tone(word)
    if word == "No data":
        reason = first_says(card) or card.get("says") or "Risk has not been reported yet."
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


def card_html(view_name, reading):
    """One calm risk card for an Overview page."""
    snapshot = reading.get("snapshot") if reading else None
    letter = _letter(view_name)
    system_name = systems.system_of(view_name)
    constellation = risk.card(snapshot, letter)
    assessed = {row["entity"] for row in (snapshot or {}).get("decisions") or [] if row.get("kind") == settings.RISK_KIND}
    plane_cards = [(plane_id, risk.card(snapshot, plane_id)) for plane_id in _plane_ids(view_name, snapshot)
                   if plane_id in assessed]   # a plane with no tracked satellite is not assessed, so not shown
    on_every_page = set((constellation.get("inputs") or {}).get("planes") or {})
    if plane_cards and on_every_page and {plane_id for plane_id, _ in plane_cards} != on_every_page:
        whole = constellation.get("word") or "No data"
        constellation = _page_card(constellation, plane_cards, system_name)   # BeiDou's MEO, or IGSO & GEO, page
    else:
        whole = None

    as_of = _as_of_line(constellation.get("as_of")) if snapshot is not None else ""
    head = escape(f"Risk · {system_name}" + (f" · {as_of}" if as_of else ""))

    shown, tone, filled, dashed, dotted = _shown_line(constellation)
    word_html = shown if constellation.get("word") is None else calm.value(shown, tone, filled=filled, dashed=dashed, html=True)
    const_face = f'<div class="risk-word {tone}">{word_html}</div>'

    const_word = constellation.get("word")
    if snapshot is not None and const_word:
        sub = escape(_high_line([card for _, card in plane_cards]))
        const_detail = _detail(system_name, constellation, snapshot, up_the_chain="Each plane is decided from its own satellites.")
        summary = _focus_card(system_name, const_face, const_detail, "risk-summary")
        plane_bits = []
        for plane_id, card in plane_cards:
            says = first_says(card)
            p_word = card.get("word")
            if p_word is None or p_word == "No data":
                p_tone = "idle"
                p_filled, p_dashed = False, True
                pip = calm.dot(p_tone, filled=p_filled, dashed=p_dashed)
                label = escape(p_word or card.get("says") or "No data")
            else:
                p_tone, p_filled, p_dashed = risk_tone(p_word)
                pip = calm.dot(p_tone, filled=p_filled, dashed=p_dashed)
                label = escape(p_word)
            face = (f'<div class="risk-plane-face"><b>{escape(card.get("name") or plane_id)}</b>'
                    f'<span class="risk-plane-says">{escape(says)}</span>'
                    f'<span class="calm-value-dot">{pip}<span>{label}</span></span></div>')
            chain = (f"{system_name} takes its worst plane, so it is {const_word} too." if whole is None else
                     f"This page takes its worst plane, so it is {const_word}; {system_name} as a whole is {whole}.")
            plane_bits.append(_focus_card(card.get("name") or plane_id, face,
                                          _detail(card.get("name") or plane_id, card, snapshot, up_the_chain=chain),
                                          "risk-plane-row"))
        body = f'<div class="risk-head">{head}</div>{summary}'
        if sub:
            body += f'<div class="risk-sub">{sub}</div>'
        body += "".join(plane_bits)
        return f'<section class="risk-card" aria-label="Risk">{body}</section>'

    return (f'<section class="risk-card" aria-label="Risk">'
            f'<div class="risk-head">{head}</div>{const_face}</section>')

def satellite_risks(view_name, reading):
    """{satellite name: (risk v1 word, its first reason, (source name, its link or None))}, read as the card reads it
    (almanac.risk.card), or {} when the snapshot was not read. A satellite its operator marks not usable in the same
    snapshot is Out of service, whatever the risk engine last said, and its source is the operator's status page."""
    snapshot = (reading or {}).get("snapshot")
    if snapshot is None:
        return {}
    operating = almanac_snapshot.current(snapshot, "operating_status")
    operator_link = OFFICIAL_STATUS_URLS.get(systems.system_of(view_name))
    out = {}
    for satellite, svn in almanac_status.svns(view_name, snapshot).items():
        card = risk.card(snapshot, svn)
        word, says, source = card["word"], first_says(card), RISK_ENGINE_SOURCE
        decision = operating.get(svn, {})
        if decision.get("value") == "not usable":
            said = str(decision.get("source") or OPERATOR_SOURCE_WORDS)
            # the operator's page only when the word came from it: a broadcast flag via BKG is linked by its own name
            source = (said, None if any(known in said for known in SOURCE_LINKS) else operator_link)
            if word != "Out of service":
                word, says = "Out of service", OPERATOR_NOT_USABLE_WORDS
        out[satellite] = (word, says, source)
    return out


def scored(score, risk_read):
    """(the score with its risk folded in, the factor used): the orbit score times RISK_SCORE_FACTORS of its risk word.
    The score unchanged, factor None, when there is no score or no risk read."""
    if score is None or not risk_read:
        return score, None
    factor = RISK_SCORE_FACTORS.get(risk_read[0] or "No data", 1.0)
    return score * factor, factor


def legend():
    """The five risk words, each with its mark as the card draws it: for the plane strips' dots."""
    return ('<div class="facts plane-risk-legend" aria-label="Each satellite\'s risk">'
            + "".join(f'<span>{calm.value(word, *risk_tone(word))}</span>' for word in RISK_LEGEND) + "</div>")
