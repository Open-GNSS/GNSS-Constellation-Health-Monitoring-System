"""How much of a constellation's service goes if one satellite alone stops, for its dependability score
(ui/satellite_score.py). Worked out once a day with the coverage map (ui/coverage_data.py build), never on a page."""
import numpy as np


def figures(satellites, lats, lons, times, mask_deg, day_grid, silent=None):
    """{"base", "by_satellite": {name: share lost, 0 to 1}, "silent": the same for the satellites in `silent`}, or None
    when no place ever gets a position.

    base: the share of place and time with a position from these satellites alone, each place weighed by the area it
    stands for (cos latitude). A position or none: no PDOP limit. A satellite's share lost is (with it − without it) / with
    it. For one of `satellites`, "with it" is base; a silent one is not among them, so "without it" is base and it is added
    back: the same question, so its figure is what it was while it worked, and does not jump on the day it falls silent.
    satellites, places, moments, mask and day_grid (ui/coverage_data.py) are the coverage map's own: the full grid and
    every 15-minute moment take under a minute for all constellations together, so nothing is made coarser."""
    weights = np.cos(np.radians(lats))

    def served(some):
        pdop, _ = day_grid(some, lats, lons, times, mask_deg)
        return float(np.average((~np.isnan(pdop)).mean(axis=1), weights=weights))

    base = served(satellites)
    if base <= 0:
        return None

    def lost(with_it, without):
        return round(min(max((with_it - without) / with_it, 0.0), 1.0), 5)

    return {"base": round(base, 5),
            "by_satellite": {name: lost(base, served({k: v for k, v in satellites.items() if k != name})) for name in satellites},
            "silent": {name: lost(served({**satellites, name: sat}), base) for name, sat in (silent or {}).items()}}
