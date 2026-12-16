"""Almanac operating status line on satellite detail cards."""

from ui import surfaces


def test_calm_tile_shows_operating_status_line_when_given():
    html = surfaces.calm_tile(
        "GSAT0202",
        score=82.0,
        status="Fair",
        slot="in step",
        slot_status="ok",
        style="bezel",
        checks=[{"key": "orbit", "label": "orbit", "status": "ok", "square": "ok", "now": "kept", "tip": "x"}],
        status_line="Not usable · broadcast health flag, 15 Dec 2026",
    )
    assert "Operating status" in html
    assert "Not usable · broadcast health flag, 15 Dec 2026" in html
