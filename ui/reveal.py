"""The one expandable section: a header that says what is inside, a chevron, and the details under it.

Every page reads top to bottom in the same order: the headline count, then the tiles or the picture, always in
view; then the details, each in one of these sections. Notices (warnings) go to the notices inbox behind its bell
(ui/notices.py). Every table sits in a section. Tables open closed, except each page's one most important table,
which opens by default:
  Overview         the "Measured against limits" table of the first orbit type for NavIC, QZSS and BeiDou-3, and of the
                   satellites picked under Compare; its sections open one at a time (OVERVIEW)
  Station-keeping  none: each satellite's pattern is a picture, always in view; the score's table is a detail
  Geometry         position quality by place; in "Sky and ground", when each satellite is in view (the question asked)
                   and each satellite's node under plane spacing
  Library          the count per system, and the lifecycles (a picture, not a table)
  Master map       none: the map is the page

The header is a checkbox drawn as a header row: Tab reaches it, Space opens and closes it, and a screen reader
hears "checked" for open. What the reader opened or closed is kept for the session, so a section stays as they
left it on every visit. The body is always on the page and only hidden by height, so it opens and closes in 200 ms
(ui/theme.css), at once for a reader who asks for reduced motion. A click reruns the header alone, as a fragment.
"""
import re
from contextlib import nullcontext

import streamlit as st

from ui import dates, surfaces, tooltip
from ui.theme import ORDINALS_KEY

HELP_TITLE = "Need help reading this page?"
OVERVIEW = "overview"   # the group of the Overview's sections, its help included: one open at a time
MEMORY = "reveal_open"   # session_state: {section key: open}
_REDRAW = "reveal_redraw"   # session_state: set when a lazy section is opened, so the page draws its body
# Characters Streamlit's markdown would read as formatting, a colour, an icon or a formula.
_MARKDOWN = re.compile(r"([\\`*_{}\[\]()#+\-.!|~<>$:])")


def _markdown_text(text):
    return _MARKDOWN.sub(r"\\\1", text)


def label(title, summary=""):
    """The header's words as Streamlit markdown: the title in bold, then the one-line summary."""
    words = f"**{_markdown_text(title)}**" + (f" {_markdown_text(summary)}" if summary else "")
    return dates.plain(words) if st.session_state.get(ORDINALS_KEY) else words


def count(n, word):
    """'1 satellite', '8 satellites': for summaries."""
    return f"{n} {word}{'' if n == 1 else 's'}"


def body(body_html):
    """The details' markup, padded inside the section."""
    return f'<div class="rv-body">{body_html}</div>'


def section(key, title, summary, body_html, open=False, group=None, lazy=False):
    """Draw one section. key must be unique on the page; open is the state until the reader changes it.
    body_html may instead be a function that draws a component frame there.

    group: sections of one group open one at a time. The page's script (links()) closes the others in the browser
    the moment one opens, each by its own header, so all move at once and no page run is waited for.
    lazy: a heavy body (a large frame) is drawn only while the section is open; opening it draws the page again,
    the body showing a loading bar until it arrives."""
    key = re.sub(r"\W", "_", key)
    shown = st.session_state.get(MEMORY, {}).get(key, open)
    with st.container(key=f"rvg_{re.sub(r'[^A-Za-z0-9]', '', group)}__{key}") if group else nullcontext():
        with st.container(key=f"rv_{key}"):
            _header(key, label(title, summary), open, lazy)
            if lazy and not shown:
                st.html(body(surfaces.skeleton()))
            else:
                body_html() if callable(body_html) else st.html(body(body_html))


def anchor(key):
    """A section's key as section() writes it, for a link to it: <a href="#key" data-open="key"> (see links).
    The href may name the id of one entry inside the section instead; the link then goes to that entry."""
    return re.sub(r"\W", "_", key)


# Run once in the page itself: opening a section of a group closes the group's others, and a link with data-open opens
# that section (by its own header, so the state stays the reader's) and brings it into view. st.html drops scripts, so
# a frame of no height adds it to the page.
_LINKS_SCRIPT = """<script>
const page = window.parent.document;
if (!page.getElementById("reveal-links-7")) {   // a new id with each change, so an open page takes the new one
  const script = page.createElement("script"); script.id = "reveal-links-7";
  script.textContent = `document.addEventListener("click", event => {
    // on the click, not the change: Streamlit's checkbox is controlled, so by "change" it reads unchecked again until
    // its own state comes back; on the click it already reads the state the reader asked for
    const input = event.target;
    if (!(input instanceof HTMLInputElement) || !input.checked) return;
    const grouped = input.closest("[class*='st-key-rvx_']") && input.closest("[class*='st-key-rvg_']");
    if (!grouped) return;
    const group = [...grouped.classList].find(name => name.startsWith("st-key-rvg_")).split("__")[0];
    setTimeout(() => document.querySelectorAll("[class*='" + group + "__']").forEach(other => {
      const header = other !== grouped && other.querySelector("[class*='st-key-rvx_'] input");
      if (header && header.checked) header.click();   // closed by its own header, so its state stays the reader's
    }), 0);
    if (!event.isTrusted) return;   // opened by a link (below), which goes to it itself
    hold(grouped);
  }, true);
  // a card's rows that open one at a time (details of one name: the browser closes the others itself)
  document.addEventListener("click", event => {
    const row = event.target.closest && !event.target.closest("a") && event.target.closest("details[name] > summary");
    if (!row || row.parentElement.open) return;
    front(row.parentElement); hold(row);
  }, true);
  // one that closes above moves the page: hold the header the reader clicked where it is until it has closed
  function hold(header) {
    const main = header.closest("[data-testid='stMain']"), top = header.getBoundingClientRect().top, until = performance.now() + 450;
    const step = () => {
      if (main) main.scrollTop += header.getBoundingClientRect().top - top;
      if (performance.now() < until) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  function front(row) { const turned = row.querySelector(".nut-flip"); if (turned) turned.checked = false; }   // opened on its content, not on the method
  document.addEventListener("click", event => {
    const link = event.target.closest && event.target.closest("a[data-open]");
    if (!link) return;
    const key = link.dataset.open, header = document.querySelector(".st-key-rvx_" + key + " input");
    const section = document.querySelector(".st-key-rv_" + key);
    if (!section) return;
    event.preventDefault();
    if (header && !header.checked) header.click();
    // the link's own address may name one entry inside the section: go to that one, and light it
    const named = document.getElementById(link.getAttribute("href").slice(1));
    const entry = named && section.contains(named) ? named : null, to = entry || section;
    shut(link, link.closest(".tt-card"));   // a link in a tooltip: its card closes, or a phone's sheet covers the entry
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    // centred, where a reader who scrolled there would hold it to read; a section taller than the window shows its top
    const go = () => to.scrollIntoView({behavior: calm ? "auto" : "smooth",
                                        block: to.offsetHeight < innerHeight ? "center" : "start"});
    setTimeout(() => {   // again, once, where the page grew on the way (a chart still drawing) and left it out of view
      const at = to.getBoundingClientRect();
      if (at.bottom < 0 || at.top > innerHeight) go();
    }, 1400);
    setTimeout(() => {
      go();
      if (entry) light(entry);
    }, 260);
  });
  // a dot of the Risk card (data-row): open its plane, on its satellites, at that satellite's row
  document.addEventListener("click", event => {
    const dot = event.target.closest && event.target.closest("a[data-row]"), row = dot && document.getElementById(dot.dataset.row);
    const plane = row && row.closest("details");
    if (!plane) return;
    event.preventDefault();
    plane.open = true;
    front(plane);
    shut(dot, dot.nextElementSibling);
    row.scrollIntoView({behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "center"});
    light(row);
  });
  // turned over, a long list becomes a few tiles: keep its heading in view, or the reader is left below them
  document.addEventListener("change", event => {
    const more = event.target.matches(".nut-flip") && event.target.closest("details.opens");
    if (more && more.getBoundingClientRect().top < 96) more.scrollIntoView({block: "start"});
  });
  // a tooltip closes until the reader's next move after the scroll: a tapped card can stay hovered on a phone
  function shut(link, card) {
    if (!card) return;
    link.blur(); card.style.display = "none";
    setTimeout(() => ["pointermove", "pointerdown", "keydown"].forEach(
      kind => document.addEventListener(kind, () => { card.style.display = ""; }, {once: true, capture: true})), 900);
  }
  function light(entry) {
    if (!entry.hasAttribute("tabindex")) entry.tabIndex = -1;
    entry.focus({preventScroll: true});   // the keyboard goes on from the entry; a card opens its window on it
    entry.classList.add("lit"); setTimeout(() => entry.classList.remove("lit"), 1600);
  }`;
  page.head.appendChild(script);
}
</script>"""


def links():
    """On this page, close a group's other sections when one opens, and make every link with data-open open its section
    and go to it. Once per page, on every page with a group or such a link."""
    import streamlit.components.v1 as components
    components.html(_LINKS_SCRIPT, height=0)


def help_foot(key, entry):
    """A tooltip's foot (ui/tooltip.py foot): a link that opens this page's help, `key`, at the entry whose id is `entry`."""
    return tooltip.foot(HELP_TITLE, entry, anchor(key))


def footer(key, summary, body_html, title=HELP_TITLE, group=None):
    """A page's help, at its foot and set apart from the details above it (a groove across, then a pressed panel with
    a ? before its title; ui/theme.css): one look on every page that has one."""
    with st.container(key="help_" + re.sub(r"\W", "_", key)):
        section(key, title, summary, body_html, group=group)


@st.fragment
def _header(key, text, default, lazy=False):
    widget = f"rvx_{key}"
    st.session_state[widget] = st.session_state.setdefault(MEMORY, {}).get(key, default)
    st.checkbox(text, key=widget, on_change=_remember, args=(key, widget, lazy))
    if st.session_state.pop(_REDRAW, False):   # a lazy body was opened: the page draws it
        st.rerun()


def _remember(key, widget, lazy=False):
    opened = st.session_state[MEMORY][key] = st.session_state[widget]
    if opened and lazy:
        st.session_state[_REDRAW] = True
