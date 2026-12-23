"""The coverage map's tiles cut along the coast: where the coast crosses a tile, the tile's parts and the cut between them.

Worked out once per grid (the coast and the grid do not change from day to day) and kept. Everything is in the map's own
units: x to the right from its west edge, y down from its north edge, `k` units to a degree both ways, as the tiles are.

A coastline ring is simplified to the tile's size and broken at every grid line, so each piece (an arc) lies in one tile.
An arc from edge to edge splits its tile's outline in two; a ring wholly inside a tile is an island, and a hole in the
part around it. A cut that would leave a part too thin to see is not made, so a tile always keeps at least one part.
"""
import json
import math
from functools import lru_cache
from itertools import groupby
from pathlib import Path

import numpy as np

from ui import nutshell_settings as ns

LAND = Path(__file__).with_name("land.json")
# The land file closes its rings along the date line and the South Pole; those edges are not coast, so they are pushed
# off the map. Every other point is moved by a hair (degrees), so none sits exactly on a grid line.
_OFF_MAP, _HAIR = 0.5, 0.0037


def _rings():
    out = []
    for flat in json.loads(LAND.read_text(encoding="utf-8"))["rings"]:
        out.append([(lon + math.copysign(_OFF_MAP, lon) if abs(lon) >= 180 else lon + _HAIR,
                     lat - _OFF_MAP if lat <= -90 else lat + _HAIR) for lon, lat in zip(flat[0::2], flat[1::2])])
    return out


def _simplify(points, tolerance):
    """Douglas-Peucker: the line through fewer points, nowhere further than `tolerance` from the one given."""
    if len(points) < 3:
        return points
    (ax, ay), (bx, by) = points[0], points[-1]
    long = math.hypot(bx - ax, by - ay)
    off = [abs((bx - ax) * (ay - y) - (ax - x) * (by - ay)) / long if long else math.hypot(x - ax, y - ay)
           for x, y in points[1:-1]]
    far = max(range(len(off)), key=off.__getitem__)
    if off[far] <= tolerance:
        return [points[0], points[-1]]
    return _simplify(points[:far + 2], tolerance)[:-1] + _simplify(points[far + 1:], tolerance)


def _simple_ring(ring, tolerance):
    """A closed ring simplified in two halves, between its first point and the one furthest from it."""
    far = max(range(len(ring)), key=lambda i: math.dist(ring[0], ring[i]))
    return _simplify(ring[:far + 1], tolerance)[:-1] + _simplify(ring[far:] + ring[:1], tolerance)[:-1]


def area(ring):
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1])) / 2


def _edges(rings):
    """Every edge of the rings as four columns: x0, y0, x1, y1."""
    return np.array([(*a, *b) for ring in rings for a, b in zip(ring, ring[1:] + ring[:1])]).T


def inside(x, y, edges):
    """Whether each point lies inside, even-odd over all the rings: a lake ring inside a land ring is water."""
    x0, y0, x1, y1 = edges
    x, y = np.atleast_1d(x)[:, None], np.atleast_1d(y)[:, None]
    with np.errstate(divide="ignore", invalid="ignore"):   # a level edge is never crossed
        return (((y0 > y) != (y1 > y)) & (x < x0 + (y - y0) * (x1 - x0) / (y1 - y0))).sum(axis=1) % 2 == 1


def width(part):
    """A part's mean width: twice its area over the length of its edges (a long strip's own width)."""
    edges = sum(math.dist(a, b) for ring in part for a, b in zip(ring, ring[1:] + ring[:1]))
    return 2 * (abs(area(part[0])) - sum(abs(area(hole)) for hole in part[1:])) / edges


def _arcs(ring, size):
    """{tile (column, row): [(points, closed)]}: the ring broken at every grid line."""
    steps = []
    for a, b in zip(ring, ring[1:] + ring[:1]):
        cuts = {0.0, 1.0}
        for p, q in zip(a, b):
            low, high = sorted((p, q))
            cuts |= {(line * size - p) / (q - p) for line in range(math.ceil(low / size), math.floor(high / size) + 1) if p != q}
        cuts = sorted(cuts)
        at = [(a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])) for t in cuts]
        for p, q in zip(at, at[1:]):
            steps.append(((math.floor((p[0] + q[0]) / 2 / size), math.floor((p[1] + q[1]) / 2 / size)), p, q))
    turn = next((i for i in range(len(steps)) if steps[i][0] != steps[i - 1][0]), None)
    out = {}
    if turn is None:
        out[steps[0][0]] = [(ring, True)]
        return out
    for cell, run in groupby(steps[turn:] + steps[:turn], key=lambda s: s[0]):
        run = list(run)
        out.setdefault(cell, []).append(([run[0][1], *(q for _, _, q in run)], False))
    return out


def _with_point(ring, p):
    """(the ring with p on it as a corner, p's place in it), or None when p is not on the ring's edge."""
    for i, (a, b) in enumerate(zip(ring, ring[1:] + ring[:1])):
        if abs(math.dist(a, p) + math.dist(p, b) - math.dist(a, b)) < 1e-9:
            return [*ring[:i + 1], p, *ring[i + 1:]], i + 1
    return None


def _split(ring, arc):
    """The ring's two parts either side of an arc from edge to edge, or None when the arc does not join its edges."""
    first = _with_point(ring, arc[0])
    second = first and _with_point(first[0], arc[-1])
    if not second:
        return None
    ring, j = second
    i = ring.index(arc[0])
    walk = lambda a, b: ring[a:b + 1] if a <= b else ring[a:] + ring[:b + 1]
    return [arc + walk(j, i)[1:-1], arc[::-1] + walk(i, j)[1:-1]]


def _crosses(line, others):
    """Whether a line crosses any of the others, or itself (simplifying can make two shores of a strait cross)."""
    def turn(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def cross(a, b, c, d):
        return turn(a, b, c) * turn(a, b, d) < 0 and turn(c, d, a) * turn(c, d, b) < 0

    mine = list(zip(line, line[1:]))
    return (any(cross(*s, *t) for s in mine for other in others for t in zip(other, other[1:]))
            or any(cross(*s, *t) for i, s in enumerate(mine) for t in mine[i + 2:]))


def _cut_tile(square, arcs):
    """(the tile's parts, the cuts between them, the coast from edge to edge it did not cut along). A part is [its
    outline, its holes...]."""
    parts, cuts, uncut = [[square]], [], []
    for points, closed in sorted(arcs, key=lambda a: a[1]):   # from edge to edge first: an island is a hole in a part
        line = points + points[:1] if closed else points
        if not _crosses(line, cuts):
            for n, part in enumerate(parts):
                if closed:
                    new = [[*part, points], [points]] if inside(*points[0], _edges(part))[0] else None
                else:
                    new = _split(part[0], points)
                    new = new and [[ring] for ring in new]
                if new:
                    if min(map(width, new)) >= ns.GEO_PART_MIN:
                        parts[n:n + 1] = new
                        cuts.append(line)
                    break
        if not closed and line not in cuts:
            uncut.append(line)
    return parts, cuts, uncut


def _is_land(part, coast_edges):
    """Whether most of a part is land, asked at points across it: a shore too fine to cut does not decide it."""
    x0, y0, x1, y1 = _edges(part)
    votes = []
    for n in range(1, 8):
        y = y0.min() + (y0.max() - y0.min()) * n / 8 + 1e-6
        on = (y0 > y) != (y1 > y)
        xs = np.sort(x0[on] + (y - y0[on]) * (x1[on] - x0[on]) / (y1[on] - y0[on]))
        votes += [(b - a, a + (b - a) * f, y) for a, b in zip(xs[0::2], xs[1::2]) for f in (0.2, 0.5, 0.8)]
    weight, x, y = np.array(votes).T
    return weight[inside(x, y, coast_edges)].sum() > weight.sum() / 2


def _runs(numbers):
    """[(first, one past the last)] of each unbroken run of whole numbers."""
    numbers = sorted(numbers)
    starts = [n for i, n in enumerate(numbers) if i == 0 or numbers[i - 1] != n - 1]
    ends = [n + 1 for i, n in enumerate(numbers) if i == len(numbers) - 1 or numbers[i + 1] != n + 1]
    return list(zip(starts, ends))


@lru_cache(maxsize=16)
def coast(west, east, south, north, k, step, centres):
    """The coast on one grid of tiles, `centres` their (lat, lon): {"tiles": [its parts, ...] in the order given, "sea":
    every part that is water, "edges": the lines between neighbouring tiles, "cuts": the cuts between a tile's parts,
    "uncut": the coast from edge to edge of a tile, too fine to cut it (drawn as a gap too, so the coast runs on
    unbroken), "outside": the coast where the map has no tile}."""
    size = step * k
    rings = [_simple_ring([((lon - west) * k, (north - lat) * k) for lon, lat in ring], ns.GEO_COAST_DETAIL * size)
             for ring in _rings()]
    rings = [ring for ring in rings if len(ring) > 2]
    arcs, coast_edges = {}, _edges(rings)
    for ring in rings:
        for cell, found in _arcs(ring, size).items():
            arcs.setdefault(cell, []).extend(found)
    tiles, cuts, uncut, sea = [], [], [], []
    cells = [(round((lon - west) / step - 0.5), round((north - lat) / step - 0.5)) for lat, lon in centres]
    for c, r in cells:
        square = [(c * size, r * size), ((c + 1) * size, r * size), ((c + 1) * size, (r + 1) * size), (c * size, (r + 1) * size)]
        crossed = arcs.get((c, r), [])
        parts, cut, left = _cut_tile(square, crossed)
        tiles.append(parts)
        cuts += cut
        uncut += left
        if crossed:
            sea += [part for part in parts if not _is_land(part, coast_edges)]
        elif not inside((c + 0.5) * size, (r + 0.5) * size, coast_edges)[0]:   # no coast in it: one point tells for all of it
            sea += parts
    at = set(cells)
    edges = [[(c * size, a * size), (c * size, b * size)] for c in range(1, round((east - west) / step))
             for a, b in _runs(r for q, r in at if q == c and (c - 1, r) in at)]
    edges += [[(a * size, r * size), (b * size, r * size)] for r in range(1, round((north - south) / step))
              for a, b in _runs(c for c, q in at if q == r and (c, r - 1) in at)]
    on_map = lambda c, r: 0 <= c < (east - west) / step and 0 <= r < (north - south) / step
    outside = [points + points[:1] if closed else points for cell, found in arcs.items()
               if on_map(*cell) and cell not in at for points, closed in found]
    return {"tiles": tiles, "sea": sea, "edges": edges, "cuts": cuts, "uncut": uncut, "outside": outside}


def path(lines, closed=False):
    """SVG path data for some lines of points."""
    return "".join("M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in line) + ("Z" if closed else "") for line in lines)
