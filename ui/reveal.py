"""The one expandable section: a header that says what is inside, a chevron, and the details under it.

Every page reads top to bottom in the same order: the headline count, then the tiles or the picture, always in
view; then the details, each in one of these sections. Notices (warnings) go to the notices inbox behind its bell
(ui/notices.py). Every table sits in a section. Tables open closed, except each page's one most important table,
which opens by default:
  Overview         the "Measured against limits" table: one per orbit type for NavIC, QZSS and BeiDou-3, one for every
                   satellite for BeiDou-3 MEO, GPS, GLONASS and Galileo, one for the satellites picked under Compare
  Station-keeping  burns per satellite
  Geometry         position quality by place; in "Sky and ground", when each satellite is in view (the question asked)
  Library          the count per system, and the lifecycles (a picture, not a table)
  Master map       none: the map is the page

The header is a checkbox drawn as a header row: Tab reaches it, Space opens and closes it, and a screen reader
hears "checked" for open. What the reader opened or closed is kept for the session, so a section stays as they
left it on every visit. The body is always on the page and only hidden by height, so it opens and closes in 200 ms
(ui/theme.css), at once for a reader who asks for reduced motion. A click reruns the header alone, as a fragment.
"""
import re

import streamlit as st

MEMORY = "reveal_open"   # session_state: {section key: open}
GROUPS = "reveal_groups"   # session_state: {group: [section keys]}, the sections of which one opens at a time
_REDRAW = "reveal_redraw"   # session_state: set when opening one section closed others, so the page is drawn again
# Characters Streamlit's markdown would read as formatting, a colour, an icon or a formula.
_MARKDOWN = re.compile(r"([\\`*_{}\[\]()#+\-.!|~<>$:])")


def _markdown_text(text):
    return _MARKDOWN.sub(r"\\\1", text)


def label(title, summary=""):
    """The header's words as Streamlit markdown: the title in bold, then the one-line summary."""
    return f"**{_markdown_text(title)}**" + (f" {_markdown_text(summary)}" if summary else "")


def count(n, word):
    """'1 satellite', '8 satellites': for summaries."""
    return f"{n} {word}{'' if n == 1 else 's'}"


def body(body_html):
    """The details' markup, padded inside the section."""
    return f'<div class="rv-body">{body_html}</div>'


def section(key, title, summary, body_html, open=False, group=None):
    """Draw one section. key must be unique on the page; open is the state until the reader changes it.
    body_html may instead be a function that draws a component frame there. Sections given the same group open one
    at a time: opening one closes the others (for large, independent sections read one by one)."""
    key = re.sub(r"\W", "_", key)
    if group:
        members = st.session_state.setdefault(GROUPS, {}).setdefault(group, [])
        if key not in members:
            members.append(key)
    with st.container(key=f"rv_{key}"):
        _header(key, label(title, summary), open, group)
        body_html() if callable(body_html) else st.html(body(body_html))


def anchor(key):
    """A section's key as section() writes it, for a link to it: <a href="#key" data-open="key"> (see links)."""
    return re.sub(r"\W", "_", key)


# Run once in the page itself: a link with data-open opens that section (by its own header, so the state stays the
# reader's) and brings it into view. st.html drops scripts, so a frame of no height adds it to the page.
_LINKS_SCRIPT = """<script>
const page = window.parent.document;
if (!page.getElementById("reveal-links")) {
  const script = page.createElement("script"); script.id = "reveal-links";
  script.textContent = `document.addEventListener("click", event => {
    const link = event.target.closest && event.target.closest("a[data-open]");
    if (!link) return;
    const key = link.dataset.open, header = document.querySelector(".st-key-rvx_" + key + " input");
    const section = document.querySelector(".st-key-rv_" + key);
    if (!section) return;
    event.preventDefault();
    if (header && !header.checked) header.click();
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    setTimeout(() => section.scrollIntoView({behavior: calm ? "auto" : "smooth", block: "start"}), 260);
  });`;
  page.head.appendChild(script);
}
</script>"""


def links():
    """Make every link with data-open on the page open its section and go to it (once per page is enough)."""
    import streamlit.components.v1 as components
    components.html(_LINKS_SCRIPT, height=0)


def footer(key, summary, body_html, title="Need help reading this page?"):
    """A page's help, at its foot and set apart from the details above it (a groove across, then a pressed panel with
    a ? before its title; ui/theme.css): one look on every page that has one."""
    with st.container(key="help_" + re.sub(r"\W", "_", key)):
        section(key, title, summary, body_html)


@st.fragment
def _header(key, text, default, group=None):
    widget = f"rvx_{key}"
    st.session_state[widget] = st.session_state.setdefault(MEMORY, {}).get(key, default)
    st.checkbox(text, key=widget, on_change=_remember, args=(key, widget, group))
    if st.session_state.pop(_REDRAW, False):   # the others' headers are fragments of their own: draw the page again
        st.rerun()


def _remember(key, widget, group=None):
    opened = st.session_state[MEMORY][key] = st.session_state[widget]
    if opened and group:
        for other in st.session_state.get(GROUPS, {}).get(group, []):
            if other != key and st.session_state.get(f"rvx_{other}"):   # open, by the reader or by default
                st.session_state[MEMORY][other] = False
                st.session_state[_REDRAW] = True
