"""The risk rules, on the Library: the chain, each level's rules with their ids, the words, a satellite's score with
one worked example, and where each input comes from. Built from the rules the code holds, so it cannot drift."""
import math
from html import escape

from almanac import risk, settings
from analysis import stop_chance
from evidence.registry_tables import registry_name
from ui import almanac_risk, almanac_status, calm, satellite_score, systems
from ui import risk_rules_settings as rs


def anchor(rule):
    return rs.ANCHOR.format(rule=rule.lower())


def link(rule=""):
    """Where a link to the rules goes: the Library, at this rule, or at the rules' top."""
    return rs.LINK.format(rule=rule.lower() or rs.ALL)


def jump(asked):
    """The anchor a ?rule= asks for: one rule's, "" for the rules' top, None when it names no rule."""
    if asked == rs.ALL:
        return ""
    known = {rule.lower() for rule in settings.RISK_FINDING_RULES}
    return anchor(asked) if isinstance(asked, str) and asked.lower() in known else None


def summary(reading):
    """"version 1, published 21 Dec · 13 rules": the section's line."""
    published = ((reading or {}).get("snapshot") or {}).get("published_at")
    when = almanac_risk._as_of_line(published).replace("as of", "published") if published else rs.NOT_PUBLISHED
    return rs.SUMMARY.format(version=rs.VERSION, when=when, count=len(settings.RISK_FINDING_RULES))


def _a(words, href):
    return (f'<a class="tt-src" href="{escape(href, quote=True)}" target="_blank" rel="noopener noreferrer">'
            f'{escape(words)}</a>')


def _chain():
    steps = "".join(f'<li><b>{escape(level)}</b><span>{escape(from_what)}</span></li>' for level, from_what in rs.CHAIN)
    return f'<ol class="risk-rules-chain" aria-label="Each level is decided from the one before it">{steps}</ol>'


def _words():
    shown = []
    for value in settings.RISK_SEVERITY:
        word = settings.RISK_WORDS[value]
        tone, filled, dashed = almanac_risk._tone(word)
        shown.append(calm.value(word, tone, filled=filled, dashed=dashed))
    return calm.section(rs.WORDS_TITLE, [calm.row("", '<span class="risk-rules-words">' + "".join(shown) + "</span>",
                                                  value_html=True)])


def _level(letter, title):
    rows = [f'<div class="risk-rules-rule" id="{anchor(rule)}">{calm.row(rule, sentence)}</div>'
            for rule, sentence in settings.RISK_FINDING_RULES.items() if rule.startswith(letter)]
    return calm.section(title, rows)


def _example(reading, loss):
    """Today's figures for the example satellite, worked through the score rule, from the same reading as its tile."""
    constellation, name = rs.EXAMPLE
    read = satellite_score.readings(constellation, {name: None}, reading, loss)[name]
    if read["dependability"] is None or not read["lost"]:
        return rs.EXAMPLE_MISSING.format(name=name)
    snapshot = reading["snapshot"]
    card = risk.card(snapshot, almanac_status.svns(constellation, snapshot)[name])
    return rs.EXAMPLE_SAYS.format(name=name, constellation=constellation, used=int(100 * card["inputs"]["used_fraction"]),
                                  years=card["inputs"]["design_life"]["years"], lost=read["lost"],
                                  chance=satellite_score.chance_of(constellation, card, snapshot), loss=round(loss["by_satellite"][name], 2), dependability=read["dependability"])


def _score(reading, loss):
    rows = [calm.row(label, said) for label, said in rs.SCORE_ROWS]
    rows.append(calm.row(rs.EXAMPLE_LABEL, _example(reading, loss)))
    return calm.section(rs.SCORE_TITLE, rows)


def _stops(snapshot):
    """A row for each constellation: how many of its satellites left service, and the probability of it in a year
    at the end of the design life; then how the rule did on past years."""
    rows = [calm.row(*rs.STOPS_MEANS)]
    today = satellite_score.as_of(snapshot or {})
    records = stop_chance.records(today)
    rows += [calm.row(rs.STOPS_NAMES.get(name, name),
                      rs.STOPS_SAYS.format(**own, chance=100 * (1 - math.exp(-own["rate"]))) + rs.STOPS_UNSURE.get(name, "")
                      if own else rs.STOPS_NONE)
             for name in systems.SYSTEMS for own in [records.get(registry_name(name))]]
    rows.append(calm.row(rs.TESTED_LABEL, rs.TESTED_SAYS.format(**stop_chance.tested(today))))
    return calm.section(rs.STOPS_TITLE, rows)


def _sources():
    return calm.section(rs.SOURCES_TITLE, [calm.row(label, " · ".join(_a(words, href) for words, href in links),
                                                    value_html=True) for label, links in rs.SOURCES])


def html(reading, loss):
    """The section's body. reading: almanac_snapshot.read_for_page(); loss: satellite_score.published_loss(), for the
    worked example."""
    sections = [_words(), *(_level(letter, title) for letter, title in rs.LEVELS), _score(reading, loss),
                _stops((reading or {}).get("snapshot")), _sources()]
    foot = f'<p class="risk-rules-foot small">{_a(*rs.DATA)} · {_a(*rs.CODE)}</p>'
    return f'<div class="risk-rules">{_chain()}{calm.list_html(sections)}{foot}</div>'
