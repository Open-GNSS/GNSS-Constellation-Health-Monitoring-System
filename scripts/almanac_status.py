"""Build durable status assertions, then send them and their receipt-linked decisions."""

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from almanac import client, content_check, decider, facts, gsc, nanu, settings, snapshot, status  # noqa: E402
from analysis import commissioning  # noqa: E402
from analysis.drift_analysis import calculate_longitudinal_drift  # noqa: E402
from data.orbit_history import get_data_file_path  # noqa: E402
from evidence.registry_settings import (  # noqa: E402
    REGISTRY_CATALOGUE_FILE, REGISTRY_CATALOGUE_COLUMNS, REGISTRY_CONSTELLATIONS_FILE,
    REGISTRY_DASHBOARD_SATELLITES_FILE, REGISTRY_DASHBOARD_SATELLITE_COLUMNS,
    REGISTRY_LEFT_OUT_FILE, REGISTRY_LEFT_OUT_COLUMNS,
    REGISTRY_SATELLITES_FILE, REGISTRY_SATELLITE_COLUMNS, REGISTRY_SIGHTINGS_FILE,
)
from evidence.registry_tables import read_table  # noqa: E402
from data import broadcast_live  # noqa: E402
from ui.data import with_broadcast  # noqa: E402

# The daily RINEX job's file as its branch holds it: this job keeps the very bytes it decided from.
ORBIT_GAP_URL = ("https://raw.githubusercontent.com/Open-GNSS/GNSS-Constellation-Health-Monitoring-System/"
                 "orbit-checks/orbit_gap.json")


class SourceReadError(RuntimeError):
    """A named source failed; no batch may be built from a partial set of inputs."""

    def __init__(self, source, detail):
        self.source = source
        super().__init__(f"{source} unreadable: {detail}")


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def _json_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


_READER_HEADERS = {"User-Agent": "OpenGNSS status reader"}


def read_gsc(*, get=requests.get, directory=None):
    """GSC constellation page and active NAGU texts, or the same from a local folder."""
    label = "gsc-europa.eu constellation status"
    try:
        if directory is not None:
            page = Path(directory) / "constellation-information.html"
            raw = page.read_bytes()
            read_at = status.utc(datetime.fromtimestamp(page.stat().st_mtime, timezone.utc))

            def text_bytes(number):
                return (Path(directory) / f"nagu-{number}.txt").read_bytes()
        else:
            reply = get(settings.GSC_STATUS_URL, timeout=settings.GSC_TIMEOUT_SECONDS, headers=_READER_HEADERS)
            reply.raise_for_status()
            raw = reply.content
            read_at = _now()

            def text_bytes(number):
                url = settings.GSC_NAGU_TEXT_URL.format(number=number)
                got = get(url, timeout=settings.GSC_TIMEOUT_SECONDS, headers=_READER_HEADERS)
                got.raise_for_status()
                return got.content
        rows = gsc.parse_table(raw)
        digest = hashlib.sha256(raw).hexdigest()
        for row in rows:
            if not row["nagu"]:
                row["start"] = None
                continue
            row["start"] = gsc.notice_start(text_bytes(row["nagu"]), row["nagu"], row["name"])
        return {"rows": rows, "read_at": read_at, "sha256": digest}
    except (requests.RequestException, OSError, ValueError, TypeError) as error:
        raise SourceReadError(label, str(error)) from error


def read_nanu(*, get=requests.get, directory=None, now=_now):
    """NAVCEN's GPS operational advisory, the newest NANU and each NANU in force, or the same from a local folder
    (current_opsadvisory.oa1, current_nanu.nnu, <number>.nnu). An advisory older than NANU_STALE_DAYS states nothing:
    the broadcast flag then decides, and stderr says so."""
    label = "navcen.uscg.gov GPS operational advisory"
    try:
        if directory is not None:
            folder = Path(directory)
            advisory_file = folder / "current_opsadvisory.oa1"
            read_at = status.utc(datetime.fromtimestamp(advisory_file.stat().st_mtime, timezone.utc))

            def fetch(url):
                if url == settings.NANU_ADVISORY_URL:
                    return advisory_file.read_bytes()
                if url == settings.NANU_CURRENT_URL:
                    return (folder / "current_nanu.nnu").read_bytes()
                return (folder / url.rsplit("/", 1)[-1]).read_bytes()
        else:
            read_at = now()

            def fetch(url):
                reply = get(url, timeout=settings.NANU_TIMEOUT_SECONDS, headers=_READER_HEADERS)
                reply.raise_for_status()
                return reply.content
        advisory = nanu.parse_advisory(fetch(settings.NANU_ADVISORY_URL))
        if nanu.stale(advisory, read_at):
            print(f"{label} OA {advisory['number']} of {advisory['date']} is stale at {read_at}: "
                  "GPS NANUs state nothing this run", file=sys.stderr)
            return {"read_at": read_at, "advisory": advisory, "rows": []}
        current = nanu.parse_nanu(fetch(settings.NANU_CURRENT_URL))
        notices = {line["number"]: nanu.parse_nanu(fetch(nanu.page(line["number"])), line["number"])
                   for line in advisory["nanus"]}
        return {"read_at": read_at, "advisory": advisory,
                "rows": nanu.statuses(advisory, notices, current, read_at)}
    except (requests.RequestException, OSError, ValueError, TypeError) as error:
        raise SourceReadError(label, str(error)) from error


def _orbit_gap(where):
    """orbit_gap.json from a file (the workflow takes it from the orbit-checks branch, so never a cached copy), or
    from a URL for a trial run by hand."""
    try:
        if isinstance(where, Path):
            raw = where.read_bytes()
        else:
            reply = requests.get(where, timeout=12)
            reply.raise_for_status()
            raw = reply.content
        payload = json.loads(raw)
        if not isinstance(payload, dict) or not isinstance(payload.get("satellites"), list):
            raise ValueError("expected a JSON object with satellites rows")
        status.utc(payload["day"], day=True)
        for row in payload["satellites"]:
            if not isinstance(row, dict) or not isinstance(row.get("satellite"), str):
                raise ValueError("invalid satellite row")
            health = row.get("health")
            if health is not None and (isinstance(health, bool) or not isinstance(health, (int, float))
                                       or not math.isfinite(health)):
                raise ValueError(f"invalid health flag for {row['satellite']}")
        return raw, status.utc(payload["day"], day=True)
    except (requests.RequestException, OSError, ValueError, TypeError, KeyError) as error:
        raise SourceReadError("orbit_gap.json", str(error)) from error


def _registry(name, columns):
    try:
        rows = read_table(name)
        for row in rows:
            if None in row or any(not isinstance(row.get(column), str) for column in columns):
                raise ValueError("missing or malformed columns")
        return rows
    except (OSError, ValueError, csv.Error) as error:
        raise SourceReadError(f"registry/{name}", str(error)) from error


def _commissioning(dashboard, satellites):
    """Strictly read the draft's three history files; derive the drift stage() needs.

    load_orbit_history intentionally hides missing/unreadable files for the UI, so a
    writer reads its paths directly. An empty, well-formed history is valid silence.
    """
    stages, epochs = {}, []
    # From the SVN's letter (constellations.csv), so a satellite listed only in sightings.csv, a new one, counts too.
    letters = {row["svn_letter"]: row["constellation"] for row in read_table(REGISTRY_CONSTELLATIONS_FILE)}
    systems = {row["svn"]: letters.get(row["svn"][:1]) for row in dashboard}
    for registry_name, system in settings.HISTORY_SYSTEMS.items():
        path = get_data_file_path(system, "gp_history")
        source = str(path) if path else f"{system} orbit history (ORBIT_HISTORY_DIR)"
        try:
            if path is None:
                raise ValueError("ORBIT_HISTORY_DIR is not configured")
            payload = json.loads(path.read_bytes())
            if not isinstance(payload, dict) or not isinstance(payload.get("satellites"), dict):
                raise ValueError("expected a JSON object with a satellites mapping")
            rows_by_name = {}
            for name, records in payload["satellites"].items():
                if not isinstance(records, list):
                    raise ValueError(f"{name}: records are not a list")
                rows = []
                for record in records:
                    epoch = status.utc(record["EPOCH"])
                    eccentricity, motion = float(record["ECCENTRICITY"]), float(record["MEAN_MOTION"])
                    if not math.isfinite(eccentricity) or not math.isfinite(motion):
                        raise ValueError(f"{name}: non-finite orbital elements")
                    epochs.append(epoch)
                    rows.append({"satellite": name, "EPOCH": epoch, "ECCENTRICITY": eccentricity,
                                 "MEAN_MOTION": motion, "LonDrift_deg_per_day": calculate_longitudinal_drift(
                                     record.get("TLE_LINE1"), record.get("TLE_LINE2"))})
                rows_by_name[name] = rows
            # The dashboard's own test of "new and on its way" and "parked under SETTLING_DAYS", judged at the newest
            # record in this history (never the clock, so a rerun over the same files builds the same batch).
            # commissioning.stage() alone is not that test: it only sorts satellites already picked by these two, and
            # given a satellite parked for years it answers "newly parked".
            frame = pd.DataFrame([record for records in rows_by_name.values() for record in records])
            if frame.empty:
                continue
            frame["EPOCH"] = pd.to_datetime(frame["EPOCH"]).dt.tz_localize(None)
            newest = frame["EPOCH"].max().tz_localize("UTC")
            moving = commissioning.moving_to_slot(frame, newest)
            parked = commissioning.settling_in(frame, newest)
            for row in dashboard:
                name = row["dashboard_name"]
                records = rows_by_name.get(name, [])
                if systems.get(row["svn"]) != registry_name or not records:
                    continue
                stage = commissioning.ON_ITS_WAY if name in moving else commissioning.NEWLY_PARKED if name in parked else None
                if stage:
                    stages[name] = {"stage": stage, "observed_at": max(record["EPOCH"] for record in records)}
        except (OSError, ValueError, TypeError, KeyError, OverflowError) as error:
            raise SourceReadError(source, str(error)) from error
    return stages, epochs


def read_broadcast(raw):
    """orbit_gap.json with each satellite's newest broadcast health from BKG's live files. A satellite they do not give
    keeps the daily file's; stderr says when they give none, and each assertion names the file it came from."""
    now = datetime.now(timezone.utc)
    live, _ = broadcast_live.read(now, (broadcast_live.NOTHING, now))
    if not live["statuses"]:
        print("BKG's live navigation files could not be read: the IGS daily file stands in", file=sys.stderr)
    return with_broadcast(json.loads(raw), live)


def last_broadcast(outbox):
    """({svn: its broadcast assertions}, when it was built) for the newest batch the Almanac has accepted, else ({}, None)."""
    batches = client.sent(outbox)
    if not batches:
        return {}, None
    batch = max(batches, key=lambda pair: pair[1]["run_id"])[0]
    held = {}
    for row in batch["assertions"]:
        if row["source"] in (settings.BROADCAST_LIVE_SOURCE, settings.BROADCAST_SOURCE):
            held.setdefault(row["entity"], []).append(row)
    return held, batch["run"]["started_at"]


def read_inputs(orbit_gap_url, *, gsc_dir=None, gsc_get=requests.get, nanu_dir=None):
    # Read the broadcast first: an unreadable daily file must not start building assertions.
    raw, day = _orbit_gap(orbit_gap_url)
    gap = read_broadcast(raw)
    gsc_input = read_gsc(get=gsc_get, directory=gsc_dir)
    nanu_input = read_nanu(directory=nanu_dir)
    dashboard = _registry(REGISTRY_DASHBOARD_SATELLITES_FILE, REGISTRY_DASHBOARD_SATELLITE_COLUMNS)
    left_out = _registry(REGISTRY_LEFT_OUT_FILE, REGISTRY_LEFT_OUT_COLUMNS)
    # A satellite the IGS file does not list yet is in sightings.csv (same columns): it counts for every rule too.
    satellites = (_registry(REGISTRY_SATELLITES_FILE, REGISTRY_SATELLITE_COLUMNS)
                  + _registry(REGISTRY_SIGHTINGS_FILE, REGISTRY_SATELLITE_COLUMNS))
    catalogue = _registry(REGISTRY_CATALOGUE_FILE, REGISTRY_CATALOGUE_COLUMNS)
    stages, epochs = _commissioning(dashboard, satellites)
    registry_time = status.utc(_git("log", "-1", "--format=%cI", "--", "registry"))
    observed = max([registry_time, day, gsc_input["read_at"], nanu_input["read_at"], *epochs])
    return {"dashboard_rows": dashboard, "left_out_rows": left_out, "satellites_rows": satellites,
            "catalogue_rows": catalogue, "commissioning": stages, "registry_commit_time": registry_time,
            "declared": [row for row in facts.assertions({settings.DECLARED_USE_KIND: registry_time})
                         if row["kind"] == settings.DECLARED_USE_KIND],
            "orbit_gap_bytes": raw, "gap": gap, "gsc": gsc_input, "nanu": nanu_input, "observed_at": observed}


def keep_context(outbox, name, context):
    """Keep what the decider needs beside the batch of this key: its rules, sources and whom they cover."""
    path, body = Path(outbox) / "contexts" / f"{name}.json", _json_bytes(context)
    if path.exists() and path.read_bytes() != body:
        raise RuntimeError("Same assertions have different decision context; the assertions-only key cannot identify both")
    path.parent.mkdir(parents=True, exist_ok=True)
    spare = path.with_suffix(".tmp")
    spare.write_bytes(body)
    spare.replace(path)


def build(outbox, orbit_gap_url=ORBIT_GAP_URL, *, gsc_dir=None, gsc_get=requests.get, nanu_dir=None):
    started = _now()
    inputs = read_inputs(orbit_gap_url, gsc_dir=gsc_dir, gsc_get=gsc_get, nanu_dir=nanu_dir)
    rows = status.assertions({**inputs, "last_broadcast": last_broadcast(outbox)})
    tracked = sorted(row["svn"] for row in inputs["dashboard_rows"])
    observed = inputs["observed_at"]   # the newest input, not the newest assertion: it dates "unknown" decisions
    # The key covers the decision context too (who is tracked, how new the inputs are): a new satellite with no
    # source yet changes the batch, so it gets its "unknown" decision instead of stopping the build.
    # ... and the rules (their order, words and version): a rule change is a new batch, decided by the new rules.
    rules = {**settings.RULE_TABLES, "sources": settings.SOURCES, "rule_version": settings.RULE_VERSION,
             "max_age_hours": settings.MAX_AGE_HOURS}
    # ... and the registry commit: a change reverted the same day is a new batch, never an earlier one already sent.
    registry = _git("log", "-1", "--format=%H", "--", "registry")
    digest = hashlib.sha256(_json_bytes({"assertions": rows, "tracked": tracked, "observed_at": observed,
                                         "rules": rules, "registry": registry})).hexdigest()
    batch = {"idempotency_key": f"status:{digest}", "assertions": rows,
             "run": {"job": settings.STATUS_JOB, "code_version": _git("rev-parse", "HEAD"),
                     "started_at": started, "finished_at": _now(), "result": "ok"}}
    # This is local replay context, never an extra field sent to the write API.
    context = {**rules, "tracked": sorted(row["svn"] for row in inputs["dashboard_rows"]),
               "observed_at": observed}
    keep_context(outbox, digest, context)
    already = client.held(outbox, batch["idempotency_key"])   # a rerun over the same inputs: already queued or sent
    return already or client.enqueue(outbox, batch)


def _decider_outbox(outbox):
    return Path(outbox).parent / "decider"


def send_status(outbox):
    """Send the status engine's outbox, oldest first."""
    return client.replay(outbox, client.token("status"))


def send_decider(outbox):
    """Send the decider's outbox: exact bytes that were pushed to the branch before any POST."""
    return client.replay(_decider_outbox(outbox), client.token("decider"))


def starts(decided):
    """{(entity, kind): (id, start)} over the decider's own sent batches: when the current operating status or lifecycle
    phase began, the earliest start in its unbroken run of the same value. A new rule, notice or message that says the
    same word is a new decision, never a new start."""
    held = {}
    for batch, receipt in sorted(decided, key=lambda pair: pair[1]["run_id"]):
        for row in batch["decisions"]:
            if row["kind"] not in settings.RULE_TABLES:
                continue
            key, start = (row["entity"], row["kind"]), row["valid_from"]
            before = held.get(key)
            if before and before["id"] == row["supersedes"] and before["value"] == row["value"]:
                start = min(start, before["start"])
            held[key] = {"id": receipt["decisions"][row["ref"]], "value": row["value"], "start": start}
    return {key: (row["id"], row["start"]) for key, row in held.items()}


def too_many(decisions, current):
    """The satellites whose operating status would change, when they are more than one run ever changes; else []."""
    held = current.get(settings.STATUS_KIND, {})
    changed = [f"{row['entity']} {held[row['entity']]['value']} -> {row['value']}" for row in decisions
               if row["kind"] == settings.STATUS_KIND and row["entity"] in held
               and held[row["entity"]]["value"] != row["value"]]
    return changed if len(changed) > settings.MAX_STATUS_CHANGES else []


def decide(outbox, session=None, *, engine="status", accept_many=False):
    """Queue (never send) one decision batch for the newest engine run not yet decided.

    Only the newest: an older undecided run is covered by it (the engine re-asserts everything every run), so stale
    evidence is never written as current. Nothing while a decision batch is still waiting to be sent: its supersedes
    would race this one. The decider reads the exact snapshot the newest receipt names (the immutable file, never
    the pointer or a memo), so it sees every write it depends on."""
    decider_outbox = _decider_outbox(outbox)
    if any((decider_outbox / settings.OUTBOX).glob("*.json")):
        raise RuntimeError("a decision batch is still waiting to be sent; send it before deciding again")
    decided = client.sent(decider_outbox)
    prefix = f"decider:{engine}-run-"
    decided_runs = [int(batch["idempotency_key"].rsplit("-", 1)[1]) for batch, _ in decided
                    if batch["idempotency_key"].startswith(prefix)]
    pending = [(batch, receipt) for batch, receipt in client.sent(outbox) if receipt["run_id"] > max(decided_runs, default=0)]
    if not pending:
        return None
    batch, receipt = max(pending, key=lambda pair: pair[1]["run_id"])
    key = f"{prefix}{receipt['run_id']}"
    if client.held(decider_outbox, key):
        return None
    newest = max([receipt["snapshot"], *(r["snapshot"] for _, r in decided)], key=lambda snap: snap["version"])
    snap = snapshot.fetch_exact(newest["version"], newest["sha256"], session=session)
    started = _now()
    context = json.loads((Path(outbox) / "contexts" / f"{batch['idempotency_key'].split(':', 1)[1]}.json").read_bytes())
    rows = [{**row, "id": receipt["assertions"][row["ref"]]} for row in batch["assertions"]]
    current = {kind: snapshot.current(snap, kind) for kind in (*settings.RULE_TABLES, *settings.FACT_RULES, settings.RISK_KIND)
               if kind in context}
    for (entity, kind), (number, start) in starts(decided).items():
        if current.get(kind, {}).get(entity, {}).get("id") == number:
            current[kind][entity] = {**current[kind][entity], "since": start}
    decisions = decider.decide(rows, current, context)
    if not accept_many and (changed := too_many(decisions, current)):
        raise RuntimeError(f"{len(changed)} operating statuses would change in one run, more than {settings.MAX_STATUS_CHANGES}: "
                           f"nothing is decided until a person runs this job with accept_many_changes. {'; '.join(changed)}")
    decision_batch = {"idempotency_key": key, "decisions": decisions,
                      "run": {"job": settings.DECIDER_JOB, "code_version": _git("rev-parse", "HEAD"),
                              "started_at": started, "finished_at": _now(), "result": "ok"}}
    return client.enqueue(decider_outbox, decision_batch)


def check(outbox, session=None):
    """[what is wrong] in the newest snapshot this job's receipts name (almanac/content_check.py). One with nothing
    wrong is saved beside the outboxes: the copy a page falls back on (almanac/snapshot.py)."""
    outboxes = Path(outbox).parent
    receipts = [receipt for name in ("registry", "status", "decider", "risk", "facts")
                for _, receipt in client.sent(outboxes / name)]
    newest = max((receipt["snapshot"] for receipt in receipts), key=lambda snap: snap["version"])
    snap = snapshot.fetch_exact(newest["version"], newest["sha256"], session=session)
    wrong = content_check.problems(snap, {row["svn"] for row in read_table(REGISTRY_DASHBOARD_SATELLITES_FILE)},
                                   {row["svn"] for name in (REGISTRY_SATELLITES_FILE, REGISTRY_SIGHTINGS_FILE)
                                    for row in read_table(name)})
    if not wrong:
        (outboxes.parent / settings.SNAPSHOT_COPY).write_bytes(client.serialise(snap))
    return wrong


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    # The workflow pushes the outbox branch between steps, so every batch is on the branch before it is sent.
    for command in ("build", "send-status", "decide", "send-decider", "check"):
        sub = commands.add_parser(command)
        sub.add_argument("--outbox", type=Path, required=True)
        if command == "build":
            source = sub.add_mutually_exclusive_group()
            source.add_argument("--orbit-gap-file", type=Path, help="orbit_gap.json as read from the orbit-checks branch")
            source.add_argument("--orbit-gap-url", default=ORBIT_GAP_URL)
            sub.add_argument("--gsc-dir", type=Path, help="constellation-information.html and nagu-<n>.txt for a trial run")
            sub.add_argument("--nanu-dir", type=Path,
                             help="current_opsadvisory.oa1, current_nanu.nnu and <number>.nnu for a trial run")
        if command == "decide":
            sub.add_argument("--accept-many", action="store_true", help="a person has looked: more changes than usual are right")
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            print(build(args.outbox, args.orbit_gap_file or args.orbit_gap_url, gsc_dir=args.gsc_dir,
                        nanu_dir=args.nanu_dir))
        elif args.command == "decide":
            print(decide(args.outbox, accept_many=args.accept_many) or "nothing to decide")
        elif args.command == "check":
            if wrong := check(args.outbox):
                raise RuntimeError("The record does not hold together: " + "; ".join(wrong))
            print("the record holds together")
        else:
            for receipt in (send_status if args.command == "send-status" else send_decider)(args.outbox):
                print(json.dumps(receipt, sort_keys=True))
    except (client.AlmanacRefused, client.AlmanacUnavailable, RuntimeError, OSError, ValueError, KeyError,
            subprocess.CalledProcessError, SourceReadError) as error:
        print(getattr(error, "body", str(error)), file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
