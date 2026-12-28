"""The published files in the Almanac (docs/almanac.md › Files): a job sends the ones it made, and anyone reads the current one.

    python -m almanac.files FILE_OR_FOLDER ... [--prefix coverage-] [--if-different]

sends JSON files after a job has published them on GitHub. A file's name in the Almanac is the prefix and its own name;
a date at the end of it is its day (GPS-2026-12-27.json, prefix coverage-: name coverage-GPS, day 2026-12-27). All of them
become current together, or none does. --if-different leaves out the files the Almanac already
holds. --keep stores them privately and nothing more: no list names them and no address hands them out. It needs only requests, as the publishing jobs install nothing else.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path

import requests

from almanac import client, settings

FILES_PATH = "/v1/files"
KEPT_PATH = "/v1/kept"
SCHEMA = "almanac-files/1"
SEND_WAITS = (5, 20, 60)   # seconds before the second, third and fourth try: a publishing job has 10 minutes
KEPT_WAITS = (5, 20)   # the same for a private copy, all of a send together: scripts/live_files.py sends three times in 10 minutes
SEND_TIMEOUT = (10, 30)
_DATED = re.compile(r"(.+)-(\d{4}-\d{2}-\d{2})")


class FilesError(RuntimeError):
    """The Almanac did not take a file, or did not give one that checks out."""


class NotKept(FilesError):
    """The files are current and the pages have them; only their private copy, or the line of this send, was not stored."""


def _base():
    return (os.getenv("ALMANAC_URL", "").strip() or settings.ALMANAC_URL).rstrip("/")


def catalogue(session=requests, timeout=settings.READ_TIMEOUT_SECONDS):
    """{(name, day or None): entry} of every current file. An entry has name, day, key, sha256, size, made_at, run."""
    try:
        reply = session.get(_base() + FILES_PATH, timeout=timeout)
        reply.raise_for_status()
        found = reply.json()
        if found["schema"] != SCHEMA:
            raise ValueError(f"schema is not {SCHEMA}")
        return {(entry["name"], entry["day"]): entry for entry in found["files"]}
    except (requests.RequestException, ValueError, KeyError, TypeError) as error:
        raise FilesError(f"the Almanac's list of files was not read: {error}") from error


def fetch(entry, session=requests, timeout=settings.READ_TIMEOUT_SECONDS):
    """The JSON object this entry names, only if its bytes are the ones the catalogue vouches for."""
    return opened(body(entry, session, timeout), entry["sha256"])


def body(entry, session=requests, timeout=settings.READ_TIMEOUT_SECONDS):
    """The bytes the Almanac hands out for this entry, not yet checked."""
    try:
        reply = session.get(f"{_base()}/v1/{entry['key']}", timeout=timeout)
        reply.raise_for_status()
        return reply.content
    except requests.RequestException as error:
        raise FilesError(f"{entry['key']} was not read: {error}") from error


def opened(body, sha256):
    """The JSON object in these gzipped bytes, only if they are the ones with this SHA-256."""
    try:
        if hashlib.sha256(body).hexdigest() != sha256:
            raise ValueError("its SHA-256 is not the catalogue's")
        payload = json.loads(gzip.decompress(body))
        if not isinstance(payload, dict) or not payload:
            raise ValueError("not a JSON object with anything in it")
        return payload
    except (OSError, EOFError, zlib.error, ValueError) as error:
        raise FilesError(f"the file {sha256[:12]} is not usable: {error}") from error


def slot(stem, prefix=""):
    """(name, day or None) in the Almanac of the file a job calls `stem`: "GPS-2026-12-27" and "coverage-" give
    ("coverage-GPS", "2026-12-27")."""
    dated = _DATED.fullmatch(stem)
    name, day = dated.groups() if dated else (stem, None)
    return prefix + name, day


def packed(path, prefix="", keeping=False):
    """(name, day or None, gzipped bytes) of one JSON file: the same content gives the same bytes on every GitHub runner
    (a Mac writes another system code into the gzip header, so there --if-different sends a file once more)."""
    path = Path(path)
    body = path.read_bytes()
    payload = json.loads(body)
    if path.suffix != ".json" or not isinstance(payload, dict) or not payload:
        raise ValueError(f"{path.name} is not a .json file holding an object with anything in it")
    if payload.get("private") and not keeping:
        raise ValueError(f"{path.name} says it is private: only --keep may send it")
    return *slot(path.stem, prefix), gzip.compress(body, 6, mtime=0)


def different(paths, prefix="", session=requests):
    """Those of these files that the Almanac lacks, or holds another version of: all of them when its list was not read,
    as a send is tried again and changes nothing when repeated."""
    try:
        held = {key: entry["sha256"] for key, entry in catalogue(session).items()}
    except FilesError:
        held = {}
    packs = [(path, *packed(path, prefix)) for path in paths]
    return [path for path, name, day, body in packs if held.get((name, day)) != hashlib.sha256(body).hexdigest()]


def send(paths, prefix="", token=None, session=requests, sleep=time.sleep):
    """Store these files and make them current together. Returns the entries now current. Raises FilesError when the
    Almanac refuses them or does not answer after four tries; the ones current before then stay current. The Worker keeps a
    private copy of each: one it could not store is tried again once the files are current, and if that fails too, NotKept."""
    made_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    files = [packed(path, prefix) for path in paths]
    if not files:
        raise ValueError("no file to send")
    headers = {"Authorization": f"Bearer {token or client.token('registry')}", "User-Agent": client.USER_AGENT}
    listed, unkept = [], []
    for name, day, body in files:
        sha256 = hashlib.sha256(body).hexdigest()
        path = f"{name}/{day or 'current'}/{sha256}.json.gz"
        if not _ask(session, "PUT", f"{FILES_PATH}/{path}", body, headers, sleep).get("kept", True):
            unkept.append(("PUT", f"{KEPT_PATH}/{path}", body))
        listed.append({"name": name, "day": day, "sha256": sha256})
    batch = json.dumps({"run": os.getenv("GITHUB_RUN_ID") or "by hand", "made_at": made_at, "files": listed}).encode()
    current = _ask(session, "POST", FILES_PATH, batch, headers, sleep)
    if not current.get("kept", True):   # the line of this send: the same send again changes nothing else
        unkept.append(("POST", FILES_PATH, batch))
    for wait in KEPT_WAITS:
        if unkept:
            sleep(wait)
            unkept = [request for request in unkept if not _kept(session, *request, headers)]
    if unkept:
        raise NotKept(f"the files are current, but not kept privately: {', '.join(path for _, path, _ in unkept)}")
    return current["files"]


def _kept(session, method, path, body, headers):
    try:
        return _ask(session, method, path, body, headers, None, waits=()).get("kept", True)
    except FilesError as error:
        print(error, file=sys.stderr)
        return False


def keep(paths, prefix="", token=None, session=requests, sleep=time.sleep):
    """Store these files among the private ones only (docs/almanac.md › Files). Returns their keys. Raises as send() does."""
    files = [packed(path, prefix, keeping=True) for path in paths]
    if not files:
        raise ValueError("no file to keep")
    headers = {"Authorization": f"Bearer {token or client.token('registry')}", "User-Agent": client.USER_AGENT}
    return [_ask(session, "PUT", f"{KEPT_PATH}/{name}/{day or 'current'}/{hashlib.sha256(body).hexdigest()}.json.gz", body, headers, sleep)["key"]
            for name, day, body in files]


def _ask(session, method, path, body, headers, sleep, waits=SEND_WAITS):
    for wait in (*waits, None):
        try:
            reply = session.request(method, _base() + path, data=body, headers=headers, timeout=SEND_TIMEOUT, allow_redirects=False)
            if reply.status_code == 200:
                return reply.json()
            said = f"answered {reply.status_code}: {reply.text[:300]}"
            if reply.status_code not in settings.RETRY_STATUSES:
                raise FilesError(f"{method} {path} {said}")
        except (requests.RequestException, ValueError) as error:   # ValueError: a 200 that is not the Worker's JSON
            said = f"gave no whole answer ({type(error).__name__})"
        if wait is not None:
            print(f"{method} {path} {said}; trying again in {wait} s", file=sys.stderr)
            sleep(wait)
    raise FilesError(f"{method} {path} {said}, after {len(waits) + 1} tries")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("paths", nargs="+", type=Path, help="JSON files, or folders of them")
    parser.add_argument("--prefix", default="", help="put before each file's own name")
    parser.add_argument("--if-different", action="store_true", help="send only the files the Almanac lacks or holds another version of")
    parser.add_argument("--keep", action="store_true", help="store the files privately only; publish nothing")
    args = parser.parse_args()
    paths = [file for path in args.paths for file in (sorted(path.glob("*.json")) if path.is_dir() else [path])]
    try:
        if args.keep:
            print("\n".join(keep(paths, args.prefix)))
            return
        if args.if_different and paths:
            paths = different(paths, args.prefix)
            if not paths:
                print("The Almanac already holds these files.")
                return
        current = send(paths, args.prefix)
    except (OSError, ValueError, RuntimeError) as error:   # FilesError is a RuntimeError, as is an unset token
        said = error if isinstance(error, NotKept) else f"Not in the Almanac: {error}"
        print(f"::error::{said}")   # the file is published on GitHub all the same
        raise SystemExit(1)
    for entry in current:
        print(f"{entry['name']} {entry['day'] or ''} {entry['size']} bytes, {entry['sha256'][:12]}")


if __name__ == "__main__":
    main()
