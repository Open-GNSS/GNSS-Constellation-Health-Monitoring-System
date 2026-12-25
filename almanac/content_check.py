"""What must hold in the record after every update; the job fails, and its alert emails, when one does not."""
from collections import Counter

from almanac import facts, settings, snapshot as almanac_snapshot


def problems(snapshot, tracked, registry_svns):
    """[what is wrong] in a snapshot, against the satellites the dashboard follows and those the registry lists."""
    found = []
    times_decided = Counter((row["entity"], row["kind"]) for row in snapshot["decisions"])
    found += [f"{entity} has {n} current values of {kind}" for (entity, kind), n in times_decided.items() if n > 1]
    for kind in settings.RULE_TABLES:
        found += [f"{svn} has no {kind}" for svn in sorted(tracked) if not times_decided[svn, kind]]
    for scheme in ("prn", "norad", "cospar"):
        held = Counter(row[scheme] for row in snapshot["satellites"] if row.get(scheme))
        found += [f"{scheme.upper()} {value} is held by {n} satellites" for value, n in held.items() if n > 1]
    found += [f"{row['entity']} {row['kind']} {row['value']} has no source or no evidence" for row in snapshot["decisions"]
              if row["value"] != "unknown" and not (row.get("source") and row.get("evidence"))]
    written = Counter(row["svn"][0] for row in snapshot["satellites"])
    listed = Counter(svn[0] for svn in registry_svns)
    found += [f"{letter}: {written[letter]} satellites written, {listed[letter]} in the registry"
              for letter in sorted(written | listed) if written[letter] != listed[letter]]
    said = {(row["entity"], row["kind"]): row["value"] for row in facts.assertions({})}
    for kind in facts.FACTS:
        decided = {entity: row["value"] for entity, row in almanac_snapshot.current(snapshot, kind).items()
                   if row["value"] != "unknown"}
        approved = {entity: value for (entity, own), value in said.items() if own == kind}
        found += [f"{entity} {kind}: {decided.get(entity)!r} held, {approved.get(entity)!r} approved in the registry"
                  for entity in sorted(decided.keys() | approved.keys()) if decided.get(entity) != approved.get(entity)]
    return found
