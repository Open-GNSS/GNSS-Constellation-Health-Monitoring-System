"""Small reusable parts of the look. Each builder returns an HTML string; show() puts one on the page.

Text passed in is escaped, because titles and captions come from outside files.
Only parameters whose names end in _html are trusted to be markup already.
"""
import base64
import re
from datetime import datetime
from html import escape

from analysis.score_rules import STATUS_FROM, status_word

STATUSES = ("ok", "warn", "bad", "idle", "accent")


def _check_status(status):
    if status not in STATUSES:
        raise ValueError(f"unknown status {status!r}; use one of {', '.join(STATUSES)}")


def _heading(title):
    return f'<div class="part-title">{escape(title)}</div>' if title else ""


def raised(body_html, title=""):
    """A card that stands out of the page."""
    return f'<div class="raised">{_heading(title)}{body_html}</div>'


def well(body_html, title=""):
    """An area pressed into the page."""
    return f'<div class="well">{_heading(title)}{body_html}</div>'


def chip(text, status):
    """A small pill. The words always say the state; colour only backs them up."""
    _check_status(status)
    return f'<span class="chip {status}">{escape(text)}</span>'


def notice(text, status, inline=False):
    """A short message for the reader.

    By default it goes to the notices inbox (ui/notices.py), out of the page's way, and "" is returned, which show()
    skips. inline=True returns it as a box with a coloured edge, for the page itself: for a message that stands in
    for what the page could not draw (an error, an empty choice, a system the page does not cover).
    """
    _check_status(status)
    if not inline:
        from ui import notices

        notices.post(text, status)
        return ""
    return f'<div class="notice {status}" role="status">{escape(text)}</div>'


def big_number(value, caption):
    """One large figure with a line of words under it."""
    return (
        f'<div class="big-number"><div class="big num">{escape(str(value))}</div>'
        f'<div class="small">{escape(caption)}</div></div>'
    )


def band(score):
    """ok from 80, warn from 60, else bad. The one place the score bands are set."""
    return {"Healthy": "ok", "Fair": "warn", "Degraded": "bad", "Critical": "bad"}[status_word(score)]


def share_tone(fraction):
    """The tone of a count-of-total share bar: the same thresholds the score bands use today."""
    return "ok" if fraction >= 80 else "warn" if fraction >= 60 else "bad"


def status_out(status):
    """The status of a reading (ui/satellite_score.py) that keeps a satellite from being drawn or counted as healthy, its
    score of 80 or more included: "silent", "not usable" or "retired", else ""."""
    return status if status in ("silent", "not usable", "retired") else ""


def statuses_out(health_df):
    """{satellite: its status, "" when it has none to say} for the pictures of where each one is, "no data" among them,
    from a health table with a Status column (ui/satellite_score.py in_table)."""
    return {} if health_df is None or "Status" not in health_df else dict(
        zip(health_df["Satellite"].astype(str), health_df["Status"]))


def score_tone(scored):
    """The colour of a satellite's number: its band, or grey for a silent one, whose number does not say that it is."""
    return "idle" if scored["score"] is None or scored["status"] == "silent" else band(scored["score"])


def _score_sum(scored):
    """The number opened, in one line: "Health 94.3 × dependability 70.0% = 66.0"."""
    from ui.overview_settings import SCORE_HEALTH_ALONE, SCORE_NO_HEALTH, SCORE_SUM
    if scored["health"] is None:
        return SCORE_NO_HEALTH
    if scored["score"] is None:   # no data: its status says why
        return scored["says"]
    return (SCORE_SUM if scored["dependability"] is not None else SCORE_HEALTH_ALONE).format(**scored)


def tile(name, orbit="", score=None, status="", slot="", slot_status="idle", weakest=None, age_html="",
         unscored="set aside", name_html="", lines_html="", scored=None):
    """One satellite: its name and orbit type, overall score, status word, slot state, weakest part.

    A score of None is a satellite set aside, or one with nothing to score it against: the tile reads `unscored`
    and shows only the slot state.
    weakest is (label, score) or None, drawn as a small chip naming the part by its technical term
    (ui/overview_settings.py PART_TERMS), its score in the shared tooltip. The score decides the tile's colour; a
    satellite set aside takes the slot state's. age_html, when given, is one more tag drawn in the tile's tag row after
    the state words. name_html, when given, is drawn after the name (a mark such as the clock record's). lines_html
    is the tile's own rows under its tags (the next step, the signals, the checks), each a block whose class sets its
    row, so in a grid of tiles (.tiles.sat, ui/theme.css) the same kind of line sits at the same height in every tile.
    scored, when given, is the satellite's reading (ui/satellite_score.py): its score, as its own page shows it, takes
    the place of the orbit score, with its status first when it has one, then the multiplication that gives the score.
    """
    _check_status(slot_status)
    out = status_out(scored["status"]) if scored else ""
    if scored:
        score, status = scored["score"], status if scored["score"] is None else status_word(scored["score"])
        unscored = "no data" if scored["status"] == "no data" else unscored
        said = [scored["says"]] + ([_score_sum(scored), scored["missing"]] if score is not None else [])
        lines_html += "".join(f'<p class="small">{escape(_sentence_words(words))}</p>' for words in said if words)
    no_data = bool(scored) and scored["score"] is None and scored["status"] == "no data"
    edge = "bad" if out else "idle" if no_data else slot_status if score is None else band(score)   # never green with no data
    tone = score_tone(scored) if scored else edge
    kind = f' <span class="muted">{escape(orbit)}</span>' if orbit else ""
    big = (f'<div class="s idle">{escape(unscored)}</div>' if score is None
           else f'<div class="s num {tone}">{score:.1f}</div>')
    chips = (chip(_first_upper(out), "bad") if out else "" if score is None else chip(status, edge)) + \
        chip(slot, "idle" if out and slot_status == "ok" else slot_status)   # no green on one that does not work
    low = _weakest(name, *weakest) if weakest and weakest[1] < 100 else ""
    return (f'<div class="tile {edge}"><div class="n">{escape(name)}{kind}{name_html}</div>{big}'
            f'<div class="r">{chips}{age_html}</div>{lines_html}{low}</div>')


def _source_links(sources, tooltip):
    """The sources as dotted links: each to its own page, or to the sources its words name."""
    return " · ".join(f'<a class="tt-src" href="{escape(link, quote=True)}" target="_blank" rel="noopener noreferrer">'
                      f'{escape(words)}</a>' if link else tooltip.link_sources(escape(words)) for words, link in sources)


def calm_tile(name, orbit="", score=None, slot="", slot_status="idle", weakest=None, age_html="",
              unscored="set aside", name_html="", style="deadband", next_step=None, signals=None, checks=None, forecast=None,
              operating=None, as_of="", notice=None, notice_place=None, weakest_words="", scored=None):
    """One calm satellite card: three answers (orbit, operating status, signals), each with its source, then the
    evidence for each in the same order.

    A number and its colour always agree (the founder, 19 Dec): each takes the band of the number shown, except beside a
    status that says the satellite does not work: that number is grey, its card's edge and checks red. A weak orbit part
    is said beside it: its check, the sentence and the orbit answer's source line. operating is {"value", "why",
    "source"} from ui.almanac_status.apply, None when the status was not read.

    style: deadband for slot-keeping constellations (GEO/IGSO), bezel for medium orbits.
    next_step is {"text", "tone", "tip_html"} from ui.next_step_data.tile_lines.
    signals is [{"name", "state", "words", "key", "day"}] from ui.signals_view.tile_pips.
    checks is [{"key", "label", "status", "square", "now", "tip"}] from ui.three_measures.tile_checks.
    scored is this satellite's reading from ui.satellite_score.readings, None when there is none: the face shows its
    status first when it has one, then its score; the score's hover and the opened card's Score section give health,
    dependability, the multiplication, the reason and its sources. score stays the orbit score, as the orbit rows show it.
    """
    from ui import calm, glossary, tooltip
    from ui.overview_settings import (ANSWER_LABELS, BEZEL_ARIA_WORDS, DEADBAND_TRAIL_DAYS, DEPENDABILITY_MEANS, DETAIL_LABELS,
                                      NOT_USABLE_NOTICE_FACE, NOT_USABLE_SENTENCE, OPERATING_DECLARED_SOURCE, OPERATING_NO_DATA_SOURCE,
                                      OPERATING_NO_DATA_WORD, OPERATING_NOT_READ_SOURCE, OPERATING_SOURCE_PREFIX,
                                      OPERATING_TONE, OPERATING_WORDS, ORBIT_SOURCE_PREFIX, ORBIT_WEAK_PART, ORBIT_WORDS,
                                      PART_TERMS, REASON_DECLARED, REASON_NO_NOTICE, REASON_NO_SOURCE, REASON_PLACE_PREFIX,
                                      SCORE_OF, SCORE_WHY, SIGNALS_CLOCK_PREFIX, SIGNALS_DAY_FALLBACK,
                                      SIGNALS_NO_DATA_WORD, SIGNALS_NOT_TRACKED_WORDS, SIGNALS_SOURCE_PREFIX,
                                      SIGNALS_TRACKED_WORDS, WEAKEST_SENTENCE_FROM)
    from ui.signal_settings import SIGNAL_STATES

    _check_status(slot_status)
    if style not in ("deadband", "bezel"):
        raise ValueError(f"unknown calm tile style {style!r}")
    operating = operating or {}
    signals, checks = signals or [], checks or []
    checks_by_key = {check.get("key"): check for check in checks}
    face_checks = [check for check in checks if check.get("key") != "flag"]
    orbit_checks = [checks_by_key[key] for key in ("orbit", "station", "burns") if key in checks_by_key]
    clock_check, flag_check = checks_by_key.get("clock"), checks_by_key.get("flag")
    weak = weakest if weakest and weakest[1] is not None and weakest[1] < STATUS_FROM[0][1] else None
    raw, score = (None if n is None else round(n, 1) for n in (score, scored["score"] if scored else score))   # as printed
    status = status_out(scored["status"]) if scored else ""   # beside the number, never in it
    out = "bad" if status else None   # and every check in it: no green on one that does not work
    edge = out or (("idle" if scored and scored["status"] == "no data" else slot_status) if score is None else band(score))
    tone = score_tone(scored) if scored else edge
    one_sentence = _one_sentence(slot, slot_status, weakest, next_step, score, unscored, PART_TERMS, WEAKEST_SENTENCE_FROM,
                                 operating, NOT_USABLE_SENTENCE, NOT_USABLE_NOTICE_FACE, notice, weakest_words)
    weak_text = _weakest_text(weakest, PART_TERMS, STATUS_FROM[0][1])
    orbit_word = ORBIT_WORDS[status_word(raw)] if raw is not None else ""
    # measured from a stale orbit record (ui/orbit_age.py calm_tags): so it was then, and never in green
    old = 'class="sat-age bad"' in (age_html or "")
    orbit_value = calm.value(f"{orbit_word} when last measured · {raw:.1f}", "idle", filled=False) if raw is not None and old else \
        calm.value(f"{orbit_word} · {raw:.1f}", band(raw), filled=True) if raw is not None else \
        calm.value(f"{unscored}: {slot or 'not known'}", "idle", filled=False)
    orbit_source = " · ".join(part for part in (
        ORBIT_SOURCE_PREFIX,
        escape(ORBIT_WEAK_PART.format(term=PART_TERMS.get(weak[0], str(weak[0]).lower()), value=below(weak[1], STATUS_FROM[0][1]),
                                      limit=STATUS_FROM[0][1])) if weak else "",
        _age_words(age_html)) if part)
    orbit_answer = calm.row(ANSWER_LABELS["orbit"], orbit_value + f'<div class="calm-src">{orbit_source}</div>', value_html=True)

    operating_value, operating_source = _operating_words(
        operating, OPERATING_WORDS, OPERATING_NO_DATA_WORD, OPERATING_NO_DATA_SOURCE, OPERATING_DECLARED_SOURCE,
        OPERATING_NOT_READ_SOURCE, OPERATING_SOURCE_PREFIX
    )
    # a silent one can still be held in service: said, and never in green
    operating_tone = "idle" if status == "silent" else OPERATING_TONE.get(operating.get("value"), "idle")
    operating_filled = operating.get("value") not in ("unknown", None)   # a decision we hold is drawn filled
    operating_answer = calm.row(
        ANSWER_LABELS["operating"],
        calm.value(operating_value, operating_tone, filled=operating_filled)
        + f'<div class="calm-src">{escape(operating_source)}</div>',
        value_html=True,
    )

    signal_words, signal_tone, signal_filled, signal_source = _signals_answer(
        signals, clock_check, SIGNALS_DAY_FALLBACK, SIGNALS_SOURCE_PREFIX, SIGNALS_CLOCK_PREFIX, SIGNALS_TRACKED_WORDS,
        SIGNALS_NOT_TRACKED_WORDS, SIGNALS_NO_DATA_WORD
    )
    signals_answer = calm.row(
        ANSWER_LABELS["signals"],
        calm.value(signal_words, signal_tone, filled=signal_filled) + f'<div class="calm-src">{escape(signal_source)}</div>',
        value_html=True,
    )

    orbit_rows = []
    if raw is not None:
        orbit_rows.append(calm.row(DETAIL_LABELS["score"], f"{raw:.1f}"))
    orbit_rows.append(calm.row(DETAIL_LABELS["weakest"], weak_text or "none"))
    orbit_rows.extend(_check_row(name, check, calm, tooltip) for check in orbit_checks)
    if not orbit_checks:
        orbit_rows.append(calm.row(DETAIL_LABELS["checks_fallback"], DETAIL_LABELS["checks_not_read"]))

    signal_rows = _signal_rows(signals, SIGNAL_STATES, calm)
    if not signal_rows:
        signal_rows = [calm.row(ANSWER_LABELS["signals"], SIGNALS_NO_DATA_WORD)]
    if clock_check:
        signal_rows.append(_check_row(name, clock_check, calm, tooltip))
    orbit_rows.extend(_position_rows(slot, style, forecast, DEADBAND_TRAIL_DAYS, calm, DETAIL_LABELS))

    operating_rows = [calm.row(DETAIL_LABELS["decision"], calm.value(operating_value, operating_tone, filled=operating_filled),
                               value_html=True)]
    operating_rows += _operator_notice_rows(notice, calm, DETAIL_LABELS)   # the operator's own reason, when we hold one
    operating_rows += _reason_rows(operating, notice, notice_place, calm, DETAIL_LABELS,
                                   REASON_NO_NOTICE, REASON_NO_SOURCE, REASON_PLACE_PREFIX, REASON_DECLARED, tooltip)
    if flag_check:
        operating_rows.append(_check_row(name, flag_check, calm, tooltip, label=DETAIL_LABELS["health_flag"]))
    if source := operating.get("source"):
        operating_rows.append(calm.row(DETAIL_LABELS["source"], source))
    if as_of:
        operating_rows.append(calm.row("", as_of))

    pips = "".join(_signal_pip(signal, SIGNAL_STATES) for signal in signals)
    kind = f' <span class="muted">{escape(orbit)}</span>' if orbit else ""
    # the face says its status, or why its dependability is the lower part; the sentence it stands in for stays in the
    # card's summary (one marked not usable already has its operator's words there)
    no_data, said = bool(scored) and scored["status"] == "no data", one_sentence
    if no_data or status == "silent":
        said = escape(_sentence_words(scored["says"]))
    elif scored and not status and None not in (score, scored["dependability"]) and scored["dependability"] < scored["health"]:
        said = escape(_sentence_words(scored["why"]))
    elif scored and score is not None and not said:
        said = escape(_sentence_words(scored["missing"]))   # health alone: why there is no dependability
    # always whole: cut, it would lose the point (the operator's words, "or earlier")
    sentence = f'<div class="sat-sentence">{said}</div>' if said else ""
    sections = []
    if no_data:
        one_sentence = said   # not "set aside" or "no score": why there is no data
    if one_sentence:
        sections.append(calm.section(DETAIL_LABELS["summary"], [calm.row("", one_sentence, value_html=True)]))
    sections += [
        calm.section(DETAIL_LABELS["answers"], [orbit_answer, operating_answer, signals_answer]),
        calm.section(ANSWER_LABELS["orbit"], orbit_rows),
        calm.section(ANSWER_LABELS["operating"], operating_rows),
        calm.section(ANSWER_LABELS["signals"], signal_rows),
    ]
    score_html = f"{score:.1f}" if score is not None else ""
    status_html = f'<div class="sat-status">{calm.value(_first_upper(status), "bad", filled=False)}</div>' if status else ""
    if no_data or (score is None and unscored == "set aside" and operating.get("value") == "unknown"):   # as the page counts it
        status_html = f'<div class="sat-status idle">{calm.value("No data", "idle", filled=False)}</div>'
    if scored:
        why, sources = scored["why"], _source_links(scored["sources"], tooltip)
        health_said = "no data" if scored["health"] is None else f"{scored['health']:.1f}"
        depends_said = "no data" if scored["dependability"] is None else f"{scored['dependability']:.1f}%"
        if score is not None:
            items = [("", "Health", health_said), ("", "Dependability", depends_said)] + [("", "Why", why or scored["missing"])]
            score_html = tooltip.tip_html(score_html, tooltip.glance(_score_sum(scored), items, SCORE_WHY)
                                          + (f'<span class="tt-note">{sources}</span>' if sources else "") + glossary.foot("score"), key=f"score_{name}")
        missing = f'<div class="calm-src">{escape(scored["missing"])}</div>' if scored["missing"] else ""
        score_rows = [calm.row("Health", health_said), calm.row(
            tooltip.tip_html("Dependability", tooltip.glance(*DEPENDABILITY_MEANS, foot_html=glossary.foot("dependability")), key=f"means_{name}"), depends_said + missing,
            label_html=True, value_html=True)]
        if why:
            score_rows.append(calm.row("Why", why))
        score_rows += [calm.row(DETAIL_LABELS["score"], _score_sum(scored)), calm.row("", SCORE_WHY)]
        if sources:
            score_rows.append(calm.row(DETAIL_LABELS["source"], sources, value_html=True))
        score_rows.append(calm.row("", glossary.words_link("score"), value_html=True))   # a tap opens this window, not the score's tooltip
        sections.insert(0, calm.section(DETAIL_LABELS["score"], score_rows))
        if status:
            status_rows = [calm.row("", calm.value(_sentence_words(scored["says"]), "bad", filled=False), value_html=True)]
            if status_sources := _source_links(scored["status_sources"], tooltip):
                status_rows.append(calm.row(DETAIL_LABELS["source"], status_sources, value_html=True))
            sections.insert(0, calm.section(DETAIL_LABELS["status"], status_rows))
    detail = (f'<i class="calm-scrim" aria-hidden="true"></i>'
              f'<div class="sat-detail calm-detail">{calm.detail_head(name)}{calm.list_html(sections)}</div>')
    if score is None:
        return (f'<div class="tile calm-card sat-card sat-{style} {edge}" tabindex="0"><div class="sat-head"><div class="sat-name">'
                f'{escape(name)}{kind}{name_html}{status_html}</div></div><div class="sat-sub">{age_html}<span class="sat-pips">{pips}</span>'
                f'</div>{sentence}{detail}</div>')

    if style == "deadband":
        picture, reason = _deadband_picture(forecast, DEADBAND_TRAIL_DAYS, works=not out)
        subline = age_html + (f'<span class="sat-sub-note">{escape(reason)}</span>' if reason else "")
        checks_line = "".join(tooltip.tip_html(
            f'<span class="sat-check-seg {out or _check_tone(check)}{" hollow" if check["status"] == "idle" else ""}" style="--i:{at}"></span>',
            check["tip"], key=f"calm_seg_{name}_{check['key']}") for at, check in enumerate(face_checks))
        return (f'<div class="tile calm-card sat-card sat-deadband {edge}" tabindex="0">'
                f'<div class="sat-head"><div class="sat-name">{escape(name)}{kind}{name_html}{status_html}</div>'
                f'<div class="sat-score-wrap"><div class="sat-score {tone}">{score_html}</div>'
                f'<div class="sat-score-of">{SCORE_OF}</div></div></div>'
                f'<div class="sat-sub">{subline}<span class="sat-pips">{pips}</span></div>'
                f'{picture}{sentence}<div class="sat-checks-line">{checks_line}</div>{detail}</div>')

    ring, ring_label = _bezel_ring(face_checks, edge, out)
    ring_label = BEZEL_ARIA_WORDS.format(score=score, checks=ring_label)   # the score sits inside an image role: say it here
    if scored:
        ring_label = (f"{_first_upper(status)}. " if status else "") + f"{ring_label}; {_score_sum(scored)}"
    return (f'<div class="tile calm-card sat-card sat-bezel {edge}" tabindex="0">'
            f'<div class="sat-bezel-top"><div class="sat-bezel-ring" style="{ring}" role="img"'
            f' aria-label="{escape(ring_label)}"><span class="sat-bezel-score {tone}"><span>{score_html}</span>'
            f'<small class="sat-score-of">{SCORE_OF}</small></span></div>'
            f'<div class="sat-meta"><div class="sat-name">{escape(name)}{kind}{name_html}{status_html}</div>'
            f'<div class="sat-sub">{age_html}</div><div class="sat-pips">{pips}</div></div></div>'
            f'{sentence}{detail}</div>')


def _one_sentence(slot, slot_status, weakest, next_step, score, unscored, terms, weakest_from, operating,
                  not_usable_sentence, not_usable_notice_sentence, notice, weakest_words=""):
    if operating.get("value") == "not usable":
        if notice:
            if notice.get("face"):
                return escape(_sentence_words(notice["face"]))
            from ui.overview_settings import NOTICE_FROM
            day = _notice_when(notice.get("start"), "day")
            said = NOTICE_FROM.format(number=notice.get("number", ""), day=day) if day else notice.get("number", "")
            face = not_usable_notice_sentence.format(notice=said)
            return escape(_sentence_words(face))
        return escape(_sentence_words(not_usable_sentence))
    if score is None:
        return escape(_sentence_words(f"{_first_upper(unscored)}: {slot or 'not known'}"))
    if next_step:
        return next_step.get("tip_html", escape(next_step["text"])) + "." * (not next_step["text"].endswith("."))
    if slot_status != "ok" and slot:
        # a slot to confirm lowers no score by itself: what does is said after it
        low = weakest_words if slot_status == "idle" and weakest and weakest[1] is not None and weakest[1] < weakest_from else ""
        return escape(" ".join(filter(None, map(_sentence_words, (slot, low)))))
    if weakest and weakest[1] is not None and weakest[1] < weakest_from:
        if weakest_words:
            return escape(_sentence_words(weakest_words))
        from ui.overview_settings import WEAKEST_SCORED
        term = terms.get(weakest[0], str(weakest[0]).lower())
        return escape(_sentence_words(WEAKEST_SCORED.format(term=_first_upper(term), score=below(weakest[1], weakest_from))))
    return ""


def _sentence_words(words):
    text = _first_upper(str(words or "").strip())
    if not text:
        return ""
    return text if text.endswith(".") else text + "."


def _first_upper(words):
    text = str(words or "")
    return text[:1].upper() + text[1:] if text else ""


def _weakest_text(weakest, terms, limit):
    if not weakest or weakest[1] is None:
        return ""
    term = terms.get(weakest[0], str(weakest[0]).lower())
    return f"{term} ({below(weakest[1], limit)})"


def _check_tone(check):
    return "ok" if check.get("square") == "ok" else "warn" if check.get("square") == "drop" else "idle"


def _age_words(age_html):
    """The orbit-age tag's own words, without its tooltip: the face keeps the tooltip, and one tooltip is drawn once."""
    found = re.search(r'class="sat-age[^"]*">([^<]*)<', age_html or "")
    return escape(found.group(1)) if found else ""


def below(value, limit):
    """A part's score in words that never round up to the limit it is below: 75, and 79.6 rather than 80."""
    return f"{value:.0f}" if round(value) < limit else f"{value:.1f}"


def _check_row(name, check, calm, tooltip, label=None):
    tone = _check_tone(check)
    return tooltip.tip_html(
        calm.row(label or check.get("title") or check["label"],
                 calm.value(check["now"], tone, filled=check["status"] != "idle"),
                 value_html=True,
                 row_class=f"calm-check {tone}{' hollow' if check['status'] == 'idle' else ''}"),
        check["tip"], key=f"calm_row_{name}_{check['key']}")


def _notice_when(stamp, shape):
    """A notice's time ('2026-11-17 14:01', '2026-11-17' or ISO 'Z') in words: shape 'day' (17 Nov), 'date'
    (17 Nov 2026) or 'time' (17 Nov 14:01 UTC); "" when there is none or it cannot be read."""
    text = (stamp or "").strip().replace("T", " ").removesuffix("Z")
    for form in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            at = datetime.strptime(text, form)
        except ValueError:
            continue
        return {"day": f"{at.day} {at:%b}", "date": f"{at.day} {at:%b %Y}",
                "time": f"{at.day} {at:%b %H:%M} UTC"}[shape]
    return ""


def _notice_signals(words):
    return "all signals" if (words or "").upper() == "ALL" else (words or "").lower()


def _sentence_case(text):
    text = (text or "").strip()
    if not text:
        return ""
    return text[0].upper() + text[1:].lower()


def _notice_link(number, address):
    safe = address if (address or "").startswith(("http://", "https://")) else ""
    if safe:
        return (f'<a class="notice-src" href="{escape(safe)}" target="_blank" rel="noopener">{escape(number)}</a>')
    return escape(number)


def _operator_notice_rows(notice, calm, labels):
    if not notice:
        return []
    number = notice.get("number", "")
    published = _notice_when(notice.get("published_at"), "date")
    head = _notice_link(number, notice.get("address", ""))
    if published:
        head = f"{head} · {escape(published)}"
    subject = _sentence_case(notice.get("subject", ""))
    signals = _notice_signals(notice.get("signals", ""))
    # a NANU comes with its own words (type · what it says); a NAGU with its subject and signals
    detail = escape(notice.get("detail") or " · ".join(part for part in (subject, signals) if part))
    rows = [calm.row(labels["operator_notice"],
                     head + f'<div class="calm-src">{detail}</div>', value_html=True)]
    start = _notice_when(notice.get("start"), "time")
    if start:
        rows.append(calm.row(labels["event_start"], escape(start)))
    if end := _notice_when(notice.get("end"), "time"):
        rows.append(calm.row(labels["event_end"], escape(end)))
    return rows


def _reason_rows(operating, notice, place, calm, labels, no_notice, no_source, place_prefix, declared_says, tooltip):
    """With no notice we hold: why we can't say more, and the one place this operator publishes its notices.
    place is the constellation's OPERATOR_NOTICES entry; None where the page gives none (no Reason row)."""
    if place is None or notice:
        return []
    value = operating.get("value")
    if value not in ("not usable", "unknown", None):
        return []
    declared = operating.get("declared") if value == "unknown" else None
    reason = no_notice if value == "not usable" else declared_says if declared else no_source
    rows = [calm.row(labels["reason"], escape(" ".join(filter(None, (reason, place.get("say"))))))]
    if declared:
        rows.append(calm.row("", f"{_source_links([(declared['source_name'], declared['source_link'])], tooltip)}: "
                                 f"{escape(declared['what'])}", value_html=True))
    if place.get("words"):
        url = place.get("url", "")
        named = (f'<a href="{escape(url)}" target="_blank" rel="noopener">{escape(place["words"])}</a>'
                 if url.startswith(("http://", "https://")) else escape(place["words"]))
        rows.append(calm.row("", f"{escape(place_prefix)}{named}", value_html=True))
    return rows


def _operating_words(operating, words, no_data_word, no_data_source, declared_source, not_read_source, source_prefix):
    value = operating.get("value")
    shown = words.get(value, value or no_data_word)   # a value added to the engine later is said as it is, never hidden
    if value is None:
        return shown, not_read_source
    if value == "unknown":
        declared = operating.get("declared")
        return shown, declared_source.format(source=declared["source_name"], what=declared["what"]) if declared else no_data_source
    # no "since": the decision's valid_from is the day our status engine first decided, not the operator's own date
    return shown, source_prefix.format(why=operating["why"]) if operating.get("why") else ""


def _signals_answer(signals, clock_check, fallback_day, source_prefix, clock_prefix, tracked_words, not_tracked_words, no_data_word):
    open_signals = [signal for signal in signals if signal.get("state") != "closed"]
    heard = sum(signal.get("state") in ("heard", "extra") for signal in open_signals)
    missing = sum(signal.get("state") == "missing" for signal in open_signals)
    total = len(open_signals)
    clock_drop = bool(clock_check and clock_check.get("square") == "drop")
    clock_ok = not clock_check or clock_check.get("square") == "ok"
    if missing:
        words, tone = not_tracked_words.format(missing=missing, open=total), "bad"
    elif clock_drop:   # the signals are tracked; the clock is what fails
        words, tone = clock_prefix.format(clock=clock_check.get("now", no_data_word)), "bad"
    elif total > 0 and heard == total and clock_ok:
        words, tone = tracked_words.format(heard=heard, open=total), "ok"
    elif heard == 0:
        words, tone = no_data_word, "idle"
    else:
        words, tone = tracked_words.format(heard=heard, open=total), "idle"
    source = source_prefix.format(day=next((signal.get("day") for signal in signals if signal.get("day")), fallback_day))
    if clock_drop and not missing:   # the clock is the answer already: its source line says what was tracked
        source += " · " + tracked_words.format(heard=heard, open=total) if total else ""
    elif clock_check:
        source += " · " + clock_prefix.format(clock=clock_check.get("now", no_data_word))
    filled = not (tone == "idle" and words == no_data_word)
    return words, tone, filled, source


def _signal_rows(signals, states, calm):
    rows = []
    for signal in signals:
        tone, _, words = states.get(signal.get("state", "unseen"), ("idle", "idle", "no data"))
        heard = signal.get("state") in ("heard", "extra")
        rows.append(calm.row(signal.get("name", "signal"), calm.value(words.split(":")[0], tone, heard), value_html=True))
    return rows


def _position_rows(slot, style, forecast, trail_days, calm, labels):
    rows = [calm.row(labels["slot"], slot or "not known")]   # the orbit's age is in the Orbit answer's source line
    if style == "deadband":
        rows.extend(calm.row(label, value) for label, value in _forecast_rows(forecast, trail_days))
    return rows


def _forecast_rows(forecast, trail_days):
    reasons = {"no_data": "too few orbit records", "settling": "settling after a manoeuvre", "stale": "no recent orbit",
               "no_slot": "no slot in our table"}
    if not forecast:
        return [("Distance from slot", "no forecast")]
    if forecast.get("status") not in ("ok", "weak"):
        return [("Distance from slot", reasons.get(forecast.get("status"), "not worked out"))]
    pos = float(forecast.get("pos") or 0.0)
    drift = float(forecast.get("v0") or 0.0)
    edge_days = forecast.get("edge_days")
    if pos > 0:
        offset = f"{abs(pos):.2f}° east"
    elif pos < 0:
        offset = f"{abs(pos):.2f}° west"
    else:
        offset = "on slot"
    if drift > 0:   # east positive, as pos
        trend = "east"
    elif drift < 0:
        trend = "west"
    else:
        trend = "steady"
    from ui.next_step_settings import FIT_DAYS
    drift_label = f"Drift, fitted over {FIT_DAYS} days"   # the table's own is its newest orbit record's alone
    drift_words = f"{abs(drift):.3f}°/day {trend}" if trend != "steady" else "0.000°/day steady"
    edge = (f"{float(edge_days):.1f} days" if edge_days is not None
            else f"more than {trail_days} days")
    if forecast.get("confirm"):   # judged about its own station: say so, and how far our table's slot is from it
        table = (float(forecast["station_lon"]) - float(forecast["slot"]) + 180) % 360 - 180
        return [("From its own station", offset), ("Our table's slot", f"{abs(table):.2f}° {'west' if table > 0 else 'east'}"
                 " of where it is kept: to confirm"), (drift_label, drift_words), ("Days to edge", edge)]
    return [("Distance from slot", offset), (drift_label, drift_words), ("Days to edge", edge)]


def _signal_pip(signal, states):
    state = signal.get("state", "unseen")
    tone = states.get(state, ("idle", "idle", "no data"))[0]
    words = states.get(state, ("idle", "idle", "no data"))[2]
    filled = state in ("heard", "extra")
    label = f'{signal.get("name", "")}: {words}'
    key = signal.get("key", "")
    return (f'<a class="sig-link sat-pip {tone}{" filled" if filled else " hollow"}" href="#{key}" data-open="{key}" '
            f'aria-label="{escape(label)}" title="{escape(label)}"><i aria-hidden="true"></i></a>')


def _deadband_picture(forecast, trail_days, works=True):
    reasons = {"no_data": "too few orbit records", "settling": "settling after a manoeuvre", "stale": "no recent orbit",
               "no_slot": "no slot in our table"}
    if not forecast or forecast.get("status") not in ("ok", "weak"):
        reason = reasons.get((forecast or {}).get("status"), "no forecast")
        return ('<div class="sat-deadband hollow" role="img" aria-label="Deadband not worked out">'
                '<div class="sat-db-axis"><i class="sat-db-band"></i><i class="sat-db-mid"></i>'
                '<span class="sat-db-end w">W</span><span class="sat-db-end e">E</span></div></div>'), reason
    box = max(float(forecast.get("box") or 0.1), 0.1)
    pos = float(forecast.get("pos") or 0.0)
    extent = max(box, abs(pos) * 1.2)
    dot = 50.0 + 50.0 * pos / extent
    lane = 100.0 * box / extent
    lane_start = 50.0 - lane / 2
    edge_days = forecast.get("edge_days")
    horizon = min(float(edge_days) if edge_days is not None else trail_days, trail_days)
    trail_deg = min(box, abs(float(forecast.get("v0") or 0.0)) * max(0.0, horizon))
    trail = 50.0 * trail_deg / extent
    trail_side = "west" if float(forecast.get("v0") or 0.0) > 0 else "east"
    trail_tone = "warn" if edge_days is not None and edge_days < trail_days else "ok" if works else "idle"
    # a satellite whose slot is to confirm is judged about its own station (pos is measured from there, not from the
    # table's slot), so its lane is centred on that station and says so
    own = bool(forecast.get("confirm"))
    centre = "its own station" if own else "its slot"
    side = "east" if pos > 0 else "west" if pos < 0 else ""
    label = (f'Deadband ±{box:g}° about {centre}, position '
             + (f"{abs(pos):.2f}° {side} of {centre}" if side else f"on {centre}")
             + (", drift only: the pull here is too weak for a curve" if forecast.get("status") == "weak" else ""))
    reason = "drift only" if forecast.get("status") == "weak" else ("about its own station" if own else "")
    classes = " ".join(filter(None, ["sat-deadband", "weak" if forecast.get("status") == "weak" else "", "own" if own else ""]))
    return (
        f'<div class="{classes}" role="img" aria-label="{escape(label)}">'
        f'<div class="sat-db-axis" style="--lane-start:{lane_start:.3f};--lane:{lane:.3f};--dot:{dot:.3f};--trail:{trail:.3f}">'
        f'<i class="sat-db-band"></i><i class="sat-db-mid"></i>'
        + (f'<i class="sat-db-trail {trail_side} {trail_tone}"></i>' if trail > 0 else "")
        + '<i class="sat-db-dot"></i><span class="sat-db-end w">W</span><span class="sat-db-end e">E</span></div></div>'
    ), reason


def _bezel_ring(checks, edge, out=None):
    """The ring's arcs, one per check: those that pass in the score's colour (edge), one that fails in its own, or all
    in `out` when given."""
    if not checks:
        return "--ring: var(--track) 0deg 360deg;", "checks not read"
    gap = 3.0
    seg = 360.0 / len(checks)
    parts, last = [], 0.0
    labels = []
    for at, check in enumerate(checks):
        start = at * seg + gap / 2
        end = (at + 1) * seg - gap / 2
        colour = "var(--track)" if check["status"] == "idle" else f'var(--{out or (edge if check.get("square") == "ok" else _check_tone(check))})'
        parts.append(f"var(--well) {last:.3f}deg {start:.3f}deg")
        parts.append(f"{colour} {start:.3f}deg {end:.3f}deg")
        last = end
        labels.append(f'{check["label"]}: {check["now"]}')
    parts.append(f"var(--well) {last:.3f}deg 360deg")
    return f'--ring: {", ".join(parts)};', "; ".join(labels)


def _weakest(name, label, score):
    """The weakest part as a chip: a down arrow and its technical term, its score out of 100 in the shared tooltip."""
    from ui import tooltip
    from ui.overview_settings import PART_TERMS

    term = PART_TERMS.get(label, label.lower())
    words = f"Weakest part of {name}'s score: {term}, {score:.0f} of 100."
    return f'<div class="low">{tooltip.tip_html(chip("weakest: " + term, band(score)), escape(words), key=name)}</div>'


def parts_matrix(rows):
    """Score parts side by side: one line per part, one column per satellite. rows: (label, [score or None per satellite]).

    Each score is coloured by its band and carries a bar, so a weak part stands out down its column.
    The columns line up with the tiles of compare_grid.
    """
    lines = ""
    for label, scores in rows:
        cells = "".join(
            '<div class="mc idle">&ndash;</div>' if s is None else
            f'<div class="mc {band(s)}"><span class="num">{s:.0f}</span>'
            f'<i style="width:{max(0.0, min(100.0, s)):g}%"></i></div>' for s in scores)
        lines += f'<div class="mrow"><span class="ml">{escape(label)}</span>{cells}</div>'
    return f'<div class="matrix" style="--n:{len(rows[0][1]) if rows else 0}">{lines}</div>'


def compare_grid(tile_htmls, matrix_html):
    """Tiles in a row with the score-part lines under them, in the same columns."""
    return (f'<div class="tiles cmp" style="--n:{len(tile_htmls)}"><div></div>{"".join(tile_htmls)}</div>'
            + matrix_html)


def skeleton(rows=3):
    """What stands in place of a part of the page while it loads: the blank outline of a heading, a picture and
    `rows` rows of a label, a bar and a number, with a sheen passing over them (.skel in ui/theme.css)."""
    lines = '<div class="sk-row"><i></i><i></i><i></i></div>' * rows
    return (f'<div class="skel" role="progressbar" aria-label="Loading" aria-busy="true"><i class="sk-head"></i>'
            f'<i class="sk-block"></i>{lines}<i class="sk-line"></i><i class="sk-line short"></i></div>')


def tally(reasons):
    """"6 off their plane, 1 out of step" from {(the reason's place among the rules, its words): how many}: the largest
    first, and the rules' own order between equals."""
    return ", ".join(f"{n} {words.replace(' its ', ' their ') if n > 1 else words}" for (_, words), n in
                     sorted(reasons.items(), key=lambda item: (-item[1], item[0][0])))


def group_head(title, line, extra_html=""):
    """The heading of one group of satellites: a short name, one plain line after it, and optionally a tip."""
    return (f'<div class="group"><span class="gt">{escape(title)}</span><span class="muted">{escape(line)}</span>'
            f'{extra_html}</div>')


def gauge(value, low, high, status, floor=False, tick=None, strict=False):
    """(markup, outside) for a small bar: the allowed range shaded in the middle half of its scale (the scale runs half
    a range past each end; from `low` itself when the quantity cannot go under it, `floor`), the value a dot in its
    status colour. low None: no lower limit, the scale mirrored about `tick` (a nominal value, drawn as a line).
    A value past the scale sits at its end as an arrow pointing out, so "outside" is said by shape as well as colour."""
    _check_status(status)
    start = 2 * tick - high if low is None else low
    span = (high - start) or abs(high) or 1.0
    lo, hi = (start, high + span / 2) if floor or low is None else (start - span / 2, high + span / 2)

    def at(v):
        return 100 * (v - lo) / (hi - lo)

    where = at(value)
    side = " hi" if where > 100 else " lo" if where < 0 else ""
    outside = not (low is None or low <= value) or (value >= high if strict else value > high)   # strict: the limit itself is out
    band_left = 0.0 if low is None else at(low)
    line = f'<b style="left:{at(tick):.1f}%"></b>' if tick is not None else ""
    return (f'<span class="gg {status}{" out" if outside else ""}" aria-hidden="true">'
            f'<em style="left:{band_left:.1f}%;width:{at(high) - band_left:.1f}%"></em>{line}'
            f'<i class="{side.strip()}" style="left:{max(0.0, min(100.0, where)):.1f}%"></i></span>'), outside


def measure(cell, lead=""):
    """One table cell from ui.measures: the value now in its status colour, what it should be, an optional note.
    A value with a figure in it is set in the number face. A cell with a "gauge" ({value, low, high, floor, tick})
    draws the value over its gauge and says what it should be and the note in the shared tooltip, led by `lead`; its
    "word", when given, stands beside the value in place of "outside"."""
    _check_status(cell["status"])
    face = "num " if any(ch.isdigit() for ch in cell["now"]) else ""
    now = f'<b class="{face}{cell["status"]}">{escape(cell["now"])}</b>'
    if cell.get("gauge"):
        from ui import tooltip

        bar, outside = gauge(status=cell["status"], **cell["gauge"])
        should = cell["should"].replace(" · outside", "")
        items = [("", "Allowed", should)] * bool(should) + [("", "", part) for part in cell["note"].split(" · ") if part]
        word = cell.get("word") or ("outside" if outside else "")   # "outside" said in words, or what stands for it
        trigger = f'<span class="gc">{now}{f"<small>{escape(word)}</small>" if word else ""}</span>{bar}'
        return tooltip.tip_html(trigger, tooltip.glance(lead or cell["now"], items), key=lead)
    should = f'<span class="sb">{escape(cell["should"])}</span>' if cell["should"] else ""
    note = f'<span class="nt">{escape(cell["note"])}</span>' if cell["note"] else ""
    return f'{now}{should}{note}'


def table(columns, rows, head_tips=False):
    """A table in a raised card that scrolls sideways when the page is narrow.

    columns: (heading, one plain line or "") pairs, the first over the names. rows: (name, [cell, ...]),
    each cell a ui.measures cell drawn by measure(). head_tips: each heading's line opens from it in the shared
    tooltip instead of standing under it; it may then be ui/tooltip.py glance's own arguments, for a card read at a glance.
    """
    from ui import tooltip

    def tip(title, line):   # a heading's tooltip: one plain line, or (lead, items, note) read at a glance
        return tooltip.tip(title, line) if isinstance(line, str) else tooltip.tip_html(escape(title), tooltip.glance(*line))

    head = "".join(f"<th>{tip(title, line) if head_tips and line else escape(title)}"
                   f"{f'<small>{escape(line)}</small>' if line and not head_tips else ''}</th>" for title, line in columns)
    titles = [title for title, _ in columns[1:]]
    body = "".join(f"<tr><th scope=\"row\">{escape(name)}</th>"
                   + "".join(f'<td>{measure(c, " · ".join([name, *titles[i:i + 1]]))}</td>' for i, c in enumerate(cells))
                   + "</tr>" for name, cells in rows)
    return f'<div class="tablewrap"><table class="grid"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


_SVG = re.compile(r"<svg\b([^>]*)>.*?</svg>", re.DOTALL)
_LABEL = re.compile(r'aria-label="([^"]*)"')


_HEX = re.compile(r"#[0-9a-fA-F]{6}\b")
_TEXT = re.compile(r"<(?:text|tspan)\b[^>]*>")   # an element that draws words


def picture(html):
    """Turn each inline <svg> in a figure's HTML into an <img> that carries it as a data URI.

    st.html drops svg elements, so a timeline would show as an empty box. The picture
    keeps its words as the image's alt text. An image cannot read the page's colour variables, so each picture is made
    twice, in the dark palette and with each of its colours swapped for the light theme's, and the page shows the one
    for its theme (--pic-dark and --pic-light, ui/theme.py; the rule in ui/theme.css).
    """
    from ui import palette

    # A status's mark and its words share one dark colour; in the light copy words take the deeper -ink value
    to_light = {dark.lower(): palette.THEMED_LIGHT[name] for name, dark in palette.THEMED_DARK.items()
                if not name.endswith("-ink") and name != "platform"}   # a picture sits on a card: platform takes surface
    words_light = {**to_light, **{palette.THEMED_DARK[name].lower(): palette.THEMED_LIGHT[name]
                                  for name in palette.THEMED_DARK if name.endswith("-ink")}}

    def image(svg, alt, look):
        encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
        return (f'<img class="pic-{look}" alt="{alt}" src="data:image/svg+xml;base64,{encoded}" '
                'style="width:100%;height:auto">')

    def as_image(found):
        svg = found.group(0)
        if "xmlns=" not in svg:
            svg = svg.replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"', 1)
        label = _LABEL.search(found.group(1))
        alt = label.group(1) if label else ""
        swap = lambda table: lambda hit: table.get(hit.group(0).lower(), hit.group(0))
        light = _TEXT.sub(lambda tag: _HEX.sub(swap(words_light), tag.group(0)), svg)   # words first
        light = _HEX.sub(swap(to_light), light)   # then marks: words already hold light colours, which no dark one shares
        return image(svg, alt, "dark") + image(light, "", "light")   # the light copy is silent: one picture is read

    return _SVG.sub(as_image, html)


def show(html):
    """Put an HTML string on the page. An empty one (a notice sent to the inbox) draws nothing."""
    import streamlit as st

    if html:
        st.html(html)
