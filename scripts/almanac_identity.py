"""Sync registry identity; build/send also let CI persist the outbox before posting."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from almanac import client, identity, settings, snapshot  # noqa: E402


def _git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_batch(outbox):
    started = _now()
    read = snapshot.read(folder=Path(outbox) / "snapshot-cache")
    if not read["live"] or (read["snapshot"] is None and not read["empty"]):
        raise snapshot.SnapshotError(read.get("error") or "identity requires a live snapshot")
    # The first sync starts from an empty Almanac: every registry slot is then a new period.
    current_slots = {row["svn"]: row.get("slot") for row in (read["snapshot"] or {"satellites": []})["satellites"]}
    commit_sha, commit_time = _git("log", "-1", "--format=%H %cI", "--", "registry").split()
    commit_time = datetime.fromisoformat(commit_time).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    section = identity.build(commit_sha, commit_time, current_slots)
    # The key is the registry's identity, without the slot periods: those are the difference from the snapshot, so a
    # rerun over the same registry (after the first wrote them) would get a new key and write a second time.
    keyed = {name: rows for name, rows in section.items() if name != "slot_periods"}
    digest = hashlib.sha256(json.dumps(keyed, sort_keys=True, separators=(",", ":"),
                                      ensure_ascii=False).encode()).hexdigest()
    return {"idempotency_key": f"registry:{digest}",
            "run": {"job": settings.IDENTITY_JOB, "code_version": _git("rev-parse", "HEAD"),
                    "started_at": started, "finished_at": _now(), "result": "ok"}, "identity": section}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", choices=("build", "send", "sync"), default="sync")
    parser.add_argument("--outbox", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "send":
            for receipt in client.replay(args.outbox, client.token("registry")):
                print(json.dumps(receipt, sort_keys=True))
        else:
            batch = build_batch(args.outbox)
            already = client.held(args.outbox, batch["idempotency_key"])   # the same registry: queued or sent before
            if args.command == "build":
                print(already or client.enqueue(args.outbox, batch))
            elif already:
                client.replay(args.outbox, client.token("registry"))
                print(json.dumps(client.receipt_for(args.outbox, batch["idempotency_key"]), sort_keys=True))
            else:
                print(json.dumps(client.send(args.outbox, batch, client.token("registry")), sort_keys=True))
    except (client.AlmanacRefused, client.AlmanacUnavailable, RuntimeError, OSError, ValueError,
            subprocess.CalledProcessError) as error:
        print(getattr(error, "body", str(error)), file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
