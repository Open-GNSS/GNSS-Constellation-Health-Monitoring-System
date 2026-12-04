"""Overview's Health card: what the score adds up, where satellites drop out, and what one more passing would add.

Its numbers are the ones today's Overview header already shows (ui/system_summary.py summary); the card only opens
them. The heading names the check that costs the most points; the what-ifs are the two costliest checks, one more
satellite passing each; the funnel names the satellites that drop out at each step.
"""
from html import escape

from analysis.commissioning import SETTLING_DAYS
from evidence.registry_tables import judged_by_plane
from ui import limits, nutshell, surfaces, systems, three_measures
from ui import nutshell_settings as ns

_FAILED = {"clock": lambda s: s.get("clock_steady") is False, "station": lambda s: s.get("station") is False,
           "orbit": lambda s: s.get("orbit") is False, "care": lambda s: s.get("care") is False}


def losses(measured):
    """[(measure, points lost of 100)] from the score's parts (rate in percent, weight a fraction), costliest first."""
    return sorted(((key, weight * (100 - rate)) for key, rate, weight in measured["score_parts"]),
                  key=lambda kv: -kv[1])


def title(measured):
    """The finding: the score, what passes, and the check that costs the most points."""
    kind = "plane" if judged_by_plane(measured["name"]) else "slot"
    passing = [ns.PASS[key] for key, rate, _ in measured["score_parts"] if rate >= 100]
    worst = next(((key, lost) for key, lost in losses(measured) if lost > 0), None)
    head = f"{measured['name']} scores {measured['score']}"
    if worst is None:
        return f"{head}: {', '.join(passing)}"
    n, of = measured[worst[0]]
    failing = ns.FAIL[kind][worst[0]].format(n=of - n, of=of)
    return f"{head}: {passing[0]}, but {failing}" if passing else f"{head}: {failing}"


def one_more(measured, key):
    """The summary as it would read with one more satellite passing `key`: the score and that part's rate."""
    n, of = measured[key]
    parts = [(k, min(100.0, rate + 100 / of) if k == key else rate, weight)
             for k, rate, weight in measured["score_parts"]]
    return {**measured, "score": round(sum(rate * weight for _, rate, weight in parts)), "score_parts": parts}


def _headline(scenario, line):
    """One small line over a what-if's score sum: the score it gives and why, so every panel is the same height."""
    score = scenario["score"]
    return (f'<div class="nut-line"><b class="nut-score {surfaces.band(score)}">{score}</b> / 100 · {escape(line)}</div>')


def _names(sats, test):
    return [s["name"] for s in sats if s.get("group") != "set aside" and test(s)]


def funnel(measured, result):
    """Tracked, scored, in position, healthy: a bar each, with who drops out and why beside it (html)."""
    sats = measured["sats"]
    moving, set_aside = list(result.get("moving", {})), list(result["set_aside"])
    tracked = len(result["health"]) + len(set_aside) + len(moving)
    in_pos, judged = measured["station"]
    off = _names(sats, _FAILED["station"])
    low = _names(sats, lambda s: s.get("station") and (s.get("score") or 0) < ns.HEALTHY_FROM)
    plane = judged_by_plane(measured["name"])
    steps = [("Tracked", tracked, ""),
             ("Scored", len(result["health"]), "; ".join(filter(None, [
                 f"{len(moving)} new: {', '.join(moving)}" if moving else "",
                 f"{len(set_aside)} set aside: {', '.join(set_aside)}" if set_aside else ""]))),
             ("In step in its plane" if plane else "In position", in_pos,
              f"{len(off)} out: {', '.join(off)}" if off else (f"{judged} judged" if judged != len(result["health"]) else "")),
             (f"Score ≥ {ns.HEALTHY_FROM}, in position", measured["healthy"],
              f"{len(low)} below {ns.HEALTHY_FROM}: {', '.join(low)}" if low else "")]
    q = "" if plane else nutshell.q("deadband")
    rows = "".join(
        f'<div class="nut-fl"><span class="nut-fl-l">{escape(label)}{q if i == 2 else ""}</span>'
        f'<span class="nut-fl-bar"><i class="{"ok" if i == 3 else ""}" style="width:{100 * n / max(tracked, 1):.1f}%"></i>'
        f'<b>{n}</b></span><span class="nut-fl-lost">{"− " + escape(lost) if lost else ""}</span></div>'
        for i, (label, n, lost) in enumerate(steps))
    return f'<div class="nut-funnel">{rows}</div>'


def _asks(measured):
    kind = "plane" if judged_by_plane(measured["name"]) else "slot"
    values = {"clock_ns": limits.CLOCK_STEADY_NS, "clock_m": limits.CLOCK_STEADY_NS * ns.RANGE_M_PER_NS,
              "geo": limits.SLOT_ALLOWED["GEO"], "tilted": limits.SLOT_ALLOWED_TILTED, "inc": 1.0,
              "care_days": limits.CARE_RECENT_DAYS, "care_share": limits.CARE_MAX_SHARE}
    keys = [key for key, _, _ in measured["score_parts"]]
    return "".join(f"<dt>{ns.MEASURE_NAMES[k]}</dt><dd>{escape(ns.ASKS[kind][k].format(**values))}</dd>" for k in keys)


def verdict(measured, header_html):
    """The page's verdict: the finding as its heading, today's header (score, count, chips), then the score's sum with
    what one more passing satellite would add for the two costliest checks, and which check costs the most."""
    if measured.get("score") is None:
        return f'<div class="nut-verdict">{header_html}</div>'
    options = [("Today", _headline(measured, "today") + three_measures.score_sum(measured, total=False))]
    for key in [key for key, lost in losses(measured) if lost > 0][:2]:
        scenario = one_more(measured, key)
        word = ns.MEASURE_NAMES[key].lower()
        options.append((f"What if one more passes {word}",
                        _headline(scenario, f"+{scenario['score'] - measured['score']} if one more satellite passes {word}")
                        + three_measures.score_sum(scenario, total=False)))
    lost = losses(measured)[0]
    term = {"station": nutshell.q("deadband"), "orbit": nutshell.q("inclination")}.get(lost[0], "")
    why = (f'<div class="nut-line">The {ns.MEASURE_NAMES[lost[0]].lower()} check{term} costs the most today: '
           f'<mark class="warn">{lost[1]:.1f} points</mark> of 100.</div>') if lost[1] > 0 else ""
    what_ifs = nutshell.what_if(f"nut_health_{measured['name']}", options)
    return (f'<section class="nut-verdict raised"><h2>{escape(title(measured))}</h2>{header_html}'
            f'{what_ifs}{why}</section>')


def method(measured):
    """(summary, body html) for "How the score is made": the method in three steps, then what it takes for granted."""
    system = systems.system_of(measured["name"])
    mission = limits.MISSION.get(system, "global")
    design = ns.DESIGN.get(system, "")
    steps = [
        ('A GNSS receiver times each satellite\'s signal to get a distance. A satellite clock off by <mark>1 ns</mark> '
         'puts that distance off by <mark>30 cm</mark>. The receiver mixes every satellite it hears, so '
         '<mark class="warn">one bad satellite blurs every fix</mark>.'),
        f'<div>{escape(ns.WHY_WEIGHTS[mission].format(design=design))} What each check asks of a satellite:</div>'
        f'<dl class="nut-kv">{_asks(measured)}</dl>',
        '<dl class="nut-kv"><dt>Score</dt><dd><span class="nut-mono">Σ weight × share of scored satellites that pass</span></dd>'
        f'<dt>Scored</dt><dd>settled in its slot {SETTLING_DAYS} days or more, not set aside</dd>'
        f'<dt>Healthy</dt><dd>its own score {ns.HEALTHY_FROM} or more, and in position</dd></dl>']
    tiles = "".join(f'<div class="nut-step"><span class="nut-n">{i}</span><div>{step}</div></div>'
                    for i, step in enumerate(steps, 1))
    limits_html = "".join(f"<li>{escape(line.format(settling=SETTLING_DAYS))}</li>" for line in ns.LIMITS)
    summary = f"{mission} constellation · " + " · ".join(
        f"{ns.MEASURE_NAMES[k].lower()} {w:.0%}" for k, _, w in measured.get("score_parts") or [])
    return summary, f'<div class="nut-steps">{tiles}</div><ul class="nut-limits small">{limits_html}</ul>'
