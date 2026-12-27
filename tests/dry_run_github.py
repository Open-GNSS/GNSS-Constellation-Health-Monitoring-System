"""A stand-in for GitHub in tests/server_dry_run.sh: what it says of the tests of each commit of /srv/origin.git.
Passed, unless /tmp/checks/<commit> holds running, failure, none (no run at all) or part (one check of the four is
missing). While /tmp/github-down exists it answers 503."""
import json
import os
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer

CHECKS = ["pytest", "workers (almanac)", "workers (clock)", "workers (newsletters)"]


def said(commit):
    try:
        return open(f"/tmp/checks/{commit}").read().strip()
    except FileNotFoundError:
        return "success"


def runs():
    commits = subprocess.run(["git", "-C", "/srv/origin.git", "rev-list", "-n", "20", "main"], capture_output=True, text=True, check=True)
    for commit in commits.stdout.split():
        if (state := said(commit)) != "none":
            yield {"id": commit, "head_sha": commit, "event": "push", "status": "in_progress" if state == "running" else "completed",
                   "conclusion": {"running": None, "failure": "failure"}.get(state, "success")}


class GitHub(BaseHTTPRequestHandler):
    def do_GET(self):
        if os.path.exists("/tmp/github-down"):
            return self.send_error(503)
        if "/jobs" in self.path:
            part = said(self.path.split("/")[-2]) == "part"
            answer = {"jobs": [{"name": name, "conclusion": "success", "run_attempt": 1} for name in CHECKS if not (part and "clock" in name)]}
        else:
            answer = {"workflow_runs": list(runs())}
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(answer).encode())


HTTPServer(("127.0.0.1", 9100), GitHub).serve_forever()
