"""The look's building blocks: text is escaped, status is always in words, and the theme comes from the palette."""
import re

import pytest

from ui import palette, surfaces
from ui.theme import theme_css

ATTACK = "<script>alert(1)</script> & more"
VARIABLES = [
    "platform", "lift", "sink", "well", "track", "fill", "ink", "muted", "accent",
    "ok", "warn", "bad", "idle", "edge", "raised", "raised-sm", "pressed", "r",
    "surface", "ok-ink", "warn-ink", "bad-ink", "accent-ink", "idle-ink",
]


def assert_escaped(html):
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "&amp; more" in html


def test_titles_and_captions_are_escaped():
    assert_escaped(surfaces.raised("<p>body</p>", title=ATTACK))
    assert_escaped(surfaces.well("<p>body</p>", title=ATTACK))
    assert_escaped(surfaces.big_number(ATTACK, ATTACK))


@pytest.mark.parametrize("status", surfaces.STATUSES)
def test_chip_and_notice_keep_their_words(status):
    assert f"words for {status}" in surfaces.chip(f"words for {status}", status)
    assert f"words for {status}" in surfaces.notice(f"words for {status}", status, inline=True)
    assert f'class="chip {status}"' in surfaces.chip("x", status)


def test_chip_and_notice_escape_text():
    assert_escaped(surfaces.chip(ATTACK, "ok"))
    assert_escaped(surfaces.notice(ATTACK, "bad", inline=True))


def test_unknown_status_is_a_clear_error():
    for build in (surfaces.chip, surfaces.notice):
        with pytest.raises(ValueError, match="unknown status 'fine'.*ok, warn, bad, idle, accent"):
            build("text", "fine")


def test_theme_defines_every_variable():
    css = theme_css()
    for name in VARIABLES:
        assert f"--{name}:" in css, name


def test_theme_takes_its_colours_from_the_palette():
    css = theme_css()
    for colour in (palette.PLATFORM, palette.LIFT, palette.SINK, palette.WELL, palette.TRACK, palette.FILL,
                   palette.INK, palette.MUTED, palette.ACCENT, palette.OK, palette.WARN, palette.BAD, palette.IDLE):
        assert colour in css


def test_stylesheet_rules_use_variables_not_colours():
    rules = re.sub(r":root \{[^}]*\}", "", theme_css())  # everything but the :root blocks (dark, then light)
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", rules)



def test_theme_keeps_icons_and_words_centred_in_controls():
    # Measured in the browser (issue 57): Streamlit's icon margin pushed icon-only buttons 4px sideways, the gear's
    # hidden arrow pushed it 1.5px, and Avenir rode 1.4px high in chips. These rules are the fix; keep them.
    css = theme_css()
    assert 'button span:has(> [data-testid="stIconMaterial"]), button [data-testid="stIconMaterial"] { margin: 0; }' in css
    assert '.st-key-notices [data-testid="stPopover"] button > div > :last-child { display: none; }' in css
    assert "text-box: trim-both cap alphabetic" in css
    assert 'button [data-testid="stMarkdownContainer"] { font-size: inherit; }' in css


def test_parts_streamlit_paints_in_its_own_dark_colours_take_the_page_s():
    # Seen in the light theme (28 Dec): an attached file's name and the help icon were pale on a pale card.
    css = theme_css()
    assert '[data-testid="stFileUploaderFile"] :is([data-testid="stFileUploaderFileName"], button, button svg) { color: var(--ink); }' in css
    assert '[data-testid="stFileUploaderFile"] :is(small, svg) { color: var(--muted); }' in css
    assert '[data-testid="stFileUploaderFile"] small:has([data-testid="stFileUploaderFileErrorMessage"]), ' in css   # a refused file stays red
    assert '[data-testid="stTooltipIcon"] [data-testid="stTooltipHoverTarget"] svg.icon { stroke: var(--muted); }' in css


def test_tabs_and_chips_show_the_keyboard_s_ring():
    # Streamlit writes `outline: none` on each of them, stronger than the one rule for every button.
    assert '[data-testid="stButtonGroup"] button[data-testid^="stBaseButton-"]:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }' in theme_css()


def test_the_framework_theme_file_matches_the_palette():
    # .streamlit/config.toml cannot import Python, so its colours are typed again there.
    # This keeps the two from drifting apart.
    import tomllib
    from pathlib import Path

    from ui import palette

    typed = tomllib.loads((Path(__file__).resolve().parent.parent / ".streamlit" / "config.toml").read_text())["theme"]

    assert typed == {"base": "dark", "primaryColor": palette.ACCENT, "backgroundColor": palette.PLATFORM,
                     "secondaryBackgroundColor": palette.WELL, "textColor": palette.INK}


def test_pages_are_sent_compressed():
    import tomllib
    from pathlib import Path

    # GPS Overview is 1,870 kB on the wire without it, 439 kB with it.
    server = tomllib.loads((Path(__file__).resolve().parent.parent / ".streamlit" / "config.toml").read_text())["server"]
    assert server["enableWebsocketCompression"] is True


@pytest.mark.parametrize("score, band", [(100, "ok"), (80, "ok"), (79.9, "warn"), (60, "warn"), (59.9, "bad"), (0, "bad")])
def test_score_bands(score, band):
    assert surfaces.band(score) == band
    assert f'class="tile {band}"' in surfaces.tile("A", score=score, status="x", slot="y", slot_status="ok")


def test_tile_says_everything_in_words():
    html = surfaces.tile("IRNSS-1B", "IGSO", 88.94, "Healthy", "in slot", "ok", ("Inclination", 73.2))

    for words in ("IRNSS-1B", "IGSO", "88.9", "Healthy", "in slot", "weakest: inclination", "inclination, 73 of 100"):
        assert words in html
    assert 'class="chip ok">Healthy' in html and 'class="chip ok">in slot' in html
    assert "weakest" not in surfaces.tile("A", "GEO", 99.0, "Healthy", "in slot", "ok", ("Drift", 100.0))


def test_tile_set_aside_reads_so_and_has_no_score():
    html = surfaces.tile("IRNSS-1D", slot="left its slot", slot_status="bad")

    assert "set aside" in html and "left its slot" in html
    assert 'class="tile bad"' in html
    assert "weakest" not in html and 'class="chip bad">left its slot' in html


def test_tile_appends_age_html_after_the_state_chips_and_defaults_to_nothing():
    age = '<span class="chip idle">no orbit record</span>'
    html = surfaces.tile("IRNSS-1D", slot="left its slot", slot_status="bad", age_html=age)

    assert html.index("left its slot") < html.index("no orbit record")
    assert html.rstrip().endswith("</div>")
    without_age = surfaces.tile("IRNSS-1D", slot="left its slot", slot_status="bad")
    assert "no orbit record" not in without_age


def test_tile_escapes_text_and_rejects_an_unknown_status():
    html = surfaces.tile(ATTACK, ATTACK, 70, ATTACK, ATTACK, "warn", (ATTACK, 1))

    assert "<script>" not in html and "&lt;script&gt;" in html
    with pytest.raises(ValueError):
        surfaces.tile("A", slot_status="shiny")


def test_calm_tile_sentence_order_is_next_step_then_slot_then_weakest():
    shared = {"style": "deadband", "signals": [], "checks": [], "age_html": '<span class="sat-age">orbit 0.9 days old</span>'}
    with_next = surfaces.calm_tile("A", score=82.0, slot="off its slot", slot_status="warn",
                                   weakest=("Inclination", 70), next_step={"text": "By 3 Dec", "tone": "warn",
                                                                            "tip_html": '<span class="tt-trigger">By 3 Dec</span>'},
                                   **shared)
    by_slot = surfaces.calm_tile("A", score=82.0, slot="off its slot, 1.3°", slot_status="warn",
                                 weakest=("Inclination", 70), **shared)
    by_weakest = surfaces.calm_tile("A", score=82.0, slot="in slot", slot_status="ok",
                                    weakest=("Inclination", 70), **shared)

    assert '<span class="tt-trigger">By 3 Dec</span>' in with_next
    assert "Off its slot, 1.3°." in by_slot   # a sentence opens with a capital
    # a bare part score means nothing on the face (founder, 18 Dec): with no measured value it says what the number is
    assert "Inclination scores 70 of 100, its lowest part." in by_weakest and "weakest measure" not in by_weakest
    # with the measured value, the satellite's own value and its limit, from the limits table (ui/measures.py)
    measured = surfaces.calm_tile("A", score=82.0, slot="in slot", slot_status="ok", weakest=("Inclination", 0),
                                  weakest_words="Inclination 6.98°, outside its limit of 5° ±1°", **shared)
    assert "Inclination 6.98°, outside its limit of 5° ±1°." in measured and "weakest measure" not in measured


def test_a_deadband_tile_with_no_forecast_shows_a_hollow_lane_and_its_reason():
    html = surfaces.calm_tile("A", score=74.0, slot="in slot", slot_status="ok", weakest=("Drift", 74),
                              age_html='<span class="sat-age">orbit 5.2 days old</span>', signals=[], checks=[],
                              style="deadband", forecast={"status": "no_data"})
    assert 'class="sat-deadband hollow"' in html
    assert "too few orbit records" in html


def test_calm_tiles_draw_not_judged_checks_as_hollow():
    checks = [{"key": "clock", "label": "clock", "status": "idle", "square": "idle", "now": "not judged",
               "tip": "<span class='tt-note'>x</span>"}]
    html = surfaces.calm_tile("A", score=88.0, slot="in slot", slot_status="ok", weakest=("Drift", 88),
                              age_html='<span class="sat-age">orbit 0.6 days old</span>', signals=[], checks=checks,
                              style="deadband")
    assert 'class="sat-check-seg idle hollow"' in html
    assert "not judged" in html


def test_calm_tiles_render_their_detail_rows_with_the_shared_calm_list():
    checks = [{"key": "clock", "label": "clock", "status": "ok", "square": "ok", "now": "steady",
               "tip": "<span class='tt-note'>x</span>"}]
    html = surfaces.calm_tile("A", score=88.0, slot="in slot", slot_status="ok", weakest=("Drift", 88),
                              age_html='<span class="sat-age">orbit 0.6 days old</span>', signals=[], checks=checks,
                              style="deadband")
    assert 'class="sat-detail calm-detail"' in html and 'class="calm-list"' in html
    assert 'class="calm-scrim"' in html and 'class="calm-list-section"' in html


def test_signal_pips_keep_their_section_link_and_accessible_name():
    signals = [{"name": "L5", "state": "heard", "words": "tracked", "key": "signals_NavIC", "day": "16 Dec"},
               {"name": "S", "state": "unseen", "words": "no data", "key": "signals_NavIC", "day": "16 Dec"}]
    html = surfaces.calm_tile("A", score=91.0, slot="in step", slot_status="ok",
                              age_html='<span class="sat-age">orbit 1.0 days old</span>', style="bezel", signals=signals,
                              checks=[{"key": "orbit", "label": "orbit", "status": "ok", "square": "ok", "now": "kept",
                                       "tip": "<span class='tt-note'>x</span>"}])
    assert html.count('data-open="signals_NavIC"') == 2
    assert 'aria-label="L5: tracked"' in html and 'aria-label="S: no data: no station tracked the satellite that day"' in html


def test_parts_matrix_colours_each_score_and_dashes_the_missing():
    html = surfaces.parts_matrix([("Inclination", [90, None]), ("Upkeep", [55, 70])])

    assert html.count('class="mrow"') == 2 and 'style="--n:2"' in html
    assert 'class="mc ok"' in html and 'class="mc bad"' in html and 'class="mc warn"' in html
    assert html.count('class="mc idle"') == 1
    assert 'width:90%' in html


def test_compare_grid_puts_tiles_and_matrix_in_the_same_columns():
    html = surfaces.compare_grid(["<i>a</i>", "<i>b</i>"], surfaces.parts_matrix([("Drift", [1, 2])]))

    assert html.count('style="--n:2"') == 2 and html.index("<i>a</i>") < html.index('class="matrix"')


def test_the_stylesheet_has_no_angle_bracket():
    # st.html drops a whole style block with a raw "<" in it, and the page loses its look (seen in issue 92).
    assert "<" not in theme_css()


def test_the_stylesheet_disables_calm_tile_motion_when_reduced_motion_is_requested():
    css = theme_css()
    assert "@keyframes sat-sweep" in css
    assert "@media (prefers-reduced-motion: reduce)" in css and "animation: none !important" in css


def test_the_calm_grid_sets_uniform_rows_and_turns_into_a_phone_strip():
    css = theme_css()
    assert "grid-auto-rows: 1fr" in css
    assert "grid-auto-flow: column" in css and "grid-auto-columns: 84%" in css
    assert "scroll-snap-type: x mandatory" in css and "overscroll-behavior-x: contain" in css


def test_a_calm_detail_opens_as_a_floating_window_on_a_click_not_a_hover():
    css = theme_css()
    assert ".calm-card:focus-within .calm-detail { opacity: 1;" in css     # a click, tap or Tab focuses the card
    assert ".calm-card:is(:hover, :focus-within) .calm-detail" not in css  # hover only lights the card
    assert "width: min(560px, 92vw)" in css and "max-height: 78vh" in css  # centred window; a phone's bottom sheet
    assert "translateY(-2px)" not in css   # no lift: a transform would hold the fixed window inside its card


def test_an_open_home_card_spans_its_row_in_place():
    css = theme_css()
    assert ".st-key-home_systems > :has(details.card[open]) { grid-column: 1 / -1; }" in css
    assert ':has(details.card[open]) [class*="st-key-home_explore_"] { position: fixed;' not in css


def test_a_picture_is_made_twice_its_light_copy_in_the_light_themes_colours():
    import base64
    import re

    from ui import palette
    html = surfaces.picture(f'<svg aria-label="a dot"><circle fill="{palette.INK}"/></svg>')
    dark, light = re.findall(r'<img class="pic-(dark|light)"', html), re.findall(r"base64,([^\"]+)", html)
    assert dark == ["dark", "light"] and 'alt="a dot"' in html
    assert palette.LIGHT["ink"] in base64.b64decode(light[1]).decode() and palette.INK in base64.b64decode(light[0]).decode()


def test_a_limit_that_is_itself_out_reads_outside_on_its_gauge():
    from ui import measures, surfaces
    assert surfaces.gauge(0.01, 0.0, 0.01, "warn", floor=True, strict=True)[1]
    assert not surfaces.gauge(0.01, 0.0, 0.01, "ok", floor=True)[1]
    cell = measures.eccentricity(0.01, {"ecc_max": 0.01}, "IGSO")
    assert "outside" in surfaces.measure(cell, "X")


def test_medium_orbit_state_bar_names_its_own_score_parts():
    import pandas as pd
    from ui import meo_overview, three_measures
    health = pd.DataFrame({"Health Status": ["Healthy"], "Overall Score": [95.0]})
    html = three_measures.states(health, meo_overview.MEO_SCORE_WEIGHTS)
    assert "along-track spacing" in html and "RAAN offset" in html


def _forecast(**extra):
    return {"status": "ok", "box": 0.1, "pos": 0.04, "v0": 0.002, "edge_days": 12.0, **extra}


def test_a_deadband_drifting_east_says_east_and_trails_west():
    from ui.surfaces import _deadband_picture, _forecast_rows

    rows = dict(_forecast_rows(_forecast(), 30))
    assert rows["Distance from slot"] == "0.04° east" and rows["Drift, fitted over 7 days"].endswith("east")
    picture, reason = _deadband_picture(_forecast(), 30)
    assert "sat-db-trail west" in picture and reason == ""


def test_a_slot_to_confirm_is_drawn_and_said_about_its_own_station():
    from ui.surfaces import _deadband_picture, _forecast_rows

    f = _forecast(confirm=True, slot=83.0, station_lon=85.5)
    picture, reason = _deadband_picture(f, 30)
    assert "own" in picture and "its own station" in picture and reason == "about its own station"
    rows = dict(_forecast_rows(f, 30))
    assert rows["From its own station"] == "0.04° east" and rows["Our table's slot"].startswith("2.50° west")


def test_weak_and_missing_forecasts_say_why_in_words():
    from ui.surfaces import _deadband_picture

    weak, why = _deadband_picture(_forecast(status="weak"), 30)
    assert 'class="sat-deadband weak"' in weak and why == "drift only"
    assert _deadband_picture(None, 30)[1] == "no forecast"


def test_the_bezel_ring_names_its_score_for_a_screen_reader():
    from ui import surfaces

    checks = [{"key": "orbit", "label": "orbit", "now": "kept", "status": "pass", "tip": "t"}]
    html = surfaces.calm_tile("G01", score=96.7, slot="in step", slot_status="ok", style="bezel",
                              checks=checks)
    assert 'aria-label="Score 96.7 of 100; orbit: kept' in html


def test_contract_not_usable_card_words_and_flag_placement():
    checks = [
        {"key": "orbit", "label": "orbit", "status": "ok", "square": "ok", "now": "kept", "tip": "tip orbit"},
        {"key": "station", "label": "station", "status": "ok", "square": "ok", "now": "held", "tip": "tip station"},
        {"key": "clock", "label": "clock", "status": "ok", "square": "ok", "now": "steady", "tip": "tip clock"},
        {"key": "burns", "label": "burns", "status": "ok", "square": "ok", "now": "passes", "tip": "tip burns"},
        {"key": "flag", "label": "health flag", "status": "bad", "square": "drop", "now": "unhealthy", "tip": "tip flag"},
    ]
    signals = [
        {"name": "E1", "state": "heard", "words": "tracked", "key": "signals_Galileo", "day": "16 Dec"},
        {"name": "E5a", "state": "heard", "words": "tracked", "key": "signals_Galileo", "day": "16 Dec"},
    ]
    html = surfaces.calm_tile(
        "GSAT0201", score=100.0, slot="in step", slot_status="ok", style="bezel",
        checks=checks, signals=signals, age_html='<span class="sat-age">orbit 0.3 days old</span>',
        operating={"value": "not usable", "why": "the operator's own broadcast health flag",
                   "source": "Broadcast health flag, IGS daily navigation file via BKG"},
        as_of="Operating status as of 06:41 UTC",
    )
    assert "normal · 100.0" in html
    assert ">not usable<" in html
    assert "from the operator&#x27;s own broadcast health flag" in html
    assert "Its operator marks it not usable." in html
    assert ">Status<" not in html
    assert html.count("Health flag") == 1
    assert "calm_seg_GSAT0201_flag" not in html


def test_contract_unknown_operating_status_reads_no_data():
    html = surfaces.calm_tile(
        "GSAT0204", score=84.0, slot="in step", slot_status="ok", style="bezel", checks=[],
        operating={"value": "unknown", "why": None, "source": None},
    )
    assert "no data" in html and "the operator gave no status we hold" in html
    assert ">unknown<" not in html and ">in service<" not in html


def test_contract_operating_status_not_read_words():
    html = surfaces.calm_tile(
        "GSAT0204", score=84.0, slot="in step", slot_status="ok", style="bezel", checks=[],
        operating={"value": None, "why": None, "source": None}, as_of="Operating status not read",
    )
    assert "no data" in html and "operating status not read" in html and "Operating status not read" in html


def test_contract_set_aside_orbit_answer_has_reason_without_band_word():
    html = surfaces.calm_tile("IRNSS-1D", score=None, slot="left its slot", slot_status="bad", checks=[],
                              operating={"value": "unknown", "why": None, "source": None})
    assert "left its slot" in html
    assert "normal ·" not in html and "marginal ·" not in html and "degraded ·" not in html and "critical ·" not in html


@pytest.mark.parametrize("score, expected", [(92.0, "normal"), (72.0, "marginal"), (50.0, "degraded"), (30.0, "critical")])
def test_contract_orbit_words_follow_band_mapping(score, expected):
    html = surfaces.calm_tile("A", score=score, slot="in slot", slot_status="ok", checks=[],
                              operating={"value": "in service", "why": "w", "source": "s"})
    assert f"{expected} · {score:.1f}" in html


def test_the_orbit_answer_follows_its_number_and_still_names_a_weak_part():
    # IRNSS-1I on 17 Dec: 92.5 overall, inclination 75. The number keeps its own band (founder, 19 Dec: one number and
    # one colour that agree); the weak part is said beside it.
    html = surfaces.calm_tile("IRNSS-1I", score=92.5, slot="in slot", slot_status="ok", weakest=("Inclination", 75),
                              checks=[], operating={"value": "in service", "why": "w", "source": "s"},
                              age_html='<span class="sat-age">orbit 0.3 days old</span>')
    assert "normal · 92.5" in html and "marginal" not in html
    assert "our measurement, from its orbit records · inclination 75, below 80 · " in html
    assert "Inclination scores 75 of 100, its lowest part." in html
    steady = surfaces.calm_tile("A", score=92.5, slot="in slot", slot_status="ok", weakest=("Inclination", 85),
                                checks=[], operating={"value": "in service", "why": "w", "source": "s"})
    assert "normal · 92.5" in steady and "below 80" not in steady


def test_contract_signal_answer_words_and_tones():
    tracked = surfaces.calm_tile(
        "A", score=90.0, slot="in slot", slot_status="ok", style="bezel",
        checks=[{"key": "clock", "label": "clock", "status": "ok", "square": "ok", "now": "steady", "tip": "t"}],
        signals=[{"name": "E1", "state": "heard", "words": "tracked", "key": "k", "day": "16 Dec"},
                 {"name": "E5a", "state": "heard", "words": "tracked", "key": "k", "day": "16 Dec"},
                 {"name": "E1 PRS", "state": "closed", "words": "encrypted, not public", "key": "k", "day": "16 Dec"}],
    )
    missing = surfaces.calm_tile(
        "A", score=90.0, slot="in slot", slot_status="ok", style="bezel",
        checks=[{"key": "clock", "label": "clock", "status": "ok", "square": "ok", "now": "steady", "tip": "t"}],
        signals=[{"name": "E1", "state": "heard", "words": "tracked", "key": "k", "day": "16 Dec"},
                 {"name": "E5a", "state": "missing", "words": "not tracked", "key": "k", "day": "16 Dec"}],
    )
    unseen = surfaces.calm_tile(
        "A", score=90.0, slot="in slot", slot_status="ok", style="bezel",
        checks=[{"key": "clock", "label": "clock", "status": "ok", "square": "ok", "now": "steady", "tip": "t"}],
        signals=[{"name": "E1", "state": "unseen", "words": "no data", "key": "k", "day": "16 Dec"},
                 {"name": "E5a", "state": "unseen", "words": "no data", "key": "k", "day": "16 Dec"}],
    )
    def signals_answer(html):   # the Signals row of the Answers section only
        answers = html[html.index(">Answers<"):html.index("<h5>Orbit</h5>")]
        return answers[answers.index(">Signals<"):]
    assert "2 of 2 open signals tracked" in signals_answer(tracked) and 'calm-dot ok filled' in signals_answer(tracked)
    assert "1 of 2 open signals not tracked" in signals_answer(missing) and 'calm-dot bad filled' in signals_answer(missing)
    assert '<span>no data</span>' in signals_answer(unseen) and 'calm-dot idle hollow' in signals_answer(unseen)


@pytest.mark.parametrize("operating", [None, {"value": None, "why": None, "source": None},
                                       {"value": "unknown", "why": None, "source": None}])
def test_what_was_not_read_is_drawn_as_no_data_never_in_green(operating):
    """No operating status and no signals: both answers say no data beside a hollow grey dot."""
    html = surfaces.calm_tile("A", score=90.0, slot="in slot", slot_status="ok", style="bezel", checks=[], signals=[],
                              operating=operating)
    answers = html[html.index(">Answers<"):html.index("<h5>Orbit</h5>")]
    for label in ("Operating status", "Signals"):
        row = answers[answers.index(f">{label}<"):].split("calm-list-row")[0]
        assert "<span>no data</span>" in row and "calm-dot idle hollow" in row, label


def test_every_compact_tile_outside_the_calm_cards_keeps_its_styles():
    from pathlib import Path

    css = (Path(__file__).resolve().parent.parent / "ui" / "theme.css").read_text()
    assert ".tile:not(.calm-card) .s {" in css and ".tile:not(.calm-card).ok {" in css


def test_signals_answer_counts_the_missing_ones_not_the_heard_ones():
    html = surfaces.calm_tile(
        "A", score=90.0, slot="in slot", slot_status="ok", style="bezel", checks=[],
        signals=[{"name": s, "state": "heard", "words": "tracked", "key": "k", "day": "16 Dec"} for s in ("E1", "E5a", "E5b")]
        + [{"name": "E6", "state": "missing", "words": "not tracked", "key": "k", "day": "16 Dec"}])
    assert "1 of 4 open signals not tracked" in html


def test_a_stepped_clock_is_the_signals_answer_not_a_red_tracked_count():
    html = surfaces.calm_tile(
        "A", score=90.0, slot="in slot", slot_status="ok", style="bezel",
        checks=[{"key": "clock", "label": "clock", "status": "bad", "square": "drop", "now": "stepped", "tip": "t"}],
        signals=[{"name": "E1", "state": "heard", "words": "tracked", "key": "k", "day": "16 Dec"}])
    assert "<span>clock stepped</span>" in html and "<span>1 of 1 open signals tracked</span>" not in html
    assert "16 Dec · 1 of 1 open signals tracked" in html and html.count("clock stepped") == 1   # each said once


def test_a_card_names_what_lowers_a_score_beside_a_slot_to_confirm_and_why_health_stands_alone():
    """25 Dec: NVS-01 read 55.9 over "Slot to confirm." alone, and NVS-03 did not say it has no design life held."""
    said = surfaces._one_sentence("slot to confirm", "idle", ("Inclination", 0.0), None, 55.9, "", {}, 80, {}, "", "", None,
                                  weakest_words="Inclination 0.7°, below 1.5°")
    assert said == "Slot to confirm. Inclination 0.7°, below 1.5°."
    alone = {"status": "", "says": "", "health": 98.0, "dependability": None, "score": 98.0, "why": "", "sources": [],
             "status_sources": [], "missing": "No design life is held for NVS-03."}
    html = surfaces.calm_tile("NVS-03", score=98.0, slot="in slot", slot_status="ok", checks=[], scored=alone)
    assert '<div class="sat-sentence">No design life is held for NVS-03.</div>' in html
    near = surfaces._one_sentence("in slot", "ok", ("Inclination", 79.6), None, 90.0, "", {}, 80, {}, "", "", None)
    assert near == "Inclination scores 79.6 of 100, its lowest part."   # never "scores 80" for one under 80
    assert surfaces.below(79.9, 80) == "79.9" and surfaces.below(75.2, 80) == "75"


def test_an_in_service_decision_without_a_reason_never_says_no_status():
    html = surfaces.calm_tile("A", score=90.0, slot="in slot", slot_status="ok", style="bezel",
                              checks=[], operating={"value": "in service", "why": None, "source": None,
                                                    })
    assert ">in service<" in html and "gave no status" not in html


def test_the_orbit_age_is_said_once_in_the_detail():
    html = surfaces.calm_tile("A", score=90.0, slot="in slot", slot_status="ok", style="deadband",
                              checks=[], age_html='<span class="sat-age">orbit 0.3 days old</span>')
    detail = html[html.index('class="sat-detail'):]
    assert detail.count("orbit 0.3 days old") == 1 and ">Orbit age<" not in detail


def test_the_operator_status_never_claims_a_since_date_and_checks_use_their_full_names():
    checks = [{"key": "orbit", "label": "orbit", "title": "Orbit kept", "status": "bad", "square": "drop",
               "now": "not kept", "tip": "t"}]
    html = surfaces.calm_tile("A", score=92.5, slot="in slot", slot_status="ok", checks=checks,
                              operating={"value": "in service", "why": "the operator's own broadcast health flag",
                                         "source": "s"}, as_of="Operating status as of 13:43 UTC")
    assert "since" not in html.lower() and ">Since<" not in html
    assert ">Orbit kept<" in html and ">As of<" not in html and "Operating status as of 13:43 UTC" in html


@pytest.mark.parametrize("value", ["testing", "spare", "retired"])
def test_every_operating_value_the_status_engine_can_decide_is_said_not_hidden_as_no_data(value):
    # cloudflare/almanac/migrations/0001_core.sql: in service, not usable, testing, spare, retired, unknown
    html = surfaces.calm_tile("A", score=90.0, slot="in slot", slot_status="ok", checks=[],
                              operating={"value": value, "why": "a person's reviewed exclusion in the registry", "source": "s"})
    answers = html[html.index(">Answers<"):html.index("<h5>Orbit</h5>")]
    operating = answers[answers.index(">Operating status<"):answers.index(">Signals<")]
    assert f"<span>{value}</span>" in operating and "no data" not in operating
    assert "hollow" not in operating   # a decision we hold is drawn filled


def test_a_set_aside_card_gives_its_whole_reason_in_the_orbit_answer():
    html = surfaces.calm_tile("IRNSS-1D", score=None, slot="left its slot", slot_status="bad", checks=[],
                              operating={"value": "unknown", "why": None, "source": None})
    answers = html[html.index(">Answers<"):]
    orbit_answer = answers[:answers.index(">Operating status<")]
    assert "<span>set aside: left its slot</span>" in orbit_answer


def test_the_health_flag_leaves_the_deadband_segments_and_the_bezel_ring():
    checks = [{"key": "orbit", "label": "orbit", "status": "ok", "square": "ok", "now": "kept", "tip": "t"},
              {"key": "flag", "label": "health flag", "status": "bad", "square": "drop", "now": "unhealthy", "tip": "t"}]
    deadband = surfaces.calm_tile("A", score=90.0, slot="in slot", slot_status="ok", style="deadband", checks=checks)
    bezel = surfaces.calm_tile("A", score=90.0, slot="in step", slot_status="ok", style="bezel", checks=checks)
    face = deadband[:deadband.index('class="calm-scrim"')]
    assert face.count('class="sat-check-seg') == 1 and 'sat-check-seg warn' not in face   # the orbit one, not the flag
    ring = bezel[bezel.index('aria-label="Score'):]
    ring = ring[:ring.index('"', len('aria-label="'))]
    assert "orbit: kept" in ring and "health flag" not in ring


def test_the_detail_says_the_orbit_age_in_words_and_leaves_its_tooltip_to_the_face():
    from ui import tooltip
    age_html = tooltip.tip_html('<span class="sat-age stale">orbit 3.2 days old</span>', "<b>Epoch</b> 14 Dec", key="NavIC:A")
    html = surfaces.calm_tile("A", score=90.0, slot="in slot", slot_status="ok", style="deadband", checks=[], age_html=age_html)
    detail = html[html.index('class="sat-detail'):]
    card_id = age_html.split('id="', 1)[1].split('"', 1)[0]
    assert html.count(f'id="{card_id}"') == 1 and card_id not in detail
    assert "our measurement, from its orbit records · orbit 3.2 days old" in detail


def test_a_weakest_part_just_under_80_is_never_rounded_up_to_its_limit():
    html = surfaces.calm_tile("A", score=95.0, slot="in slot", slot_status="ok", weakest=("Inclination", 79.6), checks=[])
    assert "inclination 79.6, below 80" in html and "inclination 80, below 80" not in html


def _operating_section(html):
    operating = html[html.index(">Operating status<"):]
    return operating[:operating.index("<h5>Signals</h5>")]


NOTICE_2026048 = {
    "number": "NAGU 2026048",
    "subject": "UNAVAILABLE FROM 2026-11-17 UNTIL FURTHER NOTICE",
    "signals": "ALL",
    "start": "2026-11-17 14:01",
    "end": "",
    "address": "https://www.gsc-europa.eu/nagu/2026048",
    "published_at": "2026-11-18T09:00:00Z",   # a day after the event: the face says when the event started
}


def test_contract_satellite_with_a_nagu_shows_notice_not_reason():
    from ui.overview_settings import OPERATOR_NOTICES

    html = surfaces.calm_tile(
        "GSAT0209", score=100.0, slot="in step", slot_status="ok", style="bezel", checks=[],
        operating={"value": "not usable", "why": "the operator's own broadcast health flag", "source": "s"},
        notice=NOTICE_2026048, notice_place=OPERATOR_NOTICES["Galileo"],
    )
    section = _operating_section(html)

    assert "Its operator marks it not usable: NAGU 2026048, from 17 Nov." in html
    assert 'href="https://www.gsc-europa.eu/nagu/2026048"' in section and 'rel="noopener"' in section
    assert ">Event start<" in section and "17 Nov 14:01 UTC" in section
    assert ">Event end<" not in section and ">Reason<" not in section
    assert "Unavailable from 2026-11-17 until further notice · all signals" in section


NANU_EVIDENCE = (
    "navcen.uscg.gov GPS operational advisory OA 337 of 2026-12-03 "
    "(https://www.navcen.uscg.gov/sites/default/files/gps/opsadvisory/current_opsadvisory.oa1): svn=G067; prn=06; "
    "nanu=2026105; nanu_type=FCSTDV; nanu_subject=SVN67 (PRN06) FORECAST OUTAGE JDAY 337/1600 - JDAY 338/0400; "
    "nanu_start=2026-12-03T16:00:00Z; nanu_stop=2026-12-04T04:00:00Z; "
    "nanu_page=https://www.navcen.uscg.gov/sites/default/files/gps/nanu/2026/2026105.nnu; read_at=2026-12-03T18:00:00Z"
)


def test_contract_gps_card_quotes_the_nanu_as_a_dotted_link():
    from almanac import nanu
    from ui.overview_settings import OPERATOR_NOTICES

    html = surfaces.calm_tile(
        "NAVSTAR 70", score=100.0, slot="in step", slot_status="ok", style="bezel", checks=[],
        operating={"value": "not usable", "why": "the operator's own notices", "source": "s"},
        notice=nanu.card_notice(NANU_EVIDENCE), notice_place=OPERATOR_NOTICES["GPS"],
    )
    section = _operating_section(html)

    assert "Its operator marks it not usable: NANU 2026105, from 3 Dec." in html
    assert ('<a class="notice-src" href="https://www.navcen.uscg.gov/sites/default/files/gps/nanu/2026/2026105.nnu"'
            in section)
    assert "FCSTDV · Forecast outage" in section and " · <" not in section
    assert "3 Dec 16:00 UTC" in section and "4 Dec 04:00 UTC" in section
    assert ">Reason<" not in section


def test_gps_notices_are_published_by_navcen():
    from ui.overview_settings import OPERATOR_NOTICES

    assert OPERATOR_NOTICES["GPS"]["url"].startswith("https://www.navcen.uscg.gov/")
    assert "CelesTrak" not in OPERATOR_NOTICES["GPS"]["words"]


def test_contract_not_usable_without_a_notice_shows_reason_and_the_nagu_page():
    from ui.overview_settings import OPERATOR_NOTICES

    html = surfaces.calm_tile(
        "GSAT0201", score=100.0, slot="in step", slot_status="ok", style="bezel", checks=[],
        operating={"value": "not usable", "why": "the operator's own broadcast health flag", "source": "s"},
        notice_place=OPERATOR_NOTICES["Galileo"],
    )
    section = _operating_section(html)

    assert "No notice from the operator that we hold." in section
    assert "gsc-europa.eu/system-service-status/nagu-information" in section
    assert "Its operator marks it not usable." in html
    assert "NAGU 2026048" not in html


def test_contract_unknown_beidou_without_a_notice_names_csno_tarc_in_words_only():
    from ui.overview_settings import OPERATOR_NOTICES

    html = surfaces.calm_tile(
        "C01", score=90.0, slot="in step", slot_status="ok", style="bezel", checks=[],
        operating={"value": "unknown", "why": None, "source": None},
        notice_place=OPERATOR_NOTICES["BeiDou"],
    )
    section = _operating_section(html)

    assert "No source we read reports on it today." in section
    assert "CSNO-TARC" in section
    assert "<a " not in section[section.index("CSNO-TARC") - 80: section.index("CSNO-TARC") + 20]


def test_operator_notice_subject_is_escaped_and_non_http_addresses_get_no_link():
    notice = {**NOTICE_2026048, "subject": '<script>alert("x")</script>', "address": "javascript:alert(1)"}
    html = surfaces.calm_tile(
        "GSAT0209", score=90.0, slot="in step", slot_status="ok", style="bezel", checks=[],
        operating={"value": "in service", "why": "w", "source": "s"}, notice=notice,
    )
    section = _operating_section(html)

    assert "<script>" not in section and "&lt;script&gt;" in section
    assert "javascript:alert(1)" not in section
    assert "NAGU 2026048" in section and "<a " not in section[:section.index("NAGU 2026048")][-200:]


def test_calm_tile_without_notice_params_draws_as_before():
    html = surfaces.calm_tile(
        "GSAT0201", score=100.0, slot="in step", slot_status="ok", style="bezel", checks=[],
        operating={"value": "not usable", "why": "the operator's own broadcast health flag",
                   "source": "Broadcast health flag, IGS daily navigation file via BKG"},
        as_of="Operating status as of 06:41 UTC",
    )
    assert ">Operator&#x27;s notice<" not in html and ">Reason<" not in html
    assert "Its operator marks it not usable." in html


def test_the_notice_comes_right_after_the_decision_and_navic_says_it_has_no_notices():
    from ui.overview_settings import OPERATOR_NOTICES

    html = surfaces.calm_tile(
        "GSAT0209", score=100.0, slot="in step", slot_status="ok", style="bezel",
        checks=[{"key": "flag", "label": "health flag", "status": "bad", "square": "drop", "now": "unhealthy", "tip": "t"}],
        operating={"value": "not usable", "why": "w", "source": "s"},
        notice=NOTICE_2026048, notice_place=OPERATOR_NOTICES["Galileo"])
    section = _operating_section(html)
    assert section.index(">Decision<") < section.index(">Operator&#x27;s notice<") < section.index(">Health flag<")
    assert "NAGU 2026048</a> · 18 Nov 2026" in section
    navic = surfaces.calm_tile("IRNSS-1B", score=90.0, slot="in slot", slot_status="ok", checks=[],
                               operating={"value": "unknown", "why": None, "source": None},
                               notice_place=OPERATOR_NOTICES["NavIC"])
    section = _operating_section(navic)
    assert "No source we read reports on it today. We read no notices from ISRO." in section
    assert "The operator&#x27;s notices" not in section


def test_a_notice_with_no_readable_start_leaves_the_date_out_of_the_face():
    html = surfaces.calm_tile("GSAT0209", score=100.0, slot="in step", slot_status="ok", style="bezel", checks=[],
                              operating={"value": "not usable", "why": "w", "source": "s"},
                              notice={**NOTICE_2026048, "start": "N/A"})
    assert "Its operator marks it not usable: NAGU 2026048." in html and "from ." not in html


def test_a_satellites_sentence_is_never_cut_and_the_page_row_opens_at_once():
    """25 Dec: IRNSS-1D's and IRNSS-1I's reasons ended in "…" with room to spare; a page opened behind another tab showed
    its Overview / Station-keeping row half faded, its opening paused where the tab stopped painting."""
    from pathlib import Path
    words = "87% through its 10-year design life, and no other satellite can cover for it"
    tile = surfaces.calm_tile("A", score=82.0, slot=words, slot_status="warn")
    assert f'<div class="sat-sentence">{words}.</div>' in tile
    css = Path("ui/theme.css").read_text()
    opened = css.split(".st-key-subnav:has(")[1].split("}")[0]
    assert "transition: none" in opened and "opacity: 1" in opened
