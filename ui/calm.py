"""Shared calm card helpers.

Cards, their floating details and detail rows share one structure, so every surface
can use the same CSS and close behavior.
"""
from html import escape

import streamlit.components.v1 as components


def _words(value, html=False):
    return str(value or "") if html else escape(str(value or ""))


def dot(tone, filled=True, dashed=False):
    shape = "filled" if filled else "hollow"
    extra = " dashed" if dashed else ""
    return f'<i class="calm-dot {escape(tone)} {shape}{extra}" aria-hidden="true"></i>'


def value(words, tone="", filled=True, dashed=False, html=False):
    shown = _words(words, html=html)
    if not tone:
        return shown
    return f'<span class="calm-value-dot">{dot(tone, filled, dashed=dashed)}<span>{shown}</span></span>'


def row(label, shown, label_html=False, value_html=False, row_class=""):
    """One hairline row: its label, then its words. With no label the words take the whole row (a sentence)."""
    classes = f"calm-list-row {row_class}".strip()
    if not label:
        return f'<div class="{classes} calm-list-text">{_words(shown, html=value_html)}</div>'
    return (f'<div class="{classes}"><span class="calm-list-label">{_words(label, html=label_html)}</span>'
            f'<span class="calm-list-value">{_words(shown, html=value_html)}</span></div>')


def section(title, rows):
    body = "".join(rows)
    return f'<section class="calm-list-section"><h5>{escape(title)}</h5>{body}</section>'


def list_html(sections):
    return f'<div class="calm-list">{"".join(sections)}</div>'


def detail_head(title, close_attr="data-calm-close"):
    return (f'<div class="calm-detail-head"><b>{escape(title)}</b>'
            f'<button type="button" class="calm-done" {close_attr}>Done</button></div>')


_SCRIPT = """<script>
const page = window.parent.document;
if (!page.getElementById("calm-links-1")) {
  const script = page.createElement("script"); script.id = "calm-links-1";
  script.textContent = `document.addEventListener("click", event => {
    const close = event.target.closest && event.target.closest(".calm-scrim, [data-calm-close]");
    if (!close) return;
    const card = close.closest(".calm-card");
    if (!card) return;
    event.preventDefault();
    const active = document.activeElement;
    if (active && card.contains(active) && typeof active.blur === "function") active.blur();
    else if (typeof card.blur === "function") card.blur();
  });
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape") return;
    const active = document.activeElement;
    const card = active && active.closest && active.closest(".calm-card");
    if (!card) return;
    if (typeof active.blur === "function") active.blur();
    else if (typeof card.blur === "function") card.blur();
  });`;
  page.head.appendChild(script);
}
</script>"""


def links():
    """Install close behavior for calm cards once per page."""
    components.html(_SCRIPT, height=0)
