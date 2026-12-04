"""The contact form: a visitor's email address and message, sent to the team's private contact inbox.

Drawn in the footer of every page and on the Library page, each in a section (ui/reveal.py), with widget keys from a
prefix so the two do not collide. With nothing configured to send to, nothing is drawn. Words and limits are in
ui/contact_settings.py.
"""
import base64
import math
import os
import re
import threading
import time
from collections import deque

import requests
import streamlit as st
import streamlit.components.v1 as components

from ui import reveal, surfaces
from ui.contact_settings import (
    ADDRESS_CHARACTERS, ADDRESS_LABEL, ADDRESS_PLACEHOLDER, BAD_ADDRESS, CAP_WAIT, EMPTY, FILE_BYTES, FILE_TYPE, FILE_TYPES,
    DAILY_FULL, FILES, FILES_HELP, FILES_LABEL, FILES_TOO_LARGE, MESSAGE_LABEL, NO_ANSWER, NOT_SENT, NOT_SET_UP, REFUSED,
    SECRETS_SECTION, SEND, SEND_TIMEOUT_SECONDS, SENDS_PER_WINDOW, SENT, SESSION_COOLDOWN_SECONDS, TOO_MANY_FILES,
    SESSION_WAIT, SUMMARY, TEXT_CHARACTERS, TITLE, TOKEN_ENV, TOKEN_KEY, TOO_LONG, URL_ENV, URL_KEY, WINDOW_SECONDS,
    CLOSE_ASK, CLOSE_CLEAR, CLOSE_SEND,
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


def problem(address, message, files=()):
    """Why the form cannot be sent as typed, in plain words, or "" when it can. Address and message already trimmed;
    `files` are (name, bytes) pairs."""
    if len(address) > ADDRESS_CHARACTERS or not _ADDRESS.fullmatch(address):
        return BAD_ADDRESS
    if not message:
        return EMPTY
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


def attempt(address, message, last_sent, now, times, lock, send, files=()):
    """(words, status) for one press of Send: checks the message and its files, then both limits, then sends with
    `send`. A send that fails gives its place under the cap back."""
    why, status = problem(address, message, files), "bad"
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
                            lambda a, m: post(*settings, a, m, files), files)
    st.session_state[status_key] = (words, status)
    if status == "ok":   # in the button's callback, so the fields can still be emptied before they are drawn
        st.session_state[LAST_SENT] = now
        st.session_state[address_key] = st.session_state[message_key] = ""
        st.session_state[f"contact_{prefix}_files_round"] = st.session_state.get(f"contact_{prefix}_files_round", 0) + 1


def form(prefix):
    """The form and, after a press of Send, what became of it. Nothing when there is nowhere to send."""
    if not config():
        return
    address_key, message_key, status_key = _keys(prefix)
    with st.container(key=f"contact_form_{prefix}"):
        with st.form(f"contact_{prefix}_form", border=False):
            st.text_input(ADDRESS_LABEL, key=address_key, max_chars=ADDRESS_CHARACTERS, placeholder=ADDRESS_PLACEHOLDER,
                          autocomplete="email")
            st.text_area(MESSAGE_LABEL, key=message_key, max_chars=TEXT_CHARACTERS)
            st.file_uploader(FILES_LABEL, type=FILE_TYPES, key=_files_key(prefix), help=FILES_HELP)
            st.form_submit_button(SEND, on_click=_send, args=(prefix,), icon=":material/send:")
        if status_key in st.session_state:
            surfaces.show(surfaces.notice(*st.session_state[status_key], inline=True))


def reset(prefix):
    """Empty the form before it opens: what was typed and not sent is cleared, as the warning on closing said."""
    address_key, message_key, status_key = _keys(prefix)
    st.session_state[address_key] = st.session_state[message_key] = ""
    st.session_state.pop(status_key, None)
    st.session_state[f"contact_{prefix}_files_round"] = st.session_state.get(f"contact_{prefix}_files_round", 0) + 1


@st.dialog(TITLE, width="large")
def dialog(prefix):
    """The form in a dialog over the page (ui/theme.css dims the page behind it and fades it in). Closing it with
    something typed asks first: CLOSE_GUARD, put on the page once by guard()."""
    form(prefix)


def guard():
    """Once per page: closing the contact dialog (its X, a click outside it, Esc) with anything typed or attached asks
    first, "Send it instead" or "Close and clear". Streamlit's dialog has no hook for its closing, so this listens in
    the page itself; with nothing typed it closes at once."""
    components.html(CLOSE_GUARD, height=0)


# Put in the page itself (window.parent) once: while the contact dialog is open and holds anything, a press on its X, a
# press outside it or Esc is held back and a small box asks first. "Close and clear" lets that one close through;
# "Send it instead" presses the form's Send. The words come from ui/contact_settings.py.
CLOSE_GUARD = """<script>
(function () {
  const doc = window.parent.document;
  if (doc.__contactGuard) return;
  doc.__contactGuard = true;
  const WORDS = __WORDS__;
  let through = false, asking = null;
  const open = () => [...doc.querySelectorAll('[role="dialog"]')].find(d => d.querySelector('[class*="st-key-contact_form_"]'));
  const filled = d => [...d.querySelectorAll('input, textarea')].some(e => e.type !== "file" && e.type !== "hidden" && e.value.trim())
    || !!d.querySelector('[data-testid="stFileUploaderFile"]');
  const closeButton = d => d.querySelector('button[aria-label="Close"]');
  function ask(d) {
    if (asking) return;
    asking = doc.createElement("div");
    asking.className = "contact-ask";
    asking.setAttribute("role", "alertdialog");
    asking.setAttribute("aria-modal", "true");
    asking.innerHTML = '<div class="contact-ask-box"><p></p><div><button type="button" class="send"></button>' +
                       '<button type="button" class="clear"></button></div></div>';
    asking.querySelector("p").textContent = WORDS.ask;
    asking.querySelector(".send").textContent = WORDS.send;
    asking.querySelector(".clear").textContent = WORDS.clear;
    const done = () => { asking.remove(); asking = null; };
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
    doc.body.appendChild(asking);
    asking.querySelector(".send").focus();
  }
  function hold(event, kind) {
    if (through) return;
    if (asking) { if (!asking.contains(event.target)) { event.stopPropagation(); event.preventDefault(); } return; }
    const d = open();
    if (!d || !filled(d)) return;
    const onX = kind !== "key" && event.target.closest && event.target.closest('button[aria-label="Close"]') && d.contains(event.target);
    const outside = kind !== "key" && !d.contains(event.target);
    const esc = kind === "key" && event.key === "Escape";
    if (!(onX || outside || esc)) return;
    event.stopPropagation();
    event.preventDefault();
    if (kind !== "down") ask(d);
  }
  doc.addEventListener("mousedown", e => hold(e, "down"), true);
  doc.addEventListener("click", e => hold(e, "click"), true);
  doc.addEventListener("keydown", e => hold(e, "key"), true);
})();
</script>""".replace("__WORDS__", __import__("json").dumps({"ask": CLOSE_ASK, "send": CLOSE_SEND, "clear": CLOSE_CLEAR}))


def section(key, prefix, open=False):
    """The form in a section titled "Contact us" (closed unless open), or nothing when there is nowhere to send."""
    if config():
        reveal.section(key, TITLE, SUMMARY, lambda: form(prefix), open=open)
