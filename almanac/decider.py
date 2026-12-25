"""Deterministic decisions over one engine batch, retaining every input's role."""

import re
from datetime import datetime, timedelta

from almanac import settings

_TIME = "%Y-%m-%dT%H:%M:%SZ"

_NOTICE = re.compile(r"\b(?:nanu|nagu)=(\d{7})\b")


def _notice(evidence):
    """What the operator published that an assertion rests on: its notice's number (GPS NANU, Galileo NAGU), or the whole
    row of its own list a person approved in registry/; None for any other evidence."""
    if '"file": "registry/' in (evidence or ""):
        return evidence
    found = _NOTICE.search(evidence or "")
    return found.group(1) if found else None


def decide(assertions_with_ids, current, rule_tables):
    """Return decisions. current is {kind: snapshot.current(snapshot, kind)}; a status also carries "since", the start
    of its unbroken run of the same value (scripts/almanac_status.py starts()), which a decision keeps.

    rule_tables contains each kind's ordered (id, words) table, plus tracked (SVNs),
    observed_at (newest input observation, including empty sources), sources and max_age_hours
    ({source: hours}: a reading older than that at observed_at no longer decides).
    Keeping this context with the outbox preserves source-free satellites on replay.
    """
    origins = {row["id"]: row["origin"] for row in rule_tables["sources"]}
    grouped = {}
    for row in assertions_with_ids:
        grouped.setdefault((row["entity"], row["kind"]), []).append(row)
    newest = max([rule_tables["observed_at"], *(row["observed_at"] for row in assertions_with_ids)])
    oldest = {source: (datetime.strptime(newest, _TIME) - timedelta(hours=hours)).strftime(_TIME)
              for source, hours in rule_tables.get("max_age_hours", {}).items()}
    out = []
    for kind in (*settings.RULE_TABLES, *settings.FACT_RULES, settings.RISK_KIND, settings.SCORE_KIND):
        if kind not in rule_tables:
            continue
        entities = set(rule_tables["tracked"])
        if kind in (settings.RISK_KIND, settings.SCORE_KIND):
            entities.update(entity for entity, own_kind in grouped if own_kind == kind)
        if kind in settings.FACT_RULES:   # those a source speaks of, and those it did: a row taken out becomes unknown
            entities = {entity for entity, own_kind in grouped if own_kind == kind} | set(current.get(kind, {}))
        for svn in sorted(entities):
            rules = rule_tables[kind]
            ranked = {source: (rank, rule, words) for rank, (rule, source, words) in enumerate(rules) if source}
            own = grouped.get((svn, kind), [])
            # ISO UTC times sort chronologically. Stable sorts make time descending and ID ascending.
            ordered = sorted(own, key=lambda row: row["id"])
            ordered.sort(key=lambda row: row["observed_at"], reverse=True)
            ordered.sort(key=lambda row: ranked[row["source"]][0])
            too_old = [row for row in ordered if row["observed_at"] < oldest.get(row["source"], "")]
            ordered = [row for row in ordered if row not in too_old]
            inputs = []
            if ordered:
                winner = ordered[0]
                _, rule, words = ranked[winner["source"]]
                value, valid_from = winner["value"], winner["valid_from"]
                for row in ordered:
                    if row is winner:
                        # The write API forbids a winner for unknown, even a person's explicit unknown.
                        role, why = ("beat" if value == "unknown" else "won"), words
                    elif origins[row["source"]] == origins[winner["source"]]:
                        if ranked[row["source"]][0] > ranked[winner["source"]][0]:
                            role, why = "beat", f"Outranked by {rule}: {words}."
                        else:
                            role, why = "beat", "Same source origin; lower rule rank, older observation or higher assertion ID."
                    elif row["value"] == value:
                        role, why = "confirms", "A different source origin gives the same value."
                    else:
                        role, why = "contradicts", "A different source origin gives a different value."
                    inputs.append({"assertion": row["id"], "role": role, "why": why})
            else:
                value, valid_from, rule = "unknown", newest, rules[-1][0]   # the table's own "nothing decides"
            inputs += [{"assertion": row["id"], "role": "beat", "why": f"Observed {row['observed_at']}, more than "
                        f"{rule_tables['max_age_hours'][row['source']]} hours before this run: too old to decide."}
                       for row in too_old]
            previous = current.get(kind, {}).get(svn)
            version = rule_tables.get("rule_version", settings.RULE_VERSION)
            since = previous.get("since") if previous and previous["value"] == value else None
            listed = rule == settings.OPERATOR_LIST_RULE
            if since:   # the same word, unbroken: a new rule, notice or message never moves its start later
                valid_from = since if listed else min(valid_from, since)
            elif listed and previous and previous["value"] != "unknown":   # it had another status after the list was written
                valid_from = newest
            if previous and (previous["value"], previous["rule"], previous.get("rule_version")) == (value, rule, version):
                # a source that now dates the same value earlier (a notice read later) renews it; a later date never does
                earlier = bool(ordered or since) and bool(previous.get("valid_from")) and valid_from < previous["valid_from"]
                evidence = ordered[0].get("evidence") if ordered else None
                # a newer operator notice saying the same word renews it too, so the card and trace quote that notice
                # (only against evidence we hold: a decision read without it is never renewed on this ground)
                same_notice = previous.get("evidence") is None or _notice(previous["evidence"]) == _notice(evidence)
                if not earlier and same_notice and (kind in settings.RULE_TABLES or previous.get("evidence") == evidence):
                    continue   # risk panels, registry facts and scores also renew when only their evidence changes
            out.append({"ref": f"{svn}/{kind}", "entity": svn, "kind": kind, "value": value,
                        "valid_from": valid_from, "rule": rule, "rule_version": version,
                        "supersedes": previous["id"] if previous else None, "inputs": inputs})
    return out
