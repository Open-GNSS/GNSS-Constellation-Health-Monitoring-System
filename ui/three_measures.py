"""Orbit kept, station held, clock steady and the burn record: the four measures on one constellation's own page, one step deeper than
Home. A strip at the top declares the counts; each satellite's tile carries what each measure read, with the figure
behind it in the square's tooltip. What counts for each measure is in ui/limits.py (MEASURES, CLOCK_STEADY_NS).
"""
from datetime import date, timedelta
from html import escape

from evidence.registry_tables import clock_record, judged_by_plane
from evidence.settings import DAYS_OUT_WINDOW
from ui import almanac_status, icons, limits, meo_overview, palette, surfaces, systems, tooltip
from ui.measures import status_counts
from ui.overview_settings import PART_TERMS, STATE_CLASS, TILE_CHECKS

# (key in ui.system_summary's counts, the words on the page), in the order shown everywhere.
MEASURES = [("orbit", "Orbit kept"), ("station", "Station held"), ("clock", "Clock steady"), ("care", "Burn record")]
# The table's columns: (heading, one plain line), by how the constellation is judged.
STATION_LINE = {"slot": "in its slot and not drifting", "plane": "in step with its plane"}
FLAG = {"ok": ("healthy", "ok"), "bad": ("unhealthy", "bad"), "silent": ("silent: no navigation message", "bad"),
        None: ("not read", "idle")}
UNCLEAR = "heard, its health not clear"
USABLE_LABEL = "In service and not silent"
USABLE_COUNT = "{ok} of {judged} satellites"   # the share's own set (ui/almanac_status.py counts_in_service)


DAYS_OUT_LABEL = f"Days out, last {DAYS_OUT_WINDOW} days"
DAYS_OUT_WHY = {"silent": "silent", "unhealthy": "flagged itself unhealthy"}


def day_runs(days):
    """ISO days in order, in words: "24 Nov, 14 Dec to 16 Dec, 21 Dec and 22 Dec"."""
    runs = []
    for day in map(date.fromisoformat, days):
        if runs and day - runs[-1][-1] == timedelta(days=1):
            runs[-1].append(day)
        else:
            runs.append([day])
    joins = {1: "", 2: " and "}
    return ", ".join(joins.get(len(run), " to ").join(f"{day.day} {day:%b}" for day in dict.fromkeys((run[0], run[-1])))
                     for run in runs)


def _days_out(summary):
    """[(satellite, its days and why, "3 of 30 days", the points they took)], most first: what the days a satellite was
    silent or flagged itself unhealthy took off the score (ui/system_summary.py _days_out)."""
    measured = sum(rate * weight for _, rate, weight in summary["score_parts"])
    return [(name, f"{day_runs([day for day, *_ in days])}: "
             + " or ".join(words for why, words in DAYS_OUT_WHY.items() if any(kind == why for _, kind, *_ in days)),
             f"{len(days)} of {judged} days", f"−{lost * measured:.1f}")
            for name, lost, days, judged in summary.get("days_out") or ()]


def _chip(words, count, of):
    if not of:
        return surfaces.chip(f"{words}: not read", "idle")
    return surfaces.chip(f"{words} {count} of {of}", surfaces.share_tone(100 * count / of))


def _whole_points(rates, score):
    """Each part's points as whole numbers that add up to the score shown: each rounded down, then the points left
    given to the parts that lost the most to rounding (so 29.64 + 19.76 shows as 29 + 20 beside a score of 49)."""
    exact = [rate * weight for _, rate, weight in rates]
    whole = [int(value) for value in exact]
    for at in sorted(range(len(exact)), key=lambda i: exact[i] - whole[i], reverse=True)[:score - sum(whole)]:
        whole[at] += 1
    return whole


def _usable(summary):
    if summary.get("usable_part"):
        ok, judged, share = summary["usable_part"]
        return ok, judged, share
    usable = summary.get("usable")
    if usable and usable[1]:
        ok, judged = usable
        return ok, judged, ok / judged
    return None


def score_sum(summary, total=True):
    """The score opened into its parts, so it can be checked: one bar of 100 cut into each attribute's share (its
    weight for the constellation's mission), each share filled as far as its pass rate, so the filled length is the
    score; under it each attribute's pass rate × weight = its points, adding up to the score. Home's open card and the
    constellation's own page show the same; the page leaves out the total (total=False), its header shows the score."""
    score, rates = summary["score"], summary["score_parts"]
    if score is None:
        return '<p class="small">No score: none of the attributes could be read today.</p>'
    names = dict(MEASURES)
    mission = limits.MISSION.get(systems.system_of(summary["name"]), "global")
    usable = _usable(summary)
    regular = summary.get("regular") if usable else None
    days = _days_out(summary) if regular is not None else []
    factor = usable[2] * (1 if regular is None else regular) if usable else 1.0
    scored = [(key, rate, weight, rate * weight * factor) for key, rate, weight in rates]
    # read aloud in full; on the page the bar says it: each part's name over it, its points under it
    words = ", ".join(f"{names[key]} {rate:.0f}% of its {weight:.0%} share: {points:.1f} points"
                      for key, rate, weight, points in scored)
    words += f"; score {score} out of 100, weighed for a {mission} constellation"
    applies = len(_read(summary))   # the burn record applies only where burns were found
    if len(rates) < applies:
        words += f"; {applies - len(rates)} not read today, so the others count for its share"
    if usable:
        ok, judged, share = usable
        words += f"; {USABLE_LABEL}: {USABLE_COUNT.format(ok=ok, judged=judged)}, factor {share:.2f}"
    if days:
        words += f"; {DAYS_OUT_LABEL}: factor {regular:.2f}, " + ", ".join(
            f"{name} {when}, {count}, {points} points" for name, when, count, points in days)
    # each part as wide as its weight, its weight said over it; filled as far as its pass rate; the points it adds under
    points = _whole_points([(key, rate * factor, weight) for key, rate, weight in rates], score)
    parts = "".join(
        f'<div class="ss-seg" style="flex:{weight:.4f}"><span class="ss-head"><span class="ss-name">'
        f'{escape(names[key].split()[0])}</span><span class="ss-w num">{weight:.0%}</span></span>'
        f'<span class="ss-slot"><i class="{surfaces.share_tone(rate)}" style="width:{rate:.1f}%"></i></span>'
        f'<span class="ss-pts">+<b class="num">{points}</b></span></div>'
        for (key, rate, weight), points in zip(rates, points))
    key = ('<div class="ssum-key small" aria-hidden="true"><span><b class="k-width">↔</b>width: its weight</span>'
           '<span><i class="k-fill"></i>filled: satellites that pass</span><span><b>+</b> points it adds</span></div>')
    usable_html = ""
    if usable:
        ok, judged, share = usable
        usable_html = (f'<div class="ssum-usable small"><span>{escape(USABLE_LABEL)}</span>'
                       f'<b class="num">{escape(USABLE_COUNT.format(ok=ok, judged=judged))}</b><span>× {share:.2f}</span></div>')
    days_html = ""
    if days:
        usable_html += (f'<div class="ssum-usable small"><span>{escape(DAYS_OUT_LABEL)}</span><span>× {regular:.2f}</span></div>')
        days_html = '<div class="ssum-days small" aria-hidden="true">' + "".join(
            f'<div><b>{escape(name)}</b><span>{escape(when)}</span><span class="num">{count}</span>'
            f'<b class="num">{points}</b></div>' for name, when, count, points in days) + "</div>"
    total_html = (f'<span class="ss-eq" aria-hidden="true">=</span><div class="ss-total {surfaces.band(score)}" '
                  f'aria-hidden="true"><b class="num">{score}</b><small>/100</small></div>') if total else ""
    return (f'<div class="ssum-wrap" role="img" aria-label="{escape(words)}">{key}<div class="ssum">'
            f'<div class="ssum-bar" aria-hidden="true">{parts}</div>{usable_html}{total_html}</div>{days_html}</div>')


PARTS_WORDS = "{system}'s score counts every satellite of its parts once, so it sits between their own scores"


def part_scores(system, current=""):
    """A constellation of several parts (BeiDou-3: IGSO & GEO, MEO): each part's own score in a small box beside the
    whole's, the part being read marked, and one line saying how the whole is made. "" for a one-part constellation."""
    if not system.get("part_scores"):
        return ""
    boxes = "".join(
        f'<span class="ps-box{" here" if label == current else ""} {surfaces.band(score) if score is not None else "idle"}">'
        f'<small>{escape(label)}</small><b class="num">{score if score is not None else "–"}</b></span>'
        for label, score in system["part_scores"])
    return (f'<div class="ps"><div class="ps-boxes">{boxes}</div>'
            f'<p class="small">{escape(PARTS_WORDS.format(system=system["name"]))}</p></div>')


def header(summary, healthy, total, words, meta_html="", official_html="", with_sum=True):
    """The page's one header: the score large in its band's colour, the count beside it ("2 of 8 healthy and in their
    slot"), then small chips (its own flag, the clock record, the window) and the operator's status link; under it
    the score's sum (score_sum, without its total) unless with_sum is False (Overview draws it with its what-ifs).
    Every satellite's result is in the section under the page."""
    part = systems.part_name(summary["name"])   # on one part's page the score names the part, never the whole
    score = summary["score"]
    band = surfaces.band(score) if score is not None else "idle"
    flag = _chip("says healthy", summary["flagged_healthy"], summary["checked"])
    label = f"{part} score" if part else "score"
    words = almanac_status.count_words(summary, words)
    return (f'<div class="ovh"><div class="ovh-score {band}" role="img" aria-label="{escape(label)} '
            f'{score if score is not None else "not read"} of 100"><b class="num">{score if score is not None else "–"}</b>'
            f'<small>/100</small><span>{escape(label)}</span></div>'
            f'<div class="ovh-main"><div class="ovh-count"><span class="big num">{healthy} of {total}</span>'
            f'<span class="muted">{escape(words)}</span></div>'
            f'<div class="ovh-meta">{flag}{record_line(summary["name"])}{meta_html}{official_html}</div></div></div>'
            + (score_sum(summary, total=False) if score is not None and with_sum else ""))


def states(health, weights=None):
    """The satellites' scores as one stacked bar: how many are healthy, fair, degraded and critical, the count in each
    part and in the key (Critical hatched, so shape tells it from Degraded). How a score is made opens from its title."""
    counts = status_counts(health)
    if not sum(n for _, n in counts):
        return ""
    said = ", ".join(f"{n} {word.lower()}" for word, n in counts)
    segments = "".join(f'<span class="lb-seg st {STATE_CLASS[word]}" style="flex:{n}"><b class="num">{n}</b></span>'
                       for word, n in counts if n)
    key = "".join(f'<span><i class="lb-sw st {STATE_CLASS[word]}" aria-hidden="true"></i>{word.lower()} '
                  f'<b class="num">{n}</b></span>' for word, n in counts)
    how = tooltip.tip_html("Satellite scores", tooltip.glance(
        "Each satellite's score out of 100, from its parts:",
        [("", PART_TERMS.get(label, label), f"{weight}%") for label, weight in (weights or limits.SCORE_WEIGHTS)],
        note=" · ".join(f"{word} from {low}" if low else f"{word} under {limits.STATUS_FROM[i - 1][1]}"
                        for i, (word, low) in enumerate(limits.STATUS_FROM))), key="overview_states")
    return (f'<div class="lb ovs"><div class="lb-head"><b>{how}</b></div>'
            f'<div class="lb-bar" role="img" aria-label="Satellite scores: {escape(said)}">{segments}</div>'
            f'<div class="lb-key small">{key}</div></div>')


def _read(summary):
    """The measures to show for a constellation: all four, but the burn record only where burns were found (the
    medium-orbit constellations have too little history to find any)."""
    return [(key, words) for key, words in MEASURES if key != "care" or summary.get("burn_record")]


def _evidence(row, when=True):
    """One satellite's clock evidence for a card: what failed, when, and the source as a link. In the constellation's
    list (when=False) the date is left out and the source is its publisher; each tile's mark gives both in full."""
    said = f' ({escape(row["when"])})' if when else ""
    return (f'<span class="tt-item"><span></span><span><b>{escape(row["name"])}</b> {escape(row["what"])}{said}; '
            f'<a class="tt-src" href="{escape(row["source_link"], quote=True)}" target="_blank" '
            f'rel="noopener noreferrer">{escape(row["source_name"] if when else row["source_name"].split(",")[0])}</a></span></span>')


def _supplier(name):
    words, sources = limits.CLOCK_SUPPLIER.get(name, ("", []))
    if not words:
        return ""
    links = "; ".join(f'<a class="tt-src" href="{escape(link, quote=True)}" target="_blank" rel="noopener noreferrer">'
                      f'{escape(source)}</a>' for source, link in sources)
    return f" {escape(words)} ({links})"


def record_line(name):
    """The constellation's clock track record as one figure, "6 of 11 lost clocks", with a clock mark: how many of the
    satellites it launched lost atomic clocks in orbit, each with its source, in the shared tooltip. "" when the
    registry holds no entry for it. Each affected satellite's tile carries the same mark (clock_marks)."""
    found = clock_record(name)
    if not found:
        return ""
    lost, launched = found
    words, note = limits.CLOCK_RECORD
    body = (f'<span class="tt-lead">{escape(words.format(lost=len(lost), launched=launched, name=name))}</span>'
            f'<span class="tt-items">{"".join(_evidence(row, when=False) for row in lost)}</span>'
            f'<span class="tt-note">{escape(note)}{_supplier(name)}</span>')
    figure = (f'<span class="chip bad clk">{icons.mask("clock-x")}<b class="num">{len(lost)} of {launched}</b>'
              f' lost clocks</span>')
    return tooltip.tip_html(figure, body, key=f"clock_{name}")


def clock_marks(name):
    """{satellite: a clock mark for its tile} for each satellite of the constellation reported to have lost atomic
    clocks in orbit; the mark opens what failed, when, and the source."""
    found = clock_record(name)
    if not found:
        return {}
    words, note = limits.CLOCK_RECORD
    return {row["name"]: tooltip.tip_html(
        f'<span class="clk-mark" role="img" aria-label="lost atomic clocks">{icons.mask("clock-x")}</span>',
        f'<span class="tt-lead">{escape(row["name"])}: atomic clocks</span><span class="tt-items">{_evidence(row)}</span>'
        f'<span class="tt-note">{escape(note)}{_supplier(name)}</span>', key=f"clk_{row['name']}")
        for row in found[0]}


def _cell(now, status, should="", note=""):
    return {"now": now, "status": status, "should": should, "note": note}


def _weakest(sat, parts, labels):
    """'inclination scores 55' for the lowest of `parts` that has a score, or ''."""
    scored = [(sat["parts"][part], part) for part in parts if sat["parts"].get(part) is not None]
    if not scored:
        return ""
    score, part = min(scored)
    return f"{labels.get(part, part).lower()} scores {score:.0f}"


def _judged(sat, key, kind, yes, no, labels):
    if sat[key] is None:
        return _cell("not judged", "idle")
    return _cell(yes if sat[key] else no, "ok" if sat[key] else "warn",
                 note=_weakest(sat, limits.MEASURES[key][kind], labels))


def _station(sat, kind, labels):
    cell = _judged(sat, "station", kind, "held", "not held", labels)
    if sat["station"] is None:
        return cell
    extra = [sat["state"]] if kind == "slot" or sat["state"] == palette.SLOT_OFF else []
    if kind == "slot":   # how it is kept there: its burns, shown beside the measure and not counted in it
        extra += [f"{part.lower()} {sat['parts'][part]:.0f}" for part in limits.BURN_PARTS
                  if sat["parts"].get(part) is not None]
    return {**cell, "note": " · ".join(filter(None, [cell["note"], *extra]))}


def _care(sat):
    if sat.get("group") == "set aside":
        return _cell("not judged", "idle", note="set aside: not judged")
    if sat.get("care") is None:
        return _cell("not judged", "idle", note="fewer than " + str(limits.CARE_MIN_JUDGED) + " judged burns in 365 days")
    return _cell("passes" if sat["care"] else "irregular burns", "ok" if sat["care"] else "warn",
                 should=f"no irregular burn in {limits.CARE_RECENT_DAYS} days, at most {limits.CARE_MAX_SHARE:.0%} in 365")


def _clock(sat):
    clock = sat.get("clock")
    if not clock or sat["clock_steady"] is None:
        return _cell("no navigation message" if sat["broadcast"] == "silent" else "not in the broadcast file"
                     if sat["broadcast"] is None and not sat.get("unclear") else "too few messages", "idle")
    return _cell("steady" if sat["clock_steady"] else "stepped", "ok" if sat["clock_steady"] else "bad",
                 should=f"up to {limits.CLOCK_STEADY_NS:g} ns",
                 note=f"largest step {clock['largest_step_ns']:,.1f} ns · typical {clock['typical_step_ns']:.2f} ns · "
                      f"drift {clock['drift_ns_per_day']:,.0f} ns a day")


SQUARE = {"ok": "ok", "warn": "drop", "bad": "drop", "idle": "idle"}   # a cell's status as a heat map square (ui/sat_grid.py)


def tile_checks(summary):
    """{satellite: [check data]} for each tile.

    Each check keeps the words and tooltip body used on the old tile, so another tile layout can draw the same
    information without reworking the check logic.
    """
    kind = "plane" if judged_by_plane(summary["name"]) else "slot"
    labels = meo_overview.LABELS if kind == "plane" else {"Inclination": "inclination", "Drift": "drift"}
    burns = bool(summary.get("burn_record"))
    out = {}
    for sat in summary["sats"]:
        checks = ([("orbit", _judged(sat, "orbit", kind, "kept", "not kept", labels)),
                   ("station", _station(sat, kind, labels)), ("clock", _clock(sat))]
                  + [("burns", _care(sat))] * burns + [("flag", _cell(*(("no navigation message", "idle") if sat.get("no_data_says")
                                                               else (UNCLEAR, "idle") if sat.get("unclear") else FLAG[sat["broadcast"]])))])
        out[sat["name"]] = [{
            "key": key,
            "label": TILE_CHECKS[key][0],
            "title": TILE_CHECKS[key][1],
            "status": cell["status"],
            "square": SQUARE[cell["status"]],
            "now": cell["now"],
            "tip": (f'<span class="tt-lead">{escape(sat["name"])} · {escape(TILE_CHECKS[key][1])}: <b>{escape(cell["now"])}</b></span>'
                    f'<span class="tt-note">{escape(TILE_CHECKS[key][2])}.'
                    + "".join(f"<br>{escape(line)}" for line in (cell["should"] and f"Passes at {cell['should']}.",
                                                                  cell["note"]) if line)
                    + "</span>"),
        } for key, cell in checks]
    return out


def tile_tags(summary):
    """{satellite: its checks as a row of squares for its tile}: the checks, colours and order of the heat map on
    Home's card (ui/sat_grid.py), each square's tooltip saying what it read and the figure behind it."""
    tags = {}
    for sat, checks in tile_checks(summary).items():
        squares = "".join(tooltip.tip_html(
            f'<span class="tc"><i class="sg-sq {check["square"]}"></i>{escape(check["label"])}</span>',
            check["tip"], key=f"tc_{sat}_{check['key']}") for check in checks)
        tags[sat] = f'<div class="tile-checks">{squares}</div>'
    return tags
