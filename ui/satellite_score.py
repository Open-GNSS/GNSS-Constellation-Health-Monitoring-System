"""A satellite's score: the lower of two, so one good answer never hides a bad one.

Orbit is the orbit score as measured. Dependability is 100 × (1 − chance × loss): chance is how likely it is to stop,
from its age against its design life (the risk engine's word, RISK_CHANCE), and loss is the share of the
constellation's service that stops with it (ui/coverage_loss.py, worked out once a day). An old satellite others cover
for keeps its score; an old one nobody covers for does not. One its operator marks not usable, or retired, scores 0, and
so does a silent one: a source says it is in use, but it sends no navigation message, so a receiver cannot use it. One
with no navigation message that no source says is in use has no data, and no score.
When chance or loss is not known, dependability has no data and the score is the orbit score: nothing is filled in.

The one place the two are put together: ui/system_summary.py reads it for the tiles, the plane strips and the counts.
"""
import math
from datetime import date, datetime, timedelta, timezone

import streamlit as st

from almanac import facts, risk
from almanac import snapshot as almanac_snapshot
from ui import almanac_status, nutshell_geometry, nutshell_settings as ns, systems
from ui.official_status_settings import OFFICIAL_STATUS_URLS
from ui.overview_settings import (AGE_PAST, AGE_THROUGH, LOSS_ALL, LOSS_NONE, LOSS_READ_EVERY_SECONDS, LOSS_SOME,
                                  LOSS_SOURCE_WORDS, MISSING_LOSS, MISSING_NOT_COUNTED, MISSING_NOT_READ,
                                  MISSING_RISK, MISSING_STATUS, OPERATOR_SOURCE_WORDS, OUT_OF_SERVICE_WHY,
                                  RISK_CHANCE, RISK_ENGINE_SOURCE, RULES_ALL, RULES_LINK)

ZERO_STATUS = ("not usable", "retired")


def _day(doc):
    """The day a coverage file says it is of, or None."""
    try:
        return date.fromisoformat(doc["day"])
    except (KeyError, TypeError, ValueError):
        return None


def _has_loss(doc):
    """A coverage file with its day and a share, 0 to 1, for the satellites it counted."""
    loss = doc.get("loss")
    shares = loss.get("by_satellite") if isinstance(loss, dict) else None
    return _day(doc) is not None and isinstance(shares, dict) and bool(shares) and \
        all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in shares.values())


@st.cache_data(ttl=LOSS_READ_EVERY_SECONDS, show_spinner=False)
def _loss(file, today):
    """published_loss's figures for a coverage file. Raises LookupError when there are none, so a failed read is asked
    again at the next page (st.cache_data keeps no exception)."""
    doc = nutshell_geometry.newest(file, today, _has_loss)
    day = _day(doc)
    if day is None or (today - day).days > ns.COVERAGE_KEPT_DAYS:
        raise LookupError(file)
    return {**doc["loss"], "made": str(doc.get("made", "")), "day": f"{day:%-d %b}", "file": nutshell_geometry.day_file(file, day)}


def published_loss(name):
    """The constellation's loss figures {"base", "by_satellite", "made", "day", "file"} from its newest coverage
    file, with that file's day, or None when it holds none."""
    try:
        return _loss(nutshell_geometry.file_name(name), datetime.now(timezone.utc).date())
    except LookupError:
        return None


def _lost(loss):
    """What stops with it, in words: "no other satellite can cover for it"."""
    if loss < 0.0005:   # 0.0 % at the one decimal the score shows
        return LOSS_NONE
    return LOSS_ALL if loss >= 0.9995 else LOSS_SOME.format(share=nutshell_geometry.pct(loss))


def _why(card, loss):
    """"Past its 10-year design life, and no other satellite can cover for it": its age, then what stops with it."""
    used, years = card["inputs"].get("used_fraction"), (card["inputs"].get("design_life") or {}).get("years")
    aged = RISK_CHANCE[card["word"]] > 0
    age = (AGE_PAST if used >= 1 else AGE_THROUGH).format(years=years, used=math.floor(100 * used))
    lost = _lost(loss)
    return f"{age}, {'and' if aged == (lost != LOSS_NONE) else 'but'} {lost}"


def _dependability(card, status, share, loss):
    """(dependability or None, its reason in one line, what has no data or "")."""
    if status == "unknown":
        return None, "", MISSING_STATUS
    if card["word"] == "No data":
        return None, "", next((f["says"] for f in card["findings"] if f["word"] == "No data"), MISSING_RISK)
    if card["word"] not in RISK_CHANCE or card["inputs"].get("used_fraction") is None:
        return None, "", MISSING_RISK
    if loss is None:
        return None, "", MISSING_LOSS
    if share is None:
        return None, "", MISSING_NOT_COUNTED
    return round(100 * (1 - RISK_CHANCE[card["word"]] * share), 1), _why(card, share), ""   # as the tile prints it


def readings(view_name, orbit_scores, reading, loss, unheard=None):
    """{satellite: {"score", "by" ("orbit", "dependability", "out of service", "silent" or "no data"), "orbit", "dependability" (None:
    no data), "why", "lost" (what stops with it, the why's second half; "" with no data), "missing" (what has no data),
    "sources": [(words, link or None)]}} for every satellite in
    orbit_scores ({name: its orbit score, None when not scored, and it then stays without a score}).
    loss: published_loss(). unheard: {satellite: ("silent" or "no data", why, sources)} for those with
    no navigation message: a silent one scores 0; one no source says is in use has no score."""
    snapshot = (reading or {}).get("snapshot")
    operating, identities = almanac_snapshot.current(snapshot, "operating_status"), almanac_status.svns(view_name, snapshot)
    out = {}
    for name, orbit in orbit_scores.items():
        orbit = None if orbit is None else round(orbit, 1)   # as every page prints it: 79.96 is 80.0, and counts as it
        read = {"score": orbit, "by": "orbit", "orbit": orbit, "dependability": None, "why": "", "lost": "",
                "missing": MISSING_NOT_READ, "sources": []}
        out[name] = read
        decision = operating.get(identities.get(name), {})
        status = decision.get("value", "unknown")
        if status not in ZERO_STATUS and name in (unheard or {}):
            by, why, sources = unheard[name]
            zero = by == "silent"
            read.update(by=by, score=0.0 if zero and orbit is not None else None, dependability=0.0 if zero else None,
                        missing="", why=why, sources=sources)
            continue
        if snapshot is None:
            continue
        if status in ZERO_STATUS:
            # the operator's page only when the word came from it: a broadcast flag's source is named, not linked to it
            page = (OFFICIAL_STATUS_URLS.get(systems.system_of(view_name))
                    if decision.get("rule") == "rule_2_operator_status"
                    else (facts.card_notice(decision.get("evidence")) or {}).get("address"))
            read.update(by="out of service", score=None if orbit is None else 0.0, dependability=0.0, missing="",
                        why=OUT_OF_SERVICE_WHY.format(status=status),
                        sources=[(str(decision.get("source") or OPERATOR_SOURCE_WORDS), page)])
            continue
        card = risk.card(snapshot, identities.get(name))
        share = (loss or {}).get("by_satellite", {}).get(name)
        depends, read["why"], read["missing"] = _dependability(card, status, share, loss)
        rule = (card.get("findings") or [{}])[0].get("rule") or RULES_ALL   # the rule that set its risk word
        read["sources"] = [(RISK_ENGINE_SOURCE[0], RULES_LINK.format(rule=rule.lower()))]
        if depends is None:
            continue
        read["dependability"], read["lost"] = depends, _lost(share)
        read["sources"].append((LOSS_SOURCE_WORDS.format(day=loss["day"]), ns.COVERAGE_URL.format(file=loss.get("file", ""))))
        if orbit is not None and depends < orbit:   # two that read the same are the orbit's
            read.update(score=depends, by="dependability")
    return out


def in_table(health, readings):
    """The health table with each satellite's score in place of its orbit score, for the 3D view's cards."""
    return health.assign(**{"Overall Score": [readings[name]["score"] for name in health["Satellite"].astype(str)]})
