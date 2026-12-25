"""Orbit kept, station held, clock steady and the burn record: the four measures on one constellation's own page, one step deeper than
Home. A strip at the top declares the counts; each satellite's tile carries what each measure read, with the figure
behind it in the square's tooltip. What counts for each measure is in ui/limits.py (MEASURES, CLOCK_STEADY_NS).
"""
from html import escape

from evidence.registry_tables import clock_record, judged_by_plane
from ui import almanac_status, icons, limits, meo_overview, palette, reveal, surfaces, systems, tooltip
from ui import nutshell_settings as ns
from ui.home_settings import LOST_CLOCKS
from ui.measures import status_counts
from ui.overview_settings import NOT_CHECKED_SAYS, PART_TERMS, SLOT_CONFIRM, STATE_CLASS, TILE_CHECKS

# (key in ui.system_summary's counts, the words on the page), in the order shown everywhere.
MEASURES = [("orbit", "Orbit kept"), ("station", "Station held"), ("clock", "Clock steady"), ("care", "Manoeuvre record")]
# The table's columns: (heading, one plain line), by how the constellation is judged.
STATION_LINE = {"slot": "in its slot", "plane": "in step with its plane"}
FLAG = {"ok": ("healthy", "ok"), "bad": ("unhealthy", "bad"), "silent": ("silent, no navigation message", "bad"),
        None: ("not read", "idle")}
NOT_IN_FILE = "not in the broadcast file"   # no message from one that is not called silent
USABLE_LABEL = "In service and not silent"
USABLE_COUNT = "{ok} of {judged} satellites"   # the share's own set (ui/almanac_status.py counts_in_service)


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


def score_words(summary):
    """The one number opened: "Health 41.5 × dependability 63.0% = 26. Dependability is not known for 1 of the 4 in use."
    "" with no score."""
    if summary.get("health") is None:
        return ""
    product, known, of = summary["dependability"]
    if product is None:
        return f"Health alone, {summary['health']:.1f}: " + (
            f"dependability has no data for any of the {of} in use." if of else "no satellite is in use.")
    left_out = f" Dependability is not known for {of - known} of the {of} in use." if known < of else ""
    return f"Health {summary['health']:.1f} × dependability {product:.1f}% = {summary['score']}.{left_out}"


def score_sum(summary, total=True):
    """The score opened into its parts, so it can be checked: one bar of 100 cut into each attribute's share (its
    weight for the constellation's mission), each share filled as far as its pass rate; under it each attribute's pass
    rate × weight × the share in use × the dependability of those in use = its points, adding up to the score, then
    health × dependability in one line. Home's open card and the
    constellation's own page show the same; the page leaves out the total (total=False), its header shows the score."""
    score, rates = summary["score"], summary["score_parts"]
    if score is None:
        return '<p class="small">No score: none of the attributes could be read today.</p>'
    names = dict(MEASURES)
    mission = limits.MISSION.get(systems.system_of(summary["name"]), "global")
    usable = _usable(summary)
    kept = (summary.get("dependability") or (None,))[0]
    factor = (usable[2] if usable else 1.0) * (1.0 if kept is None else kept / 100)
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
    if said := score_words(summary):
        words += f"; {said}"
    # each part as wide as its weight, its weight said over it; filled as far as its pass rate; the points it adds under
    points = _whole_points([(key, rate * factor, weight) for key, rate, weight in rates], score)
    parts = "".join(
        f'<div class="ss-seg{" ss-care" if key == "care" else ""}" style="flex:{weight:.4f}"><span class="ss-head"><span class="ss-name">'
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
    total_html = (f'<span class="ss-eq" aria-hidden="true">=</span><div class="ss-total {surfaces.band(score)}" '
                  f'aria-hidden="true"><b class="num">{score}</b><small>/100</small></div>') if total else ""
    return (f'<div class="ssum-wrap" role="img" aria-label="{escape(words)}">{key}<div class="ssum">'
            f'<div class="ssum-bar" aria-hidden="true">{parts}</div>{usable_html}{total_html}</div>'
            + (f'<div class="ssum-usable small">{escape(said)}</div>' if said else "") + "</div>")


PARTS_WORDS = "{system}'s score counts every satellite of its parts once. Their dependabilities all multiply, so it can be lower than both"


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
    flag = _chip("broadcasts healthy", summary["flagged_healthy"], summary["checked"])
    label = f"{part} score" if part else "score"
    words = almanac_status.count_words(summary, words)
    return (f'<div class="ovh"><div class="ovh-score {band}" role="img" aria-label="{escape(label)} '
            f'{score if score is not None else "not read"} of 100"><b class="num">{score if score is not None else "–"}</b>'
            f'<small>/100</small><span>{escape(label)}</span></div>'
            f'<div class="ovh-main"><div class="ovh-count"><span class="big num">{healthy} of {total}</span>'
            f'<span class="muted">{escape(words)}</span></div>'
            f'<div class="ovh-meta">{flag}{record_line(summary["name"], _help(summary))}{meta_html}{official_html}</div></div></div>'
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


def _link(source, link):
    return (f'<a class="tt-src" href="{escape(link, quote=True)}" target="_blank" rel="noopener noreferrer">'
            f'{escape(source)}</a>')


def _evidence(row):
    """One satellite's clock evidence for its tile's card: what failed, when, and the source as a link."""
    return (f'<span class="tt-item"><span></span><span><b>{escape(row["name"])}</b> {escape(row["what"])} '
            f'({escape(row["when"])}); {_link(row["source_name"], row["source_link"])}</span></span>')


def _lost_together(rows):
    """The constellation's list: a row per outcome and source, so each source stands by the satellites it reported."""
    groups = {}
    for row in rows:
        groups.setdefault((row["what"].split(",")[0], row["source_name"].split(",")[0], row["source_link"]), []).append(row)
    names = lambda own: ", ".join(f'<span class="nb">{escape(row["name"])}</span>' for row in own)
    return "".join(f'<span class="tt-item"><b>{escape(what[0].upper() + what[1:])}</b> '
                   f'<span class="tt-v">{names(own)} · {_link(source, link)}</span></span>'
                   for (what, source, link), own in groups.items())


def _supplier(name):
    words, sources = limits.CLOCK_SUPPLIER.get(name, ("", []))
    if not words:
        return ""
    links = "; ".join(_link(source, link) for source, link in sources)
    return f" {escape(words)} ({links})"


def _help(summary):
    """The lost clocks' link to this page's help, which is there when the constellation has a score, or ""."""
    said = summary["name"] in LOST_CLOCKS and summary.get("score") is not None
    return reveal.help_foot(ns.METHOD_KEY, ns.LOST_CLOCKS_ID) if said else ""


def record_line(name, foot_html=""):
    """The constellation's clock track record as one figure, "6 of 11 lost clocks", with a clock mark: how many of the
    satellites it launched lost atomic clocks in orbit, by what happened, with who reported it, in the shared tooltip.
    "" when the registry holds no entry for it. Each affected satellite's tile carries the same mark, with its date, its
    source in full and who supplied the clocks (clock_marks). foot_html: its link to the help of the page it is on."""
    found = clock_record(name)
    if not found:
        return ""
    lost, launched = found
    words, note = limits.CLOCK_RECORD
    share = 100 * len(lost) / launched
    picture = tooltip.picture(f'<span class="lb-bar"><span class="lb-seg" style="flex:{len(lost)};background:var(--bad)"></span>'
                              f'<span class="lb-seg" style="flex:{launched - len(lost)};background:var(--track)"></span></span>',
                              [(share / 2, f"{len(lost)} lost clocks"), (50 + share / 2, f"{launched - len(lost)} not reported")])
    body = (f'<span class="tt-lead">{escape(words.format(lost=len(lost), launched=launched, name=name))}</span>{picture}'
            f'<span class="tt-items">{_lost_together(lost)}</span>'
            f'<span class="tt-note">{escape(note)}</span>{foot_html}')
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
    return f"{labels.get(part, part).lower()} scores {surfaces.below(score, meo_overview.HEALTHY_FROM)}"


def _judged(sat, key, kind, yes, no, labels):
    if sat[key] is None:
        return _cell("not judged", "idle")
    return _cell(yes if sat[key] else no, "ok" if sat[key] else "warn",
                 note=_weakest(sat, limits.MEASURES[key][kind], labels))


def _station(sat, kind, labels, confirm=()):
    cell = _judged(sat, "station", kind, "held", "not held", labels)
    if sat["station"] is None:
        return cell
    state = SLOT_CONFIRM if sat["name"] in confirm and sat["state"] == palette.SLOT_OFF else sat["state"]
    extra = [state] if kind == "slot" or sat["state"] == palette.SLOT_OFF else []
    if kind == "slot":   # how it is kept there: its burns, shown beside the measure and not counted in it
        extra += [f"{part.lower()} {sat['parts'][part]:.0f}" for part in limits.BURN_PARTS
                  if sat["parts"].get(part) is not None]
    return {**cell, "note": " · ".join(filter(None, [cell["note"], *extra]))}


def _care(sat):
    if sat.get("group") == "set aside":
        return _cell("not judged", "idle", note="set aside: not judged")
    if sat.get("care") is None:
        return _cell("not judged", "idle", note="fewer than " + str(limits.CARE_MIN_JUDGED) + " judged manoeuvres in 365 days")
    return _cell("passes" if sat["care"] else "irregular manoeuvres", "ok" if sat["care"] else "warn",
                 should=f"no irregular manoeuvre in {limits.CARE_RECENT_DAYS} days, at most {limits.CARE_MAX_SHARE:.0%} in 365")


def _clock(sat):
    clock = sat.get("clock")
    if not clock or sat["clock_steady"] is None:
        return _cell("no navigation message" if almanac_status.is_silent(sat) else NOT_IN_FILE
                     if sat["broadcast"] in (None, "silent") else "too few messages", "idle")
    return _cell("steady" if sat["clock_steady"] else "stepped", "ok" if sat["clock_steady"] else "bad",
                 should=f"up to {limits.CLOCK_STEADY_NS:g} ns",
                 note=f"largest step {clock['largest_step_ns']:,.1f} ns · typical {clock['typical_step_ns']:.2f} ns · "
                      f"drift {clock['drift_ns_per_day']:,.0f} ns a day")


def _flag(sat):
    """The health flag's cell. "silent" is said only of a satellite shown as silent (ui/almanac_status.py is_silent)."""
    unheard = sat["broadcast"] is None and sat.get("no_data_says") not in (None, "", NOT_CHECKED_SAYS)
    if unheard or (sat["broadcast"] == "silent" and not almanac_status.is_silent(sat)):
        return _cell(NOT_IN_FILE, "idle")
    return _cell(*FLAG[sat["broadcast"]])


SQUARE = {"ok": "ok", "warn": "drop", "bad": "drop", "idle": "idle"}   # a cell's status as a heat map square (ui/sat_grid.py)


def tile_checks(summary, stale=None, confirm=()):
    """{satellite: [check data]} for each tile. stale: {satellite: how old its orbit record is, in words}, for those too old
    to judge it by today (ui/orbit_age.py stale): its orbit checks then say what was last measured, in grey. confirm: the satellites whose slot is to confirm.

    Each check keeps the words and tooltip body used on the old tile, so another tile layout can draw the same
    information without reworking the check logic.
    """
    kind = "plane" if judged_by_plane(summary["name"]) else "slot"
    labels = meo_overview.LABELS if kind == "plane" else {"Inclination": "inclination", "Drift": "drift"}
    burns = bool(summary.get("burn_record"))
    out = {}
    for sat in summary["sats"]:
        checks = ([("orbit", _judged(sat, "orbit", kind, "kept", "not kept", labels)),
                   ("station", _station(sat, kind, labels, confirm)), ("clock", _clock(sat))]
                  + [("burns", _care(sat))] * burns + [("flag", _flag(sat))])
        if age := (stale or {}).get(sat["name"]):
            checks = [(key, {**cell, "now": f"{cell['now']} when last measured", "status": "idle",
                             "note": f"orbit record {age}" + (f" · {cell['note']}" if cell["note"] else "")}
                       if key in ("orbit", "station") and cell["status"] != "idle" else cell) for key, cell in checks]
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
