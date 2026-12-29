"""A figure that arrives while the reader waits: a dim 00 holds its place, then it counts up to its value in ones.

The page has the real value from the start, so it is simply there for a screen reader, for a reader who asks for less
motion, and where scripts do not run. ui/theme.css draws the 00 (.to-come) and the count (.figure.counting).
"""
from html import escape

import streamlit.components.v1 as components

# A figure that took longer than this to work out counts up when it comes; a quicker one is simply there.
SEEN_WAIT = 0.3   # seconds
# The count shows every whole number: this long each, or one frame where the screen is slower (17 ms at 60 Hz), and
# longer when there are few, so that a count to 2 is seen too.
STEP = 10         # milliseconds
BEHIND = 17       # milliseconds: a number has had its time by then, and where frames are fewer the count goes on by the clock
AT_LEAST = 800    # milliseconds, the whole count

TO_COME = '<span class="to-come" aria-hidden="true">00</span>'   # the place of a figure still being worked out


def figure(value, key, waited):
    """A number in words, whole or with decimals (it then counts in its last decimal). Taking the place of a 00 the reader has seen (`waited`) it counts up from 0, and later on
    from the value it had to a new one; `key` says which figure of the page it is. Never for a missing value: that is "no
    data"; nor for the y of "x of y", or half way it would say "8 of 8". One with a thousands comma does not count."""
    return f'<span class="figure" data-figure="{escape(key)}"{" data-waited" if waited else ""}>{value}</span>'


# Run once in the page: counts a figure from one number to the next in ones of its last digit, one a frame. A page too busy to draw 60 frames
# a second shows fewer of the numbers, and the last one at its usual time. What was shown last is kept for the visit: the
# same value again does nothing.
_SCRIPT = """<script>
const page = window.parent.document;
if (!page.getElementById("count-up")) {
  const script = page.createElement("script"); script.id = "count-up";
  script.textContent = `{
    const shown = {};
    const count = (figure, start0, end0) => {
      const places = (figure.textContent.split(".")[1] || "").length, unit = 10 ** places;
      const from = Math.round(start0 * unit), to = Math.round(end0 * unit);
      if (from === to) return;
      const by = Math.sign(to - from), each = Math.max(__STEP__, __AT_LEAST__ / Math.abs(to - from)), ring = figure.closest(".gauge");
      const start = performance.now(), due = now => Math.min(Math.abs(to - from), Math.floor((now - start) / Math.max(__BEHIND__, each)));
      let n = from, next = start + each;
      const show = () => { figure.dataset.n = (n / unit).toFixed(places); if (ring) ring.style.setProperty("--turn", (from ? 270 : 270 * n / to) + "deg"); };
      const tick = now => {
        if (!figure.isConnected) return;
        if (now >= next) {
          const done = Math.max(Math.abs(n - from) + 1, due(now)); n = from + by * done; next = start + each * (done + 1);
          if (n === to) return figure.classList.remove("counting");
          show();
        }
        requestAnimationFrame(tick);
      };
      show(); figure.classList.add("counting"); requestAnimationFrame(tick);
    };
    const arrived = figure => {
      const key = figure.dataset.figure, to = Number(figure.textContent), from = "waited" in figure.dataset ? 0 : shown[key] ?? to;
      shown[key] = to;
      if (from !== to && isFinite(to) && isFinite(from) && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) count(figure, from, to);
    };
    // one that came before this script did: it counts if it took the place of a 00, else it has been read and stays
    document.querySelectorAll(".figure").forEach(figure => "waited" in figure.dataset ? arrived(figure) : shown[figure.dataset.figure] = Number(figure.textContent));
    new MutationObserver(changes => changes.forEach(change => change.addedNodes.forEach(node => {
      if (node.querySelectorAll) [node, ...node.querySelectorAll(".figure")].filter(e => e.matches(".figure")).forEach(arrived);
    }))).observe(document.body, {childList: true, subtree: true});
  }`;
  page.head.appendChild(script);
}
</script>""".replace("__STEP__", str(STEP)).replace("__BEHIND__", str(BEHIND)).replace("__AT_LEAST__", str(AT_LEAST))


def watch():
    """Once per page, before its first figure is drawn."""
    components.html(_SCRIPT, height=0)
