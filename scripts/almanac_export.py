"""Export the Almanac: keep one new part a night, and prove that all the parts together restore the live record.

    python scripts/almanac_export.py --archive <archive checkout>                    the nightly export
    python scripts/almanac_export.py --archive <archive checkout> --join <folder>    join the parts by hand, no download

A part is a folder, almanac/parts/<number>-<date>/, with the rows added since the part before it: one CSV per table that
has any, and part.json (the cutoff run and, per table, the rows before it, its own rows and their hash). It is written
once and never changed. Every table is append-only and read in rowid order, so the parts read by number are the table.
almanac/<table>.csv, the same record in one file per table, is written beside the parts on the first
EXPORT_SINGLE_COPY_NIGHTS verified nights (almanac/settings.py); after that it stays as it is.

Hashes cover newline-delimited compact JSON arrays, in rowid order and migration column order.
NULL stays JSON null; numbers use their SQLite column type (D1 may send a REAL as an integer).
CSV text is otherwise kept exactly, including whitespace, Unicode, commas and newlines.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import os
import random
import re
import sqlite3
import sys
import tempfile
import time
from contextlib import closing, nullcontext
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from almanac import client, settings

MIGRATIONS = ROOT / "cloudflare/almanac/migrations"   # every file, in order: later ones add tables and columns
MIGRATION = MIGRATIONS / "0001_core.sql"
# cloudflare/almanac/roles.js: EXPORT_TABLES. prn_check stores no rows and is not exported.
TABLES = ("run", "entity", "constellation", "plane", "slot", "block", "launch", "satellite",
          "satellite_identifier", "slot_period", "source", "kind", "assertion", "decision",
          "decision_input", "retraction", "news_reading")
# A retraction made after a decision must not prevent restoring that decision's historical inputs.
RESTORE_TABLES = tuple(table for table in TABLES if table != "retraction") + ("retraction",)
NULL = "\\N"
NOTHING_PUBLISHED = "no snapshot has been published yet"   # the Almanac's words (cloudflare/almanac/reads.js)


class ExportError(RuntimeError):
    """An export or restore check failed; the last verified archive must remain untouched."""


def _database(path):
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
    for migration in sorted(MIGRATIONS.glob("*.sql")):
        db.executescript(migration.read_text(encoding="utf-8"))
    return db


def _columns(db, table):
    return [(row[1], row[2]) for row in db.execute(f'PRAGMA table_info("{table}")')]


def _values(cells, columns):
    """Use column affinity for hashes, so 55 from D1 and 55.0 from SQLite mean the same REAL."""
    return [None if cell is None else int(cell) if kind == "INTEGER" else float(cell) if kind == "REAL" else cell
            for cell, (_, kind) in zip(cells, columns)]


# Text that reads \N (or \\N, ...) gets one more backslash in the CSV, so \N alone always means NULL; reading takes
# one off. A row is never edited, so text that could not be written would stop every export from then on.
def _escape(cell):
    return "\\" + cell if re.fullmatch(r"\\+N", cell) else cell


def _unescape(cell):
    return cell[1:] if re.fullmatch(r"\\{2,}N", cell) else cell


def _hash_row(digest, values):
    digest.update((json.dumps(values, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8"))


def _base():
    return (os.getenv("ALMANAC_URL", "").strip() or settings.ALMANAC_URL).rstrip("/")


def _cutoff(session):
    """The newest committed run: the snapshot pointer's version (each write publishes before it answers). Every
    table is exported up to it, so a write landing mid-export is left out of all of them alike. Run 1 (the migration)
    when nothing is published yet."""
    reply = None
    for attempt in range(1, settings.ATTEMPTS + 1):   # retried like a page: network errors and 5xx only
        if attempt > 1:
            time.sleep(settings.BACKOFF_SECONDS[attempt - 2] * (0.5 + random.random() / 2))
        try:
            reply = session.get(f"{_base()}/v1/snapshot/latest", headers={"User-Agent": client.USER_AGENT},
                                timeout=settings.TIMEOUT_SECONDS, allow_redirects=False)
        except client._UNSENDABLE as error:   # a broken URL: retrying cannot help, and the cause is named
            raise ExportError(f"the cutoff request is invalid ({type(error).__name__})") from error
        except requests.RequestException:
            continue
        if reply.status_code < 500:
            break
    try:
        if reply is None or reply.status_code >= 500:
            raise ExportError(f"the cutoff (the snapshot pointer) could not be read after {settings.ATTEMPTS} tries")
        if reply.status_code == 404 and (reply.json() or {}).get("problem") == NOTHING_PUBLISHED:
            return 1   # the Almanac's own words: nothing written yet (any other 404 is a wrong address or a lost pointer)
        if reply.status_code != 200:
            raise ExportError(f"the cutoff (the snapshot pointer) answered HTTP {reply.status_code}")
        version = reply.json()["version"]
    except (ValueError, KeyError, TypeError) as error:
        raise ExportError(f"the cutoff (the snapshot pointer) could not be read: {error}") from error
    if type(version) is not int or version < 1:
        raise ExportError(f"the snapshot pointer's version is not a run id: {version!r}")
    return version


def _page(session, table, after, credential, *, sleep, rng, until):
    url = f"{_base()}/v1/export/{table}?after={after}&until={until}"
    headers = {"Authorization": f"Bearer {credential}", "User-Agent": client.USER_AGENT}
    retry_after = None
    for attempt in range(1, settings.ATTEMPTS + 1):
        if attempt > 1:
            wait = max(retry_after or 0, settings.BACKOFF_SECONDS[attempt - 2] * (0.5 + float(rng()) / 2))
            if wait > settings.RETRY_AFTER_CAP_SECONDS:
                raise ExportError(f"{table}: download Retry-After exceeds {settings.RETRY_AFTER_CAP_SECONDS}s")
            sleep(wait)
        try:
            reply = session.get(url, headers=headers, timeout=settings.TIMEOUT_SECONDS, allow_redirects=False)
        except client._UNSENDABLE as error:
            raise ExportError(f"{table}: download request invalid ({type(error).__name__})") from error
        except requests.RequestException:
            retry_after = None
            continue
        if 500 <= reply.status_code < 600:
            retry_after = client._retry_after_seconds(reply.headers.get("Retry-After"))
            continue
        if reply.status_code != 200:   # Including 408/429: this export never retries any 4xx or follows redirects.
            raise ExportError(f"{table}: download HTTP {reply.status_code}")
        try:
            return reply.json()
        except ValueError as error:
            raise ExportError(f"{table}: download is not JSON") from error
    raise ExportError(f"{table}: download failed after {settings.ATTEMPTS} tries")


def _export_table(folder, table, columns, session, credential, *, sleep, rng, until):
    names = [name for name, _ in columns]
    digest, count, after = hashlib.sha256(), 0, 0
    with (folder / f"{table}.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(names)
        while True:
            page = _page(session, table, after, credential, sleep=sleep, rng=rng, until=until)
            if not isinstance(page, dict) or page.get("table") != table or not isinstance(page.get("rows"), list) \
                    or "next" not in page or len(page["rows"]) > 5000:
                raise ExportError(f"{table}: download page shape check failed")
            last = after
            for row in page["rows"]:
                if not isinstance(row, dict) or set(row) != {"rowid_", *names}:
                    raise ExportError(f"{table}: download columns check failed")
                if type(row["rowid_"]) is not int or row["rowid_"] <= last:
                    raise ExportError(f"{table}: download rowid order check failed")
                last = row["rowid_"]
                cells = [None if row[name] is None else str(row[name]) for name in names]
                try:
                    _hash_row(digest, _values(cells, columns))
                except (ValueError, OverflowError) as error:
                    raise ExportError(f"{table}: download value check failed: {error}") from error
                writer.writerow([NULL if cell is None else _escape(cell) for cell in cells])
                count += 1
            if page["next"] is None:
                break
            if type(page["next"]) is not int or page["next"] != last or last <= after:
                raise ExportError(f"{table}: download next cursor check failed")
            after = last
        handle.flush()
        os.fsync(handle.fileno())
    return {"rows": count, "sha256": digest.hexdigest()}


def _csv_cells(folder, table, columns, *, earlier=False):
    """The cells of each row as written. A part from before a migration added columns has only the first ones."""
    csv.field_size_limit(sys.maxsize)   # Valid evidence text may exceed csv's default 128 KiB limit.
    with (folder / f"{table}.csv").open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        header, names = next(reader, None), [name for name, _ in columns]
        if not header or header != (names[:len(header)] if earlier else names):
            raise ExportError(f"{table}: CSV header check failed")
        for cells in reader:
            if len(cells) != len(header):
                raise ExportError(f"{table}: CSV column count check failed")
            yield cells


def _read_values(cells, columns):
    return _values([None if cell == NULL else _unescape(cell) for cell in cells], columns)


def _csv_rows(folder, table, columns):
    for cells in _csv_cells(folder, table, columns):
        yield _read_values(cells, columns)


def _part_folders(almanac):
    """Every part, oldest first. The numbers must run 1, 2, 3...: a gap is a missing part, a repeat one written twice."""
    parts = almanac / "parts"
    folders = sorted(path for path in parts.iterdir() if not path.name.startswith(".")) if parts.exists() else []
    for number, path in enumerate(folders, 1):
        if not re.fullmatch(rf"{number:04d}-\d{{4}}-\d\d-\d\d", path.name):
            raise ExportError(f"expected part {number:04d}, found {path.name}: a part is missing or was written twice")
    try:
        newest = json.loads((almanac / "parts.json").read_text(encoding="utf-8"))["part"]
    except FileNotFoundError:   # the first night, or a copy of the parts alone
        return folders
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ExportError(f"the kept parts.json cannot be read: {error}") from error
    if newest not in [path.name for path in folders]:
        raise ExportError(f"part {newest} is missing")
    if newest != folders[-1].name:   # a copy of a night with no new rows changes no count and no hash
        raise ExportError(f"part {folders[-1].name} comes after the last verified one, {newest}: it was not written by a verified night")
    return folders


def _part_tables(path):
    """What part.json says the part holds; its files must be exactly those."""
    try:
        tables = json.loads((path / "part.json").read_text(encoding="utf-8"))["tables"]
        held = {table: (int(entry["after"]), int(entry["rows"]), str(entry["sha256"])) for table, entry in tables.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise ExportError(f"part {path.name}: part.json cannot be read: {error}") from error
    if not set(held) <= set(TABLES) or {item.name for item in path.iterdir()} != {"part.json", *(f"{t}.csv" for t in held)}:
        raise ExportError(f"part {path.name}: its files are not the ones part.json names")
    return held


def _write_part(path, live, before):
    """The rows of the full download that come after `before`; a table's file ends at the size limit, the rest is for
    the next part."""
    path.mkdir()
    tables = {}
    with closing(_database(":memory:")) as schema:
        for table in TABLES:
            columns, after = _columns(schema, table), before.get(table, 0)
            new = itertools.islice(_csv_cells(live, table, columns), after, None)
            first = next(new, None)
            if first is None:
                continue
            digest, count = hashlib.sha256(), 0
            with (path / f"{table}.csv").open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow([name for name, _ in columns])
                for count, cells in enumerate(itertools.chain([first], new), 1):
                    _hash_row(digest, _read_values(cells, columns))
                    writer.writerow(cells)
                    if handle.tell() > settings.EXPORT_MAX_FILE_BYTES:
                        break
            tables[table] = {"after": after, "rows": count, "sha256": digest.hexdigest()}
    return tables


def join_parts(parts, folder):
    """Write the parts' rows in order to <folder>/<table>.csv, checking each part against its own part.json."""
    held = [(path, _part_tables(path)) for path in parts]
    joined = {}
    with closing(_database(":memory:")) as schema:
        for table in TABLES:
            columns = _columns(schema, table)
            # What SQLite itself reads for a column added after the row was written: the column's default, in its type.
            defaults = [schema.execute(f"SELECT CAST({row[4] or 'NULL'} AS {row[2]})").fetchone()[0]
                        for row in schema.execute(f'PRAGMA table_info("{table}")').fetchall()]
            defaults = [NULL if value is None else _escape(str(value)) for value in defaults]
            digest, count = hashlib.sha256(), 0
            with (folder / f"{table}.csv").open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow([name for name, _ in columns])
                for path, tables in held:
                    if table not in tables:
                        continue
                    after, rows, sha256 = tables[table]
                    if after != count:
                        raise ExportError(f"part {path.name}: {table} starts after row {after}, but the parts before it "
                                          f"hold {count}: a part is missing or was written twice")
                    own = hashlib.sha256()
                    try:
                        for cells in _csv_cells(path, table, columns, earlier=True):
                            _hash_row(own, _read_values(cells, columns))   # zip stops at the part's own columns
                            cells += defaults[len(cells):]
                            _hash_row(digest, _read_values(cells, columns))
                            writer.writerow(cells)
                            count += 1
                    except (ExportError, ValueError, OverflowError, csv.Error, OSError) as error:
                        raise ExportError(f"part {path.name}: {error}") from error
                    if (count - after, own.hexdigest()) != (rows, sha256):
                        raise ExportError(f"part {path.name}: {table} holds {count - after} rows, not the rows written that night")
            joined[table] = {"rows": count, "sha256": digest.hexdigest()}
    return joined


def _same_record(joined, expected, name):
    for table in TABLES:
        wanted = expected.get(table, {"rows": 0})
        if joined[table] != wanted and (joined[table]["rows"] or wanted["rows"]):
            raise ExportError(f"{table}: the joined parts ({joined[table]['rows']} rows) differ from {name} "
                              f"({wanted['rows']} rows)")


def join_archive(archive, folder):
    """Without the live record: join the parts into a new folder, one CSV per table, and check that they restore."""
    almanac = Path(archive) / "almanac"
    parts = _part_folders(almanac)
    if not parts:
        raise ExportError(f"no parts in {almanac / 'parts'}")
    target = Path(folder)
    if target.exists():
        raise FileExistsError(f"{target} exists: give a new folder")
    target.parent.mkdir(parents=True, exist_ok=True)
    # The folder appears only when every check has passed, so half a join is never taken for the whole record.
    with tempfile.TemporaryDirectory(prefix=".almanac-join-", dir=target.parent) as temporary:
        folder = Path(temporary) / "joined"
        folder.mkdir()
        joined = join_parts(parts, folder)
        if (almanac / "parts.json").exists():   # what that night's export found equal to the live record
            _same_record(joined, json.loads((almanac / "parts.json").read_text(encoding="utf-8"))["tables"], "parts.json")
        restore_and_check(folder, joined)
        os.replace(folder, target)
    return parts, joined


def restore_and_check(folder, expected):
    """Restore with the actual constraints/triggers enabled; check seeds, counts, hashes, FKs and integrity."""
    folder = Path(folder)
    with tempfile.TemporaryDirectory(prefix=".restore-", dir=folder) as temporary:
        with closing(_database(Path(temporary) / "almanac.sqlite")) as db:
            for table in RESTORE_TABLES:
                columns = _columns(db, table)
                # Only run 1 and the kinds are seeded today; derive their keys and content from the migration.
                primary = [row[0] for row in sorted(db.execute(f'PRAGMA table_info("{table}")'), key=lambda row: row[5])
                           if row[5]]
                key = lambda row: tuple(row[index] for index in primary)
                seeds = {key(row): tuple(row) for row in db.execute(f'SELECT * FROM "{table}"')}
                remaining = set(seeds)
                digest, count = hashlib.sha256(), 0
                placeholders = ",".join("?" for _ in columns)
                try:
                    for row in _csv_rows(folder, table, columns):
                        _hash_row(digest, row)
                        count += 1
                        if key(row) in seeds:
                            if tuple(row) != seeds[key(row)] or key(row) not in remaining:
                                raise ExportError(f"{table}: migration seed check failed")
                            remaining.remove(key(row))
                        else:
                            db.execute(f'INSERT INTO "{table}" VALUES ({placeholders})', row)
                except (sqlite3.Error, ValueError, csv.Error, OSError) as error:
                    raise ExportError(f"{table}: restore check failed: {error}") from error
                if remaining:
                    raise ExportError(f"{table}: migration seed check failed: missing rows")
                if count != expected[table]["rows"]:
                    raise ExportError(f"{table}: CSV row count check failed")
                if digest.hexdigest() != expected[table]["sha256"]:
                    raise ExportError(f"{table}: CSV sha256 check failed")
                restored = db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
                if restored != count:
                    raise ExportError(f"{table}: restored row count check failed ({restored} != {count})")
                restored_digest = hashlib.sha256()
                for row in db.execute(f'SELECT * FROM "{table}" ORDER BY rowid'):
                    _hash_row(restored_digest, row)
                if restored_digest.hexdigest() != digest.hexdigest():
                    raise ExportError(f"{table}: restored sha256 check failed")
            violations = db.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise ExportError(f"{violations[0][0]}: foreign_key_check failed: {violations}")
            integrity = db.execute("PRAGMA integrity_check").fetchall()
            if integrity != [("ok",)]:
                raise ExportError(f"{', '.join(TABLES)}: integrity_check failed: {integrity}")
            try:
                db.execute("INSERT INTO prn_check VALUES (NULL)")
            except sqlite3.Error as error:
                raise ExportError(f"satellite_identifier: PRN overlap check failed: {error}") from error
            db.commit()


def _never_smaller(kept_path, manifest, holder=""):
    """The Almanac only grows, so a copy with an earlier cutoff or fewer rows in any table than the one kept is wrong
    (a lost pointer, a fresh deployment, a dropped page): refused, and the kept copy stays."""
    try:
        kept = json.loads(kept_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except (OSError, ValueError) as error:
        raise ExportError(f"the kept {kept_path.name} cannot be read: {error}") from error
    if manifest["until_run"] < kept.get("until_run", 0):
        raise ExportError(f"cutoff run {manifest['until_run']} is earlier than the kept copy's {kept['until_run']}")
    for table, kept_table in kept.get("tables", {}).items():
        if manifest["tables"].get(table, {}).get("rows", 0) < kept_table.get("rows", 0):
            raise ExportError(f"{table}: {holder}{manifest['tables'].get(table, {}).get('rows', 0)} rows, fewer than the kept copy's {kept_table['rows']}")


def _single_copy_stopped(parts, folder):
    """Why tonight writes no single copy; None while it does. Tonight's own part is not among `parts`."""
    nights = {path.name[5:] for path in parts}   # the dates: two runs in one day are one night
    if len(nights) >= settings.EXPORT_SINGLE_COPY_NIGHTS:
        return f"the parts have {len(nights)} verified nights"
    largest = max((folder / f"{table}.csv" for table in TABLES), key=lambda path: path.stat().st_size)
    if largest.stat().st_size > settings.EXPORT_MAX_FILE_BYTES:
        return f"{largest.name} is {largest.stat().st_size / 1e6:.0f} MB, near GitHub's limit"
    return None


def export_archive(archive, *, session=None, sleep=time.sleep, rng=random.random, now=lambda: datetime.now(timezone.utc)):
    credential = client.token("export")
    archive = Path(archive)
    archive.mkdir(parents=True, exist_ok=True)
    destination = archive / "almanac"
    parts = _part_folders(destination)
    # Staging and restore live under the checkout, on the same filesystem as the final rename.
    with tempfile.TemporaryDirectory(prefix=".almanac-export-", dir=archive) as temporary:
        live, folder = Path(temporary) / "live", Path(temporary) / "joined"
        live.mkdir()
        folder.mkdir()
        with closing(_database(":memory:")) as schema, \
                (requests.Session() if session is None else nullcontext(session)) as session:
            until = _cutoff(session)
            tables = {table: _export_table(live, table, _columns(schema, table), session, credential,
                                           sleep=sleep, rng=rng, until=until) for table in TABLES}
        moment = now()
        exported_at = moment.strftime("%Y-%m-%dT%H:%M:%SZ")
        manifest = {"exported_at": exported_at, "until_run": until, "tables": tables}
        for kept in ("export.json", "parts.json"):
            _never_smaller(destination / kept, manifest)
        held = {table: after + rows for path in parts for table, (after, rows, _) in _part_tables(path).items()}
        # A shortened part would otherwise be filled up again tonight, and nobody would hear of it.
        _never_smaller(destination / "parts.json", {"until_run": until, "tables": {t: {"rows": n} for t, n in held.items()}},
                       "the parts hold ")
        old, tonight = sum(held.values()), []
        # One part a night, also with no new rows; more only when a table's new rows pass GitHub's file size.
        while not tonight or any(held.get(table, 0) < tables[table]["rows"] for table in TABLES):
            part = Path(temporary) / f"{len(parts) + len(tonight) + 1:04d}-{moment:%Y-%m-%d}"
            new = _write_part(part, live, held)
            _write_json(part / "part.json", {"exported_at": exported_at, "until_run": until, "tables": new})
            held |= {table: entry["after"] + entry["rows"] for table, entry in new.items()}
            tonight.append(part)
        manifest["part"] = tonight[-1].name
        for kept in ("export.json", "parts.json"):
            _write_json(folder / kept, manifest)
        # Tonight's part is checked as it will be kept: joined to the older ones, compared with the live record, restored.
        _same_record(join_parts([*parts, *tonight], folder), tables, "the live record")
        restore_and_check(folder, tables)
        stopped = _single_copy_stopped(parts, folder)
        (destination / "parts").mkdir(parents=True, exist_ok=True)
        for part in tonight:
            os.replace(part, destination / "parts" / part.name)
        for name in [*([] if stopped else [*(f"{table}.csv" for table in TABLES), "export.json"]), "parts.json"]:
            os.replace(folder / name, destination / name)
        print(f"Part {manifest['part']}: {sum(held.values()) - old} new rows; "
              + (f"single copy not written: {stopped}" if stopped else "single copy written too"))
        return manifest


def _write_json(path, content):
    with path.open("w", encoding="utf-8") as handle:
        json.dump(content, handle, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--join", type=Path, metavar="FOLDER", help="join the archive's parts into this new folder")
    args = parser.parse_args()
    try:
        if args.join:
            parts, tables = join_archive(args.archive, args.join)
            print(f"Joined {len(parts)} part(s), {parts[0].name} to {parts[-1].name}: ", end="")
        else:
            tables = export_archive(args.archive)["tables"]
    except (ExportError, OSError, RuntimeError, sqlite3.Error) as error:
        parser.exit(1, f"Almanac export failed: {error}\n")
    print(f"Verified {sum(table['rows'] for table in tables.values())} rows in {len(TABLES)} tables")


if __name__ == "__main__":
    main()
