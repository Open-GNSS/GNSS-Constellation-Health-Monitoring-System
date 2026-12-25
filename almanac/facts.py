"""Facts a person approves in registry/: the rows the Almanac is told, and the one way pages and jobs read them back."""
import json
import logging
import re
from datetime import datetime
from typing import NamedTuple

from almanac import settings, snapshot as almanac_snapshot
from evidence.registry_settings import REGISTRY_DECLARED_USE_FILE
from evidence.registry_tables import read_table

LOG = logging.getLogger(__name__)


class Fact(NamedTuple):
    file: str       # the registry table a person approves
    constant: str   # its name in evidence/registry_settings.py: nothing else may read it (tests/test_almanac_facts.py)
    source: str
    value: str      # the column the fact's value is in


FACTS = {settings.DECLARED_USE_KIND: Fact(REGISTRY_DECLARED_USE_FILE, "REGISTRY_DECLARED_USE_FILE",
                                          settings.ISRO_SOURCE, "what")}


def assertions(observed_at):
    """What the registry says now; observed_at is {kind: when its table last changed}."""
    return [{"ref": f"{row['svn']}/{kind}/{fact.source}", "entity": row["svn"], "kind": kind, "value": row[fact.value],
             "valid_from": datetime.strptime(row["when"], "%d %b %Y").strftime("%Y-%m-%dT%H:%M:%SZ"), "valid_to": None,
             "observed_at": observed_at.get(kind), "basis": "reported", "method": None, "source": fact.source,
             "evidence": json.dumps({"file": f"registry/{fact.file}", **row}, sort_keys=True, ensure_ascii=False),
             "evidence_sha256": None}
            for kind, fact in FACTS.items() for row in read_table(fact.file)]


def held(kind, snapshot):
    """{entity: the approved row behind the value the Almanac holds}. An entity it has never decided (no snapshot, a kind
    not yet written, a satellite approved since the last write) reads from the checkout: a page never loses a fact because
    the Almanac is down or a few minutes behind. A fact it decided unknown stays unknown."""
    decided = almanac_snapshot.current(snapshot, kind)
    try:
        read = {entity: json.loads(row["evidence"]) for entity, row in decided.items() if row["value"] != "unknown"}
    except (KeyError, TypeError, ValueError) as error:
        LOG.warning("almanac fact %s: evidence not readable, the registry's rows stand in: %s", kind, error)
        decided, read = {}, {}
    try:
        approved = [row for row in assertions({}) if row["kind"] == kind]
    except (OSError, KeyError, ValueError) as error:   # a table that cannot be read costs only what the Almanac does not hold
        if not decided:
            raise
        LOG.warning("almanac fact %s: the registry's rows not readable: %s", kind, error)
        approved = []
    return {**{row["entity"]: json.loads(row["evidence"]) for row in approved if row["entity"] not in decided}, **read}


def card_notice(evidence):
    """The card's operator notice when ISRO's list decided a satellite's status, else None: ISRO's own words, with the
    list's date and address. "face" is the whole sentence for the card."""
    try:
        row = json.loads(evidence or "")
        if row["file"] != f"registry/{REGISTRY_DECLARED_USE_FILE}":
            return None
        said = re.sub(r"\bdecommission$", "decommissioned", row["what"].replace(" / ", ", ").lower())   # as ISRO wrote it: "to be decommission"
        return {"number": row["source_name"], "detail": said[:1].upper() + said[1:], "address": row["source_link"],
                "face": f"ISRO, {row['when']}: {said}"}
    except (KeyError, TypeError, ValueError):
        return None
