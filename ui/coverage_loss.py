"""How much of a constellation's service goes if one satellite alone stops, for its dependability score
(ui/satellite_score.py). Worked out once a day with the coverage map (ui/coverage_data.py build), never on a page."""
import numpy as np


def figures(satellites, lats, lons, times, mask_deg, day_grid):
    """{"base", "by_satellite": {name: share lost, 0 to 1}}, or None when no place ever gets a position.

    base: the share of place and time with a position from these satellites alone, each place weighed by the area it
    stands for (cos latitude). A position or none: no PDOP limit. A satellite's share lost is (base − without it) / base.
    satellites, places, moments, mask and day_grid (ui/coverage_data.py) are the coverage map's own: the full grid and
    every 15-minute moment take under a minute for all constellations together, so nothing is made coarser."""
    weights = np.cos(np.radians(lats))

    def served(some):
        pdop, _ = day_grid(some, lats, lons, times, mask_deg)
        return float(np.average((~np.isnan(pdop)).mean(axis=1), weights=weights))

    base = served(satellites)
    if base <= 0:
        return None
    lost = {name: (base - served({k: v for k, v in satellites.items() if k != name})) / base for name in satellites}
    return {"base": round(base, 5), "by_satellite": {name: round(min(max(share, 0.0), 1.0), 5) for name, share in lost.items()}}
