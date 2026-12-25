"""Tell the Almanac the facts a person approved in registry/ (almanac/facts.py), then decide them."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from almanac import client, facts, settings  # noqa: E402
from scripts import almanac_status as status_job  # noqa: E402


def build(outbox):
    """Queue the registry's facts when they differ from the last batch sent, else None. Compared with the last batch,
    not with any earlier one: a change made and then undone is two changes. A batch still waiting is sent first."""
    if any((Path(outbox) / settings.OUTBOX).glob("*.json")):
        return None
    times = {kind: status_job.status.utc(status_job._git("log", "-1", "--format=%cI", "--", *(f"registry/{file}" for file in fact.files)))
             for kind, fact in facts.FACTS.items()}
    rows = facts.assertions(times)
    rules = {**settings.FACT_RULES, "rule_version": settings.FACT_RULE_VERSION}
    # without the time the table was last touched: a comment or another row's change is not a new fact
    says = hashlib.sha256(status_job._json_bytes([[{**row, "observed_at": None} for row in rows], rules])).hexdigest()
    last = max(client.sent(outbox), key=lambda pair: pair[1]["run_id"], default=None)
    if last and last[0]["idempotency_key"].startswith(f"facts:{says}-"):
        return None
    commit, observed = status_job._git("rev-parse", "HEAD"), max(times.values())
    context = {**rules, "sources": settings.SOURCES, "tracked": [], "observed_at": observed}
    status_job.keep_context(outbox, f"{says}-{commit}", context)
    return client.enqueue(outbox, {"idempotency_key": f"facts:{says}-{commit}", "assertions": rows,
                                   "run": {"job": settings.FACTS_JOB, "code_version": commit, "started_at": observed,
                                           "finished_at": observed, "result": "ok"}})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "send-facts", "decide", "send-decider"))
    parser.add_argument("--outbox", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            print(build(args.outbox) or "the facts are as last sent")
        elif args.command == "decide":
            print(status_job.decide(args.outbox, engine="facts") or "nothing to decide")
        else:
            receipts = (client.replay(args.outbox, client.token("registry")) if args.command == "send-facts"
                        else status_job.send_decider(args.outbox))
            for receipt in receipts:
                print(json.dumps(receipt, sort_keys=True))
    except (client.AlmanacRefused, client.AlmanacUnavailable, RuntimeError, OSError, ValueError, KeyError,
            subprocess.CalledProcessError) as error:
        print(getattr(error, "body", str(error)), file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
