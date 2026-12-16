"""Build and append Almanac operating-status facts and decisions."""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from almanac import status as almanac_status  # noqa: E402
from almanac import write as almanac_write  # noqa: E402
from analysis import commissioning  # noqa: E402
from data.orbit_history import load_orbit_history  # noqa: E402
from evidence.registry_settings import (  # noqa: E402
    REGISTRY_CATALOGUE_FILE,
    REGISTRY_DASHBOARD_SATELLITES_FILE,
    REGISTRY_LEFT_OUT_FILE,
    REGISTRY_SATELLITES_FILE,
)
from evidence.registry_tables import read_table  # noqa: E402
from ui.data import ORBIT_GAP_URL  # noqa: E402


class SourceReadError(RuntimeError):
    """Raised when one source cannot be read as structured data."""

    def __init__(self, source, detail):
        super().__init__(f"{source} unreadable: {detail}")
        self.source = source


def _utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_json(url, source_name):
    try:
        reply = requests.get(url, timeout=12)
        reply.raise_for_status()
        payload = reply.json()
    except (requests.RequestException, ValueError) as error:
        raise SourceReadError(source_name, str(error)) from error
    if not isinstance(payload, dict):
        raise SourceReadError(source_name, "payload is not a JSON object")
    return payload


def _history_frame(constellation):
    payload = load_orbit_history(constellation)
    satellites = payload.get("satellites") if isinstance(payload, dict) else {}
    rows = [{**row, "satellite": name} for name, entries in (satellites or {}).items() for row in entries]
    return pd.DataFrame(rows) if rows else None


def _commissioning_stages(dashboard_rows, satellites_rows):
    constellation_by_svn = {row["svn"]: row.get("constellation", "") for row in satellites_rows}
    frames = {"NavIC": _history_frame("NavIC"), "QZSS": _history_frame("QZSS"), "BeiDou": _history_frame("BeiDou-3")}
    out = {}
    for row in dashboard_rows:
        frame = frames.get(constellation_by_svn.get(row["svn"], ""))
        if frame is None:
            continue
        try:
            stage = commissioning.stage(frame, row["dashboard_name"])
        except (KeyError, TypeError, ValueError):
            continue
        if stage in (commissioning.ON_ITS_WAY, commissioning.NEWLY_PARKED):
            out[row["dashboard_name"]] = stage
    return out


def build_facts_and_decisions(seen_at, written_by, orbit_gap_payload=None, id_factory=None):
    dashboard_rows = read_table(REGISTRY_DASHBOARD_SATELLITES_FILE)
    left_out_rows = read_table(REGISTRY_LEFT_OUT_FILE)
    satellites_rows = read_table(REGISTRY_SATELLITES_FILE)
    catalogue_rows = read_table(REGISTRY_CATALOGUE_FILE)
    stage_by_satellite = _commissioning_stages(dashboard_rows, satellites_rows)
    facts, decisions = almanac_status.evaluate_statuses(
        dashboard_rows=dashboard_rows,
        left_out_rows=left_out_rows,
        orbit_gap_payload=orbit_gap_payload or {},
        stage_by_satellite=stage_by_satellite,
        satellites_rows=satellites_rows,
        catalogue_rows=catalogue_rows,
        seen_at=seen_at,
        written_by=written_by,
        id_factory=id_factory,
    )
    return facts, decisions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--logs-dir", default="almanac", help="folder that holds fact.csv/decision.csv/run.csv")
    parser.add_argument("--orbit-gap-url", default=ORBIT_GAP_URL)
    parser.add_argument("--written-by", default="")
    parser.add_argument("--run-id", default="")
    parser.add_argument("--job", default="almanac status")
    args = parser.parse_args()

    started = _utc_now()
    run_id = args.run_id or os.environ.get("GITHUB_RUN_ID") or started.replace(":", "").replace("-", "")
    written_by = (
        args.written_by
        or os.environ.get("ALMANAC_WRITTEN_BY")
        or (f"job:{run_id}" if os.environ.get("GITHUB_ACTIONS") else "person:local")
    )
    try:
        orbit_gap = _safe_json(args.orbit_gap_url, "orbit_gap.json")
        facts, decisions = build_facts_and_decisions(started, written_by, orbit_gap)
    except SourceReadError as error:
        finished = _utc_now()
        result = f"failed: {error.source}"
        almanac_write.append_run_row(
            args.logs_dir,
            {"id": run_id, "job": args.job, "started": started, "finished": finished, "result": result},
        )
        print(json.dumps({"result": result}), file=sys.stderr)
        raise SystemExit(1) from error

    counts = almanac_write.append_status_logs(
        args.logs_dir,
        facts,
        decisions,
        run_row={"id": run_id, "job": args.job, "started": started, "finished": _utc_now(), "result": "success"},
    )
    print(json.dumps({"facts": counts["facts"], "decisions": counts["decisions"], "runs": counts["runs"]}))


if __name__ == "__main__":
    main()
