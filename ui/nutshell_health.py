"""Overview's Health section: what the score adds up, where satellites drop out, and what one more passing would add.

Its numbers are the ones today's Overview header already shows (ui/system_summary.py summary); the card only opens
them. The finding under it names the check that costs the most points; the what-ifs are the two costliest checks, one more
satellite passing each; the funnel names the satellites that drop out at each step.
"""
from collections import Counter
from html import escape

from analysis.commissioning import SETTLING_DAYS
from evidence.registry_tables import judged_by_plane
from ui import almanac_status, icons, limits, meo_overview, nutshell, palette, sat_grid, surfaces, systems, three_measures, tooltip
from ui import nutshell_settings as ns
from ui.home_settings import LOST_CLOCKS, WEIGHT_TONES
from ui.overview_settings import OPERATING_WORDS
from ui import system_summary


def _usable_loss(measured):
    kept = measured.get("kept_score")
    if kept is None:
        kept = system_summary.score_from(measured.get("score_parts") or [])[1]
    usable = measured.get("usable")
    if kept is None or not usable or usable[1] <= 0:
        return None
    ok, judged = usable
    return kept * (1 - ok / judged)

def losses(measured):
    """[(measure, points lost of 100)] from the score's parts (rate in percent, weight a fraction), costliest first."""
    lost = [(key, weight * (100 - rate)) for key, rate, weight in measured["score_parts"]]
    if (usable_lost := _usable_loss(measured)) is not None:
        lost.append(("usable", usable_lost))
    kept = (measured.get("dependability") or (None,))[0]
    if kept is not None and measured.get("health") is not None:
        lost.append(("dependability", measured["health"] * (1 - kept / 100)))
    return sorted(lost, key=lambda kv: -kv[1])


def _off_plane(sat):
    """(its place among the rules, the reason) for a satellite away from its place in its plane, as Home says it."""
    return next((at, why) for at, (why, applies) in enumerate(meo_overview.off_place(sat.get("parts") or {})) if applies)


def _to_confirm(measured, confirm):
    """The satellites the station check does not pass whose slot is to confirm (`confirm`: names, ui/next_step.py)."""
    return [sat["name"] for sat in measured["sats"] if sat["station"] is False and sat["name"] in confirm] if confirm else []


def title(measured, confirm=()):
    """The finding: the score, what passes, and the check that costs the most points. A satellite in `confirm` is said to
    have a slot to confirm, never to be outside its deadband, as Home and the Station-keeping card say it."""
    kind = "plane" if judged_by_plane(measured["name"]) else "slot"
    heard, says = sum(sat.get("broadcast") in ("ok", "bad") for sat in measured["sats"]), dict(ns.PASS)
    if heard < len(measured["sats"]) and measured["clock"][1] == heard:
        says["clock"] = ns.CLOCKS_HEARD.format(n=heard)
    passing = [says[key] for key, rate, _ in measured["score_parts"] if rate >= 100]
    if measured.get("usable") and measured["usable"][0] == measured["usable"][1]:
        passing.append(ns.PASS["usable"])
    worst = next(((key, lost) for key, lost in losses(measured) if lost > 0), None)
    part = systems.part_name(measured["name"]).replace("&", "and")   # the page's own part, not the whole constellation
    head = f"{systems.system_of(measured['name'])}'s {part} part" if part else measured["name"]
    head += f" scores {measured['score']}"
    if worst is None:
        return f"{head}: {', '.join(passing)}"
    if worst[0] == "usable":
        n, of = measured["usable"]
        silent = sum(sat.get("broadcast") == "silent" and sat.get("operating_status") != "not usable"
                     for sat in measured["sats"] if almanac_status.counts_in_service(sat) is False)
        marked = of - n - silent
        failing = (ns.FAIL_BOTH if marked and silent else ns.FAIL_SILENT if silent else ns.FAIL_MARKED).format(
            marked=marked, silent=silent, of=of)
    elif worst[0] == "dependability":
        in_use = [sat for sat in measured["sats"] if almanac_status.counts_in_service(sat)]
        failing = ns.FAIL_DEPENDS.format(n=sum(sat.get("dependability") is not None and sat["dependability"] < 100 for sat in in_use), of=len(in_use))
    elif (kind, worst[0]) == ("plane", "station"):   # every one the funnel shows out, not only those its spacing judges
        inside = [sat for sat in measured["sats"] if almanac_status.inside(sat.get("operating_status"))]
        why = Counter(_off_plane(sat) for sat in inside if sat["state"] == palette.SLOT_OFF)
        failing = ns.FAIL[kind]["station"].format(n=why.total(), of=len(inside), why=surfaces.tally(why))
    else:
        n, of = measured[worst[0]]
        waiting = len(_to_confirm(measured, confirm)) if worst[0] == "station" else 0
        failing, has = ns.FAIL[kind][worst[0]].format(n=of - n - waiting, of=of), "has" if waiting == 1 else "have"
        if waiting:
            failing = (ns.CONFIRM_AND if of - n > waiting else ns.CONFIRM_ONLY).format(failing=failing, n=waiting, of=of, has=has)
    return f"{head}: {passing[0]}, but {failing}" if passing else f"{head}: {failing}"


def one_more(measured, key):
    """The summary as it would read with one more satellite passing `key`: the score and that part's rate."""
    n, of = measured[key]
    parts = [(k, min(100.0, rate + 100 / of) if k == key else rate, weight)
             for k, rate, weight in measured["score_parts"]]
    score, kept, usable_part, health = system_summary.score_from(parts, measured.get("usable"), measured.get("dependability"))
    return {**measured, "score": score, "kept_score": kept, "usable_part": usable_part, "health": health, "score_parts": parts}


def _headline(scenario, line):
    """One small line over a what-if's score sum: the score it gives and why, so every panel is the same height."""
    score = scenario["score"]
    return (f'<div class="nut-line"><b class="nut-score {surfaces.band(score)}">{score}</b> / 100 · {escape(line)}</div>')


def funnel(measured, result, confirm=()):
    """Tracked, scored, in position, healthy as a heat map (ui/sat_grid.py): a row each that not every satellite passes, a
    column per satellite, so one column is one satellite all the way down. Who drops out, and why, is in each square's tooltip (html)."""
    kind = "plane" if judged_by_plane(measured["name"]) else "slot"
    moving = result.get("moving", {})
    sats = [s for s in measured["sats"] if s.get("group") != "set aside"]
    set_aside = [s["name"] for s in measured["sats"] if s.get("group") == "set aside"]
    set_aside += [n for n in result["set_aside"] if n not in set_aside]
    columns = [s["name"] for s in sats] + set_aside + [n for n in moving if n not in set_aside]
    says = ns.FUNNEL_SAYS
    tracked = [("ok", says["tracked"])] * len(columns)
    scored = ([("ok", says["scored"]) if s.get("score") is not None else
               ("drop", s.get("no_data_says") or ", ".join([says["no_score"], *(s.get("unjudged") or ())[1:]])) for s in sats]   # and why, when known
              + [("drop", says["set_aside"])] * len(set_aside)
              + [("drop", says["new"].format(date=moving[n])) for n in columns[len(sats) + len(set_aside):]])
    gone = [("out", says["earlier"])] * (len(columns) - len(sats))

    def placed(s):   # where it is, as "healthy" reads it
        if s.get("score") is None:
            return "out", says["earlier"]
        state, status = s.get("state"), s.get("operating_status")
        if state == palette.SLOT_IN and almanac_status.is_silent(s):
            return "drop", says["silent"].format(placed=says["in"][kind])
        if state == palette.SLOT_IN and not almanac_status.placed(status, True):
            return "drop", says["not_in_service"].format(placed=says["in"][kind], status=OPERATING_WORDS.get(status, status))
        if state == palette.SLOT_OFF and s["name"] in confirm:
            return "drop", says["confirm"]
        return {palette.SLOT_IN: ("ok", says["in"][kind]),
                palette.SLOT_OFF: ("drop", _off_plane(s)[1] if kind == "plane" else says["off"])}.get(
                    state, ("idle", s["unjudged"][1] if s.get("unjudged") else says["unjudged"]))

    def healthy(s, reached):   # the summary's own word ("ok"), so the row's count is the headline's
        health = s.get("orbit_score", s.get("score"))   # its health today, not its score: ui/system_summary.py
        said = "none" if health is None else f"{health:.1f}"
        if s.get("ok"):
            return "ok", says["healthy"].format(health=said)
        if reached != "ok":
            return "out", says["earlier"]
        if health is not None and round(health, 1) >= ns.HEALTHY_FROM and s.get("broadcast") == "bad":
            return "drop", says["unflagged"]
        return "drop", says["low"].format(health=said, low=ns.HEALTHY_FROM)

    in_pos = [placed(s) for s in sats] + gone
    well = [healthy(s, reached) for s, (reached, _) in zip(sats, in_pos)] + gone
    q = "" if kind == "plane" else nutshell.q("deadband")

    # the header's satellites (ui/almanac_status.py COUNTED, or all measured when no status was read): every row is
    # out of these, so the last row's count is the header's (D1, 18 Dec: "3 of 4" in the header, "3 of 6" at the
    # funnel's foot). A new satellite, or one testing, spare or retired, is drawn with its reason but outside the count.
    inside = {s["name"] for s in measured["sats"] if almanac_status.inside(s.get("operating_status"))}
    counted = [name in inside for name in columns]

    def label(words, cells, tip=""):
        """(the step's name, "x of y"): x pass, of the header's satellites."""
        passed = sum(state == "ok" for (state, _), inside in zip(cells, counted) if inside)
        return f"{escape(words)}{tip}", f'<b>{passed}</b> of {sum(counted)}'

    rows = [(label(ns.FUNNEL_STEPS["tracked"], tracked), tracked),
            (label(ns.FUNNEL_STEPS["scored"], scored), scored),
            (label(ns.FUNNEL_STEPS[kind], in_pos, q), in_pos),
            (label(ns.FUNNEL_STEPS["healthy"], well), well)]
    rows = [row for row in rows if any(state != "ok" for state, _ in row[1])] or rows[-1:]   # one every satellite passes says nothing
    return sat_grid.grid(columns, rows, f"nut_funnel_{measured['name']}", ns.FUNNEL_KEY)


def _asks(measured):
    kind = "plane" if judged_by_plane(measured["name"]) else "slot"
    values = {"clock_ns": limits.CLOCK_STEADY_NS, "clock_m": limits.CLOCK_STEADY_NS * ns.RANGE_M_PER_NS,
              "geo": limits.SLOT_ALLOWED["GEO"], "tilted": limits.SLOT_ALLOWED_TILTED,
              "care_days": limits.CARE_RECENT_DAYS, "care_share": limits.CARE_MAX_SHARE}
    keys = [key for key, _, _ in measured["score_parts"]]
    return "".join(f"<dt>{ns.MEASURE_NAMES[k]}</dt><dd>{escape(ns.ASKS[kind][k].format(**values))}</dd>" for k in keys)


def verdict(measured, header_html, funnel_html="", confirm=()):
    """The health section: today's header (score, count, chips), who drops out at each step (funnel_html), the finding
    (what the score comes to and which check costs the most), then, folded, the score's sum with what one more passing
    satellite would add for the two costliest checks."""
    if measured.get("score") is None:
        return f'<div class="nut-verdict">{header_html}{funnel_html}</div>'
    options = [("Today", _headline(measured, "today") + three_measures.score_sum(measured, total=False))]
    scored = {key for key, _, _ in measured["score_parts"]}
    for key in [key for key, lost in losses(measured) if key in scored and lost > 0][:2]:
        scenario = one_more(measured, key)
        word = ns.MEASURE_NAMES[key].lower()
        options.append((f"What if one more passes the {word} check",
                        _headline(scenario, f"+{scenario['score'] - measured['score']} if one more satellite passes the {word} check")
                        + three_measures.score_sum(scenario, total=False)))
    lost = losses(measured)[0]
    by_plane = judged_by_plane(measured["name"])
    term = "" if by_plane else {"station": nutshell.q("deadband"), "orbit": nutshell.q("inclination")}.get(lost[0], "")
    n, of = measured["station"]
    judges = f' {ns.STATION_JUDGES.format(n=of - n, of=of)}' if by_plane and lost[0] == "station" else ""
    if lost[0] == "station" and (waiting := _to_confirm(measured, confirm)):
        judges = f' {ns.CONFIRM_JUDGES.format(names=escape(", ".join(waiting)))}'
    what = ns.MEASURE_NAMES[lost[0]] if lost[0] == "dependability" else f"The {ns.MEASURE_NAMES[lost[0]].lower()} check"
    why = (f'<span class="nut-line">{what}{term} costs the most today: '
           f'<mark class="warn">{lost[1]:.1f} points</mark> of 100.{judges}</span>') if lost[1] > 0 else ""
    what_ifs = nutshell.what_if(f"nut_health_{measured['name']}", options)
    finding = (f'<div class="nut-finding">{icons.mask("info-circle")}<div><b>{escape(title(measured, confirm))}</b>{why}</div></div>')
    made = (ns.MADE_AND_ONE_MORE if len(options) > 1 else ns.MADE).format(score=measured["score"])
    return (f'<section class="nut-verdict raised" aria-label="Health">{header_html}{funnel_html}{finding}'
            f'<details class="nut-fold"><summary>{icons.mask("chevron-right")}{escape(made)}</summary>{what_ifs}</details></section>')


def method(measured):
    """(summary, body html) for the page's help: what this constellation's score weighs, what each check asks of a
    satellite here, and what the score takes for granted. How any score is made, and every state and check, is in
    Home's help, so it is linked, not repeated."""
    system = systems.system_of(measured["name"])
    mission = limits.MISSION.get(system, "global")
    design = ns.DESIGN.get(system, "")
    summary_words = " · ".join(f"{ns.MEASURE_NAMES[k].lower()} {w:.0%}" for k, _, w in measured.get("score_parts") or [])
    weights = "".join(f'<span class="{WEIGHT_TONES.get(k, "idle")}" style="flex:{w}">{escape(ns.MEASURE_NAMES[k])}'
                      f'<small>{w:.0%}</small></span>' for k, _, w in measured.get("score_parts") or [])
    steps = [f'<div>{escape(ns.SCORE_MEANS)}</div>',
             f'<div>{escape(ns.WHY_WEIGHTS[mission].format(design=design))}</div>'
             f'<div class="wbar" role="img" aria-label="Weights: {escape(summary_words, quote=True)}">{weights}</div>',
             f'<div>What each check asks of a {escape(system)} satellite:</div><dl class="nut-kv">{_asks(measured)}</dl>',
             '<div>What the score takes for granted:</div><ul class="nut-limits">'
             + "".join(f"<li>{escape(line.format(settling=SETTLING_DAYS))}</li>" for line in ns.LIMITS) + "</ul>"]
    if lost := LOST_CLOCKS.get(system):   # where the lost clocks' tooltip leads
        steps.append(f'<div id="{ns.LOST_CLOCKS_ID}"><b>Lost clocks</b><br>{tooltip.link_sources(escape(lost))}</div>')
    tiles = "".join(f'<div class="nut-step"><span class="nut-n">{i}</span><div>{step}</div></div>'
                    for i, step in enumerate(steps, 1))
    home = ('<p class="small">How any score is made, and what each state and check means, is on Home, under '
            '<b>Need help reading this page?</b></p>')
    summary = f"{mission} constellation · {summary_words}"
    return summary, f'<div class="nut-steps">{tiles}</div>{home}'
