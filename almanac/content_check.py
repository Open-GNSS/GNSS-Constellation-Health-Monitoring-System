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
    # A satellite the registry no longer lists stays written (a stand-in, once the IGS file gives its number): not a fault.
    listed = [row for row in snapshot["satellites"] if row["svn"] in registry_svns]
    for scheme in ("prn", "norad", "cospar"):
        held = Counter(row[scheme] for row in listed if row.get(scheme))
        found += [f"{scheme.upper()} {value} is held by {n} satellites" for value, n in held.items() if n > 1]
    found += [f"{row['entity']} {row['kind']} {row['value']} has no source or no evidence" for row in snapshot["decisions"]
              if row["value"] != "unknown" and not (row.get("source") and row.get("evidence"))]
    found += [f"{svn} is in the registry and not in the record"
              for svn in sorted(set(registry_svns) - {row["svn"] for row in listed})]
    said = {(row["entity"], row["kind"]): row["value"] for row in facts.assertions({})}
    for kind in facts.FACTS:
        decided = {entity: row["value"] for entity, row in almanac_snapshot.current(snapshot, kind).items()
                   if row["value"] != "unknown"}
        approved = {entity: value for (entity, own), value in said.items() if own == kind}
        found += [f"{entity} {kind}: {decided.get(entity)!r} held, {approved.get(entity)!r} approved in the registry"
                  for entity in sorted(decided.keys() | approved.keys()) if decided.get(entity) != approved.get(entity)]
    return found
