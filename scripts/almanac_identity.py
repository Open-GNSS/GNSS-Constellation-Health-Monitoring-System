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


def _current_slots(outbox):
    """{svn: slot id} as the Almanac holds it now: from the newest snapshot this outbox's own receipts name (never
    older than what it wrote itself; the pointer is cached for a minute), else from the pointer. An empty Almanac
    counts only before this outbox has ever written: after that, "nothing published" is an outage, not a fresh start."""
    sent = client.sent(outbox)
    read = snapshot.read(folder=Path(outbox) / "snapshot-cache", timeout=settings.TIMEOUT_SECONDS)
    if not read["live"] or (read["snapshot"] is None and (sent or not read["empty"])):
        raise snapshot.SnapshotError(read.get("error") or "identity requires a live snapshot")
    snap = read["snapshot"] or {"version": 0, "satellites": []}
    newest = max((receipt["snapshot"] for _, receipt in sent), key=lambda s: s["version"], default=None)
    if newest and newest["version"] > snap["version"]:
        snap = snapshot.fetch_exact(newest["version"], newest["sha256"])
    return {row["svn"]: row.get("slot") for row in snap["satellites"]}


def build_batch(outbox):
    """Deterministic over the registry and the identity code: the run is dated and versioned by the last commit that
    changed either, so two jobs syncing the same registry send the same bytes, and the second gets the first's receipt
    (a lost push or an overlapping run is then harmless)."""
    commit_sha, commit_time = _git("log", "-1", "--format=%H %cI", "--", "registry", "almanac/identity.py",
                                   "scripts/almanac_identity.py").split()
    commit_time = datetime.fromisoformat(commit_time).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    section = identity.build(commit_sha, commit_time, _current_slots(outbox))
    # The key is the registry's identity and its slot assignments, without slot_periods (the difference from the
    # snapshot, which is empty on a rerun once written): a slot swap changes the key, a rerun does not.
    keyed = {name: rows for name, rows in section.items() if name != "slot_periods"}
    keyed["assignments"] = identity.assignments()
    keyed["commit"] = commit_sha   # a revert to an earlier registry is a new commit, so it is sent, not taken as held
    digest = hashlib.sha256(json.dumps(keyed, sort_keys=True, separators=(",", ":"),
                                      ensure_ascii=False).encode()).hexdigest()
    return {"idempotency_key": f"registry:{digest}",
            "run": {"job": settings.IDENTITY_JOB, "code_version": commit_sha,
                    "started_at": commit_time, "finished_at": commit_time, "result": "ok"}, "identity": section}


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
