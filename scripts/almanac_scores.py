"""Work out every satellite's and constellation's score with the pages' own code, and store those that changed.

    python scripts/almanac_scores.py --outbox DIR             # count, then write what changed
    python scripts/almanac_scores.py --outbox DIR --dry-run   # count, then say how the stored ones differ

A satellite is stored when anything its pages show of it changed; a constellation also when something it was made from
did, so its newest row says how new its inputs are. Every page shows these rows (ui/scores.py). The outbox lasts
one run: a score can always be worked out again, so one that was not sent is counted afresh by the next run.
"""
import argparse
import hashlib
import json
import logging
import sys
import time
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from almanac import client, decider, settings, snapshot as almanac_snapshot  # noqa: E402
from data import broadcast_live, last_good  # noqa: E402
from scripts import almanac_status as status_job  # noqa: E402
from ui import almanac_status, data, home_data, satellite_score, scores, stored_scores, system_summary, systems  # noqa: E402

WHOLE = ("name", "score", "health", "dependability", "usable", "healthy", "total", "silent", "unknown", "score_rule")
MADE = "made"          # when and by which code: never a reason to store a row again
INPUTS = "made_from"   # nor is this, for a satellite


def _plain(value):
    """The value as JSON gives it back, so a new row compares equal to a stored one."""
    return json.loads(json.dumps(value, default=lambda number: number.item()))   # numpy's numbers


def read_inputs():
    """Everything the scores are made from (ui.scores.INPUTS), asked for up to three times. Stops the job when something
    every constellation needs cannot be read: the last stored scores stay. A constellation without a file of its own is
    left out."""
    for wait in (0, 20, 60):
        if wait:
            time.sleep(wait)
            last_good.ask_again()
            broadcast_live.ask_again()
            almanac_snapshot.read(force=True)
        data.refresh(clicked=wait > 0)   # as a click does: after a failed look the orbits would wait a minute
        missing = {words for names in systems.SYSTEMS.values() for name in names for words in scores.missing(name)}
        if not missing:
            return
    if missing - scores.OWN_INPUTS:
        sys.exit(f"Not read: {' and '.join(sorted(missing))}. Nothing written.")


def count(system, snapshot, at, code):
    """{entity: (value, evidence)} of one constellation and its satellites. Raises when a part cannot be scored: a
    constellation is stored whole or not at all. The rows hold all that work_out() returns (ui/stored_scores.py reads them back), unless a satellite
    is so new that the Almanac has no number for it: its constellation's row then names one with no row of its own."""
    parts = [scores.work_out(part) for part in systems.SYSTEMS[system]]
    whole = system_summary.whole(system, parts)
    inputs = {part["name"]: stored_scores.made_from(part["name"], snapshot, data.orbit_gap()) for part in parts}
    held = {row["svn"] for row in snapshot["satellites"]}
    made = {"at": at, "code": code, "snapshot": snapshot["version"],
            "as_of": snapshot.get("as_of")}   # how old the status is that this was made from (ui/almanac_status.py _age_line)
    out = {}
    for part in parts:
        name, sats = part["name"], {sat["name"]: sat for sat in part["sats"]}
        svns, decided = almanac_status.svns(name, snapshot), stored_scores.decisions(name, snapshot)
        for satellite, read in part["readings"].items():
            svn = svns.get(satellite)
            if svn not in held:   # followed since today: the registry's next sync gives the Almanac its number
                print(f"::warning::{satellite} is not in the Almanac yet, so its score is not stored")
                continue
            out[svn] = (settings.SCORE_NO_DATA if read["score"] is None else f"{read['score']:.1f}", {
                "satellite": satellite, "constellation": system, "part": name, "reading": read,
                # None for one still settling: it has a reading and a status, and is not counted yet
                "sat": {key: value for key, value in sats[satellite].items() if key != "operating"} if satellite in sats else None,
                "operating": part["operating"].get(satellite),
                INPUTS: {"orbit": inputs[name]["orbits"].get(satellite), "decisions": decided.get(satellite),
                         "coverage": inputs[name]["coverage"]}, MADE: made})
    if (almanac_snapshot.read_for_page()["snapshot"] or {}).get("version") != snapshot["version"]:
        raise RuntimeError("the Almanac was read again while this was counted, so the score and what it says it was made from differ")
    letter = system_summary.SIGNAL_PREFIX[systems.SYSTEMS[system][0]]
    out[letter] = (settings.SCORE_NO_DATA if whole["score"] is None else str(whole["score"]), {
        **{key: whole[key] for key in WHOLE},
        "parts": {part["name"]: {**{key: value for key, value in part.items() if key not in stored_scores.IN_SATELLITES},
                                 "sats": [sat["name"] for sat in part["sats"]], "readings": list(part["readings"]),
                                 "next_step": home_data.next_step(part["name"])} for part in parts},   # as Home's card says it
        INPUTS: inputs, MADE: made})
    return {entity: (value, _plain(evidence)) for entity, (value, evidence) in out.items()}


def _says(value, evidence, constellation):
    """What must differ for a row to be stored again."""
    return value, {key: held for key, held in evidence.items() if key != MADE and (constellation or key != INPUTS)}


def changed(counted, stored):
    """The counted rows that say something else than the stored ones, or were stored by another rule version."""
    out = {}
    for entity, (value, evidence) in counted.items():
        before, whole = stored.get(entity), len(entity) == 1   # a constellation's id is its letter
        if (before is None or not before.get("evidence") or before["rule_version"] != satellite_score.RULE
                or _says(before["value"], json.loads(before["evidence"]), whole) != _says(value, evidence, whole)):
            out[entity] = (value, evidence)
    return out


def report(counted, stored):
    """One line per constellation: its score stored and now, how many satellites' scores moved, and what it was made
    from that is newer than what the stored one was: how often a page could not have used the stored one."""
    lines = []
    for letter in sorted(entity for entity in counted if len(entity) == 1):
        value, evidence = counted[letter]
        before = stored.get(letter)
        if before is None:
            lines.append(f"{evidence['name']}: {value}, not stored before")
            continue
        old = json.loads(before["evidence"])
        newer = sorted({key for name, held in evidence[INPUTS].items() for key in held
                        if ((old.get(INPUTS) or {}).get(name) or {}).get(key) != held[key]})
        moved = [f"{row['satellite']} {stored[svn]['value']} -> {now}" for svn, (now, row) in sorted(counted.items())
                 if row.get("constellation") == evidence["name"] and svn in stored and stored[svn]["value"] != now]
        lines.append(f"{evidence['name']}: {before['value']} -> {value}; satellites moved: {', '.join(moved) or 'none'}; "
                     f"newer inputs since {old[MADE]['at']}: {', '.join(newer) or 'none'}")
    return lines


def write(outbox, rows, stored, at, code):
    """Send the scores, then the decisions that make them current. Returns the last receipt."""
    assertions = [{"ref": f"{entity}/{settings.SCORE_KIND}", "entity": entity, "kind": settings.SCORE_KIND, "value": value,
                   "valid_from": at, "valid_to": None, "observed_at": at, "basis": "projected",
                   "method": settings.SCORE_METHOD, "source": settings.SCORE_SOURCE,
                   "evidence": json.dumps(evidence, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
                   "evidence_sha256": None} for entity, (value, evidence) in sorted(rows.items())]
    run = {"code_version": code, "started_at": at, "finished_at": at, "result": "ok"}
    digest = hashlib.sha256(client.serialise({"rows": assertions})).hexdigest()
    source = next(row for row in settings.SOURCES if row["id"] == settings.SCORE_SOURCE)
    receipt = client.send(Path(outbox) / "scores", {   # the source too: the Almanac skips one it already holds
        "idempotency_key": f"scores:{digest}", "identity": {"sources": [source]}, "assertions": assertions,
        "run": {"job": settings.SCORES_JOB, **run}}, client.token("registry"))
    context = {settings.SCORE_KIND: settings.SCORE_RULES, "sources": settings.SOURCES, "tracked": [], "observed_at": at,
               "rule_version": satellite_score.RULE}
    decisions = decider.decide([{**row, "id": receipt["assertions"][row["ref"]]} for row in assertions],
                               {settings.SCORE_KIND: stored}, context)
    return client.send(Path(outbox) / "decider", {
        "idempotency_key": f"decider:scores-run-{receipt['run_id']}", "decisions": decisions,
        "run": {"job": settings.DECIDER_JOB, **run}}, client.token("decider"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--outbox", type=Path, required=True, help="an empty folder for this run")
    parser.add_argument("--dry-run", action="store_true", help="write nothing: say how the stored scores differ")
    args = parser.parse_args(argv)
    if not args.dry_run:
        client.token("registry"), client.token("decider")   # fail before the counting, not after it
    read_inputs()
    reading = almanac_snapshot.read(force=True)
    if not reading["live"] or reading["snapshot"] is None:
        sys.exit(f"The Almanac could not be read, so nothing is stored: {reading['error']}")
    snapshot, at, code = reading["snapshot"], status_job._now(), status_job._git("rev-parse", "HEAD")
    as_of = snapshot.get("as_of") or {}
    if (as_of.get("status") or "") > (as_of.get("decider") or "") and not args.dry_run:
        # Every page dates the operating status by the older of the two. The scores' decisions would move the second one
        # to now, and a status read but held back (almanac-status stops itself at many changes) would then look decided.
        return print(f"::warning::The status read at {as_of['status']} is not decided yet, so no score is stored")
    counted, failed = {}, []
    for system in systems.SYSTEMS:
        try:
            counted.update(count(system, snapshot, at, code))
        except Exception as error:   # the others are still stored, this one keeps its last, and the job fails at the end
            failed.append(f"{system}: {type(error).__name__}: {error}")
    stored = almanac_snapshot.current(snapshot, settings.SCORE_KIND)
    print("\n".join(report(counted, stored)))
    rows = changed(counted, stored)
    print(f"{len(rows)} of {len(counted)} scores to store")
    if rows and not args.dry_run:
        latest = almanac_snapshot.read(force=True)   # the counting takes minutes, and a status may have been read since
        if not latest["live"]:
            failed.append("nothing is stored, as the Almanac could not be read again")
        elif almanac_snapshot.besides_scores(latest["snapshot"]) != almanac_snapshot.besides_scores(snapshot):
            print("::warning::The Almanac changed during the count, so nothing is stored. The job that changed it starts the next count")
        else:
            print(json.dumps(write(args.outbox, rows, stored, at, code)["snapshot"]))
    if failed:
        sys.exit("Not done: " + "; ".join(failed))


if __name__ == "__main__":
    warnings.filterwarnings("ignore")      # Streamlit warns that it runs without a page; the counting does not need one
    logging.disable(logging.WARNING)
    settings.READ_EVERY_SECONDS = 3600   # longer than a run: every constellation is counted from the one snapshot read
    main()
