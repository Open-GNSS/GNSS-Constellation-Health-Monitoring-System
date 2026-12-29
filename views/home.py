"""Home: every system side by side, for a reader new to them. One card per system: its score out of 100 in a ring of its
satellites' states.

The page reads in the order the whole dashboard follows: all the satellites (the count), each system (the cards),
the newest stories and the satellites' lives (ui/library_shelves.py), then what is measured, how, what is left out
and what comes next (the section). A card opens in place to a heat map of its satellites against each check (_heat),
with a button on to that system's Overview.
"""
import re
from collections import Counter
from html import escape

import streamlit as st
import streamlit.components.v1 as components

from ui import (almanac_status, burn_record, count_up, orbit_age, calm, home_data, scores, icons, library, library_shelves, marks, meo_overview, next_step, palette, reveal, sat_grid, shelf, shell,
                surfaces, three_measures, tooltip)
from ui.home_settings import (LOST_CLOCKS, CAVEATS, CONTACT_ADDRESS, HEADLINE_BAR,
                              HEADLINE_IN_PLACE, HEAT_CONFIRM, HEAT_IN_SERVICE, HEAT_KEY, HEAT_MATCH, HEAT_MEASURE, HEAT_NOT_IN_FILE,
                              HEAT_NOT_SCORED,
                              HEAT_SILENT, HEAT_TEST, HEAT_ROWS, HEAT_SCALES, HEAT_SAYS, HEAT_SET_ASIDE, HEAT_WEIGHT_HEAD, HOW, HOW_LINKS,
                              SYSTEMS, WEIGHT_TONES)
from ui.overview_settings import OPERATING_AS_OF_WORDS, SCORES_AS_OF_WORDS, SLOT_CONFIRM
from ui.palette import SLOT_OFF
from ui.limits import CARE_MAX_SHARE, CARE_RECENT_DAYS, MEASURE_WEIGHTS, MISSION
from ui.system_summary import HEALTHY_FROM, whole
from ui.systems import SYSTEMS as SYSTEMS_PARTS, part_name

# A card's states are the bar's parts (ui/home_settings.py HEADLINE_BAR), each with its own mark in ui/theme.css
# (round, diamond, cross, dash), so one mark means one thing on the whole page; a new satellite not scored yet is the ring.
NEW_WORDS = "new, not scored yet"


def _under(score, line):
    return score is not None and round(score, 1) < line


def _unjudged(sat):
    """(short words, the same with the reason) for a satellite whose position is not judged: by orbital plane, what is
    missing is most often its slot (ui/meo_overview.py unjudged); by longitude slot, its current longitude."""
    return sat.get("unjudged") or (palette.SLOT_UNKNOWN, palette.SLOT_UNKNOWN)


def _reason(sat):
    """Why a satellite in service is not counted healthy: (its rule's place, words) for the first rule that applies,
    those measured or reported before those that are no data. The rules are ui/system_summary.py's; ui/home_settings.py
    HOW's "In service, not counted healthy" card says each in full. Its operating status is not among them: not
    usable, silent and no data are parts of their own (_bar_buckets)."""
    parts, state, score = sat.get("parts") or {}, sat["state"], sat["score"]
    health = sat.get("orbit_score", score)   # what works today, not its score: ui/system_summary.py
    by_plane, off = "plane" in parts or "spacing" in parts, state == palette.SLOT_OFF
    rules = [("flagged unhealthy", sat.get("broadcast") == "bad"),
             ("set aside", sat.get("group") == "set aside"),   # retired to a graveyard orbit: in the total, never judged
             (SLOT_CONFIRM, off and bool(sat.get("confirm"))),   # as its own page says it, never "off its slot"
             (SLOT_OFF, off and not by_plane),
             *((why, off and by_plane and applies) for why, applies in meo_overview.off_place(parts)),
             (f"health under {HEALTHY_FROM:g}", _under(health, HEALTHY_FROM)),
             (_unjudged(sat)[0], state == palette.SLOT_UNKNOWN),
             ("no score", score is None)]
    return next(((at, words) for at, (words, applies) in enumerate(rules) if applies), (len(rules), "not counted healthy"))


def _names(sats):
    """" (QZS-2)" for one or two satellites, so they can be told from those the sentence at the card's foot names. "" for
    more: they are in the bar's legend and on the constellation's page."""
    return f" ({', '.join(sat['name'].split(' (')[0] for sat in sorted(sats, key=_by_name))})" if len(sats) <= 2 else ""


def _counted(system, split):
    """The card face's counts in words, each beside its part's mark; after the amber one, its reasons, largest first,
    so one mark means one part and the reasons are told apart in words."""
    out, buckets = [], _bar_buckets({system["name"]: system})[0]
    for kind, meaning, count in split:
        words = meaning
        if kind == "ok":
            count = f"{count} of {system['total']}"
        if kind == "warn":
            named = {}
            for sat in buckets["warn"]:
                named.setdefault(_reason(sat), []).append(sat)
            words += ": " + surfaces.tally({(at, why + (_names(sats) if why in (SLOT_CONFIRM, SLOT_OFF) else "")): len(sats)
                                            for (at, why), sats in named.items()})
        if kind == "no":
            words += _names(buckets["no"])
        out.append(f'<span><i class="{kind}"></i>{count} {escape(words)}</span>')
    return "".join(out)


ARC, GAP = 270, 3   # the gauge's ring: degrees it spans (open at the bottom, like a speedometer), and between parts
RING_COLOURS = {"no": "bad", "silent": "bad", "none": "idle"}   # a part's colour in the ring where its class is not a colour's name


def _split(system):
    """[(part, what it means, how many)] for the bar's parts that have any satellite, in the bar's order (Home's bar
    and every card by one rule, _bar_buckets), then the new satellites not scored yet."""
    buckets, _ = _bar_buckets({system["name"]: system})
    split = [(kind, meaning, len(buckets[kind])) for kind, meaning in HEADLINE_BAR if buckets[kind]]
    return split + ([("accent", NEW_WORDS, len(system["settling"]))] if system["settling"] else [])


def _gauge(system, split, waited=False):
    """The score in the middle of a ring, the ring cut into the states in proportion to their counts, like the
    markings round a speedometer. The ring is a conic gradient: st.html keeps styles but drops SVG."""
    total, at, stops = sum(count for _, _, count in split), 0.0, []
    gaps = GAP * (len(split) > 1)
    for kind, _, count in split:
        end = at + (ARC - gaps * len(split)) * count / total
        colour = RING_COLOURS.get(kind, kind)
        stops += [f"var(--{colour}) {at:.1f}deg {end:.1f}deg", f"transparent {end:.1f}deg {end + gaps:.1f}deg"]
        at = end + gaps
    ring = f"conic-gradient(from {-ARC / 2:g}deg, {', '.join(stops)}, transparent {at:.1f}deg)" if split else "none"
    score = system["score"]
    band = surfaces.band(score) if score is not None else "idle"
    words = (f"Score {score} out of 100" if score is not None else "No score") + (
        f"; {system['healthy']} of {system['total']} satellites healthy and in place")
    return (f'<div class="gauge" style="--ring: {ring}" role="img" aria-label="{words}">'
            f'<b class="num {band}">{count_up.figure(score, system["name"], waited) if score is not None else "–"}</b><small>/ 100</small></div>')


MEASURE_WORDS = {"clock": ("Clock steady", "no clock step past 30 ns in the day"),
                 "orbit": ("Orbit kept", "on the orbit it should be on"),
                 "station": ("Station held", "held in its slot, or in step with its plane"),
                 "care": ("Manoeuvre record", f"no irregular manoeuvre in {CARE_RECENT_DAYS} days, at most {CARE_MAX_SHARE:.0%} in a year")}


def _weights(system):
    """{measure: its weight in the score}: the constellation's mission weights (ui/limits.py MEASURE_WEIGHTS). One
    with no burn record (a medium-orbit one) has three measures, the weights scaled back up to 100%."""
    mission = MISSION.get(system["name"], "global")
    applies = {key: weight for key, weight in MEASURE_WEIGHTS[mission].items() if key != "care" or system.get("burn_record")}
    return {key: weight / sum(applies.values()) for key, weight in applies.items()}


def _how_scored(system, index):
    """'how this is scored', dotted, with a card that says it in a few lines: each measure with how much it counts
    for this constellation's mission (ui/limits.py MEASURE_WEIGHTS), heaviest first."""
    used, mission = len(system["score_parts"]), MISSION.get(system["name"], "global")
    weights = sorted(_weights(system).items(), key=lambda item: -item[1])
    usable = system.get("usable")
    usable_note = (f"Then multiplied by the share in service and not silent: "
                   f"{three_measures.USABLE_COUNT.format(ok=usable[0], judged=usable[1])}. "
                   if used and usable and usable[1] else "")
    return tooltip.tip_html('how this is scored', tooltip.glance(
        f"{len(weights)} measures, weighed for a {mission} constellation", [
            ("", f"{MEASURE_WORDS[key][0]} {weight:.0%}", MEASURE_WORDS[key][1]) for key, weight in weights],
        note=("Each is the share of satellites that pass. " if used == len(weights)
              else "None could be read today, so there is no score. " if not used
              else f"From {used} of {len(weights)} today: {reveal.count(len(weights) - used, 'measure')} could not be read, so the others "
                   "count for its share. ")
        + usable_note + (said if (said := three_measures.score_words(system)) else ""),
        foot_html=reveal.help_foot("home_how", _anchor("Weights"))), key=f"score_{index}")


def _anchor(heading):
    """The id of one "Need help reading this page?" card or point, from its heading: 'What is measured' ->
    'how-what-is-measured'."""
    return "how-" + re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")


TERMS = {point[0].lower() for _, _, points in HOW for point in points if not isinstance(point, str)}


def _explained(words):
    """Words on a row that "Need help reading this page?" explains, as a link to the card that explains them (dotted under,
    like every word that opens an explanation); other words as they are. Following the link opens that section and
    scrolls to the card (_how_links_script); without scripts it still jumps to the card."""
    if words not in HOW_LINKS:
        return escape(words)
    target = _anchor(words if words.lower() in TERMS else HOW_LINKS[words])   # the point itself, else its card
    return (f'<a class="how-link" href="#{target}" '
            f'title="What this means: opens Need help reading this page?">{escape(words)}</a>')


def _heat(system, index):
    """The opened card's checks as a heat map (ui/sat_grid.py): a row per check, a column per satellite in name order,
    the set-aside ones last. Each row says how many pass of those judged; each square, the satellite and why."""
    sats = sorted(system["sats"], key=lambda sat: (sat["group"] == "set aside", sat["name"]))
    aside = ("out", HEAT_SET_ASIDE)

    weights = _weights(system)   # the same weights as its "how this is scored" card

    def row(words, cells, key=None):
        """A check's row: its name, how many pass of those judged, the squares, then its weight in the score: the
        constellation's own, by mission. A check judged on no satellite today keeps its weight and says so (the others
        then count for its share); the two rows outside the score say that instead."""
        judged = [state for state, _ in cells if state in ("ok", "drop")]
        count = f"{judged.count('ok')} of {len(judged)}" if judged else "not read"
        if key == "usable" and system.get("usable") and system["usable"][1]:
            count = "{} of {}".format(*system["usable"])   # like every row: of the squares judged, no data grey
        measure = HEAT_MEASURE.get(key, key)   # the row's key is the satellite's field; the score's may differ
        usable = system.get("usable_part")
        weight = (HEAT_SCALES.format(share=usable[2]) if key == "usable" and usable
                  else f'<span class="muted">{HEAT_NOT_SCORED}</span>' if measure not in weights
                  else f"{weights[measure]:.0%}" + ("" if judged else ' <span class="muted">· not read today</span>'))
        return (_explained(words), count, weight), cells

    state = {True: "ok", False: "drop", None: "idle"}
    keys = [key for key in HEAT_ROWS if key != "care" or system["burn_record"]]   # no burn record where no burns were found

    def answer(sat, key):
        if key == "station" and sat.get("station") is False and sat.get("confirm"):
            return HEAT_CONFIRM
        return HEAT_ROWS[key][1][sat.get(key)]

    rows = [row(HEAT_ROWS[key][0], [aside if sat["group"] == "set aside" else (state[sat.get(key)], answer(sat, key))
                                    for sat in sats], key) for key in keys]
    in_service, service_said = HEAT_IN_SERVICE

    def service(sat):   # the squares judged are the score's share (ui/almanac_status.py counts_in_service)
        if sat["group"] == "set aside":
            return aside
        if sat.get("test"):
            return "idle", HEAT_TEST
        status, fails = sat.get("operating_status"), almanac_status.counts_in_service(sat) is False
        kind, words = service_said.get(status, ("idle", status))
        if almanac_status.is_silent(sat):
            words = HEAT_SILENT
        elif status in (None, "unknown") and sat.get("no_data_says"):
            words = sat["no_data_says"]
        elif fails and status == "unknown":   # no status, and its own message says unhealthy
            words = HEAT_SAYS[1]["bad"][1]
        return "drop" if fails else kind, words
    rows.append(row(in_service, [service(sat) for sat in sats], "usable"))
    says, said = HEAT_SAYS
    rows.append(row(says, [aside if sat["group"] == "set aside" else
                           ("idle", sat["no_data_says"]) if sat.get("no_data_says") else ("idle", HEAT_NOT_IN_FILE)
                           if sat.get("broadcast") == "silent" and not almanac_status.is_silent(sat) else said[sat.get("broadcast")]
                           for sat in sats], "broadcast"))
    match, matched = HEAT_MATCH
    # a satellite whose position is not judged has no check of ours for its flag to match
    def flag_match(sat):
        if sat["group"] == "set aside":
            return aside
        flagged = sat.get("broadcast") in ("ok", "bad")
        if flagged and sat["state"] == palette.SLOT_UNKNOWN:
            return state[None], _unjudged(sat)[1]
        agree = (sat["broadcast"] == "ok") == sat["placed"] if flagged else None
        return state[agree], matched[agree]
    rows.append(row(match, [flag_match(sat) for sat in sats]))
    head = (f'<div class="sg-l small muted">Check</div><div class="sg-n small muted">Pass</div>'
            f'<div class="small muted">Satellites</div><div class="sg-w small muted">{HEAT_WEIGHT_HEAD}</div>')
    return sat_grid.grid([sat["name"] for sat in sats], rows, f"home_heat_{index}", HEAT_KEY).replace(
        '<div class="sg counted after">', '<div class="sg counted after">' + head, 1)


def _burns_tile(system):
    """The burn record's other half, for a constellation where burns were found: how many of the burns judged in the
    last 365 days were irregular, with the interval the count allows, or "too few to rate"."""
    rec = system["burn_record"]
    if not rec["decided"]:
        value = '<b class="idle">too few to rate</b>'
    else:
        share = f'{round(100 * rec["irregular"] / rec["decided"])}% ({round(100 * rec["low"])}–{round(100 * rec["high"])}%)'
        value = (f'<b class="num">{rec["irregular"]} <small>of {rec["decided"]} classified manoeuvres irregular</small></b>'
                 f'<span class="small">{share if burn_record.rated(rec) else "too few to rate"}</span>')
    return (f'<div class="tile"><span class="small">{_explained("irregular manoeuvres")}, 365 days</span>{value}</div>')


_SCORED_FROM = re.compile(r"scored from (\d{1,2} \w{3})")


def _new_chip(name, stage, index):
    """A new satellite not scored yet as a small chip, "NVS-03 · new · scored from 13 Dec", its stage in full in the
    shared tooltip (analysis/commissioning.py when_scored)."""
    when = _SCORED_FROM.search(stage)
    words = f"{name} · new" + (f" · scored from {when.group(1)}" if when else " · not scored yet")
    return tooltip.tip_html(surfaces.chip(words, "accent"),
                            escape(f"{name} is new and not scored yet: {stage}."), key=f"new_{index}_{name}")


def _broadcast_line(system):
    """A card's line for its newest broadcast message, or '' when this constellation has no broadcast health data."""
    newest = system.get("broadcast_newest")
    if not newest:
        return ""
    when = orbit_age.broadcast_time(newest)   # the World map and the orbit tables word it the same way
    return f'<div class="small muted">broadcast {when}</div>' if when else ""


def _row(system, unread=None, index=0, steps="", sentence="", waited=False):
    """One constellation as a card. Closed: its score in a ring of its satellites' states, its name, who runs it,
    the states counted in words, and how the score is made. Opened (a click anywhere on it, no page reload): the
    four measures in the score, what is shown beside it, notes, and under it the button to its own pages (page()).
    For a system of several parts each part's count is a note, and a part in `unread` ({part's name: the error})
    says why it is missing."""
    name = system["name"]
    who, where = SYSTEMS.get(name, ("", ""))
    split = _split(system)
    chips = ([surfaces.chip(f"{label} {count} of {of}", surfaces.share_tone(100 * count / of) if of else "idle")
              for label, count, of in system["parts"]]
             + [_new_chip(new, stage, index) for new, stage in system["settling"].items()])
    notes = [f"{label} could not be read just now: {_why(error)}" for label, error in (unread or {}).items()]
    notes += [CAVEATS[name]] if name in CAVEATS else []
    # in the card's head nothing is a link, so a click there always opens the card; the words link once it is open
    counted = _counted(system, split)
    key = "".join(f'<span><i class="{kind}"></i>{_explained(meaning)}</span>' for kind, meaning, _ in split)
    # the face's one sentence: the constellation's own next-step line (a sentence written for people), else its first note
    teaser = sentence or (notes[0] if notes else "")
    satellites = [calm.row("Score", said)] if (said := three_measures.score_words(system)) else []
    satellites += [calm.row("Key health attributes", _heat(system, index), value_html=True, row_class="calm-list-wide")]
    if record := three_measures.record_line(name, reveal.help_foot("home_how", _anchor("Clock steady")) if name in LOST_CLOCKS else ""):
        satellites.insert(0, calm.row("Record", record, value_html=True))
    if chips:
        satellites.append(calm.row("Parts", "".join(chips), value_html=True))
    if key:
        satellites.append(calm.row("States", f'<span class="dots mixw small card-key">{key}</span>', value_html=True))
    sections = [calm.section("Satellites", satellites)]
    if steps:
        sections.append(calm.section("Next", [calm.row("What should happen next", steps, value_html=True)]))
    notes_rows = [calm.row(f"Note {at + 1}", note) for at, note in enumerate(notes)]
    if system["burn_record"]:
        notes_rows.insert(0, calm.row("Irregular manoeuvres", f'<div class="tiles seen">{_burns_tile(system)}</div>', value_html=True))
    if notes_rows:
        sections.append(calm.section("Notes", notes_rows))
    # the healthy part's own words give "x of y"; with none healthy there is no such part, so a line says 0 of y
    count_line = ("" if any(kind == "ok" for kind, *_ in split)
                  else f'<span class="small muted">{system["healthy"]} of {system["total"]} healthy and in place</span>')
    return (f'<details class="sys card calm-card {surfaces.band(system["score"]) if system["score"] is not None else "idle"}">'
            # the face in the same places on every card: the name and the ring on top, the rest across the card, the
            # sentence at the foot (ui/theme.css .face-head / .face-body)
            f'<summary class="home-card-face" tabindex="0"><div class="face-head"><div class="sys-id">'
            f'<b>{marks.mark(name)}{escape(name)}</b>'
            f'<span class="small muted">{escape(" · ".join(filter(None, [who, where])))}</span>'
            f'{count_line}</div>{_gauge(system, split, waited)}</div>'
            f'<div class="face-body"><div class="dots mixw small">{counted}</div>'
            f'{_broadcast_line(system)}'
            f'<span class="small">{_how_scored(system, index)}</span>'
            + (f'<div class="sys-teaser">{escape(teaser)}</div>' if teaser else "")
            + '</div></summary>'
            '<div class="card-more home-open">'
            + calm.list_html(sections) + "</div></details>")


def _steps(names, ahead):
    """The card's "what should happen next", drawn: the look ahead's figures for each part of the system that was
    counted (a part of a system with several is named), or its line where nothing could be drawn. `ahead`:
    {part: home_data.next_step}."""
    out = []
    for name, (figures, line) in ahead.items():
        label = f'<b class="ol-title">{escape(part_name(name))}</b>' if len(names) > 1 and part_name(name) else ""
        if figures or line:
            out.append(label + (figures or next_step.line_html(line, short=True)))
    return "".join(out)


def _sentence(ahead):
    """The first counted part's next-step line in words ("1 of 8 satellites needs an east-west manoeuvre ..."), or ''."""
    return next((line[0] for _, line in ahead.values() if line and line[1] != "idle"), "")


def _failed(name, error):
    says = ("No data" if getattr(error, "every", False) else   # every constellation's: the headline says why, once
            f"No data. {escape(str(error))}" if isinstance(error, scores.MissingInput) else
            f"Could not be read just now: {escape(_why(error))}. The other constellations are not affected.")
    return (f'<div class="sys idle"><div class="sys-id"><b>{marks.mark(name)}{escape(name)}</b></div>'
            f'<div class="sys-mid small">{says}</div></div>')


def _waiting(name):
    """The card before its constellation has been counted: its name and ring in their places, the figures to come."""
    who, where = SYSTEMS.get(name, ("", ""))
    return ('<details class="sys card calm-card idle waiting"><summary class="home-card-face" tabindex="-1" aria-busy="true">'
            f'<div class="face-head"><div class="sys-id"><b>{marks.mark(name)}{escape(name)}</b>'
            f'<span class="small muted">{escape(" · ".join(filter(None, [who, where])))}</span></div>'
            f'<div class="gauge" role="img" aria-label="Score loading"><b class="num">{count_up.TO_COME}</b>'
            '<small>/ 100</small></div></div>'
            '<div class="skel" aria-hidden="true"><i class="sk-line"></i><i class="sk-line"></i><i class="sk-line short"></i>'
            '</div></summary></details>')


def _bar_buckets(wholes):
    """Each Home bar part's satellites, by the same rules as the count (ui/almanac_status.py apply): in service and
    healthy, in service and not, silent, not usable, no data."""
    combined = almanac_status.combine(list(wholes.values()))
    sats = [sat for whole in wholes.values() for sat in whole["sats"]]
    buckets = {kind: [] for kind, _ in HEADLINE_BAR}
    buckets["silent"], sats = [s for s in sats if almanac_status.is_silent(s)], [s for s in sats if not almanac_status.is_silent(s)]
    for sat in sats:
        status = sat.get("operating_status")
        if status == "in service":
            buckets["ok" if sat.get("ok") else "warn"].append(sat)
        elif status == "not usable":
            buckets["no"].append(sat)
        elif status == "unknown":
            buckets["none"].append(sat)
        # testing, spare, retired: outside "x of y" (ui/almanac_status.py apply), so outside the bar too
    return buckets, combined


def _by_name(sat):
    """A satellite's name as a sort key with its numbers as numbers: BeiDou-3 M9 before BeiDou-3 M10."""
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", sat["name"])]


def _each_name(sats):
    """Satellites by name, what they share said once: "COSMOS 2434, 2456"."""
    names, said = [sat["name"].split(" (")[0] for sat in sorted(sats, key=_by_name)], []
    for before, name in zip([""] + names, names):
        family, _, own = name.rpartition(" ")
        said.append(own if family and before.rpartition(" ")[0] == family else name)
    return ", ".join(said)


def _bar_row(kind, name, whole, sats):
    """One constellation in a status's card: how many of its satellites have this status, then which, under the reason
    the cards give (_reason) or since when a silent one is silent, largest group first. The healthy are only counted."""
    groups = {}
    for sat in sats if kind != "ok" else ():
        since = sat.get("silent_says", "").split(", ", 1)[-1] if kind == "silent" else ""
        groups.setdefault(_reason(sat) if kind == "warn" else (0, since), []).append(sat)
    which = ""
    for (at, why), group in sorted(groups.items(), key=lambda pair: (-len(pair[1]), pair[0][0])):
        why = surfaces.tally({(at, why): len(group)}) if kind == "warn" else why
        which += f'<small>{escape(f"{why}: " if why else "")}{escape(_each_name(group))}</small>'
    return (f'<span class="tt-item{"" if sats else " none"}"><b>{marks.named(name)}</b> '
            f'<span class="tt-v"><b class="num">{len(sats)}</b> of {whole["total"]}{which}</span></span>')


def _bar_legend(kind, label, sats, index, wholes, waited=False):
    """One bar legend entry: its mark, count and words. Focus or hover opens the same card for every status: a row per
    constellation, always all of them and in one order, so two statuses compare (_bar_row)."""
    rows = "".join(_bar_row(kind, name, whole, _bar_buckets({name: whole})[0][kind]) for name, whole in wholes.items())
    trigger = f'<span class="home-bar-key"><i class="{kind}"></i><b class="num">{count_up.figure(len(sats), kind, waited)}</b> {escape(label)}</span>'
    return tooltip.tip_html(trigger, f'<span class="tt-lead">{len(sats)} {escape(label)}</span><span class="tt-items by-system">{rows}</span>',
                            key=f"home_bar_{index}_{kind}")


def _headline_bar(buckets, parts, counting=False, wholes=None, waited=False):
    """The five-part bar and legend under the headline count; empty while counting."""
    if counting:
        # in the same box as a loaded entry (tooltip.tip_html's trigger), so the legend keeps its height
        legend = "".join(f'<span class="tt"><span class="tt-trigger"><span class="home-bar-key"><i class="{kind}"></i>'
                         f'<b class="num">{count_up.TO_COME}</b> {escape(label)}</span></span></span>' for kind, label in parts)
        aria = "counting satellites across every constellation"
        return (f'<div class="home-bar" role="img" aria-label="{escape(aria)}"></div>'
                f'<div class="home-bar-keys dots mixw small muted">{legend}</div>')
    shown = [(kind, label, buckets[kind]) for kind, label in parts if buckets.get(kind)]
    aria = ", ".join(f"{len(sats)} {label}" for kind, label, sats in shown)
    segs = "".join(f'<span class="home-bar-seg {kind}" style="flex:{len(sats)}"></span>' for kind, label, sats in shown)
    legend = "".join(_bar_legend(kind, label, sats, at, wholes, waited) for at, (kind, label, sats) in enumerate(shown))
    return (f'<div class="home-bar" role="img" aria-label="{escape(aria)}">{segs}</div>'
            f'<div class="home-bar-keys dots mixw small muted">{legend}</div>')


def _headline(wholes=None, failed=None, waited=False):
    """The count across every constellation, once with its operating-status time, and the five-part bar beneath. With
    none counted, "No data" and why, from `failed` ({part: its error})."""
    if wholes is None:
        # the loaded line's words with its figures still to come, so nothing below moves when they arrive
        count = f"{count_up.TO_COME} of {count_up.TO_COME.replace('00', '000')}"
        words = (HEADLINE_IN_PLACE.format(constellations=reveal.count(len(SYSTEMS_PARTS), "constellation"))
                 + " · " + OPERATING_AS_OF_WORDS.format(words="…") + " · " + SCORES_AS_OF_WORDS.format(words="…"))
        bar = _headline_bar({}, HEADLINE_BAR, counting=True)
    elif not wholes:
        count, words, bar = "No data", _why(next(iter(failed.values()))), ""
    else:
        healthy, total = sum(s["healthy"] for s in wholes.values()), sum(s["total"] for s in wholes.values())
        count = f"{count_up.figure(healthy, 'healthy', waited)} of {total}"
        buckets, combined = _bar_buckets(wholes)
        constellations = reveal.count(len(wholes), "constellation")
        # the bar says how many have no data; the line says it once, with the one status time
        words = HEADLINE_IN_PLACE.format(constellations=constellations) + " · " + almanac_status.times(combined)
        bar = _headline_bar(buckets, HEADLINE_BAR, wholes=wholes, waited=waited)
    loading = ' aria-busy="true" aria-label="Loading the count"' if wholes is None else ""
    return (f'<div class="head head-home"><span role="status"{loading}><span class="calm-headline-num">{count}</span> '
            f'<span class="muted">{escape(words)}</span></span>{bar}</div>')


def _why(error):
    """A ValueError is the assessment saying in plain words what is missing; anything else is named by its kind."""
    return str(error) if isinstance(error, ValueError) else f"{type(error).__name__}: {error}"



def _picture(name):
    """What stands before a term in Need help reading this page? (see HOW): an icon, a state's mark, a small score ring, or
    the mission weights as bars."""
    if not name:
        return ""
    if name.startswith("mark:"):
        return f'<span class="dots"><i class="{name[5:]}"></i></span>'
    if name == "gauge":   # a sample ring: a score of 80, most satellites healthy, a few not, one not usable
        return ('<span class="gauge mini" style="--ring: conic-gradient(from -135deg, var(--ok) 0deg 190deg, '
                'transparent 190deg 193deg, var(--warn) 193deg 245deg, transparent 245deg 248deg, var(--bad) 248deg '
                '270deg, transparent 270deg)" aria-hidden="true"><b class="num ok">80</b></span>')
    if name == "weights":
        rows = ""
        for mission, weights in MEASURE_WEIGHTS.items():
            members = ", ".join(sorted(m for m, kind in MISSION.items() if kind == mission)) or "the rest"
            parts = "".join(f'<span class="{WEIGHT_TONES[key]}" style="flex:{weight}">{escape(MEASURE_WORDS[key][0].split()[0])}'
                            f'<small>{weight:.0%}</small></span>' for key, weight in sorted(weights.items(), key=lambda item: -item[1]))
            rows += (f'<div class="wrow"><span class="small"><b>{escape(mission.title())}</b> '
                     f'{escape(members if mission == "regional" else "GPS, Galileo, GLONASS, BeiDou-3")}</span>'
                     f'<div class="wbar">{parts}</div></div>')
        return f'<div class="wbars">{rows}</div>'
    return icons.mask(name)


def _face_line(words):
    if isinstance(words, str):
        return words
    for line in words:
        if isinstance(line, tuple) and str(line[0]).lower() == "means":
            return str(line[1])
    first = words[0] if words else ""
    return str(first[1] if isinstance(first, tuple) else first)


def _detail_rows(term, words, picture):
    rows = []
    if isinstance(words, str):
        rows.append(calm.row("Means", words))
    else:
        for at, line in enumerate(words):
            if isinstance(line, tuple):
                rows.append(calm.row(line[0], line[1]))
            else:
                rows.append(calm.row("Means" if at == 0 else "Notes", line))
    if term == "Working together" and CONTACT_ADDRESS:
        rows.append(calm.row("Contact", f'<a href="mailto:{escape(CONTACT_ADDRESS)}">{escape(CONTACT_ADDRESS)}</a>', value_html=True))
    if picture == "weights":
        rows.append(calm.row("Weights", _picture("weights"), value_html=True))
    return rows


def _point(term, words, picture=""):
    """One point: its picture, its term, then its words as one line or short bullets; a bullet given as (label,
    words) leads with its label ("Means", "Passes when"), so every definition reads the same way. The mission
    weights' bars go under the words."""
    line = _face_line(words) or term
    side = "" if picture == "weights" else _picture(picture)
    sections = [calm.section("Details", _detail_rows(term, words, picture))]
    return (f'<div class="calm-card how-term" id="{_anchor(term)}" tabindex="0"><div class="how-term-face">'
            f'<span class="how-pic">{side}</span><div><b>{escape(term)}</b><span class="calm-clamp-2">{escape(line)}</span></div>'
            f'</div><i class="calm-scrim" aria-hidden="true"></i>'
            f'<div class="calm-detail">{calm.detail_head(term)}{tooltip.link_sources(calm.list_html(sections))}</div></div>')


def _how():
    """Four cards, in the order every page follows: an icon and a heading, then each point with a picture, its term
    and its words in short bullets. A card with groups (HOW's plain strings) takes the full width and sets them side
    by side."""
    cards = []
    for icon, title, points in HOW:
        groups = []
        for point in points:
            if isinstance(point, str) or not groups:
                groups.append((point if isinstance(point, str) else "", []))
            if not isinstance(point, str):
                groups[-1][1].append(point)
        body = "".join(
            f'<div class="how-g">{f"<h4>{escape(name)}</h4>" if name else ""}'
            f'<div class="calm-grid how-term-grid" style="--calm-min:220px">{"".join(_point(*point) for point in group)}</div></div>'
            for name, group in groups
        )
        cards.append(f'<section class="how-section" id="{_anchor(title)}"><div class="how-h">{icons.mask(icon)}'
                     f'<span>{escape(title)}</span></div><div class="how-groups">{body}</div></section>')
    return '<div class="how-grid home-how">' + "".join(cards) + "</div>"


# Run once in the page itself: a click on a row's explained words opens "Need help reading this page?" by its own header
# (so the section's state stays the reader's) and scrolls to the card. st.html drops scripts, so a frame of no height
# adds it to the page; a browser that blocks that still follows the link to the card.
_HOW_LINKS_SCRIPT = """<script>
const page = window.parent.document;
if (!page.getElementById("how-links")) {
  const script = page.createElement("script"); script.id = "how-links";
  script.textContent = `document.addEventListener("click", event => {
    const link = event.target.closest && event.target.closest("a.how-link");
    if (!link) return;
    const card = document.getElementById(link.getAttribute("href").slice(1));
    const header = document.querySelector(".st-key-rvx_home_how input");
    if (!card || !header) return;
    event.preventDefault();
    if (!header.checked) header.click();
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    setTimeout(() => { card.scrollIntoView({behavior: calm ? "auto" : "smooth", block: "center"});
                       card.classList.add("lit"); setTimeout(() => card.classList.remove("lit"), 1600); }, 260);
  });`;
  page.head.appendChild(script);
}
</script>"""

# Run once in the page too: a card opens at the row it was clicked in, full width, and the rest of its row goes below it.
# Which row that is depends on what is open already, so each click numbers the cards and ui/theme.css places them:
# the closed ones in their usual order, an open one after as many whole rows of them as it had above it. The clicked card
# stays where it was on screen, and the change fades (at once with reduced motion). Without scripts a card still opens.
_CARDS_SCRIPT = """<script>
{   // its own block: the links script in the same frame already declares page
const page = window.parent.document;
if (!page.getElementById("home-cards-3")) {
  const script = page.createElement("script"); script.id = "home-cards-3";
  script.textContent = `document.addEventListener("click", event => {
    const summary = event.target.closest && event.target.closest("details.card > summary");
    const grid = summary && summary.closest(".st-key-home_systems");
    // a link in a tooltip goes where it says; already prevented: a tab open since an older version holds its listener too
    if (summary && grid && !event.defaultPrevented && !event.target.closest("a")) {
      event.preventDefault();
      // several may stay open at once, so constellations can be compared side by side
      const card = summary.parentElement;
      const toggle = () => {
        const cells = [...grid.children], isOpen = el => el.querySelector("details.card[open]");
        const top = el => el.getBoundingClientRect().top, was = top(card), tops = new Map(cells.map(el => [el, top(el)]));
        const above = new Map(cells.map(el => [el, cells.filter(o => !isOpen(o) && tops.get(o) < tops.get(el) - 2).length]));
        if (!cells.some(isOpen)) grid.style.setProperty("--face", grid.firstElementChild.offsetHeight + "px");
        card.toggleAttribute("open");
        const closed = cells.filter(el => !isOpen(el)), across = getComputedStyle(grid).gridTemplateColumns.split(" ").length;
        const inRows = closed.length - closed.length % across;   // a row not full comes last, so it leaves no gap
        cells.forEach((el, n) => el.style.setProperty("--home", n * 10 + 9));
        cells.filter(isOpen).sort((a, b) => tops.get(a) - tops.get(b))
          .forEach((el, n) => {   // just before the closed card that follows it, or after the last one
            const next = cells.indexOf(closed[Math.min(above.get(el), inRows)]);
            el.style.setProperty("--at", (next < 0 ? cells.length : next) * 10 + n);
          });
        grid.closest('[data-testid="stMain"]').scrollTop += top(card) - was;
      };
      const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      if (calm || !document.startViewTransition) toggle();
      else document.startViewTransition(toggle);
    }
  });`;
  page.head.appendChild(script);
}
}
</script>"""


def page():
    """The rows are drawn as each constellation is counted, so a first visit (when nothing is kept yet and the
    counting takes a while) shows every name at once and fills in row by row; the count across all of them comes last.
    A later run of the page still open leaves what is shown in its place, open cards too, until its successor is ready."""
    again = st.session_state.get("home_head")   # a first visit has none: every card counts up, however fast it came
    params = st.session_state.get("params")   # the reader's limits: the same as on each constellation's own page
    head = st.empty()
    head.html(again or _headline())
    count_up.watch()   # before the first figure comes
    parts, failed, wholes, no_input = {}, {}, {}, None
    with st.container(key="home_systems"):
        slots = [] if again else [st.empty() for _ in SYSTEMS_PARTS]
        for slot, system in zip(slots, SYSTEMS_PARTS):
            slot.container().html(_waiting(system))   # in a box, as the card that takes its place
        for index, (system, names) in enumerate(SYSTEMS_PARTS.items()):
            for name in names:   # one that fails says why in its row; the others still show (issue 39)
                try:
                    if no_input:   # it may arrive while the page counts: some scored and some not would be a partial count
                        raise no_input
                    parts[name] = scores.summary(name, params)   # the one source of every score
                except Exception as error:
                    failed[name] = error
                    no_input = error if getattr(error, "every", False) else None
            for name in names:
                confirm = home_data.slots_to_confirm(name, params) if name in parts else ()
                for sat in parts[name]["sats"] if confirm else ():
                    sat["confirm"] = sat["name"] in confirm
            if any(name in parts for name in names):
                wholes[system] = whole(system, [parts[name] for name in names if name in parts])
            with (slots[index] if slots else st).container(key=f"home_card_{index}"):
                unread = {part_name(name) or name: failed[name] for name in names if name in failed}
                ahead = {name: home_data.next_step(name, params) for name in names if name in parts}
                st.html(_row(wholes[system], unread, index, _steps(names, ahead), _sentence(ahead), not again)
                        if system in wholes else _failed(system, failed[names[0]]))
                # shown only while the card is open (ui/theme.css), as the way on to the constellation's own pages
                st.button(f"Explore {system} further", key=f"home_explore_{index}", type="primary",
                          icon=":material/arrow_forward:", on_click=shell.open_system,
                          args=(next((name for name in names if name in parts), names[0]),))
    head.html(_headline(wholes, failed, not again))
    st.session_state["home_head"] = _headline(wholes, failed)

    # what is new and what each satellite has lived through (ui/library_shelves.py; Library has them too)
    surfaces.show(library.CSS)
    surfaces.show(shelf.CSS)
    news_file, news_problem = shelf.published()["news"]
    library_shelves.stories("home", library_shelves.newest(news_file, news_problem), news_problem)
    library_shelves.lives("home", library_shelves.load())
    reveal.footer("home_how", "what is measured, how, and what we are working towards", _how())
    components.html(_HOW_LINKS_SCRIPT + _CARDS_SCRIPT, height=0)
    calm.links()
    reveal.links()   # the satellites' lives open one at a time


page()
