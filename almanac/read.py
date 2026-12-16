"""Read Almanac logs from the almanac branch and query operating status."""

import csv
import sqlite3
from datetime import datetime
from pathlib import Path
from time import monotonic

import requests

from almanac import logs, settings
from evidence.registry_settings import REGISTRY_DASHBOARD_SATELLITES_FILE
from evidence.registry_tables import dashboard_registry_rows, read_table

_LAST_GOOD = None
_LAST_LOAD = 0.0
CACHE_TTL_SECONDS = 1200


class AlmanacReadError(RuntimeError):
    """Raised when Almanac logs cannot be read and no cached copy exists."""


def _clear_cache_for_tests():
    global _LAST_GOOD, _LAST_LOAD
    _LAST_GOOD = None
    _LAST_LOAD = 0.0


def _is_missing(error):
    response = getattr(error, "response", None)
    return getattr(response, "status_code", None) == 404


def _fetch_table(table):
    try:
        reply = requests.get(f"{settings.RAW_LOG_ROOT}/{table}.csv", timeout=8)
        reply.raise_for_status()
    except Exception as error:
        if isinstance(error, requests.HTTPError):
            if table == "retraction" and _is_missing(error):
                return []
            raise AlmanacReadError(
                f"{table}.csv unreadable: HTTP {getattr(error.response, 'status_code', 'error')}"
            ) from error
        if isinstance(error, requests.RequestException):
            raise AlmanacReadError(f"{table}.csv unreadable: {error}") from error
        raise AlmanacReadError(f"{table}.csv unreadable: {error}") from error
    try:
        return logs.read_rows_from_text(reply.text)
    except (csv.Error, ValueError, KeyError) as error:
        raise AlmanacReadError(f"{table}.csv unreadable: invalid csv") from error


def _load_logs():
    global _LAST_GOOD, _LAST_LOAD
    if _LAST_GOOD is not None and monotonic() - _LAST_LOAD < CACHE_TTL_SECONDS:
        return _LAST_GOOD
    try:
        loaded = {table: _fetch_table(table) for table in settings.TABLE_COLUMNS}
    except AlmanacReadError:
        if _LAST_GOOD is not None:
            return _LAST_GOOD
        raise
    _LAST_GOOD = loaded
    _LAST_LOAD = monotonic()
    return loaded


def _schema():
    return (Path(__file__).resolve().parent / "schema.sql").read_text(encoding="utf-8")


def _store(rows_by_table):
    store = sqlite3.connect(":memory:")
    store.row_factory = sqlite3.Row
    store.execute("PRAGMA foreign_keys = ON")
    store.executescript(_schema())
    for table, columns in settings.TABLE_COLUMNS.items():
        rows = rows_by_table.get(table, [])
        if not rows:
            continue
        placeholders = ", ".join("?" for _ in columns)
        store.executemany(
            f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})",
            [[row.get(column, "") for column in columns] for row in rows],
        )
    return store


def _dashboard_lookup():
    rows = read_table(REGISTRY_DASHBOARD_SATELLITES_FILE)
    by_name = {row["dashboard_name"]: row["svn"] for row in rows}
    svns = {row["svn"] for row in rows}
    return by_name, svns


def _resolve_svn(svn_or_dashboard_name):
    by_name, svns = _dashboard_lookup()
    return svn_or_dashboard_name if svn_or_dashboard_name in svns else by_name.get(svn_or_dashboard_name, svn_or_dashboard_name)


def _status_from_store(store, svn):
    decision = store.execute(
        "SELECT d.svn, d.kind, d.fact_id, d.rule, d.beat, d.decided_at "
        "FROM decision AS d "
        "LEFT JOIN retraction AS r ON r.fact_id = d.fact_id "
        "WHERE d.svn = ? AND d.kind = ? AND r.fact_id IS NULL "
        "ORDER BY d.decided_at DESC, d.fact_id DESC LIMIT 1",
        (svn, settings.STATUS_KIND),
    ).fetchone()
    if decision is None:
        return "unknown", None, None
    fact = store.execute(
        "SELECT id, svn, kind, value, valid_from, source, reference, seen_at, written_by "
        "FROM fact WHERE id = ? LIMIT 1",
        (decision["fact_id"],),
    ).fetchone()
    if fact is None:
        return "unknown", None, dict(decision)
    return fact["value"], dict(fact), dict(decision)


def status(svn_or_dashboard_name):
    """(value, winning fact row or None, decision row or None)."""
    store = None
    try:
        rows_by_table = _load_logs()
        svn = _resolve_svn(svn_or_dashboard_name)
        store = _store(rows_by_table)
        return _status_from_store(store, svn)
    except AlmanacReadError:
        raise
    except (csv.Error, sqlite3.Error, ValueError, KeyError) as error:
        raise AlmanacReadError(f"almanac logs unreadable: {error}") from error
    finally:
        if store is not None:
            store.close()


def _statuses_or_error(constellation):
    store = None
    try:
        rows = dashboard_registry_rows(constellation)
        rows_by_table = _load_logs()
        store = _store(rows_by_table)
        return {name: _status_from_store(store, found["svn"]) for name, found in rows.items()}
    except AlmanacReadError:
        raise
    except (csv.Error, sqlite3.Error, ValueError, KeyError) as error:
        raise AlmanacReadError(f"almanac logs unreadable: {error}") from error
    finally:
        if store is not None:
            store.close()


def statuses(constellation):
    """({dashboard name: (value, winning fact, decision)}, read_succeeded)."""
    try:
        return _statuses_or_error(constellation), True
    except AlmanacReadError:
        return {}, False


def detail_line(value, fact):
    """One short operating-status line for satellite detail cards."""
    if value == settings.NO_DATA_STATUS:
        return "No data"
    shown = (value or "unknown").capitalize()
    if not fact:
        return shown
    source = str(fact.get("source", "")).split(",", 1)[0].strip()
    when = str(fact.get("seen_at") or fact.get("valid_from") or "").strip()
    day = ""
    try:
        if "T" in when:
            day = datetime.fromisoformat(when.replace("Z", "+00:00")).strftime("%d %b %Y")
        elif len(when) >= 10:
            day = datetime.fromisoformat(when[:10]).strftime("%d %b %Y")
    except ValueError:
        day = ""
    if source and day:
        return f"{shown} · {source}, {day}"
    if source:
        return f"{shown} · {source}"
    return shown
