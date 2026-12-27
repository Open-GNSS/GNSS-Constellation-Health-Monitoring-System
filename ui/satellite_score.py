"""A satellite's score: its health × its dependability / 100, for every satellite.

Health is today's orbit score as measured. Dependability is 100 × (1 − chance × loss): chance is how likely it is to
leave service within the next 12 months, from its own constellation's record of satellites that did and its age against its
design life (analysis/stop_chance.py), and loss is the share of the constellation's position accuracy that goes with it
(ui/coverage_loss.py, worked out once a day). One its operator marks not usable or retired has a
dependability of 0, as nobody can count on it, so it scores 0. The score says how much working service can be counted on:
health is how much works now, dependability how much of that we can expect to keep, so it is a share of a share. An
average would give a dead satellite that is brand new 50.

Its status is said beside the number. Silent (a source says it is in use, but it sends no navigation message) never
changes it: its two parts are worked out as a working one's. Whatever its number, a silent satellite is never drawn as
healthy and never counts as healthy or in use. One with no navigation message that no source says is in use has no data,
and no score.
A part with no data is left out and named, never filled in: with no dependability the score is health alone. With no
health (set aside, or not scored yet) there is no score: how long a satellite may last does not say that it works.

The one place the two are put together: ui/system_summary.py reads it for the tiles, the plane strips and the counts.
"""
import math
from datetime import date, datetime, timedelta, timezone

import streamlit as st

from almanac import facts, risk
from almanac import snapshot as almanac_snapshot
from analysis import stop_chance
from evidence.registry_tables import registry_name
from ui import almanac_status, coverage_loss, nutshell_geometry, nutshell_settings as ns, systems
from ui.official_status_settings import OFFICIAL_STATUS_URLS
from ui.overview_settings import (AGE_PAST, AGE_THROUGH, CHANCE_CLAUSE, CHANCE_LEAST, LOSS_ALL, LOSS_NONE, LOSS_READ_EVERY_SECONDS, LOSS_SOME,
                                  LOSS_SOURCE_WORDS, MISSING_LOSS, MISSING_NOT_COUNTED, MISSING_NOT_READ,
                                  MISSING_RISK, OPERATOR_SOURCE_WORDS, MARKED_SAYS, MARKED_WHY,
                                  RISK_ENGINE_SOURCE, STOPS_SOURCE)

RULE = "health-x-dependability-3"   # the rule a score was made by: a new name whenever the rule changes, so a score stored
                                    # under an older one is never read as this one's (ui/system_summary.py "score_rule")
MARKED = ("not usable", "retired")   # the statuses an operator's mark gives: a dependability of 0


def _day(doc):
    """The day a coverage file says it is of, or None."""
    try:
        return date.fromisoformat(doc["day"])
    except (KeyError, TypeError, ValueError):
        return None


def _has_loss(doc):
    """A coverage file with its day and a share, 0 to 1, for the satellites it counted, and for any silent ones it gives."""
    loss = doc.get(coverage_loss.KEY)
    shares = loss.get("by_satellite") if isinstance(loss, dict) else None
    silent = loss.get("silent", {}) if shares else None
    return _day(doc) is not None and isinstance(shares, dict) and bool(shares) and isinstance(silent, dict) and \
        all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in [*shares.values(), *silent.values()])


@st.cache_data(ttl=LOSS_READ_EVERY_SECONDS, show_spinner=False)
def _loss(file, today):
    """published_loss's figures for a coverage file. Raises LookupError when there are none, so a failed read is asked
    again at the next page (st.cache_data keeps no exception)."""
    doc = nutshell_geometry.newest(file, today, _has_loss)
    day = _day(doc)
    if day is None or (today - day).days > ns.COVERAGE_KEPT_DAYS:
        raise LookupError(file)
    loss = doc[coverage_loss.KEY]   # one satellite is in one of the two: in use, or silent
    return {**loss, "by_satellite": {**loss.get("silent", {}), **loss["by_satellite"]}, "made": str(doc.get("made", "")), "day": f"{day:%-d %b}", "file": nutshell_geometry.day_file(file, day)}


def published_loss(name):
    """The constellation's loss figures {"base", "by_satellite" (its silent satellites' among them), "made", "day",
    "file"} from its newest coverage file, with that file's day, or None when it holds none."""
    try:
        return _loss(nutshell_geometry.file_name(name), datetime.now(timezone.utc).date())
    except LookupError:
        return None


def _lost(loss):
    """What goes with it, in words: "no other satellite can cover for it"."""
    if loss < 0.0005:   # 0.0 % at the one decimal the score shows
        return LOSS_NONE
    return LOSS_ALL if loss >= 0.9995 else LOSS_SOME.format(share=nutshell_geometry.pct(loss))


def _likely(chance, loss):
    """The two figures its dependability is made of: "20.4% likely to leave service within 12 months, and no other satellite can
    cover for it"."""
    lost = _lost(loss)
    likely = f"{100 * chance:.1f}%" if chance >= 0.0005 else CHANCE_LEAST
    return f"{CHANCE_CLAUSE.format(chance=likely)}, {'but' if lost == LOSS_NONE else 'and'} {lost}"


def _why(card, chance, loss):
    """"Past its 10-year design life, 20.4% likely to leave service within 12 months, and no other satellite can cover for it": its
    age and its chance, then what goes with it."""
    used, years = card["inputs"].get("used_fraction"), (card["inputs"].get("design_life") or {}).get("years")
    age = (AGE_PAST if used >= 1 else AGE_THROUGH).format(years=years, used=math.floor(100 * used))
    return f"{age}, {_likely(chance, loss)}"


def _age_finding(card):
    """What the risk engine found of its age: S1 and S2 are about its status, which is no part of its chance."""
    return next((f for f in card["findings"] if f["rule"] not in ("S1", "S2")), {})


def as_of(snapshot):
    """The day a snapshot was published: the ages in it are of that day, so the record of stops is read up to it too."""
    published = snapshot.get("published_at")
    return date.fromisoformat(published[:10]) if published else datetime.now(timezone.utc).date()


def chance_of(view_name, card, snapshot):
    """0 to 1: that it stops within the 12 months after the snapshot, or None when its age is not known."""
    used, years = card["inputs"].get("used_fraction"), (card["inputs"].get("design_life") or {}).get("years")
    if used is None or not years:
        return None
    return stop_chance.chance(registry_name(view_name), used, years, as_of(snapshot))


def _dependability(card, chance, share, loss):
    """(dependability, not rounded, or None, its reason in one line, what has no data or "")."""
    if chance is None:
        return None, "", _age_finding(card).get("says") or MISSING_RISK
    if loss is None:
        return None, "", MISSING_LOSS
    if share is None:
        return None, "", MISSING_NOT_COUNTED
    return 100 * (1 - chance * share), _why(card, chance, share), ""


def readings(view_name, health_scores, reading, loss, unheard=None):
    """{satellite: {"score" (None: no data), "health" and "dependability" (its two parts, each None: no data), "why" (its
    dependability's reason), "lost" (what goes with it) and "likely" (its chance, then what goes with it: the why after its age), each "" with no data, "missing" (why
    dependability has no data), "sources": [(words, link or None)], and beside the number "status" ("", "silent",
    "not usable", "retired" or "no data"), "says" (that status in one line) and "status_sources"}} for every satellite
    in health_scores ({name: its orbit score, None when not scored, and it then stays without a score}).
    loss: published_loss(). unheard: {satellite: ("silent" or "no data", why, sources)} for those with
    no navigation message."""
    snapshot = (reading or {}).get("snapshot")
    operating, identities = almanac_snapshot.current(snapshot, "operating_status"), almanac_status.svns(view_name, snapshot)
    out = {}
    for name, health in health_scores.items():
        health = None if health is None else round(health, 1)   # as every page prints it: 79.96 is 80.0, and counts as it
        read = {"score": health, "health": health, "dependability": None, "why": "", "lost": "", "likely": "",
                "missing": MISSING_NOT_READ, "sources": [], "status": "", "says": "", "status_sources": []}
        out[name] = read
        decision = operating.get(identities.get(name), {})
        if (marked := decision.get("value")) in MARKED:
            # the operator's page only when the word came from it: a broadcast flag's source is named, not linked to it
            page = (OFFICIAL_STATUS_URLS.get(systems.system_of(view_name))
                    if decision.get("rule") == "rule_2_operator_status"
                    else (facts.card_notice(decision.get("evidence")) or {}).get("address"))
            read.update(status=marked, says=MARKED_SAYS.format(status=marked),
                        status_sources=[(str(decision.get("source") or OPERATOR_SOURCE_WORDS), page)])
            read.update(score=None if health is None else 0.0, dependability=0.0, why=MARKED_WHY.format(status=marked),
                        missing="", sources=read["status_sources"])
            continue
        elif name in (unheard or {}):
            read["status"], read["says"], read["status_sources"] = unheard[name]
        if read["status"] == "no data":
            read.update(score=None, missing="")
            continue
        if snapshot is None:
            continue
        card = risk.card(snapshot, identities.get(name))
        share = (loss or {}).get("by_satellite", {}).get(name)
        chance = chance_of(view_name, card, snapshot)
        depends, read["why"], read["missing"] = _dependability(card, chance, share, loss)
        read["sources"] = [RISK_ENGINE_SOURCE]
        if depends is None:
            continue
        read.update(dependability=depends, lost=_lost(share), likely=_likely(chance, share))
        read["sources"].append(STOPS_SOURCE)
        read["sources"].append((LOSS_SOURCE_WORDS.format(day=loss["day"]), ns.COVERAGE_URL.format(file=loss.get("file", ""))))
        if health is not None:   # the parts as printed, so the multiplication on the page comes out
            read["score"] = round(health * round(depends, 1) / 100, 1)
    return out


def in_table(health, readings):
    """The health table with each satellite's score in place of its orbit score, and its status, for the 3D view's cards."""
    reads = [readings.get(name) or {} for name in health["Satellite"].astype(str)]   # none: followed since the scores were stored
    return health.assign(**{"Overall Score": [read.get("score") for read in reads], "Status": [read.get("status", "no data") for read in reads]})
