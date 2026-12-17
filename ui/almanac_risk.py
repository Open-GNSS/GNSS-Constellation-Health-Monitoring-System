"""Risk card on a constellation Overview: reads the page snapshot and risk.card data."""
from datetime import datetime, timezone
from html import escape

from almanac import risk
from evidence.registry_tables import _membership, constellation_names, registry_name
from ui import calm, systems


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
    return f"as of {when.day} {when:%b %Y}"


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


def _first_says(card):
    findings = card.get("findings") or []
    return findings[0]["says"] if findings else ""


def _high_line(plane_cards):
    high = sum(1 for row in plane_cards if row.get("word") == "High risk")
    total = len(plane_cards)
    if not total:
        return ""
    if not high:
        return "No plane is high risk."
    return f"{high} of {total} planes are high risk."


def _where_rows(used):
    rows = []
    launch = used.get("launch")
    if launch:
        check = launch.get("check") or ""
        if check == "checked against SATCAT":
            rows.append("Launch dates from the IGS satellite metadata file, checked against SATCAT.")
        elif check == "launch date sources disagree":
            rows.append("Launch dates from the IGS satellite metadata file disagree with SATCAT.")
        elif check == "not checked: SATCAT has no launch date":
            rows.append("Launch dates from the IGS satellite metadata file; SATCAT has no launch date to check.")
        else:
            rows.append("Launch dates from the IGS satellite metadata file.")
    life = used.get("design_life")
    if life and life.get("years"):
        years = life["years"]
        source = life.get("source") or "the design-life table"
        line = f"Design life: {years:g} years ({source})"
        block = life.get("block") or {}
        other_years = block.get("other_years")
        other_source = block.get("other_source")
        if other_years and other_source:
            line += f"; {other_years} years in {other_source}"
        rows.append(f"{line}.")
    orbit = used.get("orbit")
    if orbit and orbit.get("name"):
        rows.append(f"Orbit data from {orbit['name']}.")
    if not rows:
        rows.append("The snapshot and registry tables named in the Almanac risk rules.")
    return [calm.row("", row) for row in rows]


def _detail(title, card, *, up_the_chain):
    findings = card.get("findings") or []
    why = [calm.row(str(index + 1), finding["says"]) for index, finding in enumerate(findings)]
    seen = set()
    how = []
    for finding in findings:
        rule = finding.get("rule")
        if rule in seen:
            continue
        seen.add(rule)
        how.append(calm.row("", finding.get("how", "")))
    sections = [
        calm.section("Why", why or [calm.row("", "No finding is recorded.")]),
        calm.section("How we decide", how or [calm.row("", "No rule explanation is recorded.")]),
        calm.section("Where the numbers come from", _where_rows(card.get("inputs") or {})),
        calm.section("Up the chain", [calm.row("", up_the_chain)]),
    ]
    return (f'<i class="calm-scrim" aria-hidden="true"></i>'
            f'<div class="calm-detail">{calm.detail_head(title)}{calm.list_html(sections)}</div>')


def _focus_card(title, face_html, detail_html, row_class=""):
    classes = f"calm-card {row_class}".strip()
    return f'<div class="{classes}" tabindex="0">{face_html}{detail_html}</div>'


def _shown_line(card):
    if card.get("word") is None:
        return escape(card.get("says") or "Almanac not read"), "idle", False, False, True
    word = card.get("word") or "No data"
    tone, filled, dashed = _tone(word)
    if word == "No data":
        reason = _first_says(card) or card.get("says") or "Risk has not been reported yet."
        text = f"{word}: {reason}" if reason else word
        return escape(text), tone, filled, dashed, True
    return escape(word), tone, filled, dashed, False


def card_html(view_name, reading):
    """One calm risk card for an Overview page."""
    snapshot = reading.get("snapshot") if reading else None
    letter = _letter(view_name)
    system_name = systems.system_of(view_name)
    constellation = risk.card(snapshot, letter)
    plane_cards = [(plane_id, risk.card(snapshot, plane_id)) for plane_id in _plane_ids(view_name, snapshot)]

    as_of = _as_of_line(constellation.get("as_of")) if snapshot is not None else ""
    head = escape(f"Risk · {system_name}" + (f" · {as_of}" if as_of else ""))

    shown, tone, filled, dashed, dotted = _shown_line(constellation)
    word_html = shown if constellation.get("word") is None else calm.value(shown, tone, filled=filled, dashed=dashed, html=True)
    const_face = f'<div class="risk-word {tone}">{word_html}</div>'

    const_word = constellation.get("word")
    if snapshot is not None and const_word and const_word != "No data":
        sub = escape(_high_line([card for _, card in plane_cards]))
        const_detail = _detail(system_name, constellation, up_the_chain="Each plane is decided from its own satellites.")
        summary = _focus_card(system_name, const_face, const_detail, "risk-summary")
        plane_bits = []
        for plane_id, card in plane_cards:
            says = _first_says(card)
            p_word = card.get("word")
            if p_word is None or p_word == "No data":
                p_tone = "idle"
                p_filled, p_dashed = False, True
                pip = calm.dot(p_tone, filled=p_filled, dashed=p_dashed)
                label = escape(p_word or card.get("says") or "No data")
            else:
                p_tone, p_filled, p_dashed = _tone(p_word)
                pip = calm.dot(p_tone, filled=p_filled, dashed=p_dashed)
                label = escape(p_word)
            face = (f'<div class="risk-plane-face"><b>{escape(card.get("name") or plane_id)}</b>'
                    f'<span class="risk-plane-says">{escape(says)}</span>'
                    f'<span class="calm-value-dot">{pip}<span>{label}</span></span></div>')
            chain = f"{escape(system_name)} takes its worst plane, so it is {escape(const_word)} too."
            plane_bits.append(_focus_card(card.get("name") or plane_id, face,
                                          _detail(card.get("name") or plane_id, card, up_the_chain=chain),
                                          "risk-plane-row"))
        body = f'<div class="risk-head">{head}</div>{summary}'
        if sub:
            body += f'<div class="risk-sub">{sub}</div>'
        body += "".join(plane_bits)
        return f'<section class="calm-card risk-card" aria-label="Risk">{body}</section>'

    return (f'<section class="calm-card risk-card" aria-label="Risk">'
            f'<div class="risk-head">{head}</div>{const_face}</section>')