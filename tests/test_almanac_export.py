"""No network: serve paginated rows from the real schema, then damage CSVs before their restore."""
import csv
import hashlib
import json
import re
import shutil
import sqlite3
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from scripts import almanac_export as export


class Reply:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code, self.payload, self.headers = status, payload, headers or {}

    def json(self):
        return self.payload


class Session:
    def __init__(self, db, replies=(), latest=None):
        self.db, self.replies, self.seen, self.latest = db, list(replies), [], latest

    def get(self, url, **options):
        parts = urlsplit(url)
        if parts.path.endswith("/v1/snapshot/latest"):   # the cutoff (not counted in seen: those are export pages)
            latest = self.latest or self.db.execute("SELECT max(id) FROM run").fetchone()[0]
            return Reply(payload={"schema": "almanac-snapshot/1", "version": latest})
        self.seen.append((url, options))
        if self.replies:
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        query = parse_qs(parts.query)
        table, after, until = parts.path.rsplit("/", 1)[1], int(query["after"][0]), int(query["until"][0])
        cutoff = ("id <= ?" if table == "run" else "decision_id IN (SELECT id FROM decision WHERE run_id <= ?)"
                  if table == "decision_input" else "run_id <= ?")   # as cloudflare/almanac/reads.js
        assert table in export.TABLES
        # Two rows per page exercises continuation and the final empty page without thousands of fixtures.
        rows = [dict(row) for row in self.db.execute(
            f'SELECT rowid AS rowid_, * FROM "{table}" WHERE rowid > ? AND {cutoff} ORDER BY rowid LIMIT 2', (after, until))]
        # JavaScript JSON.stringify(55.0) emits 55, unlike Python's json.dumps.
        for row in rows:
            for name, value in row.items():
                if isinstance(value, float) and value.is_integer():
                    row[name] = int(value)
        return Reply(payload={"table": table, "rows": rows, "next": rows[-1]["rowid_"] if len(rows) == 2 else None})


@pytest.fixture
def database(monkeypatch):
    monkeypatch.setenv("ALMANAC_TOKEN_EXPORT", " export-secret\n")
    monkeypatch.setenv("ALMANAC_URL", " https://almanac.test/ ")
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    for migration in sorted(export.MIGRATIONS.glob("*.sql")):   # the live database has every migration applied
        db.executescript(migration.read_text())
    db.executescript("""
        INSERT INTO run SELECT 2, 'status', 'almanac-status', 'abc', started_at, finished_at,
            'ok', 'test:2', request_sha256, 20, recorded_at FROM run WHERE id = 1;
        INSERT INTO run SELECT 3, 'decider', 'decider', 'abc', started_at, finished_at,
            'ok', 'test:3', request_sha256, 2, recorded_at FROM run WHERE id = 1;
        INSERT INTO run SELECT 4, 'registry', 'retraction', 'abc', started_at, finished_at,
            'ok', 'test:4', request_sha256, 1, recorded_at FROM run WHERE id = 1;
        INSERT INTO entity VALUES ('G', 'constellation', 2), ('G/1', 'plane', 2), ('G/1/A', 'slot', 2),
            ('G063', 'satellite', 2), ('broadcast-health', 'source', 2);
        INSERT INTO constellation VALUES ('G', 'constellation', 'GPS', 2);
        INSERT INTO plane VALUES ('G/1', 'plane', 'G', '1', 'MEO', 55.0, 123.25, 2);
        INSERT INTO slot VALUES ('G/1/A', 'slot', 'G/1', 'A', NULL, 2);
        INSERT INTO block VALUES ('GPS-IIF', 'G', 2);
        INSERT INTO launch VALUES ('2007-011', NULL, 2);
        INSERT INTO satellite VALUES ('G063', 'satellite', 'G', 'GPS-IIF', '2007-011', '', 2);
        INSERT INTO satellite_identifier VALUES (1, 'G063', 'NORAD', '001234', NULL, 2),
            (2, 'G063', 'PRN', NULL, '2026-12-17T00:00:00Z', 2);
        INSERT INTO slot_period VALUES (1, 'G063', NULL, '2026-12-17T00:00:00Z', 2);
        INSERT INTO source VALUES ('broadcast-health', 'source', ' Broadcast, "health" é
second line ', 'operator:gps', 2);
        INSERT INTO assertion VALUES (1, 2, 'G063/status', 'G063', 'operating_status', 'in service',
            '2026-12-17T00:00:00Z', NULL, '2026-12-17T00:00:00Z', 'reported', NULL,
            'broadcast-health', 'a file, a line', NULL, 'status', '2026-12-17T00:00:00Z');
        INSERT INTO decision VALUES (1, 3, 'G063/status', 'G063', 'operating_status', 'in service',
            '2026-12-17T00:00:00Z', '2026-12-17T00:01:00Z', 'rule_1', '1', NULL, 'decider');
        INSERT INTO decision_input VALUES (1, 1, 'won', 'the broadcast flag');
        INSERT INTO decision VALUES (2, 3, 'G063/status/2', 'G063', 'operating_status', 'in service',
            '2026-12-17T00:00:00Z', '2026-12-17T00:02:00Z', 'rule_1', '1', 1, 'decider');
        INSERT INTO decision_input VALUES (2, 1, 'won', 'still the broadcast flag');
        INSERT INTO retraction VALUES (1, 1, 'wrong satellite', 'github:tester', NULL, 4, '2026-12-17T00:03:00Z');
    """)
    yield db
    db.close()


def run(folder, database, **kwargs):
    return export.export_archive(folder, session=Session(database), sleep=lambda _: None, **kwargs)


def files(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def read_csv(folder, table):
    with (folder / f"{table}.csv").open(newline="", encoding="utf-8") as handle:
        return list(csv.reader(handle))


def change_csv(folder, table, change):
    rows = read_csv(folder, table)
    change(rows)
    with (folder / f"{table}.csv").open("w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerows(rows)


def test_exports_all_tables_with_exact_columns_nulls_text_and_matching_restore_hashes(tmp_path, database):
    session = Session(database)
    manifest = export.export_archive(tmp_path, session=session)
    folder = tmp_path / "almanac"
    assert json.loads((folder / "export.json").read_text()) == manifest
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", manifest["exported_at"])
    assert set(p.name for p in folder.iterdir()) == {"export.json", "parts", "parts.json", *(f"{t}.csv" for t in export.TABLES)}
    for table in export.TABLES:
        columns = [row[1] for row in database.execute(f'PRAGMA table_info("{table}")')]
        rows = [list(row) for row in database.execute(f'SELECT * FROM "{table}" ORDER BY rowid')]
        digest = hashlib.sha256(b"".join((json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
                                         for row in rows)).hexdigest()
        assert manifest["tables"][table] == {"rows": len(rows), "sha256": digest}
        assert read_csv(folder, table)[0] == columns
    assert read_csv(folder, "satellite_identifier")[1][3:5] == ["001234", "\\N"]
    assert read_csv(folder, "satellite")[1][-2] == ""
    assert read_csv(folder, "plane")[1][5:7] == ["55", "123.25"]
    assert read_csv(folder, "source")[1][2] == ' Broadcast, "health" é\nsecond line '
    assert read_csv(folder, "assertion")[1][7] == "\\N"
    # Both decisions still restore, although their shared input was retracted later.
    export.restore_and_check(folder, manifest["tables"])
    assert manifest["tables"]["decision_input"]["rows"] == 2
    assert len(session.seen) > len(export.TABLES)
    assert any("/run?after=4&until=" in url for url, _ in session.seen)
    for url, options in session.seen:
        assert url.startswith("https://almanac.test/v1/export/")
        assert options["headers"]["Authorization"] == "Bearer export-secret"
        assert options["allow_redirects"] is False and options["timeout"] == export.settings.TIMEOUT_SECONDS


def test_export_table_order_matches_worker_policy():
    roles = (export.ROOT / "cloudflare/almanac/roles.js").read_text().split("export const EXPORT_TABLES = [", 1)[1]
    assert re.findall(r'"(\w+)"', roles) == list(export.TABLES)


def test_every_table_the_migrations_make_is_exported():
    """A migration that adds a table must add it to TABLES (and to the Worker's list), or no night would save it."""
    with export._database(":memory:") as db:
        made = {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert made - {"prn_check"} == set(export.TABLES)   # prn_check stores no rows


@pytest.mark.parametrize("table,change,check", [
    ("launch", lambda rows: rows.pop(), "CSV row count"),
    ("source", lambda rows: rows[1].__setitem__(2, "a changed source name"), "CSV sha256"),
    ("satellite", lambda rows: rows[1].__setitem__(-1, "99999"), "FOREIGN KEY"),
    ("kind", lambda rows: rows[1].__setitem__(5, "a changed seed"), "migration seed"),
    ("run", lambda rows: rows.pop(1), "migration seed"),
])
def test_bad_csv_names_the_table_and_check_and_replaces_nothing(tmp_path, database, monkeypatch, table, change, check):
    run(tmp_path, database)
    previous = files(tmp_path / "almanac")
    real_check = export.restore_and_check

    def damage_then_check(folder, expected):
        change_csv(folder, table, change)
        real_check(folder, expected)

    monkeypatch.setattr(export, "restore_and_check", damage_then_check)
    with pytest.raises(export.ExportError, match=f"{table}: .*{check}"):
        run(tmp_path, database)
    assert files(tmp_path / "almanac") == previous
    assert sorted(p.name for p in tmp_path.iterdir()) == ["almanac"]


def test_files_are_renamed_only_after_every_check_passes(tmp_path, database, monkeypatch):
    checked, replaced = [], []
    real_check, real_replace = export.restore_and_check, export.os.replace

    def check(folder, expected):
        assert not (tmp_path / "almanac").exists()
        real_check(folder, expected)
        checked.append(True)

    def replace(source, target):
        assert checked
        replaced.append(target.name)
        real_replace(source, target)

    monkeypatch.setattr(export, "restore_and_check", check)
    monkeypatch.setattr(export.os, "replace", replace)
    run(tmp_path, database)
    assert re.fullmatch(r"0001-\d{4}-\d\d-\d\d", replaced[0])
    assert replaced[1:] == [*(f"{table}.csv" for table in export.TABLES), "export.json", "parts.json"]


@pytest.mark.parametrize("status", [301, 302, 400, 401, 403, 404, 408, 429])
def test_4xx_and_redirects_are_never_retried(tmp_path, database, status):
    waits = []
    session = Session(database, [Reply(status)])
    with pytest.raises(export.ExportError, match=f"run: download HTTP {status}"):
        export.export_archive(tmp_path, session=session, sleep=waits.append)
    assert len(session.seen) == 1 and not waits
    assert not (tmp_path / "almanac").exists()


def test_network_and_5xx_retry_with_client_backoff_and_retry_after(tmp_path, database):
    waits = []
    session = Session(database, [requests.ConnectionError("reset"), Reply(503, headers={"Retry-After": "40"}),
                                 requests.Timeout("slow")])
    export.export_archive(tmp_path, session=session, sleep=waits.append, rng=lambda: 1)
    assert waits == [10, 40, 90]
    assert len({url for url, _ in session.seen[:4]}) == 1


def test_retry_limit_leaves_the_archive_untouched(tmp_path, database):
    waits = []
    session = Session(database, [Reply(503)] * export.settings.ATTEMPTS)
    with pytest.raises(export.ExportError, match="run: download failed after 6 tries"):
        export.export_archive(tmp_path, session=session, sleep=waits.append, rng=lambda: 1)
    assert len(session.seen) == 6 and waits == list(export.settings.BACKOFF_SECONDS)
    assert not (tmp_path / "almanac").exists()


def test_retry_after_beyond_budget_stops_without_sleeping(tmp_path, database):
    waits = []
    session = Session(database, [Reply(503, headers={"Retry-After": "601"})])
    with pytest.raises(export.ExportError, match="run: download Retry-After"):
        export.export_archive(tmp_path, session=session, sleep=waits.append)
    assert len(session.seen) == 1 and not waits


def test_a_nonadvancing_cursor_fails(tmp_path, database):
    session = Session(database, [Reply(payload={"table": "run", "rows": [], "next": 0})])
    with pytest.raises(export.ExportError, match="run: download next cursor"):
        export.export_archive(tmp_path, session=session)


def test_text_that_reads_like_the_null_marker_is_kept_exactly(tmp_path, database):
    """A row is never edited, so text that could not be exported would stop every night: it is escaped instead."""
    for index, text in enumerate(("\\N", "\\\\N")):   # \N and \\N as stored text, never NULL
        database.execute(f"INSERT INTO entity VALUES ('odd-{index}', 'source', 2)")
        database.execute(f"INSERT INTO source VALUES ('odd-{index}', 'source', ?, 'test', 2)", (text,))
    run(tmp_path, database)
    restored = list(csv.reader((tmp_path / "almanac" / "source.csv").open(encoding="utf-8")))
    assert ["odd-0", "source", "\\\\N", "test", "2"] in restored   # written with one more backslash


def test_large_text_is_not_limited_to_csvs_default_field_size(tmp_path, database):
    database.execute("INSERT INTO entity VALUES ('long-source', 'source', 2)")
    database.execute("INSERT INTO source VALUES ('long-source', 'source', ?, 'test', 2)", ("x" * 150_000,))
    manifest = run(tmp_path, database)
    assert manifest["tables"]["source"]["rows"] == 2


def test_a_missing_parent_in_the_server_pages_fails_the_restore(tmp_path, database):
    session = Session(database)
    get = session.get

    def omit_parent(url, **options):
        reply = get(url, **options)
        if "/launch?" in url:
            reply.payload["rows"] = []
            reply.payload["next"] = None
        return reply

    session.get = omit_parent
    with pytest.raises(export.ExportError, match="satellite: restore check failed: FOREIGN KEY"):
        export.export_archive(tmp_path, session=session)
    assert not (tmp_path / "almanac").exists()


def test_cli_exits_nonzero_naming_the_failed_check(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(export.sys, "argv", ["almanac_export.py", "--archive", str(tmp_path)])

    def fail(*args):
        raise export.ExportError("decision: restored sha256 check failed")

    monkeypatch.setattr(export, "export_archive", fail)
    with pytest.raises(SystemExit) as error:
        export.main()
    assert error.value.code == 1
    assert "decision: restored sha256 check failed" in capsys.readouterr().err


def test_workflow_checks_out_archive_logs_publishes_only_success_and_pings_last():
    workflow = (export.ROOT / ".github/workflows/almanac-export.yml").read_text()
    assert "workflow_dispatch:" in workflow and "schedule:" not in workflow
    assert "if: github.repository == 'Open-GNSS/GNSS-Constellation-Health-Monitoring-System'" in workflow
    assert "ssh-key: ${{ secrets.ARCHIVE_DEPLOY_KEY }}" in workflow
    assert "python-version: '3.11'" in workflow
    assert "ALMANAC_TOKEN_EXPORT: ${{ secrets.ALMANAC_TOKEN_EXPORT }}" in workflow
    assert "python scripts/almanac_export.py --archive archive" in workflow
    assert "scripts/log_run.py --archive . --log almanac-export" in workflow
    assert 'if [ "$EXPORTED" = "success" ]; then\n            git add almanac/' in workflow
    assert "git add runs/almanac-export.csv" in workflow and "git push --quiet" in workflow
    ping = workflow.split("- name: Tell Healthchecks.io", 1)[1]
    assert "if: always()" in ping
    assert "job.status == 'success' && '0' || '1'" in ping
    assert "https://hc-ping.com/$KEY/almanac-export/$OUTCOME?create=1" in ping
    assert "- name:" not in ping



def test_a_write_landing_mid_export_is_left_out_of_every_table_and_the_restore_passes(database, tmp_path):
    """The cutoff is read once, first: a run committed after it (here run 5, with its assertion) is in no table."""
    session = Session(database, latest=4)
    database.executescript("""
        INSERT INTO run SELECT 5, 'status', 'almanac-status', 'abc', started_at, finished_at,
            'ok', 'test:5', request_sha256, 1, recorded_at FROM run WHERE id = 1;
        INSERT INTO assertion (run_id, ref, entity_id, kind, value, valid_from, observed_at, basis, source_id, evidence,
            written_by, recorded_at) SELECT 5, 'late', entity_id, kind, value, valid_from, observed_at, basis, source_id,
            evidence, written_by, recorded_at FROM assertion LIMIT 1;
    """)
    manifest = export.export_archive(tmp_path, session=session, sleep=lambda _: None)
    assert manifest["until_run"] == 4
    runs = (tmp_path / "almanac" / "run.csv").read_text()
    assert "test:5" not in runs and "late" not in (tmp_path / "almanac" / "assertion.csv").read_text()



def test_a_smaller_or_older_copy_never_replaces_the_kept_one(tmp_path, database):
    run(tmp_path, database)
    kept = files(tmp_path / "almanac")
    with pytest.raises(export.ExportError, match="earlier than the kept copy"):
        export.export_archive(tmp_path, session=Session(database, latest=1), sleep=lambda _: None)   # a lost pointer
    assert files(tmp_path / "almanac") == kept


def test_the_cutoff_read_is_retried_like_a_page(tmp_path, database, monkeypatch):
    monkeypatch.setattr(export.time, "sleep", lambda _: None)
    session = Session(database)
    real = session.get
    failures = iter([Reply(503), requests.ConnectionError("reset")])
    def get(url, **options):
        failure = next(failures, None) if url.endswith("/latest") else None
        if isinstance(failure, Exception):
            raise failure
        return failure or real(url, **options)
    session.get = get
    assert export.export_archive(tmp_path, session=session, sleep=lambda _: None)["until_run"] == 4


def test_the_restore_applies_every_migration_in_order(monkeypatch, tmp_path):
    folder = tmp_path / "migrations"
    folder.mkdir()
    (folder / "0001_core.sql").write_text(export.MIGRATION.read_text())
    (folder / "0002_more.sql").write_text("CREATE TABLE later (x TEXT);")
    monkeypatch.setattr(export, "MIGRATIONS", folder)
    db = export._database(":memory:")
    assert db.execute("SELECT count(*) FROM sqlite_master WHERE name = 'later'").fetchone()[0] == 1



def test_only_the_almanacs_own_nothing_published_starts_from_scratch(tmp_path, database):
    class Lost(Session):
        def get(self, url, **options):
            if url.endswith("/v1/snapshot/latest"):
                return Reply(404, {"error": "not_found", "problem": "some other route"})
            return super().get(url, **options)
    with pytest.raises(export.ExportError, match="answered HTTP 404"):
        export.export_archive(tmp_path, session=Lost(database), sleep=lambda _: None)
    assert not (tmp_path / "almanac").exists()


def test_a_broken_url_for_the_cutoff_is_named_at_once_never_retried():
    tries = []
    class Broken:
        def get(self, url, **options):
            tries.append(url)
            raise requests.exceptions.MissingSchema("no scheme")
    with pytest.raises(export.ExportError, match="cutoff request is invalid"):
        export._cutoff(Broken())
    assert len(tries) == 1


def test_a_copy_with_fewer_rows_never_replaces_the_kept_one(tmp_path, database):
    run(tmp_path, database)
    kept_file = tmp_path / "almanac/export.json"
    held = json.loads(kept_file.read_text())
    held["tables"]["decision"]["rows"] += 1   # the kept copy holds a decision the server no longer gives
    kept_file.write_text(json.dumps(held))
    kept = files(tmp_path / "almanac")
    with pytest.raises(export.ExportError, match="decision: .* fewer than the kept copy"):
        run(tmp_path, database)
    assert files(tmp_path / "almanac") == kept


# ------------------------------------------------------------------ One part a night

def night(folder, database, day, **kwargs):
    return run(folder, database, now=lambda: datetime(2027, 1, day, 4, 35, tzinfo=timezone.utc), **kwargs)


def add_run(database, *more):
    """One more run with one more assertion, as an engine writes them; then any other statements."""
    number = database.execute("SELECT max(id) + 1 FROM run").fetchone()[0]
    database.execute("INSERT INTO run SELECT ?, 'status', 'almanac-status', 'abc', started_at, finished_at, 'ok', ?, "
                     "request_sha256, 1, recorded_at FROM run WHERE id = 1", (number, f"test:{number}"))
    database.execute("INSERT INTO assertion (run_id, ref, entity_id, kind, value, valid_from, observed_at, basis, source_id, "
                     "evidence, written_by, recorded_at) SELECT ?, 'a', entity_id, kind, value, valid_from, observed_at, "
                     "basis, source_id, evidence, written_by, recorded_at FROM assertion WHERE id = 1", (number,))
    for statement in more:
        database.execute(statement, (number,))


def names(tmp_path):
    return sorted(p.name for p in (tmp_path / "almanac/parts").iterdir())


def test_each_night_adds_one_part_with_only_the_new_rows_and_never_touches_an_older_one(tmp_path, database):
    night(tmp_path, database, 1)
    first = files(tmp_path / "almanac/parts")
    add_run(database)
    manifest = night(tmp_path, database, 2)
    assert names(tmp_path) == ["0001-2027-01-01", "0002-2027-01-02"]
    second = tmp_path / "almanac/parts/0002-2027-01-02"
    assert sorted(p.name for p in second.iterdir()) == ["assertion.csv", "part.json", "run.csv"]
    assert [row[0] for row in read_csv(second, "run")] == ["id", "5"]
    part = json.loads((second / "part.json").read_text())
    assert part["until_run"] == 5 and part["tables"]["assertion"]["after"] == 1 and part["tables"]["assertion"]["rows"] == 1
    assert {name: data for name, data in files(tmp_path / "almanac/parts").items() if name.startswith("0001")} == first
    assert manifest["part"] == "0002-2027-01-02"
    assert json.loads((tmp_path / "almanac/parts.json").read_text()) == manifest


def test_the_joined_parts_are_the_same_bytes_as_one_full_copy(tmp_path, database):
    night(tmp_path / "parts", database, 1)
    add_run(database)
    night(tmp_path / "parts", database, 2)
    night(tmp_path / "whole", database, 2)
    export.join_archive(tmp_path / "parts", tmp_path / "joined")
    whole = {name: data for name, data in files(tmp_path / "whole/almanac").items() if name.endswith(".csv") and "/" not in name}
    assert files(tmp_path / "joined") == whole


def test_a_night_with_no_new_rows_keeps_a_part_that_says_so(tmp_path, database):
    night(tmp_path, database, 1)
    night(tmp_path, database, 2)
    assert names(tmp_path) == ["0001-2027-01-01", "0002-2027-01-02"]
    quiet = tmp_path / "almanac/parts/0002-2027-01-02"
    assert [p.name for p in quiet.iterdir()] == ["part.json"]
    assert json.loads((quiet / "part.json").read_text())["tables"] == {}
    add_run(database)
    assert night(tmp_path, database, 3)["tables"]["assertion"]["rows"] == 2


def test_two_nights_in_one_day_are_two_parts(tmp_path, database):
    night(tmp_path, database, 1)
    add_run(database)
    night(tmp_path, database, 1)
    add_run(database)
    assert night(tmp_path, database, 1)["tables"]["run"]["rows"] == 6
    assert names(tmp_path) == ["0001-2027-01-01", "0002-2027-01-01", "0003-2027-01-01"]


def test_a_failed_night_leaves_nothing_and_the_next_part_holds_both_nights(tmp_path, database, monkeypatch):
    night(tmp_path, database, 1)
    kept = files(tmp_path)
    add_run(database)
    with monkeypatch.context() as broken:
        def fail(*args):
            raise export.ExportError("decision: restored sha256 check failed")
        broken.setattr(export, "restore_and_check", fail)
        with pytest.raises(export.ExportError):
            night(tmp_path, database, 2)
    assert files(tmp_path) == kept
    add_run(database)
    night(tmp_path, database, 3)
    assert names(tmp_path) == ["0001-2027-01-01", "0002-2027-01-03"]
    assert [row[0] for row in read_csv(tmp_path / "almanac/parts/0002-2027-01-03", "run")] == ["id", "5", "6"]


def test_a_retraction_of_an_older_row_is_a_new_row_and_the_older_part_stays(tmp_path, database):
    add_run(database)
    night(tmp_path, database, 1)
    first = files(tmp_path / "almanac/parts")
    add_run(database, "INSERT INTO retraction VALUES (2, 2, 'read wrongly', 'github:tester', NULL, ?, '2026-12-28T00:00:00Z')")
    night(tmp_path, database, 2)
    assert read_csv(tmp_path / "almanac/parts/0002-2027-01-02", "retraction")[1][:3] == ["2", "2", "read wrongly"]
    assert {name: data for name, data in files(tmp_path / "almanac/parts").items() if name.startswith("0001")} == first
    export.join_archive(tmp_path, tmp_path / "joined")
    assert len(read_csv(tmp_path / "joined", "retraction")) == 3


@pytest.fixture
def three_parts(tmp_path, database):
    for day in (1, 2, 3):
        night(tmp_path, database, day)
        add_run(database)
    return tmp_path / "almanac/parts"


def refuses(tmp_path, database, message):
    """Tonight's export and a join by hand both name the fault, and nothing in the archive changes."""
    kept = files(tmp_path)
    with pytest.raises(export.ExportError, match=message):
        night(tmp_path, database, 4)
    with pytest.raises(export.ExportError, match=message):
        export.join_archive(tmp_path, tmp_path / "joined")
    assert files(tmp_path) == kept   # and no half-joined folder that could be taken for the whole record


@pytest.mark.parametrize("gone,message", [
    ("0001-2027-01-01", "expected part 0001, found 0002-2027-01-02"),
    ("0002-2027-01-02", "expected part 0002, found 0003-2027-01-03"),
    ("0003-2027-01-03", "part 0003-2027-01-03 is missing"),   # the newest: only parts.json knows it
])
def test_a_missing_part_is_named(tmp_path, database, three_parts, gone, message):
    shutil.rmtree(three_parts / gone)
    refuses(tmp_path, database, message)


@pytest.mark.parametrize("copy,message", [
    ("0002-2027-01-03", "expected part 0003, found 0002-2027-01-03"),   # the same number twice
    ("0004-2027-01-04", "part 0004-2027-01-04 comes after the last verified one"),   # the same rows under the next number
])
def test_a_part_written_twice_is_named(tmp_path, database, three_parts, copy, message):
    shutil.copytree(three_parts / "0002-2027-01-02", three_parts / copy)
    refuses(tmp_path, database, message)


def test_a_part_written_twice_is_named_from_the_parts_alone(tmp_path, database, three_parts):
    shutil.copytree(three_parts / "0002-2027-01-02", three_parts / "0004-2027-01-04")
    (tmp_path / "almanac/parts.json").unlink()
    refuses(tmp_path, database, "part 0004-2027-01-04: .* starts after row")


def test_a_copy_of_a_part_with_no_new_rows_is_named(tmp_path, database, three_parts):
    for day in (4, 5):   # the second has nothing new, so its copy changes no count and no hash
        night(tmp_path, database, day)
    shutil.copytree(three_parts / "0005-2027-01-05", three_parts / "0006-2027-01-06")
    refuses(tmp_path, database, "part 0006-2027-01-06 comes after the last verified one, 0005-2027-01-05")


@pytest.mark.parametrize("change,message", [
    (lambda rows: rows[1].__setitem__(5, "retired"), "part 0002-2027-01-02: assertion .* not the rows written"),
    (lambda rows: rows.pop(), "part 0002-2027-01-02: assertion .* not the rows written"),
    (lambda rows: rows[0].pop(), "part 0002-2027-01-02: assertion: CSV"),
])
def test_a_part_changed_afterwards_is_named(tmp_path, database, three_parts, change, message):
    change_csv(three_parts / "0002-2027-01-02", "assertion", change)
    refuses(tmp_path, database, message)


def test_a_part_that_lost_a_file_or_gained_one_is_named(tmp_path, database, three_parts):
    moved = (three_parts / "0002-2027-01-02/run.csv").rename(three_parts / "0003-2027-01-03/source.csv")
    refuses(tmp_path, database, "part 0002-2027-01-02: its files are not the ones")
    moved.rename(three_parts / "0002-2027-01-02/run.csv")
    (three_parts / "0003-2027-01-03/source.csv").write_text("id\n")
    refuses(tmp_path, database, "part 0003-2027-01-03: its files are not the ones")


def test_a_changed_part_with_a_matching_hash_still_differs_from_the_live_record(tmp_path, database, three_parts):
    folder = three_parts / "0002-2027-01-02"
    change_csv(folder, "assertion", lambda rows: rows[1].__setitem__(5, "retired"))
    part = json.loads((folder / "part.json").read_text())
    digest = hashlib.sha256()
    columns = export._columns(database, "assertion")
    for cells in read_csv(folder, "assertion")[1:]:
        export._hash_row(digest, export._values([None if c == "\\N" else c for c in cells], columns))
    part["tables"]["assertion"]["sha256"] = digest.hexdigest()
    (folder / "part.json").write_text(json.dumps(part))
    refuses(tmp_path, database, "assertion: the joined parts")


def test_a_shortened_newest_part_with_matching_counts_is_named_not_filled_up_again(tmp_path, database, three_parts):
    folder = three_parts / "0003-2027-01-03"
    part = json.loads((folder / "part.json").read_text())
    del part["tables"]["run"]   # every row of the table gone, and part.json made to agree
    (folder / "run.csv").unlink()
    (folder / "part.json").write_text(json.dumps(part))
    refuses(tmp_path, database, r"run: .*parts.* \(?5 rows")


def test_a_column_added_later_reads_as_its_default_in_older_parts(tmp_path, database, monkeypatch):
    night(tmp_path, database, 1)
    folder = tmp_path / "migrations"
    shutil.copytree(export.MIGRATIONS, folder)
    change = "ALTER TABLE block ADD COLUMN bus TEXT; ALTER TABLE block ADD COLUMN life REAL NOT NULL DEFAULT 12;" \
             "ALTER TABLE block ADD COLUMN clocks INTEGER DEFAULT 3.0;"   # SQLite stores the integer 3
    (folder / "9999_later.sql").write_text(change)
    monkeypatch.setattr(export, "MIGRATIONS", folder)
    database.executescript(change)
    add_run(database, "INSERT INTO block VALUES ('GPS-III', 'G', ?, 'A2100', 15, 4)")
    night(tmp_path, database, 2)
    assert read_csv(tmp_path / "almanac/parts/0001-2027-01-01", "block")[0] == ["id", "constellation", "run_id"]
    assert read_csv(tmp_path / "almanac", "block")[1:] == [["GPS-IIF", "G", "2", "\\N", "12.0", "3"],
                                                           ["GPS-III", "G", "5", "A2100", "15", "4"]]


def test_news_readings_restore_and_parts_from_before_them_still_join(tmp_path, database):
    night(tmp_path, database, 1)
    with database:
        database.executescript("""
            INSERT INTO run SELECT 5, 'news', 'publish-news', 'abc', started_at, finished_at, 'ok', 'test:5', request_sha256, 2, recorded_at
                FROM run WHERE id = 1;
            INSERT INTO news_reading (run_id, item_address, text_sha256, constellation, constellation_words, kind, news_group, item_use, outcome,
                    model, prompt_version, tokens_in, tokens_cached, tokens_out, cost_usd, duration_ms, rules_answer, read_at)
                SELECT 5, 'https://news.example/1', request_sha256, 'NavIC', 'NVS-03, "NavIC"', 'other', 'background', 'page', 'passed',
                    'm', '1', 643, 0, 54, 0.000257731, 880, '{"group":"background"}', '2026-12-28T09:00:00Z' FROM run WHERE id = 1;
            INSERT INTO news_reading (run_id, item_address, text_sha256, outcome, reason, model, prompt_version, duration_ms, read_at)
                SELECT 5, 'https://news.example/2', request_sha256, 'failed', 'timed out', 'm', '1', 30000, '2026-12-28T09:00:00Z' FROM run WHERE id = 1;
        """)
    night(tmp_path, database, 2)   # joined, compared with the live record and restored before anything is kept
    first, second = sorted((tmp_path / "almanac" / "parts").iterdir())
    assert not (first / "news_reading.csv").exists()
    header, answer, failed = read_csv(second, "news_reading")
    assert (answer[header.index("cost_usd")], answer[header.index("model")]) == ("0.000257731", "m")
    assert failed[header.index("constellation")] == export.NULL and failed[header.index("reason")] == "timed out"



def test_the_single_copy_is_written_on_ten_good_nights_then_stays_as_it_is(tmp_path, database):
    folder = tmp_path / "almanac"
    for day in range(1, 11):
        night(tmp_path, database, day)
        night(tmp_path, database, day)   # a second run the same day is not another night
        add_run(database)
    assert len(names(tmp_path)) == 20
    tenth = {name: data for name, data in files(folder).items() if "/" not in name and name != "parts.json"}
    manifest = night(tmp_path, database, 11)
    assert {name: data for name, data in files(folder).items() if "/" not in name and name != "parts.json"} == tenth
    assert manifest["tables"]["run"]["rows"] == json.loads(tenth["export.json"])["tables"]["run"]["rows"] + 1
    assert json.loads((folder / "parts.json").read_text()) == manifest


def test_a_single_copy_near_githubs_limit_stops_while_the_parts_go_on(tmp_path, database, monkeypatch, capsys):
    night(tmp_path, database, 1)
    kept = (tmp_path / "almanac/assertion.csv").read_bytes()
    monkeypatch.setattr(export.settings, "EXPORT_MAX_FILE_BYTES", (tmp_path / "almanac/kind.csv").stat().st_size - 1)
    add_run(database)
    night(tmp_path, database, 2)
    assert (tmp_path / "almanac/assertion.csv").read_bytes() == kept
    assert names(tmp_path)[-1] == "0002-2027-01-02"
    assert re.search(r"single copy not written: \w+\.csv is .* near GitHub's limit", capsys.readouterr().out)


def test_a_night_too_large_for_one_file_becomes_several_parts(tmp_path, database, monkeypatch):
    monkeypatch.setattr(export.settings, "EXPORT_MAX_FILE_BYTES", 1200)
    for _ in range(12):
        add_run(database)
    manifest = night(tmp_path, database, 1)
    assert names(tmp_path) == ["0001-2027-01-01", "0002-2027-01-01", "0003-2027-01-01"]
    assert manifest["part"] == "0003-2027-01-01" and manifest["tables"]["run"]["rows"] == 16
    assert not (tmp_path / "almanac/run.csv").exists()   # the single copy would be past the limit
    export.join_archive(tmp_path, tmp_path / "joined")
    assert len(read_csv(tmp_path / "joined", "run")) == 17


def test_the_first_part_never_replaces_a_larger_copy_kept_before_parts_existed(tmp_path, database):
    night(tmp_path, database, 1)
    shutil.rmtree(tmp_path / "almanac/parts")
    (tmp_path / "almanac/parts.json").unlink()
    held = json.loads((tmp_path / "almanac/export.json").read_text())
    held["tables"]["decision"]["rows"] += 1
    (tmp_path / "almanac/export.json").write_text(json.dumps(held))
    kept = files(tmp_path)
    with pytest.raises(export.ExportError, match="decision: .* fewer than the kept copy"):
        night(tmp_path, database, 2)
    assert files(tmp_path) == kept


def test_a_join_never_writes_into_a_folder_that_exists(tmp_path, database):
    night(tmp_path, database, 1)
    with pytest.raises(FileExistsError):
        export.join_archive(tmp_path, tmp_path / "almanac")


def test_the_parts_alone_are_enough_to_restore(tmp_path, database, monkeypatch, capsys):
    night(tmp_path, database, 1)
    (tmp_path / "copy/almanac").mkdir(parents=True)
    shutil.copytree(tmp_path / "almanac/parts", tmp_path / "copy/almanac/parts")
    monkeypatch.setattr(export.sys, "argv", ["almanac_export.py", "--archive", str(tmp_path / "copy"),
                                              "--join", str(tmp_path / "joined")])
    export.main()
    assert "Joined 1 part" in capsys.readouterr().out
    assert read_csv(tmp_path / "joined", "run") == read_csv(tmp_path / "almanac", "run")
