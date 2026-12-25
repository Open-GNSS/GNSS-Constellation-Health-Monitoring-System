"""The administration console (admin.py, console/*): who gets in, what each page shows, and deciding on a change.

GitHub is never called: console.common.read_page/read_status are replaced by stand-ins that answer from the figures below.
"""
from pathlib import Path
import re
from types import SimpleNamespace

import pytest
import requests
import streamlit
from streamlit.testing.v1 import AppTest

from console import common, pages
from evidence import alerts, contact, decisions, github_api, jobs, pipeline as live_pipeline
from evidence.decision_settings import AFTER_CHANGES, APPROVE, KINDS, LABEL_PREFIX, REJECT, REPOSITORY, REQUIRED_CHECKS
from test_dashboard_shell import segmented_controls_rerun  # noqa: F401  (AppTest 1.45's segmented controls)
from test_decisions import FINDINGS_STAND_IN, NOW, finding_comment, findings_body, pr
from test_jobs import LOG, RUNS, WORKFLOWS, run as workflow_run
from ui import admin, console as console_ui

ROOT = Path(__file__).resolve().parent.parent
SECRETS = {"auth": {field: "set" for field in common.SIGN_IN_FIELDS},
           "admin": {"allowed": ["member@example.com"], "github_token": "t0ken"}}


class GitHub:
    """Stands in for console.common page readers: the figures above, and any pull requests a test gives it."""

    def __init__(self, prs=(), fail=None, issues=(), comments=None, reviews=None, credit_readings=()):
        self.prs, self.fail, self.asked, self.issues = list(prs), fail, 0, list(issues)
        self.comments, self.reviews = comments or {}, reviews or {}
        self.credit_readings = list(credit_readings)

    def _seen(self):
        self.asked += 1
        if self.fail:
            raise self.fail
        return {"workflows": WORKFLOWS, "runs": RUNS, "log": jobs.run_log(LOG), "prs": self.prs, "decision_prs": self.prs,
                "comments": self.comments, "reviews": self.reviews,
                "issues": self.issues, "archive_commits": {}, "archive_versions": [], "credit_readings": self.credit_readings,
                "problems": [], "read_at": NOW}

    def read_page(self, _path):
        return self._read()

    def read_status(self):
        seen = self._read()
        if seen is None:
            return None
        rows = jobs.job_rows(seen["workflows"], seen["runs"], seen["log"], NOW)
        seen["status"] = {
            "failing": sum(r["result"][0] == "bad" for r in rows),
            "off": sum(r["state"] == "Turned off" for r in rows),
            "waiting": len(decisions.pending(seen["prs"], NOW)),
        }
        return seen

    def _read(self):
        try:
            return self._seen()
        except requests.RequestException as error:
            streamlit.html(console_ui.notice(common.github_trouble(error, reading=True), "bad"))
        except (KeyError, TypeError, ValueError):
            streamlit.html(console_ui.notice("GitHub's answer was not in the shape the console expects, so it cannot be shown now. "
                                             "Try Refresh; if it stays, the console needs updating.", "bad"))
        streamlit.stop()

    def clear(self):
        pass


@pytest.fixture(autouse=True)
def fresh_reading():
    streamlit.cache_data.clear()


def signed_in(monkeypatch, email, name="A Member"):
    user = {"email": email, "name": name} if email else {}
    monkeypatch.setattr(streamlit, "user", SimpleNamespace(is_logged_in=bool(email), get=user.get))


def run(monkeypatch, github=None, secrets=SECRETS, page=None, then=None):
    fake = github or GitHub()
    monkeypatch.setattr(common, "read_page", fake.read_page)
    monkeypatch.setattr(common, "read_status", fake.read_status)
    monkeypatch.setattr(common, "clear_reading", fake.clear)
    at = AppTest.from_file(str(ROOT / "admin.py"), default_timeout=60)
    at.secrets = secrets
    at.run()
    if page:
        at.switch_page(page).run()
    if then:
        then(at)
        at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def text(at):
    return " ".join(part.proto.body for part in at.get("html"))


# ---- who gets in ----

def test_without_its_settings_the_console_says_it_is_not_set_up(monkeypatch):
    signed_in(monkeypatch, None)

    at = run(monkeypatch, secrets={"admin": {"allowed": ["member@example.com"]}})

    page = text(at)
    assert "not set up" in page and not at.button
    assert "[auth] client_id" in page and "[admin] github_token" in page and "[admin] allowed" not in page


def test_a_sign_in_block_with_an_empty_field_counts_as_not_set_up(monkeypatch):
    signed_in(monkeypatch, None)

    at = run(monkeypatch, secrets={**SECRETS, "auth": {**SECRETS["auth"], "client_secret": ""}})

    page = text(at)
    assert "Missing or empty: [auth] client_secret." in page   # named, and only that one
    assert "t0ken" not in page   # names only, never a value


def test_someone_not_signed_in_is_offered_google_sign_in_and_github_is_not_read(monkeypatch):
    signed_in(monkeypatch, None)
    github = GitHub()

    at = run(monkeypatch, github)

    assert [b.label for b in at.button] == ["Sign in with Google"] and github.asked == 0


def test_someone_not_on_the_list_is_told_so_and_github_is_not_read(monkeypatch):
    signed_in(monkeypatch, "stranger@example.com")
    github = GitHub()

    at = run(monkeypatch, github)

    assert "stranger@example.com, which is not on the list" in text(at)
    assert [b.label for b in at.button] == ["Sign out"] and github.asked == 0


def test_a_signed_in_name_is_shown_as_plain_text(monkeypatch):
    signed_in(monkeypatch, "member@example.com", name="<b>Member</b>")

    assert "Signed in as <b>&lt;b&gt;Member&lt;/b&gt;</b>" in text(run(monkeypatch))


# ---- the pages ----

def test_the_summary_puts_what_needs_attention_first_and_the_status_bar_counts_it(monkeypatch):
    signed_in(monkeypatch, "member@example.com")

    page = text(run(monkeypatch))

    assert page.index("Needs attention") < page.index("At a glance") < page.index("Recent events")
    assert "Archive: news: failed: 6 of 44 sources" in page and "Update orbit data is turned off on GitHub" in page
    assert "candidate sources do not answer" in page and "No decisions waiting" in page
    assert "1 job failing" in page and "1 turned off" in page and "0 waiting for a decision" in page


def test_the_jobs_page_lists_every_job_with_its_schedule_in_words(monkeypatch):
    signed_in(monkeypatch, "member@example.com")

    page = text(run(monkeypatch, page="console/jobs.py"))

    for words in ("Archive: documents", "daily 00:30", "every 3 hours from 00:50", "Sundays 01:00", "Turned off",
                  "Reliability, day by day", "Run log", "failed: 6 of 44 sources"):
        assert words in page, words


def test_the_admin_console_lists_the_alerts_page(monkeypatch):
    signed_in(monkeypatch, "member@example.com")

    at = run(monkeypatch, page="console/alerts.py")

    page = text(at)
    assert "Alerts" in page and "Healthchecks.io checks" in page


def test_every_console_page_file_is_in_the_pages_list_and_every_listed_path_exists():
    listed = {entry.path for entry in pages.PAGES}
    files = {f"console/{path.name}" for path in (ROOT / "console").glob("*.py")
             if path.name not in {"__init__.py", "common.py", "pages.py"}}

    assert listed == files
    assert all((ROOT / path).exists() for path in listed)


def test_alerts_page_handles_a_malformed_healthchecks_answer(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    monkeypatch.setattr(alerts, "read_checks", lambda key: {"oops": 1})

    page = text(run(monkeypatch, page="console/alerts.py", secrets={**SECRETS, "alerts": {"key": "s3cr3t-key"}}))

    assert "Healthchecks.io did not answer" in page
    assert "Checks are not available right now." in page


def test_alerts_page_with_a_key_lists_checks_and_missing_slugs_without_showing_the_key(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    checks = [
        {"slug": "archive-documents", "name": "Archive documents", "unique_key": "u-docs", "status": "up",
         "last_ping": "2026-10-20T10:00:00Z", "next_ping": "2026-10-20T13:00:00Z"},
        {"slug": "archive-catalogues", "name": "Archive catalogues", "unique_key": "u-catalogues", "status": "up",
         "last_ping": "2026-10-20T10:00:00Z", "next_ping": "2026-10-20T13:00:00Z"},
        {"slug": "archive-orbital", "name": "Archive orbital", "unique_key": "u-orbital", "status": "up",
         "last_ping": "2026-10-20T10:00:00Z", "next_ping": "2026-10-20T13:00:00Z"},
        {"slug": "archive-social", "name": "Archive social", "unique_key": "u-social", "status": "up",
         "last_ping": "2026-10-20T10:00:00Z", "next_ping": "2026-10-20T13:00:00Z"},
        {"slug": "archive-x", "name": "Archive x", "unique_key": "u-x", "status": "up",
         "last_ping": "2026-10-20T10:00:00Z", "next_ping": "2026-10-20T13:00:00Z"},
        {"slug": "archive-launches", "name": "Archive launches", "unique_key": "u-launches", "status": "up",
         "last_ping": "2026-10-20T10:00:00Z", "next_ping": "2026-10-20T13:00:00Z"},
        {"slug": "source-record", "name": "Source record", "unique_key": "u-source-record", "status": "up",
         "last_ping": "2026-10-20T10:00:00Z", "next_ping": "2026-10-20T13:00:00Z"},
        {"slug": "registry-update", "name": "Registry update", "unique_key": "u-registry", "status": "up",
         "last_ping": "2026-10-20T10:00:00Z", "next_ping": "2026-10-20T13:00:00Z"},
        {"slug": "update-tle-data", "name": "Update TLE data", "unique_key": "u-tle", "status": "up",
         "last_ping": "2026-10-20T10:00:00Z", "next_ping": "2026-10-20T13:00:00Z"},
        {"slug": "orbit-ages", "name": "Orbit ages", "unique_key": "u-ages", "status": "up",
         "last_ping": "2026-10-20T10:00:00Z", "next_ping": "2026-10-20T13:00:00Z"},
        {"slug": "orbit-fresh", "name": "Orbit fresh", "unique_key": "u-fresh", "status": "up",
         "last_ping": "2026-10-20T10:00:00Z", "next_ping": "2026-10-20T13:00:00Z"},
        {"slug": "rinex-check", "name": "RINEX check", "unique_key": "u-rinex", "status": "up",
         "last_ping": "2026-10-20T10:00:00Z", "next_ping": "2026-10-20T13:00:00Z"},
        {"slug": "extra-watch", "name": "Extra watch", "unique_key": "u-extra", "status": "down",
         "last_ping": "2026-10-20T10:00:00Z", "next_ping": "2026-10-20T13:00:00Z"},
    ]
    flips = {"u-extra": [{"up": 0}], "u-docs": [{"up": 1}]}
    monkeypatch.setattr(alerts, "read_checks", lambda key: checks)
    monkeypatch.setattr(alerts, "read_flips", lambda key, unique_key, seconds: flips.get(unique_key, []))

    page = text(run(monkeypatch, page="console/alerts.py", secrets={**SECRETS, "alerts": {"key": "s3cr3t-key"}}))

    assert "Healthchecks.io checks" in page and "Down, last 14 days" in page
    assert "No check on Healthchecks.io for:" in page
    assert "archive-news" in page and "clock" in page
    assert "extra-watch" in page
    assert "s3cr3t-key" not in page


CONTACT_SECRETS = {**SECRETS, "admin": {**SECRETS["admin"], "contact_read_token": "c0ntact-t0ken"}}


def test_without_its_token_the_contact_inbox_says_it_is_not_connected_and_which_secret_to_set(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    monkeypatch.setattr(contact, "read_messages", lambda token: pytest.fail("the inbox was read without a token"))

    page = text(run(monkeypatch, page="console/contact.py"))

    assert "The contact inbox is not connected" in page and "[admin] contact_read_token" in page
    assert "CONTACT_READ_TOKEN" in page


THREAD = [   # newest first, as the Worker answers
    {"id": "m3", "thread": "t1", "direction": "in", "from": "Newer <newer@example.org>", "address": "newer@example.org",
     "subject": "Re: Let's <b>work</b> together", "at": "2026-11-15T16:00:00.000Z", "text": "Great, thanks.",
     "attachments": [{"id": "f-clean", "name": "plan.pdf", "size": 2048, "scan": "clean"},
                     {"id": "f-wait", "name": "data.csv", "size": 10, "scan": "pending"},
                     {"id": "f-bad", "name": "tool.docx", "size": 10, "scan": "infected", "signature": "Eicar-Test-Signature"},
                     {"name": "huge.pdf", "size": 9000000, "note": "not kept: too large"}]},
    {"id": "m2", "thread": "t1", "direction": "out", "from": "contact@opengnss.org", "address": "contact@opengnss.org",
     "to": "newer@example.org", "subject": "Re: Let's <b>work</b> together", "at": "2026-11-15T15:00:00.000Z", "text": "Happy to."},
    {"id": "m1", "thread": "t1", "direction": "in", "from": "Newer <newer@example.org>", "address": "newer@example.org",
     "subject": "Let's <b>work</b> together", "at": "2026-11-15T14:30:00.000Z", "text": "We track a constellation too.\nCan we help?"},
    {"id": "m0", "thread": "t0", "direction": "in", "from": "form@example.org", "address": "form@example.org", "via": "form",
     "subject": "", "at": "2026-11-10T09:00:00.000Z", "text": "Old note"},
]


def test_messages_are_grouped_into_threads_the_latest_activity_first():
    found = contact.threads(contact.messages(THREAD))

    assert [t["id"] for t in found] == ["t1", "t0"]
    t1, t0 = found
    assert [m["id"] for m in t1["messages"]] == ["m1", "m2", "m3"]   # oldest first
    assert (t1["correspondent"], t1["address"], t1["subject"], t1["count"], t1["form"]) == (
        "Newer <newer@example.org>", "newer@example.org", "Let's <b>work</b> together", 3, False)
    assert (t0["subject"], t0["form"]) == ("(no subject)", True)
    # a message kept before threads existed is a thread of its own
    old = contact.threads(contact.messages([{"id": "x", "from": "a@example.org", "at": "2026-11-01T00:00:00Z", "text": "Hi"}]))
    assert old[0]["id"] == "x" and old[0]["messages"][0]["direction"] == "in"


def test_each_attachment_says_where_its_scan_stands():
    states = [contact.attachment_state(a) for a in contact.messages(THREAD)[0]["attachments"]]

    assert states == [("clean", "scanned: no virus found; download it below"), ("wait", "being scanned; Read again in a few minutes"),
                      ("bad", "removed: virus found (Eicar-Test-Signature)"), ("note", "not kept: too large")]
    assert [contact.size_words(n) for n in (512, 2048, 4_404_019)] == ["512 B", "2 KB", "4.2 MB"]


def test_the_contact_inbox_shows_threads_and_opens_the_latest_oldest_message_first_escaped(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    asked = []
    monkeypatch.setattr(contact, "read_messages", lambda token: asked.append(token) or THREAD)
    monkeypatch.setattr(contact, "read_attachment", lambda token, attachment_id: asked.append(attachment_id) or b"%PDF")
    scans = []
    monkeypatch.setattr(contact, "start_scan", lambda token: scans.append(token) or "")
    streamlit.cache_data.clear()

    at = run(monkeypatch, page="console/contact.py", secrets=CONTACT_SECRETS)
    page = text(at)

    assert asked == ["c0ntact-t0ken", "f-clean"] and "c0ntact-t0ken" not in page   # only the clean file is read
    assert "Newer &lt;newer@example.org&gt;" in page and "Let&#x27;s &lt;b&gt;work&lt;/b&gt; together" in page
    assert page.count("address not verified") == 1   # the form thread, in the list
    assert page.index("We track a constellation too.\nCan we help?") < page.index("Happy to.") < page.index("Great, thanks.")
    assert 'class="c-msg out"' in page and "Sent by the team to newer@example.org" in page
    assert "being scanned; Read again in a few minutes" in page and "removed: virus found (Eicar-Test-Signature)" in page
    # a file is waiting, so opening the inbox started the scan with the console's GitHub token, and says so
    assert len(scans) == 1 and "1 waiting to be scanned for viruses: the scan started at" in page
    assert "not kept: too large" in page
    assert [b.label for b in at.get("download_button")] == ["Download plan\\.pdf (2 KB)"]   # escaped: a label is Markdown
    # replies from contact@opengnss.org are off for now: a reply from the reader's own mail, address and subject filled
    assert not at.get("text_area")
    assert [b.proto.url for b in at.get("link_button")] == ["mailto:newer@example.org?subject=Re%3A%20Let%27s%20%3Cb%3Ework%3C/b%3E%20together"]


def test_a_thread_from_the_dashboard_form_is_marked_as_not_verified_when_open(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    monkeypatch.setattr(contact, "read_messages", lambda token: THREAD)

    def open_form_thread(at):
        at.selectbox(key="contact_thread").set_value("t0")

    page = text(run(monkeypatch, page="console/contact.py", secrets=CONTACT_SECRETS, then=open_form_thread))

    assert "sent from the dashboard form; address not verified" in page and "Old note" in page


def test_a_reply_is_posted_for_the_open_thread_and_says_it_was_sent(monkeypatch):
    from evidence import contact_settings
    monkeypatch.setattr(contact_settings, "REPLIES_FROM_US", True)   # once email sending is set up
    monkeypatch.setattr(contact, "start_scan", lambda token: "")
    signed_in(monkeypatch, "member@example.com")
    monkeypatch.setattr(contact, "read_messages", lambda token: THREAD)
    monkeypatch.setattr(contact, "read_attachment", lambda token, attachment_id: b"%PDF")
    posted = []
    monkeypatch.setattr(contact, "reply", lambda token, thread, text, address: posted.append((token, thread, text, address))
                        or ("ok", f"Sent to {address}."))

    def write_and_send(at):
        at.text_area(key="contact_reply_t1").input("Thanks, we will be in touch.")
        at.button(key="contact_send_t1").click()

    at = run(monkeypatch, page="console/contact.py", secrets=CONTACT_SECRETS, then=write_and_send)

    assert posted == [("c0ntact-t0ken", "t1", "Thanks, we will be in touch.", "newer@example.org")]
    assert "Sent to newer@example.org." in text(at) and at.text_area(key="contact_reply_t1").value == ""


class Answer:
    def __init__(self, status_code, body=None):
        self.status_code, self.body = status_code, body

    def json(self):
        if self.body is None:
            raise ValueError("no JSON")
        return self.body


@pytest.mark.parametrize("answer, tone, words", [
    (Answer(201, {"ok": True}), "ok", "Sent to a@example.org."),
    (Answer(503, {"ok": False, "problem": "email sending is not set up: the Worker has no EMAIL binding"}), "bad",
     "Not sent: the inbox refused it (email sending is not set up: the Worker has no EMAIL binding)."),
    (Answer(404, {"ok": False, "problem": "no such thread"}), "bad", "Not sent: the inbox refused it (no such thread)."),
    (Answer(401), "bad", "Not sent: the inbox refused the console's token"),
    (Answer(500), "warn", "may or may not have been sent"),
    (requests.Timeout("slow"), "warn", "may or may not have been sent"),
])
def test_a_reply_carries_the_token_and_its_answer_reads_in_plain_words(monkeypatch, answer, tone, words):
    from evidence.contact_settings import REPLY_URL
    seen = {}

    def post(url, json, headers, timeout):
        seen.update(url=url, json=json, headers=headers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(contact.requests, "post", post)

    said_tone, said = contact.reply("s3cr3t-r34d", "t1", "  Hello  ", "a@example.org")
    assert said_tone == tone and words in said and "s3cr3t-r34d" not in said
    assert seen == {"url": REPLY_URL, "json": {"thread": "t1", "text": "Hello"}, "headers": {"Authorization": "Bearer s3cr3t-r34d"}}


def test_an_empty_or_too_long_reply_is_not_sent(monkeypatch):
    monkeypatch.setattr(contact.requests, "post", lambda *a, **k: pytest.fail("sent"))

    assert contact.reply("tok", "t1", "   ", "a@example.org") == ("bad", "Not sent: the reply is empty.")
    assert contact.reply("tok", "t1", "x" * 4001, "a@example.org")[1] == "Not sent: the reply is 4001 characters long; the most is 4000."


@pytest.mark.parametrize("trouble, words", [
    (requests.HTTPError("401", response=SimpleNamespace(status_code=401)), "refused the console&#x27;s token"),
    (requests.ConnectionError("down"), "did not answer"),
    ({"not": "a list"}, "not in the shape the console expects"),
    ([{"from": "a@example.org", "at": "not a time"}], "not in the shape the console expects"),
])
def test_when_the_contact_inbox_cannot_be_read_the_page_says_so_without_the_token(monkeypatch, trouble, words):
    signed_in(monkeypatch, "member@example.com")

    def read(token):
        if isinstance(trouble, Exception):
            raise trouble
        return trouble

    monkeypatch.setattr(contact, "read_messages", read)

    page = text(run(monkeypatch, page="console/contact.py", secrets=CONTACT_SECRETS))

    assert words in page and "c0ntact-t0ken" not in page


def test_an_empty_contact_inbox_says_no_message_has_arrived(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    monkeypatch.setattr(contact, "read_messages", lambda token: [])

    assert "No message has arrived yet." in text(run(monkeypatch, page="console/contact.py", secrets=CONTACT_SECRETS))


def test_the_contact_inbox_is_read_with_the_bearer_token_and_kept_at_most_five_minutes(monkeypatch):
    from evidence.console_settings import CONTACT_INBOX_URL, CONTACT_READ_EVERY_SECONDS
    seen = {}

    class Answer:
        def raise_for_status(self):
            pass

        def json(self):
            return []

    def get(url, headers, timeout):
        seen.update(url=url, headers=headers)
        return Answer()

    monkeypatch.setattr(contact.requests, "get", get)

    assert contact.read_messages("t") == [] and seen == {"url": CONTACT_INBOX_URL, "headers": {"Authorization": "Bearer t"}}
    assert CONTACT_READ_EVERY_SECONDS <= 300


def test_when_github_cannot_be_read_the_page_says_why_without_the_token(monkeypatch):
    signed_in(monkeypatch, "member@example.com")

    page = text(run(monkeypatch, GitHub(fail=requests.HTTPError("404", response=SimpleNamespace(status_code=404)))))

    assert "may not have access to that repository" in page and "t0ken" not in page


@pytest.mark.parametrize("scheme, dark_always", [("light", False), ("dark", True)])
def test_light_and_dark_can_be_chosen_and_auto_follows_the_computer(monkeypatch, scheme, dark_always):
    signed_in(monkeypatch, "member@example.com")

    def pick(at):
        at.session_state[common.CONSOLE_SCHEME_KEY] = scheme

    style = text(run(monkeypatch, then=pick))

    assert ("--pane: #0d1117" in style.split("@media")[0]) is dark_always
    assert "prefers-color-scheme" not in style


def test_the_ask_about_section_styles_follow_the_console_palette():
    css = (ROOT / "ui" / "console.css").read_text()

    for selector in ('[data-testid="stHeading"]', '[data-testid="stCaptionContainer"]',
                     '[data-testid="stAlertContainer"]', '[data-testid="stChatMessage"]',
                     '[data-testid="stChatInput"]', '[data-testid="stSpinner"]'):
        assert selector in css
    assert re.search(r'\[data-testid="stHeading"\][^{]*\{[^}]*color: var\(--ink\)', css)
    assert re.search(r'\[data-testid="stCaptionContainer"\][^{]*\{[^}]*color: var\(--muted\)', css)
    assert re.search(r'\[data-testid="stChatInputTextArea"\][^{]*\{[^}]*background: var\(--input-bg\)', css)
    assert re.search(r'\.c-sect > \.in\.flush \{[^}]*padding: 0', css)
    assert re.search(r'\[data-testid="stButtonGroup"\] \[data-baseweb="button-group"\] \{[^}]*display: flex', css)
    assert re.search(r'\.c-subhead \{[^}]*color: var\(--ink\)', css)


# ---- approvals ----

REGISTRY_PR = pr(5, ["decision: registry update"], title="Registry update from the IGS satellite metadata file",
                 body="This is a proposed update.\n\n## What changed\n- G01: slot was blank, now A1.")
FINDINGS_PR = pr(8, ["decision: registry update"], title="Weekly registry findings",
                 body=findings_body(FINDINGS_STAND_IN))


def test_approvals_list_each_waiting_item_with_its_evidence(monkeypatch):
    signed_in(monkeypatch, "member@example.com")

    at = run(monkeypatch, GitHub([REGISTRY_PR, pr(6, ["enhancement"], title="Some code change")]), page="console/approvals.py")

    page = text(at)
    assert "Registry update from the IGS satellite metadata file" in page and "Some code change" not in page
    assert "<li>G01: slot was blank, now A1.</li>" in page and "pull request 5" in page


def registry_reading(tests="passed", mergeable=True):
    from evidence.table_changes import split_diff
    from test_table_changes import DIFF
    return {"files": [{"path": path, "additions": 1, "deletions": 1, "patch": patch} for path, patch in split_diff(DIFF).items()],
            "tests": tests, "mergeable": mergeable, "sha": "sha5"}


def test_a_registry_update_reads_ask_changes_checks_unusual_then_the_decision(monkeypatch):
    signed_in(monkeypatch, "member@example.com")

    at = run(monkeypatch, GitHub([REGISTRY_PR], reviews={5: registry_reading()}), page="console/approvals.py")

    page = text(at)
    ask = "The weekly job asks to change 5 registry tables: 3 rows added, 3 changed, 1 removed."
    order = [ask, "On the dashboard: Master map", "tests passed", "no conflicts with main", "Changes, by kind",
             "<h3>Needs a look", "2 payloads not identified"]
    assert [page.index(words) for words in order] == sorted(page.index(words) for words in order)
    assert "GCAT, J. McDowell&#x27;s catalogue of space objects" in page and "https://planet4589.org/space/gcat/" in page
    assert "Changed, routine" in page and "years in service and GCAT&#x27;s date only" in page
    assert at.radio(key="choice_5")   # the decision sits with the card, before what is one step deeper
    assert [e.label for e in at.expander] == ["Each change: old and new value, and its source",
                                              "The pull request's description, by heading"]   # the line-by-line diff is on GitHub
    assert "<td>registry satellites</td><td>101</td><td>102</td>" in page   # old beside new, one step deeper


def test_checks_that_have_not_passed_are_said_in_words(monkeypatch):
    signed_in(monkeypatch, "member@example.com")

    page = text(run(monkeypatch, GitHub([REGISTRY_PR], reviews={5: registry_reading("running", None)}),
                    page="console/approvals.py"))

    assert "tests still running" in page and "GitHub is still checking for conflicts" in page


def test_without_a_reading_the_card_falls_back_to_the_description(monkeypatch):
    signed_in(monkeypatch, "member@example.com")

    page = text(run(monkeypatch, GitHub([REGISTRY_PR]), page="console/approvals.py"))

    assert "This is a proposed update." in page and "GitHub did not give its changes or checks" in page


def test_the_description_folds_by_heading_and_leaves_out_the_findings_block():
    html = admin.description_html(decisions.without_findings_block(
        "Opening line.\n\n## What changed\n- G01\n\n<!-- findings\n{\"findings\": []}\n-->\n# Other\nText"))

    assert html.startswith('<div class="pr-text"><p>Opening line.</p></div>')
    assert '<summary>What changed</summary><div class="pr-text"><ul><li>G01</li></ul></div>' in html
    assert "<summary>Other</summary>" in html and "findings" not in html


def test_approvals_show_findings_by_category_before_old_style_items(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    findings = [{**FINDINGS_STAND_IN[0], "statement": "We saw <script>alert(1)</script> in one source."},
                FINDINGS_STAND_IN[1]]
    findings_pr = {**FINDINGS_PR, "body": findings_body(findings)}
    at = run(monkeypatch, GitHub([findings_pr, REGISTRY_PR], comments={8: []}), page="console/approvals.py")

    page = text(at)
    assert "New satellite" in page and "Signal ID change" in page
    assert "Pull request 5: Registry update from the IGS satellite metadata file" in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page and "<script>alert(1)</script>" not in page


def test_each_pull_request_is_its_own_card_with_only_its_own_findings(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    other = [{**FINDINGS_STAND_IN[0], "id": "R810", "statement": "A different new satellite, R810."}]
    second = {**FINDINGS_PR, "number": 9, "title": "Second batch", "body": findings_body(other), "head": {"sha": "sha9"}}
    at = run(monkeypatch, GitHub([FINDINGS_PR, second], comments={8: [], 9: []}), page="console/approvals.py")

    page = text(at)
    order = ["Pull request 8: Weekly registry findings", "COSMOS 2620", "Pull request 9: Second batch", "R810"]
    assert [page.index(words) for words in order] == sorted(page.index(words) for words in order)
    assert page.count('class="c-pr-banner"') == 2   # one title band per pull request


def test_a_finding_stays_open_once_a_decision_on_it_is_under_way(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    at = run(monkeypatch, GitHub([FINDINGS_PR], comments={8: []}), page="console/approvals.py")
    assert not any(e.proto.expanded for e in at.expander)

    at.radio(key=f"finding_choice_8_{FINDINGS_STAND_IN[0]['id']}").set_value(APPROVE).run()

    opened = [e.label for e in at.expander if e.proto.expanded]
    assert opened == [f"{FINDINGS_STAND_IN[0]['id']}: sources, what we measured, decision"]


def test_approvals_show_a_finding_result_notice_once_at_the_top_of_the_findings_area(monkeypatch):
    signed_in(monkeypatch, "member@example.com")

    def after_read(at):
        at.session_state["admin_finding_result"] = ((8, "R809"), "ok", "Approved one finding.")

    at = run(monkeypatch, GitHub([FINDINGS_PR], comments={8: [{"body": finding_comment(APPROVE, "R809", "sha8")}]}),
             page="console/approvals.py", then=after_read)

    assert "Approved one finding." in text(at)
    assert "admin_finding_result" not in at.session_state


def test_approvals_show_a_finish_notice_and_merge_button_when_all_findings_are_approved(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    comments = {8: [{"body": finding_comment(APPROVE, "R809", "sha8")},
                    {"body": finding_comment(APPROVE, "R723", "sha8")}]}

    at = run(monkeypatch, GitHub([FINDINGS_PR], comments=comments), page="console/approvals.py")

    page = text(at)
    assert "Pull request 8: every finding is approved, but it is not merged yet." in page
    assert [b.label for b in at.button if b.key == "finish_8"] == ["Merge pull request 8"]


def test_the_finish_button_calls_finish_and_shows_its_result_notice(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    comments = {8: [{"body": finding_comment(REJECT, "R809", "sha8")},
                    {"body": finding_comment(REJECT, "R723", "sha8")}]}
    called = []
    monkeypatch.setattr(decisions, "finish", lambda *args: called.append(args) or ("ok", "Closed from Findings."))
    at = run(monkeypatch, GitHub([FINDINGS_PR], comments=comments), page="console/approvals.py")

    at.button(key="finish_8").click().run()

    token, item, who, _ = called[0]
    assert (token, item["number"], who) == ("t0ken", 8, "A Member")
    assert "Closed from Findings." in text(at)


def test_finding_statement_is_listed_once_and_expander_label_uses_the_finding_id(monkeypatch):
    signed_in(monkeypatch, "member@example.com")

    at = run(monkeypatch, GitHub([FINDINGS_PR], comments={8: []}), page="console/approvals.py")
    page = text(at)

    assert page.count(FINDINGS_STAND_IN[0]["statement"]) == 1
    assert "R809: sources, what we measured, decision" in [expander.label for expander in at.expander]


def test_the_reason_box_appears_only_once_a_choice_is_made(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    at = run(monkeypatch, GitHub([REGISTRY_PR]), page="console/approvals.py")
    assert not at.text_area

    at.radio(key="choice_5").set_value(AFTER_CHANGES).run()

    assert [t.label for t in at.text_area] == ["Reason (every decision needs one)", "Changes asked for"]


def test_recording_a_decision_passes_who_decided_and_says_what_happened(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    decided = []
    monkeypatch.setattr(decisions, "decide", lambda *args: decided.append(args) or ("ok", "Approved and merged."))
    at = run(monkeypatch, GitHub([REGISTRY_PR]), page="console/approvals.py")

    at.radio(key="choice_5").set_value(APPROVE).run()
    at.text_area(key="reason_5").set_value("Checked against the IGS file")
    at.button(key="record_5").click().run()

    token, item, choice, reason, changes, who, _ = decided[0]
    assert (token, item["number"], choice, reason, who) == ("t0ken", 5, APPROVE, "Checked against the IGS file", "A Member")
    assert "Approved and merged." in text(at)


def test_approve_on_the_screen_is_approve_in_the_record(monkeypatch):
    """The words a person reads, on the choices and on the button, against the decision that is stored."""
    signed_in(monkeypatch, "member@example.com")
    finding = FINDINGS_STAND_IN[0]["id"]
    for word, decision in (("Approve", APPROVE), ("Reject", REJECT)):
        stored = []
        monkeypatch.setattr(decisions, "decide_finding", lambda *args: stored.append(args[3]) or ("ok", "Recorded."))
        monkeypatch.setattr(decisions, "decide", lambda *args: stored.append(args[2]) or ("ok", "Recorded."))
        at = run(monkeypatch, GitHub([FINDINGS_PR, REGISTRY_PR], comments={8: []}), page="console/approvals.py")
        for choice, reason, record in ((f"finding_choice_8_{finding}", f"finding_reason_8_{finding}", f"record_finding_8_{finding}"),
                                       ("choice_5", "reason_5", "record_5")):
            shown = at.radio(key=choice)
            shown.set_value(next(kind for kind in (APPROVE, REJECT) if shown.format_func(kind).startswith(word))).run()
            at.text_area(key=reason).set_value("Checked").run()
            assert word in at.button(key=record).label
            at.button(key=record).click().run()
        assert stored == [decision, decision], word


def test_a_decision_that_cannot_go_through_is_said_beside_its_item_and_the_choice_is_kept(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    monkeypatch.setattr(decisions, "decide", lambda *args: ("warn", "Write the reason first: every decision needs one."))
    at = run(monkeypatch, GitHub([REGISTRY_PR]), page="console/approvals.py")

    at.radio(key="choice_5").set_value(APPROVE).run()
    at.button(key="record_5").click().run()

    assert "Write the reason first" in text(at) and at.radio(key="choice_5").value == APPROVE


# ---- parts that stand alone ----

def test_pull_request_text_is_read_as_plain_text_except_headings_lists_bold_and_web_links():
    html = admin.text_html('## What changed\n- **G01**: <script>x</script>\n\n'
                           '[archived copy](https://example.org/a?b=1&c=2) [bad](javascript:alert(1))\n\n    IGS line')

    assert "<h4>What changed</h4>" in html and "<li><b>G01</b>: &lt;script&gt;x&lt;/script&gt;</li>" in html
    assert '<a href="https://example.org/a?b=1&amp;c=2"' in html and 'href="javascript' not in html
    assert "<pre>IGS line</pre>" in html


def test_the_dashboard_no_longer_has_an_admin_tab():
    from ui.shell import OWN_FILTERS, PAGES

    assert "Admin" not in OWN_FILTERS and all("admin" not in path for _, path in PAGES)


def test_the_weekly_registry_job_labels_its_pull_request_and_starts_its_tests():
    registry = (ROOT / ".github/workflows/registry-update.yml").read_text()
    tests = (ROOT / ".github/workflows/tests.yml").read_text()

    assert f'--label "{LABEL_PREFIX}registry update"' in registry and "registry update" in KINDS
    assert "gh workflow run tests.yml --ref registry-update" in registry and "actions: write" in registry
    assert "workflow_dispatch:" in tests


def test_google_sign_in_keeps_its_state_with_the_installed_authlib():
    """Streamlit 1.45 passes no session; Authlib 1.6.6+ writes to one anyway, and sign-in failed with "'NoneType'
    object does not support item assignment". ui/sign_in_fix.py keeps the state in the cache, as Streamlit 1.53 does."""
    from streamlit.web.server.authlib_tornado_integration import TornadoIntegration

    from ui import sign_in_fix

    assert sign_in_fix.needed(), "Streamlit now has this fix itself: delete ui/sign_in_fix.py and its two uses"
    sign_in_fix.apply()

    class Cache:   # like Streamlit's AuthCache: a plain object, so it is never empty-and-false like a dict
        def __init__(self):
            self.kept = {}

        def get(self, key):
            return self.kept.get(key)

        def set(self, key, value, expires=None):
            self.kept[key] = value

        def delete(self, key):
            self.kept.pop(key, None)

    sign_in = TornadoIntegration("google", cache=Cache())
    sign_in.set_state_data(None, "state", {"nonce": "n"})

    assert sign_in.get_state_data(None, "state") == {"nonce": "n"}
    sign_in.clear_state_data(None, "state")
    assert sign_in.get_state_data(None, "state") is None


def test_runs_are_read_page_by_page_and_the_tests_on_main_on_their_own(monkeypatch):
    asked = []

    def ask(method, path, token, repository=None, **request):
        asked.append((path, request["params"]))
        page = request["params"].get("page", 1)
        return {"workflow_runs": [{}] * (100 if page == 1 and "archive" in path else 3)}

    monkeypatch.setattr(common.github_api, "ask", ask)

    assert len(common._runs("t", "archive.yml")) == 103 and len(common._runs("t", "tests.yml")) == 3
    assert asked[0][1]["created"].startswith(">=") and asked[1][1]["page"] == 2
    assert asked[2][1] == {"branch": "main", "event": "push", "per_page": 10}


def test_a_workflow_missing_on_github_is_named_and_the_rest_still_shows(monkeypatch):
    def ask(method, path, token, repository=None, **request):
        if path == "/commits":
            return []
        if "orbit-history" in path:
            raise requests.HTTPError("404", response=SimpleNamespace(status_code=404))
        return {"workflow_runs": [], "workflows": []}

    monkeypatch.setattr(common.github_api, "ask", ask)
    seen = common._runs_reading.__wrapped__("t") if hasattr(common._runs_reading, "__wrapped__") else common._runs_reading("t")

    assert any("orbit-history.yml" in problem for problem in seen["problems"])


def test_github_reads_comments_only_for_open_decision_pull_requests_with_findings_blocks(monkeypatch):
    called = []

    monkeypatch.setattr(decisions, "fetch_open", lambda token: [FINDINGS_PR, REGISTRY_PR, pr(9, ["enhancement"])])
    monkeypatch.setattr(decisions, "fetch_recent_closed", lambda token: [])
    monkeypatch.setattr(decisions, "fetch_comments", lambda token, number: called.append(number) or [{"id": number}])
    reviewed = []
    monkeypatch.setattr(decisions, "review_reading", lambda token, pr: reviewed.append(pr["number"]) or {"files": []})
    seen = (common._approvals_reading.__wrapped__("t") if hasattr(common._approvals_reading, "__wrapped__")
            else common._approvals_reading("t"))

    assert called == [8]
    assert seen["comments"] == {8: [{"id": 8}]}
    assert reviewed == [8, 5] and set(seen["reviews"]) == {8, 5}   # every decision pull request, no other


def test_a_pull_request_whose_changes_github_will_not_give_is_named_and_the_rest_still_shows(monkeypatch):
    monkeypatch.setattr(decisions, "fetch_open", lambda token: [REGISTRY_PR])
    monkeypatch.setattr(decisions, "fetch_recent_closed", lambda token: [])
    monkeypatch.setattr(decisions, "review_reading", lambda token, pr: (_ for _ in ()).throw(requests.ConnectionError()))
    seen = (common._approvals_reading.__wrapped__("t") if hasattr(common._approvals_reading, "__wrapped__")
            else common._approvals_reading("t"))

    assert seen["reviews"] == {} and any("pull request 5" in problem for problem in seen["problems"])


def test_a_review_reading_asks_for_files_tests_and_mergeable(monkeypatch):
    asked = []

    class Reply:
        def __init__(self, data):
            self.data, self.content = data, b"x"

        def raise_for_status(self):
            pass

        def json(self):
            return self.data

    def ask(method, url, timeout, headers, **request):
        path = url.removeprefix(f"{github_api.API}/repos/{REPOSITORY}")
        asked.append(path)
        if path.endswith("/files"):
            data = [{"filename": "registry/unidentified.csv", "additions": 1, "deletions": 0, "patch": "+1,A"}]
        elif "check-runs" in path:
            data = {"check_runs": [{"id": 1, "name": name, "status": "completed", "conclusion": "success"}
                                   for name in REQUIRED_CHECKS]}
        else:
            data = {"mergeable": True}
        return Reply(data)

    monkeypatch.setattr(github_api.requests, "request", ask)

    reading = decisions.review_reading("t", REGISTRY_PR)

    assert reading == {"files": [{"path": "registry/unidentified.csv", "additions": 1, "deletions": 0, "patch": "+1,A"}],
                       "tests": "passed", "mergeable": True, "sha": "sha5"}
    assert asked == ["/pulls/5/files", "/commits/sha5/check-runs", "/pulls/5"]


def test_the_work_page_lists_open_pull_requests_and_issues_and_finds_by_title(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    issues = [{"number": 87, "title": "Signal-to-noise per source", "user": {"login": "SumanthVarma798"}, "comments": 0,
               "created_at": "2026-10-19T16:04:46Z", "updated_at": "2026-10-19T16:04:46Z", "html_url": "https://github.com/x/issues/87",
               "labels": []},
              {"number": 47, "title": "Demo tracker", "user": {"login": "SumanthVarma798"}, "comments": 4,
               "created_at": "2026-10-10T00:00:00Z", "updated_at": "2026-10-20T07:00:00Z", "html_url": "https://github.com/x/issues/47",
               "labels": [{"name": "documentation", "color": "0075ca"}]}]
    at = run(monkeypatch, GitHub([REGISTRY_PR], issues=issues), page="console/work.py")

    page = text(at)
    assert "Registry update from the IGS satellite metadata file" in page and "waits on a decision: registry update" in page
    assert page.index("Demo tracker") < page.index("Signal-to-noise per source")   # the most recently updated first
    assert "#0075ca" in page   # each label is drawn in its own GitHub colour

    at.text_input(key="work_find").set_value("signal").run()
    assert "Signal-to-noise per source" in text(at) and "Demo tracker" not in text(at)


def test_the_summary_leads_with_one_figure_and_draws_grades_in_one_blue_ramp(monkeypatch):
    signed_in(monkeypatch, "member@example.com")

    page = text(run(monkeypatch))

    assert page.count('class="c-hero') == 1 and "things need a look" in page
    assert "var(--g-a)" in page and "var(--c-ok)\" title=\"A" not in page


def test_an_answer_github_gives_in_another_shape_is_said_plainly(monkeypatch):
    signed_in(monkeypatch, "member@example.com")

    assert "not in the shape the console expects" in text(run(monkeypatch, GitHub(fail=KeyError("workflows"))))


def test_the_hero_says_in_words_whether_any_of_it_is_failing(monkeypatch):
    signed_in(monkeypatch, "member@example.com")

    assert "things need a look, 1 of them failing" in text(run(monkeypatch))


def test_refresh_reads_github_again_and_shows_when_it_was_read(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    github = GitHub()
    at = run(monkeypatch, github)
    asked = github.asked
    assert not at.toast

    at.button(key="console_refresh").click().run()

    assert github.asked > asked
    assert at.toast and "Read again from GitHub at" in at.toast[0].value


def test_the_system_design_page_opens_with_its_picture(monkeypatch):
    signed_in(monkeypatch, "member@example.com")

    at = run(monkeypatch, page="console/design.py")

    assert "How the system works" in text(at) and at.get("iframe")


def test_the_live_pipeline_page_opens_with_its_sections_and_links(monkeypatch):
    signed_in(monkeypatch, "member@example.com")

    at = run(monkeypatch, page="console/pipeline.py")
    page = text(at)
    links = [link.label for link in at.get("page_link")]

    assert "Live pipeline" in page
    assert "Running now" in page and "Next up" in page and "Proof of work" in page
    assert "Collect official documents" in page and "Collect news" in page
    assert "Open proof" not in page
    assert at.get("iframe")
    assert links == ["Jobs", "Approvals"]


def test_the_live_pipeline_component_defaults_to_what_runs_next(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    stage_rows = live_pipeline.stages(WORKFLOWS, RUNS, jobs.run_log(LOG), [], NOW)
    upcoming = live_pipeline.what_next(stage_rows, NOW, hours=24)
    expected = upcoming[0]["key"] if upcoming else stage_rows[0]["key"]

    at = run(monkeypatch, page="console/pipeline.py")
    frame = at.get("iframe")[0].proto.srcdoc

    assert '"default_key"' in frame and expected in frame


def test_the_live_pipeline_component_defaults_to_the_stage_running_now(monkeypatch):
    class RunningGitHub(GitHub):
        def __call__(self, token):
            seen = super().__call__(token)
            seen["runs"] = [workflow_run("registry-update.yml", "2026-10-20T14:30:00Z", status="in_progress"),
                            *seen["runs"]]
            return seen

    signed_in(monkeypatch, "member@example.com")
    at = run(monkeypatch, github=RunningGitHub(), page="console/pipeline.py")
    frame = at.get("iframe")[0].proto.srcdoc

    assert '"default_key"' in frame and "registry_update" in frame


def test_the_live_pipeline_uses_clear_fallback_words_for_proof_links(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    page = text(run(monkeypatch, page="console/pipeline.py"))

    assert "GitHub run" in page and ">run</a>" not in page


def test_back_and_forward_follow_the_pages_visited_and_the_browser_own_buttons():
    trail = {"back": [], "forward": [], "at": None}
    for path in ("", "jobs", "work"):
        common.follow(trail, path)
    assert trail == {"back": ["", "jobs"], "forward": [], "at": "work"}

    common.follow(trail, "jobs")   # back one step
    assert trail == {"back": [""], "forward": ["work"], "at": "jobs"}
    common.follow(trail, "work")   # forward again
    assert trail == {"back": ["", "jobs"], "forward": [], "at": "work"}
    common.follow(trail, "jobs")
    common.follow(trail, "approvals")   # somewhere new: forward is gone
    assert trail == {"back": ["", "jobs"], "forward": [], "at": "approvals"}
    common.follow(trail, "approvals")   # the same page again (a refresh) is no step
    assert trail["back"] == ["", "jobs"]


def test_back_and_forward_show_only_when_there_is_a_page_that_way(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    at = run(monkeypatch)
    assert not [b for b in at.button if b.key in ("console_back", "console_forward")]

    at.switch_page("console/jobs.py").run()
    assert [b.key for b in at.button if b.key in ("console_back", "console_forward")] == ["console_back"]
    assert "Monitoring › <b>Jobs</b>" in text(at)

    at.button(key="console_back").click().run()
    assert "Overview › <b>Summary</b>" in text(at)
    assert [b.key for b in at.button if b.key in ("console_back", "console_forward")] == ["console_forward"]


def test_back_is_not_offered_to_a_page_that_no_longer_exists(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    at = run(monkeypatch)
    at.session_state["console_trail"] = {"back": ["gone"], "forward": [], "at": ""}

    at.run()

    assert not at.exception and not [b for b in at.button if b.key == "console_back"]


def test_sign_out_forgets_the_session_and_signs_out(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    out = []
    monkeypatch.setattr(streamlit, "logout", lambda: out.append(True))
    at = run(monkeypatch)
    at.session_state["design_chat"] = [{"role": "user", "content": "kept?"}]

    at.button(key="console_sign_out").click().run()

    assert out == [True] and "design_chat" not in at.session_state


def test_a_secrets_file_that_cannot_be_read_is_named_with_its_line(monkeypatch):
    import toml
    from streamlit.errors import StreamlitSecretNotFoundError

    class Broken:
        def get(self, *_):
            try:
                toml.loads('a = "1"\na = "2"\n')
            except toml.TomlDecodeError as reason:
                raise StreamlitSecretNotFoundError("Error parsing secrets file") from reason

    monkeypatch.setattr(streamlit, "secrets", Broken())
    said = common.missing()[0]

    assert said.startswith("a readable secrets file (Duplicate keys!") and "line 2" in said and '"2"' not in said


def test_the_inbox_token_comes_from_the_secrets_or_else_the_environment(monkeypatch):
    from evidence import contact
    monkeypatch.delenv("CONTACT_READ_TOKEN", raising=False)
    assert contact.inbox_token({}) == ""
    monkeypatch.setenv("CONTACT_READ_TOKEN", " from-env ")
    assert contact.inbox_token({}) == "from-env"
    assert contact.inbox_token({"contact_read_token": "from-secrets"}) == "from-secrets"


def test_names_from_outside_are_escaped_before_they_become_markdown_widget_labels():
    from evidence import contact
    assert contact.label_text("![x](http://attacker.example)@b.co") == (
        "\\!\\[x\\]\\(http\\://attacker\\.example\\)@b\\.co")
    source = (ROOT / "console" / "contact.py").read_text()
    assert 'contact.label_text(a["name"])' in source and 'contact.label_text(thread["address"])' in source


def test_starting_the_scan_says_plainly_when_github_will_not(monkeypatch):
    import requests as http
    from evidence import github_api

    def refuse(*args, **kwargs):
        raise http.HTTPError(response=SimpleNamespace(status_code=403))
    monkeypatch.setattr(github_api, "ask", refuse)
    assert contact.start_scan("t") == "its GitHub token may not start workflows (it needs Actions: write)"
    monkeypatch.setattr(github_api, "ask", lambda *a, **k: None)
    assert contact.start_scan("t") == ""
