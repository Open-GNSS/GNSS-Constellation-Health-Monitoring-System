"""Build durable risk assertions after the status decision receipt, then send and decide them."""
import argparse
import csv
from datetime import date
import hashlib
import io
import json
import math
from pathlib import Path
import subprocess
import sys
import time

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from almanac import client, risk, settings, snapshot, status  # noqa: E402
from evidence import registry_settings as registry  # noqa: E402
from evidence.sources import CELESTRAK_SATCAT_URL, CELESTRAK_SATCAT_NUMBER_URL  # noqa: E402
from scripts import almanac_status as status_job  # noqa: E402
from scripts.almanac_status import SourceReadError, _json_bytes, _registry, send_decider  # noqa: E402


def _orbits(path):
    """The exact branch copy the dashboard reads; a valid empty copy means no plane check."""
    try:
        raw = path.read_bytes()
        payload = json.loads(raw)
        status.utc(payload["fetched_at"])
        rows = payload["rows"] + payload.get("outside_group", [])
        for row in rows:
            if int(row["NORAD_CAT_ID"]) <= 0:
                raise ValueError("invalid catalogue number")
            status.utc(row["EPOCH"])
            for field in ("MEAN_MOTION", "ECCENTRICITY", "INCLINATION", "RA_OF_ASC_NODE", "ARG_OF_PERICENTER", "MEAN_ANOMALY"):
                if not math.isfinite(float(row[field])):
                    raise ValueError(f"non-finite {field}")
            if float(row["MEAN_MOTION"]) <= 0 or not 0 <= float(row["ECCENTRICITY"]) < 1:
                raise ValueError("invalid mean motion or eccentricity")
        return rows, {"name": "orbit-data/latest_gnss.json", "fetched_at": payload["fetched_at"],
                      "sha256": hashlib.sha256(raw).hexdigest()}
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise SourceReadError("orbit-data/latest_gnss.json", str(error)) from error


SATCAT_TRIES = 3          # CelesTrak timed out from GitHub's runners on 19 and 20 Dec (runs 50545336661, 50634762703)
SATCAT_WAIT_SECONDS = 30  # between tries: about a minute in all before the build stops


def _get(url):
    """One answer from CelesTrak, trying again only when it could not be reached or answered 5xx/429."""
    for attempt in range(1, SATCAT_TRIES + 1):
        try:
            reply = requests.get(url, timeout=12)
            if reply.status_code != 429 and reply.status_code < 500:
                return reply
            if attempt == SATCAT_TRIES:
                return reply
        except (requests.ConnectionError, requests.Timeout):
            if attempt == SATCAT_TRIES:
                raise
        time.sleep(SATCAT_WAIT_SECONDS * attempt)


def _satcat(wanted):
    """GNSS group, then each absent catalogue number; an unreadable source stops the whole build."""
    sources = []
    def read(url, *, single=False):
        try:
            reply = _get(url)
            reply.raise_for_status()
            raw = reply.content
            text = raw.decode("utf-8-sig")
            if single and text.strip().startswith("No SATCAT records found"):
                rows = []
            else:
                reader = csv.DictReader(io.StringIO(text))
                if not {"NORAD_CAT_ID", "LAUNCH_DATE"} <= set(reader.fieldnames or []):
                    raise ValueError("missing SATCAT columns")
                rows = list(reader)
                for row in rows:
                    if None in row or not row["NORAD_CAT_ID"].isdigit() or row["LAUNCH_DATE"] is None:
                        raise ValueError("malformed SATCAT row")
                    if row["LAUNCH_DATE"]:
                        date.fromisoformat(row["LAUNCH_DATE"])
            sources.append({"url": url, "sha256": hashlib.sha256(raw).hexdigest()})
            return rows
        except (requests.RequestException, UnicodeError, ValueError, TypeError, KeyError, csv.Error) as error:
            raise SourceReadError(url, str(error)) from error
    rows = read(CELESTRAK_SATCAT_URL)
    missing = wanted - {row["NORAD_CAT_ID"] for row in rows}
    for norad in sorted(missing):
        rows += read(CELESTRAK_SATCAT_NUMBER_URL.format(norad=norad), single=True)
    return [row for row in rows if row["NORAD_CAT_ID"] in wanted], sources


def _launch_checks(snap, wanted):
    """SATCAT rows for the wanted catalogue numbers: those the last risk decisions hold, then CelesTrak for the rest.

    A satellite CelesTrak does not answer for has no row (its launch date is "not checked") and is asked for again at
    the next build. With no row held at all, an unreadable SATCAT still stops the build."""
    held, sources = {}, []
    for decision in snap["decisions"]:
        evidence = json.loads(decision.get("evidence") or "{}") if decision["kind"] == settings.RISK_KIND else {}
        launch = evidence.get("inputs", {}).get("launch") or {}
        row = launch.get("satcat") or {}
        if row.get("NORAD_CAT_ID") in wanted and row.get("LAUNCH_DATE"):   # a blank date is asked for again
            held[row["NORAD_CAT_ID"]] = row
            sources += [source for source in launch["satcat_sources"] if source not in sources]
    # ponytail: a row with a launch date is never read again; the date does not change. Ask again if SATCAT ever corrects one.
    missing = wanted - held.keys()
    if missing:
        try:
            rows, new = _satcat(missing)
        except SourceReadError as error:
            if not held:
                raise
            print(f"::warning::SATCAT not read, launch dates not checked for {', '.join(sorted(missing))}: {error}")
        else:
            held.update((row["NORAD_CAT_ID"], row) for row in rows)
            sources += [source for source in new if source not in sources]
    return list(held.values()), sources


def read_inputs(outbox, orbit_file):
    receipts = [receipt for batch, receipt in client.sent(status_job._decider_outbox(outbox))
                if batch["idempotency_key"].startswith("decider:status-run-")]
    if not receipts:
        raise RuntimeError("no status decision receipt; risk must wait for status to be decided")
    pointer = max(receipts, key=lambda r: r["run_id"])["snapshot"]
    snap = snapshot.fetch_exact(pointer["version"], pointer["sha256"])
    dashboard = _registry(registry.REGISTRY_DASHBOARD_SATELLITES_FILE, registry.REGISTRY_DASHBOARD_SATELLITE_COLUMNS)
    satellites = (_registry(registry.REGISTRY_SATELLITES_FILE, registry.REGISTRY_SATELLITE_COLUMNS)
                  + _registry(registry.REGISTRY_SIGHTINGS_FILE, registry.REGISTRY_SATELLITE_COLUMNS))
    lives = _registry(registry.REGISTRY_DESIGN_LIFE_FILE, registry.REGISTRY_DESIGN_LIFE_COLUMNS)
    budgets = _registry(registry.REGISTRY_BUS_BUDGETS_FILE, registry.REGISTRY_BUS_BUDGET_COLUMNS)
    for source, rows, field in ((registry.REGISTRY_DESIGN_LIFE_FILE, lives, "years"),
                                (registry.REGISTRY_BUS_BUDGETS_FILE, budgets, "design_life_years")):
        try:
            for row in rows:
                if row[field] and (not math.isfinite(float(row[field])) or float(row[field]) <= 0):
                    raise ValueError(f"invalid {field}")
        except ValueError as error:
            raise SourceReadError(f"registry/{source}", str(error)) from error
    orbit_rows, orbit_source = _orbits(orbit_file)
    tracked = {row["svn"] for row in dashboard}
    wanted = {row["catalogue_no"] for row in satellites if row["svn"] in tracked and row["catalogue_no"]}
    satcat_rows, satcat_sources = _launch_checks(snap, wanted)
    return {"snapshot": snap, "snapshot_sha256": pointer["sha256"], "dashboard_rows": dashboard,
            "satellites_rows": satellites, "design_life_rows": lives, "budget_rows": budgets,
            "satcat_rows": satcat_rows, "satcat_sources": satcat_sources,
            "orbit_rows": orbit_rows, "orbit_source": orbit_source}


def build(outbox, orbit_file):
    inputs = read_inputs(outbox, orbit_file)
    rows = risk.assertions(inputs)
    observed = inputs["snapshot"]["published_at"]
    context = {settings.RISK_KIND: settings.RISK_RULES, "sources": settings.SOURCES,
               "rule_version": settings.RULE_VERSION, "tracked": sorted(row["entity"] for row in rows),
               "observed_at": observed}
    digest = hashlib.sha256(_json_bytes({"assertions": rows, "context": context,
                                         "rules": settings.RISK_FINDING_RULES,
                                         "registry": status_job._git("log", "-1", "--format=%H", "--", "registry")})).hexdigest()
    batch = {"idempotency_key": f"risk:{digest}", "assertions": rows,
             "run": {"job": settings.RISK_JOB, "code_version": status_job._git("rev-parse", "HEAD"),
                     "started_at": observed, "finished_at": observed, "result": "ok"}}
    context_path = Path(outbox) / "contexts" / f"{digest}.json"
    body = _json_bytes(context)
    if context_path.exists() and context_path.read_bytes() != body:
        raise RuntimeError("Same risk key has different decision context")
    context_path.parent.mkdir(parents=True, exist_ok=True)
    spare = context_path.with_suffix(".tmp")
    spare.write_bytes(body)
    spare.replace(context_path)
    return client.held(outbox, batch["idempotency_key"]) or client.enqueue(outbox, batch)


def send_risk(outbox):
    return client.replay(outbox, client.token("risk"))


def decide(outbox, session=None):
    return status_job.decide(outbox, session=session, engine="risk")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("build", "send-risk", "decide", "send-decider"):
        sub = commands.add_parser(command)
        sub.add_argument("--outbox", type=Path, required=True)
        if command == "build":
            sub.add_argument("--orbit-file", type=Path, required=True, help="latest_gnss.json from orbit-data")
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            print(build(args.outbox, args.orbit_file))
        elif args.command == "decide":
            print(decide(args.outbox) or "nothing to decide")
        else:
            for receipt in (send_risk if args.command == "send-risk" else send_decider)(args.outbox):
                print(json.dumps(receipt, sort_keys=True))
    except (client.AlmanacRefused, client.AlmanacUnavailable, RuntimeError, OSError, ValueError, KeyError,
            subprocess.CalledProcessError) as error:
        print(getattr(error, "body", str(error)), file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
