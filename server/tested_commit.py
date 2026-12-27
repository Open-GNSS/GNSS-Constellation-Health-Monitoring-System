#!/usr/bin/env python3
"""The newest commit of main whose tests have passed: the only one server/update.sh takes.

    git rev-list --first-parent -n 100 origin/main | opengnss-tested-commit <commits the server runs already>

It prints that commit, or one the server runs already when nothing newer has passed, and says on stderr why each newer
one waits. It ends with 1 when there is none, or when GitHub does not answer: the updater then changes nothing.
Installed by server/setup.sh as /usr/local/sbin/opengnss-tested-commit, so a version never decides about itself. It asks
as anybody may, without a token: at most twice each time, and not at all when nothing is new (GitHub allows 60 an hour).
"""
import json
import sys
import urllib.request

API = "https://api.github.com/repos/Open-GNSS/GNSS-Constellation-Health-Monitoring-System"
RUNS = "/actions/workflows/tests.yml/runs?branch=main&per_page=100"
JOBS = "/actions/runs/{run}/jobs?filter=all&per_page=100"   # all: also what passed before only the failed ones ran again
REQUIRED = {"pytest", "workers (almanac)", "workers (clock)", "workers (newsletters)"}   # as main's branch protection


def ask(path):
    with urllib.request.urlopen(API + path, timeout=20) as answer:
        return json.load(answer)


def waits_for(run, ask):
    """Why a commit with this test run (its newest, or None) is not taken; "" when its tests have passed."""
    if run is None:
        return "it has no tests"
    if run["status"] != "completed":
        return "its tests have not ended"
    if run["conclusion"] != "success":
        return f"its tests ended with {run['conclusion']}"
    jobs = sorted(ask(JOBS.format(run=run["id"]))["jobs"], key=lambda job: job["run_attempt"])
    passed = {name for name, conclusion in {job["name"]: job["conclusion"] for job in jobs}.items() if conclusion == "success"}   # the last one of each
    return "" if REQUIRED <= passed else f"it was not tested by {', '.join(sorted(REQUIRED - passed))}"


def newest_tested(commits, served, ask=ask, say=lambda words: print(words, file=sys.stderr)):
    """The first of commits (newest first) that the server runs already or whose tests have passed, or None."""
    runs = None
    for commit in commits:
        if commit in served:
            return commit
        if runs is None:   # newest first: a run started again by hand counts, not the one before it
            runs = {}
            for run in ask(RUNS)["workflow_runs"]:
                if run["event"] != "pull_request":
                    runs.setdefault(run["head_sha"], run)
        why = waits_for(runs.get(commit), ask)
        if not why:
            return commit
        say(f"{commit[:8]} waits: {why}")
    return None


if __name__ == "__main__":
    try:
        found = newest_tested(sys.stdin.read().split(), set(sys.argv[1:]))
    except (OSError, ValueError, KeyError) as error:   # no answer (urllib's errors are OSErrors), or not the one expected
        sys.exit(f"GitHub did not say which commits are tested: {error!r}")
    if not found:
        sys.exit("none of the newest commits of main is tested")
    print(found)
