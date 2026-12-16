"""Append-only writer for Almanac CSV logs."""

from pathlib import Path

from almanac import logs, settings


def validate_fact(row):
    """Raise ValueError when required traceability fields are missing."""
    for field in ("source", "reference", "seen_at", "written_by"):
        if not str(row.get(field, "")).strip():
            raise ValueError(f"fact missing {field}")


def _table_path(log_dir, table):
    return Path(log_dir) / f"{table}.csv"


def _ensure_all_tables(log_dir):
    for table, columns in settings.TABLE_COLUMNS.items():
        logs.append_rows(_table_path(log_dir, table), columns, [])


def _latest_fact_by_signature(rows):
    latest = {}
    for row in rows:
        key = (row.get("svn", ""), row.get("kind", ""), row.get("source", ""))
        held = latest.get(key)
        if held is None or (row.get("seen_at", ""), row.get("id", "")) >= (held.get("seen_at", ""), held.get("id", "")):
            latest[key] = row
    return latest


def _latest_decision_by_key(rows):
    latest = {}
    for row in rows:
        key = (row.get("svn", ""), row.get("kind", ""))
        held = latest.get(key)
        if held is None or (row.get("decided_at", ""), row.get("fact_id", "")) >= (
            held.get("decided_at", ""),
            held.get("fact_id", ""),
        ):
            latest[key] = row
    return latest


def append_status_logs(log_dir, facts, decisions, run_row=None):
    """Append only new/changed fact and decision rows. Optionally append one run row when anything changed."""
    log_dir = Path(log_dir)
    _ensure_all_tables(log_dir)
    existing_facts = logs.read_rows(_table_path(log_dir, "fact"))
    existing_decisions = logs.read_rows(_table_path(log_dir, "decision"))

    by_signature = _latest_fact_by_signature(existing_facts)
    id_map = {}
    fresh_facts = []
    for row in facts:
        validate_fact(row)
        key = (row["svn"], row["kind"], row["source"])
        latest = by_signature.get(key)
        if latest and latest.get("value", "") == row.get("value", ""):
            id_map[row["id"]] = latest["id"]
            continue
        fresh_facts.append({name: row.get(name, "") for name in settings.FACT_COLUMNS})
        by_signature[key] = fresh_facts[-1]
        id_map[row["id"]] = row["id"]

    if fresh_facts:
        logs.append_rows(_table_path(log_dir, "fact"), settings.FACT_COLUMNS, fresh_facts)

    by_decision = _latest_decision_by_key(existing_decisions)
    fresh_decisions = []
    for row in decisions:
        mapped = {**row, "fact_id": id_map.get(row["fact_id"], row["fact_id"])}
        key = (mapped["svn"], mapped["kind"])
        latest = by_decision.get(key)
        if latest and all(
            latest.get(field, "") == str(mapped.get(field, ""))
            for field in ("fact_id", "rule", "beat")
        ):
            continue
        fresh_decisions.append({name: mapped.get(name, "") for name in settings.DECISION_COLUMNS})
        by_decision[key] = fresh_decisions[-1]

    if fresh_decisions:
        logs.append_rows(_table_path(log_dir, "decision"), settings.DECISION_COLUMNS, fresh_decisions)

    fresh_runs = []
    if run_row and (fresh_facts or fresh_decisions):
        fresh_runs.append({name: run_row.get(name, "") for name in settings.RUN_COLUMNS})
        logs.append_rows(_table_path(log_dir, "run"), settings.RUN_COLUMNS, fresh_runs)

    return {"facts": len(fresh_facts), "decisions": len(fresh_decisions), "runs": len(fresh_runs)}


def append_run_row(log_dir, run_row):
    """Append exactly one run row (used for early failures before facts/decisions are built)."""
    log_dir = Path(log_dir)
    _ensure_all_tables(log_dir)
    logs.append_rows(_table_path(log_dir, "run"), settings.RUN_COLUMNS, [{name: run_row.get(name, "") for name in settings.RUN_COLUMNS}])
