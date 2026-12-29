"""ui/count_up.py: a figure that arrives while the reader waits."""
import json
import shutil
import subprocess

import pytest

from ui import count_up


def test_the_page_has_the_value_from_the_start_and_only_a_waited_one_counts_up(monkeypatch):
    monkeypatch.undo()   # tests/conftest.py replaces figure() by its value
    assert count_up.figure(48, "GPS", waited=False) == '<span class="figure" data-figure="GPS">48</span>'
    assert count_up.figure(48, "GPS", waited=True) == '<span class="figure" data-figure="GPS" data-waited>48</span>'


# The script as the page runs it, on a screen that draws a frame every `gap` ms, the first after a `stall`: [time, number shown] at each change.
_SCREEN = """
const [code, from, to, gap, stall] = JSON.parse(require("fs").readFileSync(0));
let now = 0, frame = null, arrive; const drawn = [];
const figure = {isConnected: true, dataset: {figure: "x"}, textContent: String(to), closest: () => null, matches: () => true, querySelectorAll: () => [],
                classList: {add: () => {}, remove: () => drawn.push([now, to])}};
globalThis.performance = {now: () => now}; globalThis.requestAnimationFrame = f => { frame = f; };
globalThis.MutationObserver = class { constructor(f) { arrive = f; } observe() {} };
globalThis.document = {getElementById: () => null, createElement: () => ({}), head: {appendChild: s => (0, eval)(s.textContent)}, body: {},
                       querySelectorAll: () => [{dataset: {figure: "x"}, textContent: String(from)}]};
globalThis.window = {parent: {document}, matchMedia: () => ({matches: false})};
(0, eval)(code);
figure.dataset = new Proxy(figure.dataset, {set: (all, key, n) => { all[key] = n; if (key === "n") drawn.push([now, Number(n)]); return true; }});
arrive([{addedNodes: [figure]}]);
while (frame && now < 60000) { const f = frame; frame = null; now += now ? gap : gap + stall; f(now); }
console.log(JSON.stringify(drawn));
"""


def drawn(start, end, a_second, stall=0):
    code = count_up._SCRIPT.replace("<script>", "").replace("</script>", "")
    done = subprocess.run(["node", "-e", _SCREEN], input=json.dumps([code, start, end, 1000 / a_second, stall]), capture_output=True, text=True, check=True)
    return json.loads(done.stdout)


needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs Node")


@needs_node
@pytest.mark.parametrize("start, end", [(0, 89), (89, 82), (0, 2)])
@pytest.mark.parametrize("a_second", [60, 120])
def test_on_a_normal_screen_every_number_is_shown_in_ones(start, end, a_second):
    shown = drawn(start, end, a_second)
    assert [n for _, n in shown] == list(range(start, end + 1) if end > start else range(start, end - 1, -1))
    assert 780 <= shown[-1][0] <= 1520   # 89 numbers take 1.5 s at 60 frames a second, and no count less than 0.8 s


@needs_node
@pytest.mark.parametrize("start, end", [(0, 89), (89, 82), (0, 2)])
@pytest.mark.parametrize("a_second", [1, 4, 20])
def test_where_frames_are_few_the_count_still_ends_at_its_usual_time(start, end, a_second):
    """28 Dec: Home showed 12 for BeiDou-3, which is 89, for over 10 seconds on a page drawn once a second."""
    shown, usual = drawn(start, end, a_second), drawn(start, end, 60)[-1][0]
    assert shown[-1][1] == end and shown[-1][0] <= usual + 1000 / a_second + 20   # at the first frame after its time
    assert all((b - a) * (end - start) > 0 for (_, a), (_, b) in zip(shown, shown[1:]))   # never back, never past the value


@needs_node
@pytest.mark.parametrize("waited, first", [(True, 0), (False, None)])
def test_a_figure_drawn_before_the_script_came_counts_when_it_took_the_place_of_a_00(waited, first):
    """29 Dec: NavIC and QZSS come so fast that they were simply there, while the other four counted up."""
    early = _SCREEN.replace('querySelectorAll: () => [{dataset: {figure: "x"}, textContent: String(from)}]', "querySelectorAll: () => [figure]")
    early = early.replace('dataset: {figure: "x"}, textContent: String(to)', 'dataset: {figure: "x"' + (', waited: ""' if waited else "") + '}, textContent: String(to)')
    early = early.replace("(0, eval)(code);\n", "").replace("arrive([{addedNodes: [figure]}]);", "(0, eval)(code);")
    code = count_up._SCRIPT.replace("<script>", "").replace("</script>", "")
    done = subprocess.run(["node", "-e", early], input=json.dumps([code, 0, 82, 17, 0]), capture_output=True, text=True, check=True)
    shown = json.loads(done.stdout)
    assert (shown[0][1] if shown else None) == first and (not waited or shown[-1][1] == 82)


@needs_node
def test_a_number_with_a_decimal_counts_in_tenths():
    assert [n for _, n in drawn(0, 1.1, 60)] == [round(n / 10, 1) for n in range(12)]


@needs_node
@pytest.mark.parametrize("stall", [100, 540, 700])
def test_one_stall_does_not_end_a_short_count_early(stall):
    assert 780 <= drawn(0, 3, 60, stall)[-1][0] <= 840


def test_the_script_has_its_settings():
    assert "__" not in count_up._SCRIPT


def test_the_stylesheet_has_no_less_than_sign():
    """25 Dec: with one in it, st.html drops the whole stylesheet and says nothing."""
    from ui import theme
    assert "<" not in theme.theme_css()
