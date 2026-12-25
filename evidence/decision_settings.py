"""Settings for the admin page (issue 17): which pull requests wait on a decision, how they are grouped, who may sign in.

Every item on the page is a pull request in OpenGNSS's repository, and the pull request stays the only record. A pull
request waits on a decision when it carries a label "decision: <kind>". The reading is in evidence/decisions.py, the
page in views/admin.py.

Who may sign in, and the GitHub token the page reads with, are never here: they are in .streamlit/secrets.toml (git
ignores it), under [admin], next to the [auth] block Google sign-in needs. .streamlit/secrets.example.toml shows the
shape.
"""

REPOSITORY = "Open-GNSS/GNSS-Constellation-Health-Monitoring-System"   # OpenGNSS's repository, never the team's original
LABEL_PREFIX = "decision: "

# Each kind (the label after the prefix) and the group it is shown in. A pull request whose kind is not listed is
# still shown, under OTHER_GROUP, so nothing waiting is hidden. The four news kinds are the labels issue 16 names.
KINDS = {
    "source grade": "Sources",   # a batch of candidate sources whose proposed grade the team confirms
    "registry update": "Satellites",   # the weekly rebuild from the IGS file (.github/workflows/registry-update.yml)
    "status": "Satellites",
    "slot": "Satellites",
    "signal ID": "Satellites",
    "retirement": "Satellites",
}
GROUPS = ["Sources", "Satellites", "Rules"]   # issue 17's three groups, in the order the page shows them
OTHER_GROUP = "Other kinds"

# Findings on approvals: shown in this order, grouped by what changed.
FINDING_CATEGORIES = [
    "New satellite",      # a satellite to add to the registry and dashboard
    "Satellite removed",  # a satellite to remove from the registry and dashboard
    "Signal ID change",   # a signal ID on a known satellite changed
    "Satellite change",   # other satellite metadata changed (slot, launch date, name, etc.)
    "News",               # a news finding that may become a visible note
    "Status change",      # a source or signal status changed
    "Source grade",       # a source's grade the record proposes to move
    "Error",              # a bad line, parse issue or data error to fix
    "Rule change",        # a proposal to change how the weekly job decides
]
OTHER_FINDINGS = "Other findings"

# An item waiting longer than this is shown as a warning.
WAIT_WARN_DAYS = 14

# GitHub accounts that are the system, not a person, in the words the page uses.
RAISED_BY = {"github-actions[bot]": "the weekly job"}

SECRETS_SECTION = "admin"   # in .streamlit/secrets.toml: allowed = [emails], github_token = "..."

# The three calls the team can make (issue 16), and what each does to the pull request (decided 20 Oct 2026, issue 17):
# the decision is always written on the pull request first, as a comment; then it is merged, left open or closed.
APPROVE, AFTER_CHANGES, REJECT = "approved as proposed", "approved after changes", "rejected"
CHOICES = {APPROVE: "Approve as proposed", AFTER_CHANGES: "Approve after changes", REJECT: "Reject"}
ACTIONS = {APPROVE: "then merges it, once its tests have passed", AFTER_CHANGES: "and leaves it open until the changes are made",
           REJECT: "then closes it"}
FINDING_ACTIONS = {
    APPROVE: "records this finding as approved on the pull request",
    REJECT: "records this finding as rejected on the pull request",
}
# A pull request's checks on the Approvals page, as (tone, words): its tests (decisions.tests_state), then whether
# GitHub can merge it (the pull request's "mergeable": None while GitHub is still working it out).
TESTS_WORDS = {"passed": ("ok", "tests passed"), "failed": ("bad", "tests failed"),
               "running": ("info", "tests still running"), "not run": ("warn", "tests not run yet")}
MERGE_WORDS = {True: ("ok", "no conflicts with main"), False: ("bad", "conflicts with main: it needs updating first"),
               None: ("info", "GitHub is still checking for conflicts")}
DECISION_MARKER ="admin-decision"   # an HTML comment in each decision, so the outcomes can be counted from GitHub
# The Tests workflow's checks (.github/workflows/tests.yml): every one must pass on the commit merged.
REQUIRED_CHECKS = ("pytest", "workers (almanac)", "workers (clock)", "workers (newsletters)")
MERGE_METHOD = "squash"
READ_EVERY_SECONDS = 300    # how long one reading of GitHub is kept before the page reads again
