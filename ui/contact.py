"""The contact form: a visitor's email address and message, sent to the team's private contact inbox.

Drawn in the footer of every page and on the Library page, each in a section (ui/reveal.py), with widget keys from a
prefix so the two do not collide. With nothing configured to send to, nothing is drawn. Words and limits are in
ui/contact_settings.py.

data_wanted() is a line under a card that names data we do not have and opens the same dialog with a ready message. That
message is the field's placeholder, so it is never the reader's until they take it (SUGGESTION).
"""
import base64
import json
import math
import os
import re
import threading
import time
from collections import deque
from html import escape

import requests
import streamlit as st
import streamlit.components.v1 as components

from ui import reveal, surfaces
from ui.contact_settings import (
    ADDRESS_CHARACTERS, ADDRESS_LABEL, ADDRESS_PLACEHOLDER, BAD_ADDRESS, CAP_WAIT, EMPTY, FILE_BYTES, FILE_TYPE, FILE_TYPES,
    DAILY_FULL, FILES, FILES_HELP, FILES_LABEL, FILES_TOO_LARGE, MESSAGE_LABEL, NO_ANSWER, NOT_SENT, NOT_SET_UP, REFUSED,
    SECRETS_SECTION, SEND, SEND_TIMEOUT_SECONDS, SENDS_PER_WINDOW, SENT, SESSION_COOLDOWN_SECONDS, TOO_MANY_FILES,
    SESSION_WAIT, SUMMARY, TEXT_CHARACTERS, TITLE, TOKEN_ENV, TOKEN_KEY, TOO_LONG, URL_ENV, URL_KEY, WINDOW_SECONDS,
    CLOSE_ASK, CLOSE_CLEAR, CLOSE_SEND, DATA_WANTED, DATA_WANTED_LINE, EMPTY_SUGGESTED, SUGGEST_ESCAPE, SUGGEST_HEARD,
    SUGGEST_TAB, SUGGEST_USE, SUGGEST_USED,
)

LAST_SENT = "contact_last_sent"   # session_state: when this visitor last sent, from either form
_ADDRESS = re.compile(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+")   # as the Worker checks it


def config():
    """(url, token) from the server's env or secrets, else None."""
    url, token = os.environ.get(URL_ENV), os.environ.get(TOKEN_ENV)
    if url and token:
        return url, token
    try:
        section = st.secrets[SECRETS_SECTION]
        url, token = section[URL_KEY], section[TOKEN_KEY]
        return (url, token) if url and token else None
    except Exception:
        return None


def problem(address, message, files=(), empty=EMPTY):
    """Why the form cannot be sent as typed, in plain words, or "" when it can. Address and message already trimmed;
    `files` are (name, bytes) pairs; `empty`: what to say of no message."""
    if len(address) > ADDRESS_CHARACTERS or not _ADDRESS.fullmatch(address):
        return BAD_ADDRESS
    if not message:
        return empty
    if len(message) > TEXT_CHARACTERS:
        return TOO_LONG.format(length=len(message), limit=TEXT_CHARACTERS)
    if len(files) > FILES:
        return TOO_MANY_FILES.format(count=len(files))
    for name, _ in files:
        if "." not in name or name.rpartition(".")[2].lower() not in FILE_TYPES:
            return FILE_TYPE.format(name=name)
    if (size := sum(len(data) for _, data in files)) > FILE_BYTES:
        return FILES_TOO_LARGE.format(size=f"{size / 1024 / 1024:.1f}")
    return ""


def session_wait(last_sent, now):
    """Whole seconds this visitor must still wait before sending again; 0 when they may."""
    return 0 if last_sent is None else max(0, math.ceil(last_sent + SESSION_COOLDOWN_SECONDS - now))


def cap_wait(times, now):
    """Whole seconds until the shared cap has room again; 0 when it has. `times` (a deque, oldest first) loses the
    sends that have left the window."""
    while times and times[0] <= now - WINDOW_SECONDS:
        times.popleft()
    return 0 if len(times) < SENDS_PER_WINDOW else math.ceil(times[0] + WINDOW_SECONDS - now)


@st.cache_resource
def _sent_times():
    # ponytail: one server process holds the count, so a restart (each deploy restarts it) or a second
    # process starts it afresh; a count kept by the Worker (a Durable Object) if abuse ever gets past this
    return deque(), threading.Lock()


def post(url, token, address, message, files=()):
    """Send one message, with its (name, bytes) files. "" when the inbox kept it, else why not, in plain words. Never
    says the token."""
    body = {"from": address, "text": message}
    if files:
        body["attachments"] = [{"name": name, "content": base64.b64encode(data).decode()} for name, data in files]
    try:
        answer = requests.post(url, json=body,
                               headers={"Authorization": f"Bearer {token}"}, timeout=SEND_TIMEOUT_SECONDS)
    except requests.RequestException:
        return NO_ANSWER
    if answer.status_code == 201:
        return ""
    if answer.status_code == 400:
        try:
            said = str(answer.json().get("problem") or "")
        except (ValueError, AttributeError):
            said = ""
        return REFUSED.format(problem=said or "no reason given")
    if answer.status_code == 429:
        return DAILY_FULL
    return NOT_SET_UP if answer.status_code == 401 else NO_ANSWER


def attempt(address, message, last_sent, now, times, lock, send, files=(), empty=EMPTY):
    """(words, status) for one press of Send: checks the message and its files, then both limits, then sends with
    `send`. A send that fails gives its place under the cap back."""
    why, status = problem(address, message, files, empty), "bad"
    if not why and (wait := session_wait(last_sent, now)):
        why, status = SESSION_WAIT.format(seconds=wait), "warn"
    if not why:
        with lock:
            wait = cap_wait(times, now)
            if not wait:
                times.append(now)
        if wait:
            why, status = CAP_WAIT.format(minutes=math.ceil(wait / 60)), "warn"
        elif why := send(address, message):
            with lock:
                if now in times:
                    times.remove(now)
    return (NOT_SENT.format(why=why), status) if why else (SENT.format(address=address), "ok")


def _keys(prefix):
    return f"contact_{prefix}_address", f"contact_{prefix}_message", f"contact_{prefix}_status"


def _suggestion_key(prefix):
    """session_state: the ready message this form was opened with, shown in grey until the reader takes it."""
    return f"contact_{prefix}_suggestion"


def _files_key(prefix):
    """The uploader's key. Streamlit cannot empty an uploader, so a sent message moves it to a new, empty one."""
    return f"contact_{prefix}_files_{st.session_state.get(f'contact_{prefix}_files_round', 0)}"


def _send(prefix):
    address_key, message_key, status_key = _keys(prefix)
    settings = config()
    if not settings:
        return
    address, message, now = st.session_state[address_key].strip(), st.session_state[message_key].strip(), time.time()
    times, lock = _sent_times()
    chosen = st.session_state.get(_files_key(prefix))
    files = [(chosen.name, chosen.getvalue())] if chosen else []
    words, status = attempt(address, message, st.session_state.get(LAST_SENT), now, times, lock,
                            lambda a, m: post(*settings, a, m, files), files,
                            EMPTY_SUGGESTED if st.session_state.get(_suggestion_key(prefix)) else EMPTY)
    st.session_state[status_key] = (words, status)
    if status == "ok":   # in the button's callback, so the fields can still be emptied before they are drawn
        st.session_state[LAST_SENT] = now
        st.session_state[address_key] = st.session_state[message_key] = ""
        st.session_state.pop(_suggestion_key(prefix), None)
        st.session_state[f"contact_{prefix}_files_round"] = st.session_state.get(f"contact_{prefix}_files_round", 0) + 1


def form(prefix):
    """The form and, after a press of Send, what became of it. Nothing when there is nowhere to send."""
    if not config():
        return
    address_key, message_key, status_key = _keys(prefix)
    suggestion = st.session_state.get(_suggestion_key(prefix))
    with st.container(key=f"contact_form_{prefix}"):
        with st.form(f"contact_{prefix}_form", border=False):
            st.text_input(ADDRESS_LABEL, key=address_key, max_chars=ADDRESS_CHARACTERS, placeholder=ADDRESS_PLACEHOLDER,
                          autocomplete="email")
            st.text_area(MESSAGE_LABEL, key=message_key, max_chars=TEXT_CHARACTERS, placeholder=suggestion)
            if suggestion:
                surfaces.show(suggestion_hint(suggestion))
            st.file_uploader(FILES_LABEL, type=FILE_TYPES, key=_files_key(prefix), help=FILES_HELP)
            st.form_submit_button(SEND, on_click=_send, args=(prefix,), icon=":material/send:")
        if status_key in st.session_state:
            surfaces.show(surfaces.notice(*st.session_state[status_key], inline=True))


def reset(prefix, suggestion=None):
    """Empty the form before it opens: what was typed and not sent is cleared, as the warning on closing said.
    `suggestion`: a ready message to show in grey, for the reader to take or type over."""
    address_key, message_key, status_key = _keys(prefix)
    st.session_state[address_key] = st.session_state[message_key] = ""
    st.session_state.pop(status_key, None)
    st.session_state[_suggestion_key(prefix)] = suggestion
    st.session_state[f"contact_{prefix}_files_round"] = st.session_state.get(f"contact_{prefix}_files_round", 0) + 1


@st.dialog(TITLE, width="large")
def dialog(prefix):
    """The form in a dialog over the page (ui/theme.css dims the page behind it and fades it in). Closing it with
    something typed asks first: CLOSE_GUARD, put on the page once by guard()."""
    form(prefix)


@st.fragment   # a click opens the dialog at once, without drawing the page again
def data_wanted(spot, name=""):
    """The line under a card that names the data that would improve it for constellation `name` ("" for a card of several), and opens the contact
    dialog with a ready message when clicked. Nothing where DATA_WANTED (ui/contact_settings.py) has no line for it, or
    there is nowhere to send."""
    if (spot, name) not in DATA_WANTED or not config():
        return
    data, message = DATA_WANTED[spot, name]
    if st.button(DATA_WANTED_LINE.format(data=data), key=f"data_wanted_{spot}_{name}", type="tertiary", on_click=reset,
                 args=("footer", message)):
        dialog("footer")


def guard():
    """Once per page: the ready message's keys and button (SUGGESTION), and the question on closing: closing the contact
    dialog (its X, a click outside it, Esc) with anything typed or attached asks first, "Send it instead" or "Close and
    clear". Streamlit's dialog has no hook for its closing, so this listens in the page itself; with nothing typed it
    closes at once."""
    components.html(SUGGESTION + CLOSE_GUARD, height=0)


def suggestion_hint(suggestion):
    """The line under a message field that holds a suggestion. SUGGESTION finds it by its class and works it. It also
    describes the field to a screen reader: the suggestion, then how to take it and how to leave it out."""
    return (f'<div class="contact-use" id="contact-use" role="status"><span class="sr">{escape(SUGGEST_HEARD.format(message=suggestion))} </span>'
            f'<span class="tab">{escape(SUGGEST_TAB)}</span><span class="sr tab">. {escape(SUGGEST_ESCAPE)}. </span>'
            f'<button type="button">{escape(SUGGEST_USE)}</button></div>')


# Put in the page itself (window.parent) once. The suggestion is the message field's placeholder: the browser drops it at
# the first letter typed, and it is never part of the form. Tab in the empty field, or a press on the line's button, writes
# it in as ordinary text; Escape or typing puts it away for good. From then on Tab and Escape do what they always do.
# It goes before CLOSE_GUARD, whose Escape would otherwise ask about closing first.
SUGGESTION = """<script>
(function () {
  const doc = window.parent.document;
  if (doc.__contactSuggestion) return;
  doc.__contactSuggestion = true;
  const FORM = '[class*="st-key-contact_form_"]', USED = __USED__;
  const finePointer = window.parent.matchMedia("(pointer: fine)").matches;
  const fieldOf = hint => hint.closest(FORM).querySelector("textarea");
  // the hint of a message field whose suggestion still waits, or nothing
  function waiting(field) {
    if (!field || field.tagName !== "TEXTAREA" || field.value || !field.placeholder) return null;
    const form = field.closest(FORM);
    return form && form.querySelector(".contact-use:not(.done)");
  }
  function finish(field, hint, words) {
    hint.classList.add("done");
    hint.textContent = words;
    field.placeholder = "";
  }
  function use(field, hint) {
    const words = field.placeholder;
    finish(field, hint, USED);
    field.setRangeText(words, 0, 0, "end");
    field.dispatchEvent(new Event("input", { bubbles: true }));   // how Streamlit hears of it
  }
  doc.addEventListener("keydown", event => {
    const field = event.target, hint = waiting(field);
    if (!hint || event.isComposing || event.shiftKey || event.ctrlKey || event.altKey || event.metaKey) return;
    if (event.key !== "Tab" && event.key !== "Escape") return;
    event.preventDefault();
    event.stopImmediatePropagation();
    if (event.key === "Tab") return use(field, hint);
    finish(field, hint, "");
    doc.__contactEscape = true;
  }, true);
  // the dialog closes as Escape is let go: not when its press was taken here or by CLOSE_GUARD
  doc.addEventListener("keyup", event => {
    if (event.key !== "Escape" || !doc.__contactEscape) return;
    doc.__contactEscape = false;
    event.stopImmediatePropagation();
  }, true);
  doc.addEventListener("input", event => {
    const field = event.target, form = field.tagName === "TEXTAREA" && field.closest(FORM);
    const hint = form && form.querySelector(".contact-use:not(.done)");
    if (hint) finish(field, hint, "");
  }, true);
  doc.addEventListener("click", event => {
    const hint = event.target.closest && event.target.closest(".contact-use button") && event.target.closest(".contact-use");
    const field = hint && fieldOf(hint);
    if (!field || !waiting(field)) return;
    event.stopImmediatePropagation();   // the button goes with the line: CLOSE_GUARD would take this for a press outside
    use(field, hint);
    if (finePointer) return field.focus();
    hint.tabIndex = -1;   // on a phone the keyboard would cover the form: the focus stays on the line, which says it is filled in
    hint.focus();
  }, true);
  // each time the form opens with a suggestion: the line describes the field, and the cursor is in it, so Tab works at once
  new MutationObserver(() => {
    const hint = doc.querySelector(".contact-use:not(.ready)"), field = hint && fieldOf(hint);
    if (!field) return;
    hint.classList.add("ready");
    field.setAttribute("aria-describedby", hint.id);
    if (finePointer) setTimeout(() => field.focus(), 0);
  }).observe(doc.body, { childList: true, subtree: true });
})();
</script>""".replace("__USED__", json.dumps(SUGGEST_USED))

# Put in the page itself (window.parent) once: while the contact dialog is open and holds anything, a press on its X, a
# press outside it or Esc is held back and a small box asks first. "Close and clear" lets that one close through;
# "Send it instead" presses the form's Send. The words come from ui/contact_settings.py.
CLOSE_GUARD = """<script>
(function () {
  const doc = window.parent.document;
  if (doc.__contactGuard) return;
  doc.__contactGuard = true;
  const WORDS = __WORDS__;
  let through = false, asking = null, back = null;   // back: where the cursor was when the question came up
  const open = () => [...doc.querySelectorAll('[role="dialog"]')].find(d => d.querySelector('[class*="st-key-contact_form_"]'));
  const filled = d => [...d.querySelectorAll('input, textarea')].some(e => e.type !== "file" && e.type !== "hidden" && e.value.trim())
    || !!d.querySelector('[data-testid="stFileUploaderFile"]');
  const closeButton = d => d.querySelector('button[aria-label="Close"]');
  const done = () => { asking.remove(); asking = null; };
  function ask(d) {
    if (asking) return;
    back = doc.activeElement;
    asking = doc.createElement("div");
    asking.className = "contact-ask";
    asking.setAttribute("role", "alertdialog");
    asking.setAttribute("aria-modal", "true");
    asking.innerHTML = '<div class="contact-ask-box"><p></p><div><button type="button" class="send"></button>' +
                       '<button type="button" class="clear"></button></div></div>';
    asking.querySelector("p").textContent = WORDS.ask;
    asking.querySelector(".send").textContent = WORDS.send;
    asking.querySelector(".clear").textContent = WORDS.clear;
    asking.querySelector(".send").addEventListener("click", () => {
      done();
      const send = d.querySelector('[data-testid="stFormSubmitButton"] button');
      if (send) send.click();
    });
    asking.querySelector(".clear").addEventListener("click", () => {
      done();
      through = true;
      const x = closeButton(d);
      if (x) x.click();
      setTimeout(() => { through = false; }, 400);
    });
    d.appendChild(asking);   // inside the dialog, which takes the focus back from anything outside it
    asking.querySelector(".send").focus();
  }
  function hold(event, kind) {
    if (through) return;
    if (asking && !asking.isConnected) asking = null;   // the page was drawn again and took the dialog with it
    if (asking) {
      const key = kind === "key" && event.key;
      if (key !== "Tab" && key !== "Escape" && asking.contains(event.target)) return;
      event.stopPropagation();
      event.preventDefault();
      if (key === "Tab") {   // between its two buttons
        const [send, clear] = asking.querySelectorAll("button");
        (doc.activeElement === send ? clear : send).focus();
      } else if (key === "Escape") {   // back to the form, with nothing lost
        doc.__contactEscape = true;
        done();
        back.focus();
      }
      return;
    }
    const d = open();
    if (!d || !filled(d)) return;
    const onX = kind !== "key" && event.target.closest && event.target.closest('button[aria-label="Close"]') && d.contains(event.target);
    const outside = kind !== "key" && !d.contains(event.target);
    const esc = kind === "key" && event.key === "Escape";
    if (!(onX || outside || esc)) return;
    event.stopPropagation();
    event.preventDefault();
    if (esc) doc.__contactEscape = true;
    if (kind !== "down") ask(d);
  }
  doc.addEventListener("mousedown", e => hold(e, "down"), true);
  doc.addEventListener("click", e => hold(e, "click"), true);
  doc.addEventListener("keydown", e => hold(e, "key"), true);
})();
</script>""".replace("__WORDS__", json.dumps({"ask": CLOSE_ASK, "send": CLOSE_SEND, "clear": CLOSE_CLEAR}))


def section(key, prefix, open=False):
    """The form in a section titled "Contact us" (closed unless open), or nothing when there is nowhere to send."""
    if config():
        reveal.section(key, TITLE, SUMMARY, lambda: form(prefix), open=open)
