"""The contact form (ui/contact.py): what it checks, its two limits, how it sends, and that it hides with nowhere to send."""
import html
import json
import os
import re
import subprocess
import threading
from collections import deque
from types import SimpleNamespace

import pytest
import requests
from streamlit.testing.v1 import AppTest

from tests.test_home import _chrome
from ui import contact
from ui.contact_settings import (BAD_ADDRESS, DATA_WANTED, DATA_WANTED_LINE, EMPTY, EMPTY_SUGGESTED, FILE_BYTES,
                                 NO_ANSWER, NOT_SET_UP, SEND, SENDS_PER_WINDOW, SESSION_COOLDOWN_SECONDS, SUGGEST_ESCAPE,
                                 SUGGEST_HEARD, SUGGEST_TAB, SUGGEST_USE, SUGGEST_USED, TEXT_CHARACTERS, TOKEN_ENV, URL_ENV, WINDOW_SECONDS)

URL = "http://localhost:8787/contact"


@pytest.fixture(autouse=True)
def nowhere_to_send(monkeypatch):
    monkeypatch.delenv(URL_ENV, raising=False)
    monkeypatch.delenv(TOKEN_ENV, raising=False)
    monkeypatch.setattr(contact.st, "secrets", {})   # never the developer's own secrets file
    contact._sent_times.clear()


def configured(monkeypatch):
    monkeypatch.setenv(URL_ENV, URL)
    monkeypatch.setenv(TOKEN_ENV, "test-write-token")


def test_the_address_and_message_are_checked_before_sending():
    assert contact.problem("a@example.org", "Hello") == ""
    for address in ("", "a@example", "not an address", "A <a@example.org>", "a@b@c.org", f"{'a' * 250}@example.org"):
        assert contact.problem(address, "Hello") == BAD_ADDRESS, address
    assert contact.problem("a@example.org", "") == EMPTY
    assert contact.problem("a@example.org", "x" * TEXT_CHARACTERS) == ""
    assert "the most is 4000" in contact.problem("a@example.org", "x" * (TEXT_CHARACTERS + 1))


def test_the_attachment_is_checked_before_sending_as_the_worker_checks_it():
    assert contact.problem("a@example.org", "Hello", [("photo.JPG", b"x")]) == ""
    assert contact.problem("a@example.org", "Hello", [("plan.pdf", b"%PDF"), ("data.csv", b"a,b")]) == (
        "there are 2 attachments; the most is 1.")   # one file a message on the form: it bounds server memory
    assert contact.problem("a@example.org", "Hello", [("setup.exe", b"x")]) == "setup.exe is not a type the form accepts."
    assert contact.problem("a@example.org", "Hello", [("pdf", b"x")]) == "pdf is not a type the form accepts."
    assert contact.problem("a@example.org", "Hello", [("a.pdf", b"x" * FILE_BYTES)]) == ""
    assert contact.problem("a@example.org", "Hello", [("a.pdf", b"x" * (FILE_BYTES + 1))]) == (
        "the attachments are 5.0 MB in all; the most is 5 MB.")


def test_a_full_inbox_for_the_day_is_said_in_plain_words(monkeypatch):
    from ui.contact_settings import DAILY_FULL
    monkeypatch.setattr(contact.requests, "post", lambda *a, **k: SimpleNamespace(status_code=429))
    assert contact.post(URL, "t", "a@example.org", "Hello") == DAILY_FULL


def test_one_visitor_waits_a_minute_between_messages():
    assert contact.session_wait(None, 1000.0) == 0
    assert contact.session_wait(1000.0, 1000.5) == SESSION_COOLDOWN_SECONDS
    assert contact.session_wait(1000.0, 1000.0 + SESSION_COOLDOWN_SECONDS) == 0


def test_every_visitor_together_sends_at_most_the_cap_in_a_window_and_old_sends_leave_it():
    times = deque([0.0] + [100.0] * (SENDS_PER_WINDOW - 1))

    assert contact.cap_wait(times, 200.0) == WINDOW_SECONDS - 200
    assert contact.cap_wait(times, float(WINDOW_SECONDS)) == 0 and len(times) == SENDS_PER_WINDOW - 1


def _attempt(times, send, last_sent=None, now=5000.0, address="a@example.org"):
    return contact.attempt(address, "Hello", last_sent, now, times, threading.Lock(), send)


def test_a_sent_message_names_the_reply_address_and_takes_a_place_under_the_cap():
    times = deque()

    assert _attempt(times, lambda a, m: "") == ("Sent. We will reply to a@example.org.", "ok")
    assert list(times) == [5000.0]


def test_a_failed_send_says_why_and_gives_its_place_back():
    times = deque()

    assert _attempt(times, lambda a, m: NO_ANSWER) == (f"Not sent: {NO_ANSWER}", "bad") and not times


def test_over_a_limit_nothing_is_sent_and_the_visitor_is_told_when_to_try_again():
    never = lambda a, m: pytest.fail("sent over a limit")   # noqa: E731

    words, status = _attempt(deque(), never, last_sent=4990.0)
    assert status == "warn" and "another in 50 seconds" in words
    words, status = _attempt(deque([4000.0] * SENDS_PER_WINDOW), never)
    assert status == "warn" and "Try again in 44 minutes" in words
    assert _attempt(deque(), never, address="nope")[1] == "bad"


class Answer:
    def __init__(self, status_code, body=None):
        self.status_code, self.body = status_code, body

    def json(self):
        if self.body is None:
            raise ValueError("no JSON")
        return self.body


@pytest.mark.parametrize("answer, words", [
    (Answer(201, {"ok": True}), ""),
    (Answer(400, {"ok": False, "problem": "text is empty"}), "the inbox refused it (text is empty)."),
    (Answer(400), "the inbox refused it (no reason given)."),
    (Answer(401), NOT_SET_UP),
    (Answer(500), NO_ANSWER),
    (requests.ConnectionError("down"), NO_ANSWER),
])
def test_a_post_carries_the_token_and_its_answer_reads_in_plain_words(monkeypatch, answer, words):
    seen = {}

    def post(url, json, headers, timeout):
        seen.update(url=url, json=json, headers=headers, timeout=timeout)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(contact.requests, "post", post)

    said = contact.post(URL, "tok", "a@example.org", "Hi")
    assert said == words and "tok" not in said
    assert seen == {"url": URL, "json": {"from": "a@example.org", "text": "Hi"},
                    "headers": {"Authorization": "Bearer tok"}, "timeout": 10}


def test_attachments_go_with_the_message_as_base64(monkeypatch):
    seen = {}
    monkeypatch.setattr(contact.requests, "post", lambda url, json, headers, timeout: seen.update(json=json) or Answer(201))

    assert contact.post(URL, "tok", "a@example.org", "Hi", [("note.txt", b"hello")]) == ""
    assert seen["json"]["attachments"] == [{"name": "note.txt", "content": "aGVsbG8="}]


def test_config_comes_from_the_environment_or_else_the_secrets(monkeypatch):
    assert contact.config() is None
    monkeypatch.setattr(contact.st, "secrets", {"contact": {"url": "https://feeds.example/contact", "token": "from-secrets"}})
    assert contact.config() == ("https://feeds.example/contact", "from-secrets")
    monkeypatch.setattr(contact.st, "secrets", {"contact": {"url": "https://feeds.example/contact", "token": ""}})
    assert contact.config() is None   # half set up is not set up
    configured(monkeypatch)
    assert contact.config() == (URL, "test-write-token")   # the environment wins over the secrets


def _page():
    from ui import contact

    contact.section("library_contact", "library")


def test_with_nowhere_to_send_no_form_is_drawn():
    at = AppTest.from_function(_page).run()

    assert not at.checkbox and not at.text_input and not at.text_area


def _press_send(monkeypatch, said):
    configured(monkeypatch)
    posted = []
    monkeypatch.setattr(contact, "post", lambda url, token, a, m, files: posted.append((url, a, m, files)) or said)
    at = AppTest.from_function(_page).run()
    assert [box.label for box in at.checkbox] == ["**Contact us** write to the team; only the team reads it, and we reply by email"]
    at.text_input(key="contact_library_address").input(" a@example.org ")
    at.text_area(key="contact_library_message").input("Hello team")
    at.button[0].click().run()
    return at, posted


def test_sending_from_the_form_says_so_and_empties_the_fields(monkeypatch):
    at, posted = _press_send(monkeypatch, "")

    assert posted == [(URL, "a@example.org", "Hello team", [])]
    assert any("Sent. We will reply to a@example.org." in h.proto.body for h in at.get("html"))
    assert at.text_input(key="contact_library_address").value == "" and at.text_area(key="contact_library_message").value == ""


def test_a_failed_send_keeps_what_was_typed_and_says_why(monkeypatch):
    at, _ = _press_send(monkeypatch, NO_ANSWER)

    assert any(f"Not sent: {NO_ANSWER}" in h.proto.body and 'class="notice bad"' in h.proto.body for h in at.get("html"))
    assert at.text_area(key="contact_library_message").value == "Hello team"


# ---- "Data that would improve this": the note on a page, and its ready message, a suggestion until the reader takes it ----

def _noted_page():
    from ui import contact

    contact.data_wanted("health", "NavIC")


NOTED, READY = DATA_WANTED[("health", "NavIC")]


def _suggested_form():   # the dialog's form as a note opens it: AppTest runs the whole page, never a dialog's own rerun
    import streamlit as st

    from ui import contact
    from ui.contact_settings import DATA_WANTED

    if "opened" not in st.session_state:
        st.session_state["opened"] = True
        contact.reset("footer", DATA_WANTED[("health", "NavIC")][1])
    contact.form("footer")


def _form_with_suggestion(monkeypatch):
    configured(monkeypatch)
    posted = []
    monkeypatch.setattr(contact, "post", lambda url, token, a, m, files: posted.append((a, m)) or "")
    return AppTest.from_function(_suggested_form).run(), posted


def _send_button(at):
    return next(b for b in at.button if b.label == SEND)


def test_a_note_opens_the_contact_form_with_its_ready_message_as_a_grey_suggestion_only(monkeypatch):
    configured(monkeypatch)
    at = AppTest.from_function(_noted_page).run()
    assert [b.label for b in at.button] == [DATA_WANTED_LINE.format(data=NOTED)] and not at.text_area   # a line, no form yet
    at.button[0].click().run()

    message = at.text_area(key="contact_footer_message")
    assert message.placeholder == READY and message.value == ""
    assert any(contact.suggestion_hint(READY) in h.proto.body for h in at.get("html"))


def test_an_unused_suggestion_is_never_sent_as_the_readers_message(monkeypatch):
    at, posted = _form_with_suggestion(monkeypatch)

    at.text_input(key="contact_footer_address").input("a@example.org")
    _send_button(at).click().run()

    assert posted == []
    assert any(EMPTY_SUGGESTED in h.proto.body for h in at.get("html"))   # and says the grey text is not a message
    assert at.text_area(key="contact_footer_message").placeholder == READY   # still there to be used


def test_once_a_message_is_sent_its_suggestion_is_gone(monkeypatch):
    at, posted = _form_with_suggestion(monkeypatch)

    at.text_input(key="contact_footer_address").input("a@example.org")
    at.text_area(key="contact_footer_message").input("I have it, for 2026")   # used and edited, or written afresh
    _send_button(at).click().run()

    assert posted == [("a@example.org", "I have it, for 2026")]
    assert at.text_area(key="contact_footer_message").placeholder == ""
    assert not any("contact-use" in h.proto.body for h in at.get("html"))


def test_the_foots_own_button_opens_the_form_without_the_last_notes_suggestion(monkeypatch):
    def page():
        from ui import contact, shell

        contact.data_wanted("health", "NavIC")
        shell.footer()

    configured(monkeypatch)
    at = AppTest.from_function(page).run()
    at.button(key="data_wanted_health_NavIC").click().run()
    assert at.text_area(key="contact_footer_message").placeholder == READY
    at.button(key="contact_open").click().run()

    assert at.text_area(key="contact_footer_message").placeholder == ""


def test_a_note_is_drawn_only_where_the_table_has_one_and_there_is_somewhere_to_send(monkeypatch):
    def page():
        from ui import contact

        contact.data_wanted("health", "NavIC")
        contact.data_wanted("health", "Galileo")

    assert not AppTest.from_function(page).run().button
    configured(monkeypatch)
    assert len(AppTest.from_function(page).run().button) == 1


def test_every_ready_message_can_be_sent_as_it_is_and_fits_the_field_on_a_phone():
    for (spot, name), (data, message) in DATA_WANTED.items():
        assert contact.problem("a@example.org", message) == "", (spot, name)
        assert len(message) <= 160, (spot, name)   # four lines of the field at 320 px: grey text cannot be scrolled
        assert data[0].islower() or data.split()[0] in ("NavIC", "QZSS", "GLONASS"), (spot, name)   # it follows a colon


# A stand-in for Streamlit's dialog: it closes on its X, on a press outside it and, as the real one, when Escape is let go.
# Each step is a key, or the name of a thing done; after each: [the message held to send, grey text, line under it, open, asked, focused].
_STEPS = """<script>
const $ = s => document.querySelector(s), log = [];
const box = document.createElement("div");
box.setAttribute("role", "dialog");
box.innerHTML = '<button aria-label="Close">x</button><div class="st-key-contact_form_footer"><input type="text">' +
  '<textarea></textarea>HINT<div data-testid="stFormSubmitButton"><button>send</button></div></div>';
const field = box.querySelector("textarea");
let held = "";   // what Streamlit holds, and would send: it hears of the field only through its input event
field.addEventListener("input", () => { held = field.value; });
field.placeholder = READY;
document.addEventListener("keyup", e => { if (e.key === "Escape") box.remove(); });
document.addEventListener("click", e => { if (!box.contains(e.target) && !$(".contact-ask")?.contains(e.target)) box.remove(); });
box.firstChild.addEventListener("click", () => box.remove());
const press = key => {
  const on = document.activeElement, all = { key, bubbles: true, cancelable: true };
  const free = on.dispatchEvent(new KeyboardEvent("keydown", all));
  if (key === "Tab" && free) $('[data-testid="stFormSubmitButton"] button').focus();   // the browser's own move
  document.activeElement.dispatchEvent(new KeyboardEvent("keyup", all));
};
const acts = {
  type: () => { field.setRangeText("m", 0, 0, "end"); field.dispatchEvent(new Event("input", { bubbles: true })); },
  wipe: () => { field.value = ""; field.dispatchEvent(new Event("input", { bubbles: true })); },
  address: () => { box.querySelector("input").value = "a@example.org"; },
  use: () => $(".contact-use button").click(),
  outside: () => $("#page").click(),
  clear: () => $(".contact-ask .clear").click(),
  redraw: () => box.remove(),   // the page is drawn again, and the dialog goes with whatever is in it
  reopen: () => { box.querySelector(".contact-ask")?.remove(); document.body.append(box); },   // drawn new, with no question in it
};
document.body.append(box);
setTimeout(() => {
  field.focus();
  for (const step of STEPS) {
    acts[step] ? acts[step]() : press(step);
    log.push([held, field.placeholder, $(".contact-use")?.textContent ?? "", box.isConnected, !!$(".contact-ask"),
              document.activeElement.className || document.activeElement.tagName]);
  }
  document.title = JSON.stringify(log);
}, 50);
</script>"""


@pytest.fixture
def steps(tmp_path):
    if not _chrome() and not os.environ.get("CI"):
        pytest.skip("needs Chrome, to press the keys")

    def run(*names):
        page = tmp_path / "form.html"
        page.write_text("<!doctype html><title></title><body><button id=page>page</button>" + contact.SUGGESTION + contact.CLOSE_GUARD
                        + _STEPS.replace("HINT", contact.suggestion_hint(READY)).replace("READY", json.dumps(READY))
                        .replace("STEPS", json.dumps(names)))
        said = subprocess.run([_chrome(), "--headless", "--disable-gpu", "--dump-dom", "--virtual-time-budget=2000",
                               f"--user-data-dir={tmp_path / 'profile'}", page.as_uri()],
                              capture_output=True, text=True, timeout=60).stdout
        return json.loads(html.unescape(said.split("<title>")[1].split("</title>")[0]))
    return run


def test_tab_takes_the_suggestion_and_the_next_tab_leaves_the_field(steps):
    assert steps("Tab", "Tab") == [[READY, "", SUGGEST_USED, True, False, "TEXTAREA"],
                                   [READY, "", SUGGEST_USED, True, False, "BUTTON"]]


def test_escape_puts_the_suggestion_away_with_the_form_still_open_and_tab_then_leaves(steps):
    assert steps("Escape", "Tab") == [["", "", "", True, False, "TEXTAREA"], ["", "", "", True, False, "BUTTON"]]
    assert steps("Escape", "Escape")[1][3] is False   # with nothing typed, the second one closes the form


def test_a_screen_reader_hears_the_suggestion_with_how_to_take_it_and_how_to_leave_it_out():
    heard = html.unescape(re.sub(r"<[^>]+>", "", contact.suggestion_hint(READY)))   # the field's description
    assert heard == f"{SUGGEST_HEARD.format(message=READY)} {SUGGEST_TAB}. {SUGGEST_ESCAPE}. {SUGGEST_USE}"
    hidden = contact.suggestion_hint(READY).replace(f'<span class="tab">{SUGGEST_TAB}</span>', "")   # all a phone hides: it has no Tab key
    assert "tab" not in "".join(re.findall('class="([^"]*)"', hidden))
    assert 'field.setAttribute("aria-describedby", hint.id)' in contact.SUGGESTION


def test_typing_replaces_the_suggestion_for_good(steps):
    typed, _, left = steps("type", "wipe", "Tab")
    assert typed[:3] == ["m", "", ""]
    assert left[0] == "" and left[5] == "BUTTON"   # the emptied field does not catch Tab again


def test_the_button_takes_the_suggestion_without_the_question_on_closing(steps):
    assert steps("address", "use")[1][:5] == [READY, "", SUGGEST_USED, True, False]


def test_escape_with_something_typed_asks_and_escape_again_goes_back_to_it(steps):
    asked, other, back = steps("type", "Escape", "Tab", "Escape")[1:]
    assert asked[3:] == [True, True, "send"] and other[5] == "clear"
    assert back == ["m", "", "", True, False, "TEXTAREA"]


def test_the_question_never_outlives_the_form_it_asks_about(steps):
    assert steps("type", "outside", "clear")[-1][3:5] == [False, False]
    # drawn again with the question up: the page's own buttons still work, and the next closing asks afresh
    assert steps("type", "outside", "redraw", "outside", "wipe", "reopen", "type", "outside")[-1][3:5] == [True, True]
