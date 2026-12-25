"""ui/count_up.py: a figure that arrives while the reader waits."""
import re

from ui import count_up


def test_the_page_has_the_value_from_the_start_and_only_a_waited_one_counts_up(monkeypatch):
    monkeypatch.undo()   # tests/conftest.py replaces figure() by its value
    assert count_up.figure(48, "GPS", waited=False) == '<span class="figure" data-figure="GPS">48</span>'
    assert count_up.figure(48, "GPS", waited=True) == '<span class="figure" data-figure="GPS" data-waited>48</span>'


def test_the_script_has_its_settings_and_only_steps_by_one():
    assert "__" not in count_up._SCRIPT and f"Math.max({count_up.STEP}, {count_up.AT_LEAST} /" in count_up._SCRIPT
    assert re.findall(r"\bn [+-]= \w+", count_up._SCRIPT) == ["n += by"] and "Math.sign(to - from)" in count_up._SCRIPT
    assert count_up._SCRIPT.count("requestAnimationFrame(tick)") == 2 and "while" not in count_up._SCRIPT   # one step a frame at most


def test_the_stylesheet_has_no_less_than_sign():
    """25 Dec: with one in it, st.html drops the whole stylesheet and says nothing."""
    from ui import theme
    assert "<" not in theme.theme_css()
