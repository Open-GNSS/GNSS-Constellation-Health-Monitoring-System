"""How much of a constellation's position accuracy goes if one satellite alone stops, for its dependability score
(ui/satellite_score.py). Worked out once a day with the coverage map (ui/coverage_data.py build), never on a page.

Position error is about PDOP × range error, so 1/PDOP is proportional to accuracy: half of it means twice the error. No
position is an accuracy of 0. Counting only whether a position exists gave every GPS satellite a loss of 0, though the
error grows without it."""
import numpy as np

# Where a coverage file holds these figures. Until 26 Dec 2026 "loss" held the share of place and time that loses its
# position: another measure under another name, so no code reads the one as the other.
KEY = "accuracy_loss"


def figures(satellites, lats, lons, times, mask_deg, day_grid, silent=None):
    """{"base", "by_satellite": {name: share of the accuracy lost, 0 to 1}, "silent": the same for the satellites in
    `silent`}, or None when no place ever gets a position.

    base: the share of place and time with a position from these satellites alone, each place weighed by the area it
    stands for (cos latitude). A position or none: no PDOP limit. No page shows it.
    Accuracy is 1/PDOP, 0 with no position, averaged over the same places and moments. A satellite's loss is (with it −
    without it) / with it. For one of `satellites`, "with it" is all of them; a silent one is not among them, so "without
    it" is all of them and it is added back: the same question, so its figure is what it was while it worked, and does
    not jump on the day it falls silent.
    satellites, places, moments, mask and day_grid (ui/coverage_data.py) are the coverage map's own: the full grid and
    every 15-minute moment take under a minute for all constellations together, so nothing is made coarser."""
    weights = np.cos(np.radians(lats))

    def average(values):
        return float(np.average(values.mean(axis=1), weights=weights))

    def accuracy(some):
        return average(np.nan_to_num(1 / day_grid(some, lats, lons, times, mask_deg)[0]))

    pdop, _ = day_grid(satellites, lats, lons, times, mask_deg)
    base, now = average(~np.isnan(pdop)), average(np.nan_to_num(1 / pdop))
    if base <= 0:
        return None

    def lost(with_it, without):
        return round(min(max((with_it - without) / with_it, 0.0), 1.0), 5)

    return {"base": round(base, 5),
            "by_satellite": {name: lost(now, accuracy({k: v for k, v in satellites.items() if k != name})) for name in satellites},
            "silent": {name: lost(accuracy({**satellites, name: sat}), now) for name, sat in (silent or {}).items()}}
