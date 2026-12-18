"""Where each medium Earth orbit (MEO) satellite is against where its system says it should be.

BeiDou-3 MEO, GPS, GLONASS and Galileo are judged by orbital plane, not by longitude slot. From each satellite's
newest mean elements, all moved to one common time (the newest epoch among them):

  plane         Which plane its orbit is in, from its node (right ascension of the ascending node, RAAN).
                The planes sit an equal step apart (config/meo_nominal.py), so the whole pattern's turn
                is fitted to every satellite at once; each satellite is in the nearest plane of that
                pattern and its offset is how far its node is from that plane's. The plane is named by
                the registry plane most of its satellites have; a satellite the registry puts in
                another plane is named in `plane_agrees`.
  spacing       The gap in argument of latitude to the next satellite ahead in the same plane, against
                the gap between their two slots in the source's slot table. Both neighbours count:
                the worse of the gap ahead and the gap behind is scored. The sources give how far one
                satellite may be from its slot, so a gap, set by two satellites, is allowed twice that.
                A satellite away from its working height (outside the height tolerance) is passing
                through the plane, not holding a slot: it is left out of its neighbours' gaps.
                Two satellites the registry puts in one slot (GPS keeps an older satellite near the slot a
                newer one took over): the one nearer the slot holds it; the other, `shares_slot`, is left
                out of the gaps too and is not judged on spacing.
  inclination   Tilt against the nominal.     height   Semi-major axis against the nominal.
  eccentricity  Against the most the system allows.

Galileo's two satellites in the eccentric orbit (registry plane X) are judged against that orbit:
inclination, height and eccentricity only.

Health score (0 to 100, bands as the other scores: 80 healthy, 60 fair, 40 degraded, below critical):
each part scores 100 while its error is within its tolerance and falls in a straight line to 0 at three
times the tolerance. The overall score is the weighted mean of the parts that could be worked out,
with WEIGHTS (spacing counts most: it is what keeps coverage even). Manoeuvres are not part of the
score: they need history, which these systems mostly lack (see analysis/meo_run.py).

Two diagnostics, not scored, as the team's static MEO app (ElectricPlant19/Static_MEO_GNSS_Monitor) shows them:
  along_track_km_day   2 pi a0 (n - n0): how fast it gains (+) or loses (-) its place along the orbit against a
                       satellite at the nominal height, from its mean motion. A circular-orbit approximation.
  tilt_vs_peers_deg    The angle between its orbit's normal and the mean normal of the OTHER satellites in its fitted
                       plane: node and inclination differences in one number. None with no peer.

Two-body motion only, with the Earth's flattening (J2) for the node's drift. Over the day or two
between epochs that is well inside the tolerances. The argument of latitude from mean elements uses
the first-order correction for eccentricity.
"""
import math

import numpy as np

from analysis import score_rules
from config.meo_nominal import NOMINAL

MU = 398600.4418      # km^3/s^2
EARTH_KM = 6378.137
J2 = 1.08262668e-3
WEIGHTS = {"plane": 0.20, "spacing": 0.30, "inclination": 0.20, "height": 0.15, "eccentricity": 0.15}
EXTENDED = "Extended"   # the plane name for Galileo's eccentric-orbit pair
NO_PLANE = "No plane"   # the plane name for a GPS or GLONASS satellite the registry gives no plane yet: no score


def wrap(deg):
    """An angle in degrees, to -180..180."""
    return (deg + 180) % 360 - 180


def part_score(error, tolerance):
    """100 within the tolerance, then a straight line to 0 at three times it."""
    over = abs(error) - tolerance
    return 100.0 if over <= 0 else max(0.0, 100.0 - 50.0 * over / tolerance)


def status_of(score):
    word = score_rules.status_word(score)
    return f"{score_rules.STATUS_EMOJI[word]} {word}"


def semi_major_axis_km(mean_motion_rev_day):
    n = mean_motion_rev_day * 2 * math.pi / 86400
    return (MU / n ** 2) ** (1 / 3)


def _node_rate_deg_day(a, e, i_deg, n_rev_day):
    """The node's drift from the Earth's flattening (J2), degrees a day."""
    return -1.5 * n_rev_day * 360 * J2 * (EARTH_KM / a) ** 2 * math.cos(math.radians(i_deg)) / (1 - e * e) ** 2


def at_common_time(elements):
    """{name: {raan, u, i, a, e}} for {name: newest element row}, all moved to the newest epoch among them."""
    when = max(row["EPOCH"] for row in elements.values())
    moved = {}
    for name, row in elements.items():
        n, e, i = float(row["MEAN_MOTION"]), float(row["ECCENTRICITY"]), float(row["INCLINATION"])
        a = semi_major_axis_km(n)
        days = (when - row["EPOCH"]).total_seconds() / 86400
        m = float(row["MEAN_ANOMALY"])
        u = float(row["ARG_OF_PERICENTER"]) + m + math.degrees(2 * e * math.sin(math.radians(m))) + n * 360 * days
        moved[name] = {"raan": (float(row["RA_OF_ASC_NODE"]) + _node_rate_deg_day(a, e, i, n) * days) % 360,
                       "u": u % 360, "i": i, "a": a, "e": e}
    return moved


def _normal(raan_deg, inclination_deg):
    """The unit normal of an orbit plane (its angular momentum's direction) in the inertial frame."""
    node, tilt = math.radians(raan_deg), math.radians(inclination_deg)
    return np.array([math.sin(node) * math.sin(tilt), -math.cos(node) * math.sin(tilt), math.cos(tilt)])


def _diagnostics(rows, now, elements, nominal):
    """Adds along_track_km_day and tilt_vs_peers_deg to each row (see the module's notes). Scores are not touched."""
    for name, row in rows.items():
        a0 = nominal["extended"]["semi_major_axis_km"] if row["plane"] == EXTENDED else nominal["semi_major_axis_km"]
        n0 = math.sqrt(MU / a0 ** 3) * 86400 / (2 * math.pi)   # rev/day at the nominal height
        row["along_track_km_day"] = 2 * math.pi * a0 * (float(elements[name]["MEAN_MOTION"]) - n0)
        peers = [_normal(now[other]["raan"], now[other]["i"]) for other in rows
                 if other != name and rows[other]["plane"] == row["plane"] and row["plane"] not in (EXTENDED, NO_PLANE)]
        row["tilt_vs_peers_deg"] = None
        if peers:
            mean, own = np.sum(peers, axis=0), _normal(now[name]["raan"], now[name]["i"])
            mean /= np.linalg.norm(mean)
            row["tilt_vs_peers_deg"] = math.degrees(math.atan2(np.linalg.norm(np.cross(own, mean)), float(own @ mean)))


def fit_planes(raans, spacing):
    """(turn, [plane index per satellite], [offset per satellite]) for planes `spacing` degrees apart.

    Multiplying every node by the number of planes puts all the planes on one angle, so its circular
    mean gives the pattern's turn."""
    count = round(360 / spacing)
    turn = math.degrees(np.angle(np.mean(np.exp(1j * count * np.radians(raans))))) / count
    index = [round((r - turn) / spacing) % count for r in raans]
    return turn, index, [wrap(r - turn - k * spacing) for r, k in zip(raans, index)]


def _name_planes(index, registry_planes):
    """{plane index: name}: the registry plane most of its satellites have."""
    names = {}
    for k in set(index):
        given = [p for j, p in zip(index, registry_planes) if j == k and p]
        names[k] = max(sorted(set(given)), key=given.count) if given else f"unnamed {k + 1}"
    return names


def _slot_key(slot):
    """The registry's slot name as the slot tables write it: GLONASS's "07" is slot "7"."""
    return str(int(slot)) if slot.isdigit() else slot


def _spacing(members, now, slots):
    """{name: [(gap is, gap should be, error), ahead then behind]} for one plane's satellites with a known slot.

    members: [(name, registry slot)], only satellites at their working height."""
    known = sorted((now[name]["u"], name, slots[_slot_key(slot)]) for name, slot in members if _slot_key(slot) in slots)
    gaps = {name: [] for _, name, _ in known}
    if len(known) < 2:
        return gaps
    for (u, name, nominal), (u_next, name_next, nominal_next) in zip(known, known[1:] + known[:1]):
        actual, should = (u_next - u) % 360, (nominal_next - nominal) % 360
        gap = (actual, should, wrap(actual - should))
        gaps[name].append(gap)
        gaps[name_next].append(gap)
    return gaps


def _holders(rows, working, slot_of):
    """`working` without the satellites that share a listed slot with one nearer it, marking those `shares_slot`."""
    by_slot = {}
    for name in working:
        if rows[name]["slot_at"] is not None:
            by_slot.setdefault(_slot_key(slot_of[name]), []).append(name)
    for names in by_slot.values():
        for name in sorted(names, key=lambda n: abs(wrap(rows[n]["u"] - rows[n]["slot_at"])))[1:]:
            rows[name]["shares_slot"] = True
    return [name for name in working if not rows[name]["shares_slot"]]


def _slot_positions(rows, working, now, slot_of, slots):
    """Set each row's "slot_at": where its own slot is now, in argument of latitude, or None without one.

    All slots move together, so one turn, fitted to the satellites at their working height, places them all."""
    held = [name for name in working if _slot_key(slot_of[name]) in slots]
    if not held:
        return
    turn = math.degrees(np.angle(np.mean([np.exp(1j * math.radians(now[name]["u"] - slots[_slot_key(slot_of[name])]))
                                          for name in held])))
    for name, slot in slot_of.items():
        rows[name]["slot_at"] = (slots[_slot_key(slot)] + turn) % 360 if _slot_key(slot) in slots else None


def assess(system, elements, registry):
    """One row per satellite of `system` ("BeiDou-3 MEO", "GPS", "GLONASS" or "Galileo"), in the order of `elements`.

    elements: {name: newest element row, with EPOCH a datetime}. registry: {name: registry row (plane,
    slot, signal_id_now)}. Each row: name, signal_id, plane (from the orbit), registry_plane, plane_agrees,
    slot (the registry's), u (argument of latitude now), slot_at (where its slot is now, or None), shares_slot
    (another satellite nearer its slot holds it),
    node_rate (its node's drift from J2, degrees a day), checks ([(measure, should be, is, error, score)]),
    parts ({measure: score}), score, status. A GPS or GLONASS satellite the registry gives no plane yet has plane
    NO_PLANE, no checks, score None and status "": there is nothing to judge it against.
    """
    nominal = {key: value.value for key, value in NOMINAL[system].items()}
    now = at_common_time(elements)
    names = list(elements)
    plane_of = {name: nominal["registry_planes"].get(registry[name]["plane"]) for name in names}
    in_planes = [name for name in names if plane_of[name]]
    rows = {name: {"name": name, "signal_id": registry[name]["signal_id_now"], "u": now[name]["u"],
                   "registry_plane": plane_of[name], "slot": registry[name]["slot"], "slot_at": None,
                   "checks": [], "plane": EXTENDED if "extended" in nominal else NO_PLANE, "plane_agrees": True,
                   "shares_slot": False,
                   "node_rate": _node_rate_deg_day(now[name]["a"], now[name]["e"], now[name]["i"],
                                                   float(elements[name]["MEAN_MOTION"]))} for name in names}

    if in_planes:
        _, index, offsets = fit_planes([now[name]["raan"] for name in in_planes], nominal["plane_spacing_deg"])
        plane_names = _name_planes(index, [plane_of[name] for name in in_planes])
        for name, k, offset in zip(in_planes, index, offsets):
            rows[name]["plane"], rows[name]["plane_agrees"] = plane_names[k], plane_names[k] == plane_of[name]
            rows[name]["checks"].append(("plane", 0.0, offset, offset,
                                         part_score(offset, nominal["plane_tolerance_deg"])))
        working = [name for name in in_planes
                   if abs(now[name]["a"] - nominal["semi_major_axis_km"]) <= nominal["semi_major_axis_tolerance_km"]]
        slot_of = {name: registry[name]["slot"] for name in in_planes}
        _slot_positions(rows, working, now, slot_of, nominal["slots"])
        working = _holders(rows, working, slot_of)
        _slot_positions(rows, working, now, slot_of, nominal["slots"])   # placed again without the second in a slot
        for plane in set(plane_names.values()):
            members = [(name, registry[name]["slot"]) for name in working if rows[name]["plane"] == plane]
            for name, gaps in _spacing(members, now, nominal["slots"]).items():
                if gaps:
                    actual, should, error = max(gaps, key=lambda gap: abs(gap[2]))
                    rows[name]["checks"].append(("spacing", should, actual, error,
                                                 part_score(error, 2 * nominal["spacing_tolerance_deg"])))

    for name in names:
        orbit, row = now[name], rows[name]
        if plane_of[name]:
            targets = [("inclination", nominal["inclination_deg"], orbit["i"], nominal["inclination_tolerance_deg"]),
                       ("height", nominal["semi_major_axis_km"], orbit["a"], nominal["semi_major_axis_tolerance_km"])]
            row["checks"].append(("eccentricity", nominal["eccentricity_max"], orbit["e"],
                                  max(0.0, orbit["e"] - nominal["eccentricity_max"]),
                                  part_score(orbit["e"], nominal["eccentricity_max"])))
        elif "extended" in nominal:
            ext = nominal["extended"]
            targets = [("inclination", ext["inclination_deg"], orbit["i"], nominal["inclination_tolerance_deg"]),
                       ("height", ext["semi_major_axis_km"], orbit["a"], nominal["semi_major_axis_tolerance_km"]),
                       ("eccentricity", ext["eccentricity"], orbit["e"], nominal["extended_eccentricity_tolerance"])]
        else:
            targets = []
        for measure, should, actual, tolerance in targets:
            row["checks"].append((measure, should, actual, actual - should, part_score(actual - should, tolerance)))
        row["checks"].sort(key=lambda check: list(WEIGHTS).index(check[0]))
        row["parts"] = {measure: score for measure, *_, score in row["checks"]}
        weight = sum(WEIGHTS[m] for m in row["parts"])
        row["score"] = sum(WEIGHTS[m] * s for m, s in row["parts"].items()) / weight if weight else None
        row["status"] = status_of(row["score"]) if row["score"] is not None else ""
    _diagnostics(rows, now, elements, nominal)
    return [rows[name] for name in names]


def plane_drift(system, rows):
    """{plane: {offset, offset_limit, rate, gap, gap_limit}} for each plane of slots in `rows` (assess's), not the
    eccentric orbit.

      offset  How far the plane's node sits from the fitted pattern of equally spaced planes: the mean of its
              satellites' plane offsets, degrees.
      rate    How fast that offset is changing, degrees a year: the plane's node drift from the Earth's flattening
              (J2), worked out from its satellites' tilt and height, less the whole pattern's (every satellite in a
              plane, as fit_planes weighs them). From the newest elements, so it needs no history. The same sign
              as offset means moving away from the pattern.
      gap     The spacing spread inside the plane: the worst gap error against the slot table, degrees, or None
              when no gap could be measured.
    The limits are those the satellites' own plane and spacing checks use.
    """
    nominal = NOMINAL[system]
    in_planes = [row for row in rows if row["plane"] not in (EXTENDED, NO_PLANE)]
    if not in_planes:
        return {}
    pattern_rate = np.mean([row["node_rate"] for row in in_planes])
    out = {}
    for plane in {row["plane"] for row in in_planes}:
        members = [row for row in in_planes if row["plane"] == plane]
        checks = [{check[0]: check for check in row["checks"]} for row in members]
        gaps = [abs(check["spacing"][3]) for check in checks if "spacing" in check]
        out[plane] = {"offset": float(np.mean([check["plane"][3] for check in checks])),
                      "offset_limit": nominal["plane_tolerance_deg"].value,
                      "rate": float(np.mean([row["node_rate"] for row in members]) - pattern_rate) * 365.25,
                      "gap": max(gaps) if gaps else None,
                      "gap_limit": 2 * nominal["spacing_tolerance_deg"].value}
    return out
