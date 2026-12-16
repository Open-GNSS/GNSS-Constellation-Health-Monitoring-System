"""The look must stay readable: text and marks keep their contrast in both themes."""
import pytest

from ui import palette


def luminance(colour):
    """Relative luminance of '#rrggbb', as the web accessibility guidelines (WCAG) define it."""
    channels = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    red, green, blue = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(one, other):
    lighter, darker = sorted((luminance(one), luminance(other)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


@pytest.mark.parametrize("name", ["INK", "MUTED", "ACCENT_INK", "OK_INK", "WARN_INK", "BAD_INK", "IDLE_INK"])
@pytest.mark.parametrize("surface", ["PLATFORM", "WELL"])
def test_dark_text_colours_are_readable(name, surface):
    # 4.5 to 1 is the guideline's minimum for body text.
    assert contrast(getattr(palette, name), getattr(palette, surface)) >= 4.5, f"{name} on {surface}"


def test_every_slot_state_has_a_colour():
    assert set(palette.SLOT_COLOURS) == {palette.SLOT_IN, palette.SLOT_OFF, palette.SLOT_LEFT, palette.SLOT_UNKNOWN}


@pytest.mark.parametrize("name", ["ink", "muted", "accent-ink", "ok-ink", "warn-ink", "bad-ink", "idle-ink"])
@pytest.mark.parametrize("surface", ["platform", "surface", "well"])
def test_light_text_colours_are_readable(name, surface):
    assert contrast(palette.LIGHT[name], palette.LIGHT[surface]) >= 4.5, f"light {name} on {surface}"


def test_each_theme_choice_gives_its_colours():
    from ui.theme import root_block

    assert "#e9edf2" not in root_block("dark")
    assert root_block("light").rindex("--platform: #e9edf2") > root_block("light").rindex("--platform: #20242b")
    assert "@media (prefers-color-scheme: light)" in root_block("system")
    assert "--fs-body" in root_block("light")   # the light block adds colours to the full set, never replaces it


@pytest.mark.parametrize("name", ["ok", "warn", "bad", "accent", "idle"])
@pytest.mark.parametrize("ground", ["platform", "surface", "well"])
def test_light_status_marks_stand_out_on_every_ground(name, ground):
    # 3 to 1 is the guideline's minimum for a mark that carries meaning; alerts put their marks on the well.
    assert contrast(palette.LIGHT[name], palette.LIGHT[ground]) >= 3, f"light {name} mark on {ground}"


def test_a_status_border_is_a_mark_not_words():
    """Borders and outlines draw marks: they take the mark value, so a stripe matches its dot."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "ui"
    found = [f"{path.name}: {hit}" for path in [*root.glob("*.css"), *root.glob("components/**/*.html"), *root.glob("*.py")]
             for hit in re.findall(r"(?:border|outline)[a-z-]*\s*:[^;{}\"]*var\(--[a-z]+-ink\)", path.read_text())]
    assert found == []


def test_the_platform_colour_names_the_platform():
    assert palette.css(palette.PLATFORM) == "var(--platform)" and palette.css(palette.OK) == "var(--ok)"


@pytest.mark.parametrize("dark, light", list(zip(palette.PLANE_COLOURS, palette.LIGHT_PLANE_COLOURS)))
def test_plane_colours_stand_out_as_marks_in_both_themes(dark, light):
    # 3 to 1 is the guideline's minimum for a mark that carries meaning.
    assert min(contrast(dark, palette.PLATFORM), contrast(dark, palette.WELL)) >= 3
    assert min(contrast(light, palette.LIGHT["platform"]), contrast(light, palette.LIGHT["surface"]),
               contrast(light, palette.LIGHT["well"])) >= 3


@pytest.mark.parametrize("colour", palette.LIGHT_CONSTELLATION_COLOURS.values())
def test_light_constellation_colours_stand_out_as_marks(colour):
    assert min(contrast(colour, palette.LIGHT["platform"]), contrast(colour, palette.LIGHT["surface"])) >= 3


@pytest.mark.parametrize("mark, ink", [("accent", "accent-ink"), ("ok", "ok-ink"), ("warn", "warn-ink"),
                                       ("bad", "bad-ink"), ("idle", "idle-ink")])
def test_dark_status_ink_matches_mark(mark, ink):
    assert palette.DARK[ink] == palette.DARK[mark]


def test_a_light_picture_draws_marks_vivid_and_words_deep():
    """A status's mark and its words share one dark colour; the light copy splits them again."""
    import base64
    import re

    from ui import surfaces, theme

    for name in ("ok", "warn", "bad", "accent", "idle"):
        dark = palette.THEMED_DARK[name]
        html = surfaces.picture(f'<svg viewBox="0 0 9 9"><rect fill="{dark}"/><text fill="{dark}">x</text></svg>')
        light = base64.b64decode(re.findall(r'class="pic-light"[^>]*base64,([^"]+)', html)[0]).decode()
        assert f'<rect fill="{palette.THEMED_LIGHT[name]}"/>' in light
        assert f'<text fill="{palette.THEMED_LIGHT[name + "-ink"]}">' in light
        assert f"text[style*=" in theme.figure_rules() and f"var(--{name}-ink)" in theme.figure_rules()
