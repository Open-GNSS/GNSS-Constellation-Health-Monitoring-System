"""Every colour in the dashboard, named once.

The look is neumorphic, after CRED's Synth: one platform colour, with a lighter
shadow up and to the left and a darker one down and to the right. There is no
official web version of Synth, so this is an approximation written by hand.

ui/theme.css carries the same values for surfaces. Pictures drawn in Python
(charts, diagrams) take theirs from here. tests/test_ui_palette.py checks that
text and status colours stay readable on the platform.
"""

PLATFORM = "#20242b"   # the page
SURFACE = PLATFORM     # raised cards, tiles and controls
LIFT = "#2b3039"       # the lighter shadow, up and to the left
SINK = "#14171b"       # the darker shadow, down and to the right
WELL = "#1a1d23"       # a pressed-in area
TILE_GAP = "#e0e4ec"   # the gap that parts a coverage map's tiles: light in both themes, see below
TRACK = "#3a404b"      # axes, rails and quiet lines in pictures
FILL = "#4a5361"       # a neutral bar or shape in pictures

INK = "#e8ebf1"        # text
MUTED = "#a6afbd"      # secondary text
ACCENT = "#7fb0ff"     # the one accent: a blue lifted from the old navy
ACCENT_INK = ACCENT    # accent when used as text

# A status is always said in words as well. Colour is never the only signal.
OK = "#74d6a0"
WARN = "#f0c36a"
BAD = "#ff9a94"
IDLE = "#8d96a5"
OK_INK = OK            # statuses when used as text
WARN_INK = WARN
BAD_INK = BAD
IDLE_INK = IDLE

# The light look (Settings, Theme): one page colour, one raised surface colour, one pressed colour. A status has a mark
# value (at least 3:1 on page, surface and well: alerts sit on the well) and an -ink value for words.
# Pictures drawn in Python keep the dark values above; ui/theme.py puts these in their place in the browser.
LIGHT = {"platform": "#e9edf2", "surface": "#f8f9fb", "lift": "#ffffff", "sink": "#b8c0cc", "well": "#e6eaf0", "tile-gap": "#e6eaf0",
         "track": "#b3bbc7", "fill": "#98a2b1", "ink": "#11161d", "muted": "#465061",
         "accent": "#2f6fe0", "ok": "#1a8a4f", "warn": "#b96f00", "bad": "#dc3d33", "idle": "#76808f",
         "accent-ink": "#1d55c0", "ok-ink": "#146c41", "warn-ink": "#8a4f00", "bad-ink": "#b3261e", "idle-ink": "#566070"}

# A coverage map's gap (tile-gap) crosses every position-error step (ui/geometry_settings.py METRE_SCALE), dark maroon to
# yellow, and no one colour is 3:1 against both ends. On the dark theme the well's own dark was 1.4:1 on maroon, so the
# gap is light there too: 8.6:1 on maroon, 5.0 on purple, 3.8 on grey, 3.1 on red; the light steps differ by hue
# (ΔE 75 or more), as they do on the light theme, where the gap is the well itself.

# How a satellite stands against ITS OWN slot, and how each state is drawn.
# Never judge a satellite against the nearest slot: one that drifts onto
# another satellite's slot would then look fine.
SLOT_IN = "in slot"
SLOT_OFF = "off its slot"
SLOT_LEFT = "left its slot"
SLOT_UNKNOWN = "position not known"
SLOT_COLOURS = {SLOT_IN: OK, SLOT_OFF: WARN, SLOT_LEFT: BAD, SLOT_UNKNOWN: IDLE}
SLOT_EMPTY = BAD       # a slot whose own satellite is not on it

# One quiet colour per navigation system, for the master map's cards. Never text, and
# never a status: a card that needs a look also carries a marked sign.
# Each lifecycle step's colour in the Library's lifecycles, the one thing colour means there (step bar, card edge,
# icon, pin): getting there blue, raising the orbit amber, on station violet, working green, before launch and after
# service grey; red is kept for failure. A step's state is said in words too (its tooltip).
LIFECYCLE_STEP_COLOURS = {"built": IDLE, "launch": ACCENT, "separation": ACCENT, "burn": WARN, "gso": "#c9a2ff",
                          "slot": "#c9a2ff", "payload": OK, "service": OK, "end": IDLE, "disposal": IDLE, "note": MUTED}
CONSTELLATION_COLOURS = {"GPS": "#8f9cf0", "Galileo": "#6fc3cf", "GLONASS": "#d98f7a", "BeiDou": "#d3b56b",
                         "NavIC": "#8fcf8a", "QZSS": "#d58fc6"}

# The same hues darker for the light theme: at least 3 to 1 against its platform and well, as a mark must be.
LIGHT_CONSTELLATION_COLOURS = {"GPS": "#4a5bc7", "Galileo": "#1d7a87", "GLONASS": "#a4513a", "BeiDou": "#7f6212",
                               "NavIC": "#3a7f35", "QZSS": "#94457f"}

# One colour per orbital plane of a medium-orbit constellation, in plane order (A to F, or 1 to 3), on the Geometry
# page's map, sky and in-view bands. Never a status: the plane's name is always written with it. At least 3 to 1
# against the platform and the well in each theme.
PLANE_COLOURS = ("#79b4f2", "#ef9a5a", "#b993f5", "#5cc8c2", "#ee8fc0", "#b9d36b")
LIGHT_PLANE_COLOURS = ("#2b63a8", "#a8541a", "#6b45b8", "#16797a", "#a3336f", "#5a7012")

# Every colour that follows the theme, by its CSS variable's name (ui/theme.py defines both sets on :root).
DARK = {"platform": PLATFORM, "surface": SURFACE, "lift": LIFT, "sink": SINK, "well": WELL, "tile-gap": TILE_GAP, "track": TRACK, "fill": FILL,
        "ink": INK, "muted": MUTED, "accent": ACCENT, "ok": OK, "warn": WARN, "bad": BAD, "idle": IDLE,
        "accent-ink": ACCENT_INK, "ok-ink": OK_INK, "warn-ink": WARN_INK, "bad-ink": BAD_INK, "idle-ink": IDLE_INK}
THEMED_DARK = {**DARK, **{f"sys-{key.lower()}": colour for key, colour in CONSTELLATION_COLOURS.items()},
               **{f"plane-{n}": colour for n, colour in enumerate(PLANE_COLOURS, 1)}}
THEMED_LIGHT = {**LIGHT, **{f"sys-{key.lower()}": colour for key, colour in LIGHT_CONSTELLATION_COLOURS.items()},
                **{f"plane-{n}": colour for n, colour in enumerate(LIGHT_PLANE_COLOURS, 1)}}
# -ink and surface share their dark colour with a mark and the platform; the dark colour names the mark and the platform
_AS_VARIABLE = {colour: f"var(--{name})" for name, colour in THEMED_DARK.items()
                if not name.endswith("-ink") and name != "surface"}


def css(colour):
    """A colour for a page or a frame: one that follows the theme becomes its variable (var(--ok)), any other stays.
    A canvas resolves the variable when it draws (the frames' themed())."""
    return _AS_VARIABLE.get(colour, colour)


# Words and numbers alike; figures line up in columns through tabular-nums (.num in ui/theme.css).
FONT = '"Avenir Next", "Segoe UI", system-ui, -apple-system, sans-serif'
# The name in the top bar only: Orbitron (OFL), self-hosted in ui/assets/fonts and put on the page by ui/theme.py.
FONT_BRAND = '"Orbitron", ' + FONT
RADIUS_PX = 20         # surfaces; chips and buttons are fully rounded
