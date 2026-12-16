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


def test_body_html_is_passed_through():
    assert "<p>body</p>" in surfaces.raised("<p>body</p>")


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
    assert '[data-testid="stPopover"] button > :not(:first-child) { display: none; }' in css
    assert "text-box: trim-both cap alphabetic" in css
    assert 'button [data-testid="stMarkdownContainer"] { font-size: inherit; }' in css


def test_the_framework_theme_file_matches_the_palette():
    # .streamlit/config.toml cannot import Python, so its colours are typed again there.
    # This keeps the two from drifting apart.
    import tomllib
    from pathlib import Path

    from ui import palette

    typed = tomllib.loads((Path(__file__).resolve().parent.parent / ".streamlit" / "config.toml").read_text())["theme"]

    assert typed == {"base": "dark", "primaryColor": palette.ACCENT, "backgroundColor": palette.PLATFORM,
                     "secondaryBackgroundColor": palette.WELL, "textColor": palette.INK}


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
    with_next = surfaces.calm_tile("A", score=82.0, status="Fair", slot="off its slot", slot_status="warn",
                                   weakest=("Inclination", 70), next_step={"text": "By 3 Dec", "tone": "warn",
                                                                            "tip_html": '<span class="tt-trigger">By 3 Dec</span>'},
                                   **shared)
    by_slot = surfaces.calm_tile("A", score=82.0, status="Fair", slot="off its slot, 1.3°", slot_status="warn",
                                 weakest=("Inclination", 70), **shared)
    by_weakest = surfaces.calm_tile("A", score=82.0, status="Fair", slot="in slot", slot_status="ok",
                                    weakest=("Inclination", 70), **shared)

    assert '<span class="tt-trigger">By 3 Dec</span>' in with_next
    assert "off its slot, 1.3°." in by_slot
    assert "Inclination is its weakest measure (70)." in by_weakest


def test_a_deadband_tile_with_no_forecast_shows_a_hollow_lane_and_its_reason():
    html = surfaces.calm_tile("A", score=74.0, status="Fair", slot="in slot", slot_status="ok", weakest=("Drift", 74),
                              age_html='<span class="sat-age">orbit 5.2 days old</span>', signals=[], checks=[],
                              style="deadband", forecast={"status": "no_data"})
    assert 'class="sat-deadband hollow"' in html
    assert "too few orbit records" in html


def test_calm_tiles_draw_not_judged_checks_as_hollow():
    checks = [{"key": "clock", "label": "clock", "status": "idle", "square": "idle", "now": "not judged",
               "tip": "<span class='tt-note'>x</span>"}]
    html = surfaces.calm_tile("A", score=88.0, status="Healthy", slot="in slot", slot_status="ok", weakest=("Drift", 88),
                              age_html='<span class="sat-age">orbit 0.6 days old</span>', signals=[], checks=checks,
                              style="deadband")
    assert 'class="sat-check-seg idle hollow"' in html
    assert "not judged" in html


def test_calm_tiles_render_their_detail_rows_with_the_shared_calm_list():
    checks = [{"key": "clock", "label": "clock", "status": "ok", "square": "ok", "now": "steady",
               "tip": "<span class='tt-note'>x</span>"}]
    html = surfaces.calm_tile("A", score=88.0, status="Healthy", slot="in slot", slot_status="ok", weakest=("Drift", 88),
                              age_html='<span class="sat-age">orbit 0.6 days old</span>', signals=[], checks=checks,
                              style="deadband")
    assert 'class="sat-detail calm-detail"' in html and 'class="calm-list"' in html
    assert 'class="calm-scrim"' in html and 'class="calm-list-section"' in html


def test_signal_pips_keep_their_section_link_and_accessible_name():
    signals = [{"name": "L5", "state": "heard", "words": "tracked", "key": "signals_NavIC"},
               {"name": "S", "state": "unseen", "words": "no data", "key": "signals_NavIC"}]
    html = surfaces.calm_tile("A", score=91.0, status="Healthy", slot="in step", slot_status="ok",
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
    assert rows["Distance from slot"] == "0.04° east" and rows["Drift"].endswith("east")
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
    html = surfaces.calm_tile("G01", score=96.7, status="Healthy", slot="in step", slot_status="ok", style="bezel",
                              checks=checks)
    assert 'aria-label="Score 96.7 of 100; orbit: kept' in html


def test_every_compact_tile_outside_the_calm_cards_keeps_its_styles():
    from pathlib import Path

    css = (Path(__file__).resolve().parent.parent / "ui" / "theme.css").read_text()
    assert ".tile:not(.calm-card) .s {" in css and ".tile:not(.calm-card).ok {" in css
