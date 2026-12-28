"""The Library's comparisons, each answering one question with a picture: who maintains their constellation best,
who has done this longest and how well, did one design generation keep failing, and what public sources say each
cost. Each builder returns an HTML string; each *_answer returns the one line that answers its question.

Counts come from registry/library_counts.csv (built from GCAT by scripts/build_library_table.py); cost figures
from registry/library_figures.csv (kept by hand, each with its public source). What each count means opens from its
key as a tooltip (LIBRARY_COLUMN_HELP).
"""
from collections import Counter
from html import escape
from urllib.parse import urlparse

from evidence.library_settings import AMOUNT_SCALES, GRADE_STATUS, LIBRARY_COLUMN_HELP, OTHER_PROGRAMME, SYSTEMS
from evidence.settings import GCAT_CITATION, RELIABILITY_GRADES, TOO_LITTLE_EVIDENCE
from ui import palette, surfaces, tooltip

COUNTS = ("launched", "failed_at_launch", "failed_in_orbit", "retired", "operating", "status_not_recorded")
NOT_KNOWN = "not known"

CSS = """<style>
.lib { padding-top: 2px; }
.gen-caption { color: var(--fc-small); font-size: var(--fs-small); margin: 0 0 8px; }
.gen-key { display: flex; flex-wrap: wrap; gap: 6px 16px; font-size: var(--fs-small); color: var(--fc-small); margin-bottom: 6px; }
.gen-key > span { display: inline-flex; align-items: center; gap: 6px; }
.gen-key i { width: 14px; height: 8px; border-radius: var(--r-mark); }
.gen-sys { margin: 18px 0 4px; font-size: var(--fs-side); font-weight: var(--fw-side); color: var(--fc-side); letter-spacing: .02em; }
.gen-row { display: grid; grid-template-columns: minmax(150px, 300px) 1fr auto; align-items: center; gap: 4px 14px; padding: 8px 0;
  border-top: 1px solid var(--edge); }
.gen-name { min-width: 0; } .gen-name > b { display: block; font-weight: 600; } .gen-name .small { display: block; }
:is(.gen-name, .gen-sys) .dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 8px; }
.gen-name .chip { margin: 4px 6px 0 0; }
.gen-name a { color: var(--accent-ink); font-size: var(--fs-small); overflow-wrap: anywhere; }
.gen-row.worst { box-shadow: inset 3px 0 0 var(--bad); } .gen-row.worst .gen-name { padding-left: 12px; }
.gen-track { height: 22px; display: flex; align-items: center; min-width: 0; }
.gen-bar { display: flex; gap: 2px; height: 12px; min-width: 6px; border-radius: var(--r-mark); outline-offset: 3px; cursor: default; }
.gen-bar i { display: grid; place-items: center; height: 100%; border-radius: var(--r-mark); min-width: 3px; overflow: hidden; }
.gen-bar i b { font-size: var(--fs-small); font-weight: 700; font-style: normal; font-variant-numeric: tabular-nums; color: var(--sink); opacity: 0; }
/* hovered or focused, the bar grows to hold each part's count; a part too thin for its number widens to fit it */
.gen-track > .tt, .gen-track .tt-trigger { display: block; width: 100%; text-decoration: none; }
.gen-track .tt-trigger { display: flex; align-items: center; height: 22px; border-radius: var(--r-mark); }
.gen-dot { width: 10px; height: 10px; border-radius: var(--r-mark); margin-top: 4px; }
.gen-track .tt-trigger:is(:hover, :focus-visible) .gen-bar { height: 22px; }
.gen-track .tt-trigger:is(:hover, :focus-visible) .gen-bar i { min-width: 1.9em; }
.gen-track .tt-trigger:is(:hover, :focus-visible) .gen-bar i b { opacity: 1; }
.gen-bar i[style*="gradient"] b { color: var(--ink); text-shadow: 0 0 3px var(--sink); }
@media (prefers-reduced-motion: no-preference) { .gen-bar { transition: height 150ms ease; } .gen-bar i b { transition: opacity 150ms ease; } }
.gen-n { text-align: right; white-space: nowrap; } .gen-n b { font-size: var(--fs-body); margin-right: 4px; }
.gen-n .block { display: block; }
.gen-n .bad-count { color: var(--bad-ink); }
/* a whole cut into each constellation's share: a ring drawn as a conic gradient (st.html drops svg), the total in
   its middle, and beside it a row per constellation with its colour, its number and its share */
.dn-pair { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 320px), 1fr)); gap: 24px 32px; margin: 4px 0 12px; }
.dn { margin: 0; min-width: 0; } .dn > figcaption { font-weight: 600; margin-bottom: 12px; }
.dn-body { display: flex; flex-wrap: wrap; align-items: center; gap: 16px 24px; }
.dn-ring { flex: none; display: grid; place-items: center; width: clamp(132px, 34vw, 168px); aspect-ratio: 1; border-radius: 50%;
  background: var(--well); box-shadow: var(--pressed); }
.dn-ring > * { grid-area: 1 / 1; }
.dn-ring > i { width: calc(100% - 16px); aspect-ratio: 1; border-radius: 50%;
  mask: radial-gradient(farthest-side, transparent calc(70% - 1px), #000 70%); -webkit-mask: radial-gradient(farthest-side, transparent calc(70% - 1px), #000 70%); }
.dn-mid { display: grid; justify-items: center; text-align: center; line-height: 1.15; max-width: 58%; }
.dn-mid b { font-size: var(--fs-section); line-height: 1.1; } .dn-mid span { font-size: var(--fs-small); color: var(--fc-small); }
.dn-key { flex: 1 1 180px; list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: max-content max-content minmax(0, 1fr);
  gap: 6px 12px; align-items: baseline; font-size: var(--fs-small); min-width: 0; }
.dn-key li { display: contents; }
.dn-key .who { display: inline-flex; align-items: center; gap: 8px; font-weight: 600; }
.dn-key .dot { width: 10px; height: 10px; border-radius: var(--r-mark); flex: none; }
.dn-key b { text-align: right; font-weight: 700; } .dn-key .small { color: var(--fc-small); }
/* a stated figure as a tile: the amount large, what it is and who says so under it; no bar, as figures in different
   currencies, years and scopes cannot be set side by side */
.cost-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 230px), 1fr)); gap: 12px; margin-bottom: 6px; }
.cost { display: grid; gap: 6px; align-content: start; padding: 14px 16px; border-radius: var(--r); background: var(--surface);
  box-shadow: var(--raised-sm); border: 1px solid var(--edge); min-width: 0; }
.cost-what { font-weight: 600; } .cost-what .tt-trigger { text-decoration: underline dotted var(--muted); }
.cost-n { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 8px; }
.cost-n b { font-size: var(--fs-num); font-weight: 700; line-height: 1.1; }
.cost-src { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; font-size: var(--fs-small); }
.cost-src a { color: var(--accent-ink); overflow-wrap: anywhere; }
.cost-src .chip { white-space: normal; }
.cost-part { display: flex; align-items: center; gap: 10px; font-size: var(--fs-small); color: var(--fc-small); }
.cost-part i { flex: none; width: 34px; aspect-ratio: 1; border-radius: 50%;
  mask: radial-gradient(farthest-side, transparent calc(58% - 1px), #000 58%); -webkit-mask: radial-gradient(farthest-side, transparent calc(58% - 1px), #000 58%); }
@media (max-width: 640px) {
  .gen-row { grid-template-columns: 1fr auto; }
  .gen-name { grid-column: 1 / -1; }
}
</style>"""


def _int(row, name):
    return int(row[name])


def system_rows(counts):
    """One summed row per system, in the order of SYSTEMS: counts, years, first and last launch year, GCAT's update date."""
    sums = {}
    for row in counts:
        one = sums.setdefault(row["system"], dict.fromkeys(COUNTS, 0) | {"years_retired": 0.0, "years_operating": 0.0,
                                                                     "approximate_dates": 0, "first": row["first_launch"],
                                                                     "last": row["last_launch"], "updated": row["gcat_updated"]})
        for name in COUNTS + ("approximate_dates",):
            one[name] += _int(row, name)
        one["years_retired"] += float(row["years_retired"])
        one["years_operating"] += float(row["years_operating"])
        one["first"], one["last"] = min(one["first"], row["first_launch"]), max(one["last"], row["last_launch"])
    return [{"system": system, **sums[system]} for system in SYSTEMS if system in sums]


def programme_rows(counts):
    """The programme rows as numbers, in file order."""
    return [{**row, **{name: _int(row, name) for name in COUNTS + ("approximate_dates",)},
             "years_retired": float(row["years_retired"]), "years_operating": float(row["years_operating"])} for row in counts]


def failures(row):
    """Failed at launch plus failed in orbit."""
    return row["failed_at_launch"] + row["failed_in_orbit"]


def failure_share(row):
    """Failures per satellite launched; 0 when nothing was launched."""
    return failures(row) / row["launched"] if row["launched"] else 0


def satellite_years(row):
    return row["years_retired"] + row["years_operating"]


def average_retired_years(row):
    """Years from launch to end of regular operations, averaged over the retired satellites; None if none retired."""
    return row["years_retired"] / row["retired"] if row["retired"] else None


def _and(names):
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _help(key, updated=""):
    """The card a key opens: what the count is, read at a glance (LIBRARY_COLUMN_HELP)."""
    lead, items, note = LIBRARY_COLUMN_HELP[key]
    return tooltip.glance(lead, items, note.format(updated=updated))


def _cited(updated):
    """GCAT's citation, which its licence (CC-BY) asks for wherever its data is shown."""
    return f"{escape(GCAT_CITATION)}, as of {escape(updated)}." if updated else f"{escape(GCAT_CITATION)}."


def _who(system, line=""):
    """A constellation's name with its colour dot, and a small line under it."""
    dot = palette.css(palette.CONSTELLATION_COLOURS.get(system, palette.FILL))
    return (f'<b><span class="dot" style="background:{dot}"></span>{escape(system)}</b>'
            + (f'<span class="small">{line}</span>' if line else ""))


# What became of a constellation's or generation's satellites, in bar order: the part, its words, its colour (the
# same meanings as the lifecycles: working green, after service grey, failure red) and the help its key opens.
GENERATION_PARTS = (("operating", "operating", "var(--ok)", "operating"), ("retired", "retired", "var(--idle)", "retired"),
                    ("failed_in_orbit", "failed in orbit", "var(--bad)", "failed_in_orbit"),
                    ("failed_at_launch", "failed at launch", "repeating-linear-gradient(135deg, var(--bad) 0 3px, var(--well) 3px 6px)",
                     "failed_at_launch"),
                    ("status_not_recorded", "status not recorded", "var(--track)", None))


def _parts_key(rows, updated, length_help=True):
    """The key over a set of outcome bars: what the length means, then the colour of each part some row has, each
    opening its help."""
    length = f'<span>bar length: {tooltip.tip_html("launched", _help("launched", updated))}</span>' if length_help else ""
    return '<div class="gen-key">' + length + "".join(
        f'<span><i style="background: {colour}"></i>' + (tooltip.tip_html(words, _help(help)) if help else words) + "</span>"
        for name, words, colour, help in GENERATION_PARTS if any(row[name] for row in rows)) + "</div>"


def _outcome_bar(row, width, name):
    """One bar of what became of a row's satellites, split by part; a part that is zero is not drawn. Each part
    carries its count, shown when the bar is hovered or focused (the bar grows to hold it); the shared tooltip names
    the row and gives each part's count and share, in the parts' own colours."""
    parts = [(row[key], words, colour) for key, words, colour, _ in GENERATION_PARTS if row[key]]
    said = ", ".join(f"{n} {words}" for n, words, _ in parts)
    segments = "".join(f'<i style="flex: {n} 1 0; background: {colour}"><b>{n}</b></i>' for n, words, colour in parts)
    launched = row["launched"] or 1
    body = (f'<span class="tt-lead">{escape(name)}: {row["launched"]} launched</span><span class="tt-items">'
            + "".join(f'<span class="tt-item"><i class="gen-dot" style="background: {colour}"></i><span><b>{n} {escape(words)}</b> '
                      f'{round(100 * n / launched)}%</span></span>' for n, words, colour in parts) + "</span>")
    bar = (f'<div class="gen-bar" role="img" aria-label="{escape(name, quote=True)}, {row["launched"]} launched: '
           f'{escape(said, quote=True)}" style="width: {width:.1f}%">{segments}</div>')
    return f'<div class="gen-track">{tooltip.tip_html(bar, body, key=f"gen_{name}")}</div>'


def _origin(row):
    return escape(SYSTEMS[row["system"]]["country"]) + " · launches " + _span(row["first"], row["last"])


def _failed_cell(row):
    lost = failures(row)
    return (f'<div class="gen-n"><b class="num{" bad-count" if lost else ""}">{lost}</b>'
            f'<span class="small">failed of {row["launched"]}</span></div>')


# ---- Who maintains their constellation best? ----

def upkeep_order(counts):
    """The constellations, fewest failures per launch first; a tie goes to the one that launched more."""
    return sorted((row for row in system_rows(counts) if row["launched"]), key=lambda row: (failure_share(row), -row["launched"]))


def upkeep_answer(counts):
    rows = upkeep_order(counts)
    if not rows:
        return "nothing counted"
    clean = [row["system"] for row in rows if not failures(row)]
    worst = max(rows, key=lambda row: (failures(row), failure_share(row)))   # the most failures, not the last in order
    first = f"none failed: {_and(clean)}" if clean else f"fewest failures per launch: {rows[0]['system']}"
    return first + (f" · most: {worst['system']}, {failures(worst)} of {worst['launched']}" if failures(worst) else "")


def upkeep(counts):
    """Every satellite each constellation launched, as one full-width bar split by what became of it, ranked by
    failures per launch."""
    rows = upkeep_order(counts)
    if not rows:
        return '<div class="lib"><p class="small">Nothing counted.</p></div>'
    updated = rows[0]["updated"]
    body = "".join(f'<div class="gen-row"><div class="gen-name">{_who(row["system"], _origin(row))}</div>'
                   f'{_outcome_bar(row, 100, row["system"])}{_failed_cell(row)}</div>' for row in rows)
    return (f'<div class="lib">{_parts_key(rows, updated, length_help=False)}{body}'
            f'<p class="gen-caption">Each bar is every satellite the constellation launched; hover it for the counts. '
            f'{_cited(updated)}</p></div>')


# ---- Who has done this longest, and how well? ----

def experience_answer(counts):
    rows = [row for row in system_rows(counts) if satellite_years(row)]
    if not rows:
        return "nothing counted"
    top = max(rows, key=satellite_years)
    lasting = max((row for row in rows if row["retired"]), key=average_retired_years, default=None)
    words = f"longest: {top['system']}, {satellite_years(top):,.0f} satellite-years"
    if lasting:
        words += (f" · longest-serving retired satellites: {lasting['system']}, {average_retired_years(lasting):.1f} years "
                  f"each ({lasting['retired']} retired)")
    return words


def _donut(title_html, slices, middle, label):
    """A ring cut into slices: [(constellation, value, number html, small words html)], largest first; the middle
    says the whole (number, words). Slices with no value are listed without a slice. label is read aloud."""
    total = sum(value for _, value, _, _ in slices if value) or 1
    at, stops = 0.0, []
    for system, value, _, _ in slices:
        if value:
            end = at + value / total * 100
            colour = palette.css(palette.CONSTELLATION_COLOURS.get(system, palette.FILL))
            stops.append(f"{colour} {at:.2f}% {max(at, end - 0.5):.2f}%, transparent {max(at, end - 0.5):.2f}% {end:.2f}%")
            at = end
    rows = "".join(
        f'<li><span class="who"><span class="dot" style="background:{palette.css(palette.CONSTELLATION_COLOURS.get(system, palette.FILL))}">'
        f'</span>{escape(system)}</span>{number}<span class="small">{words}</span></li>' for system, _, number, words in slices)
    return (f'<figure class="dn"><figcaption>{title_html}</figcaption><div class="dn-body">'
            f'<div class="dn-ring" role="img" aria-label="{escape(label, quote=True)}"><i style="background: conic-gradient({", ".join(stops)})"></i>'
            f'<span class="dn-mid"><b class="num">{middle[0]}</b><span>{escape(middle[1])}</span></span></div>'
            f'<ul class="dn-key">{rows}</ul></div></figure>')


def experience(counts):
    """Two rings: the satellite-years in service, cut into each constellation's share; and the years a retired
    satellite served on average, each constellation's slice as wide as its average (the averages compare with each
    other; the middle gives the average over every retired satellite)."""
    rows = sorted(system_rows(counts), key=satellite_years, reverse=True)
    if not rows:
        return '<div class="lib"><p class="small">Nothing counted.</p></div>'
    updated = rows[0]["updated"]
    all_years = sum(satellite_years(row) for row in rows) or 1
    years = _donut(
        tooltip.tip_html("Satellite-years in service", _help("satellite_years")),
        [(row["system"], satellite_years(row), f'<b class="num">{satellite_years(row):,.0f}</b>',
          f'{satellite_years(row) / all_years:.0%} · since {escape(row["first"])}') for row in rows],
        (f"{all_years:,.0f}", "satellite-years in all"),
        "Satellite-years in service: " + ", ".join(f'{row["system"]} {satellite_years(row):,.0f}' for row in rows))
    retired = sorted(rows, key=lambda row: average_retired_years(row) or 0, reverse=True)
    gone = sum(row["retired"] for row in rows)
    mean = sum(row["years_retired"] for row in rows) / gone if gone else 0
    served = _donut(
        tooltip.tip_html("Years a retired satellite served, on average", _help("average_retired")),
        [(row["system"], average_retired_years(row),
          f'<b class="num">{average_retired_years(row):,.1f}</b>' if row["retired"] else "<b>–</b>",
          f'years · {row["retired"]} retired' if row["retired"] else "none retired yet") for row in retired],
        (f"{mean:,.1f}", f"years, all {gone} retired"),
        "Years a retired satellite served, on average: " + ", ".join(
            f'{row["system"]} {average_retired_years(row):.1f} years over {row["retired"]} retired' for row in retired if row["retired"]))
    return f'<div class="lib"><div class="dn-pair">{years}{served}</div><p class="gen-caption">{_cited(updated)}</p></div>'


# ---- Did one design generation keep failing? ----

def generations_answer(counts):
    rows = programme_rows(counts)
    failing = [row for row in rows if failures(row)]
    if not failing:
        return "no: no generation has a failure"
    worst = max(failing, key=failures)
    rest = sum(map(failures, failing)) - failures(worst)
    if failures(worst) > rest:
        return (f"yes: {worst['programme']}, {failures(worst)} of {worst['launched']} failed, more than every other "
                f"generation together ({rest})")
    return f"no: failures are spread over {len(failing)} generations, at most {failures(worst)} in one ({worst['programme']})"


def generations(counts):
    """One bar per design generation, as long as the satellites it launched, split by what became of them; the
    generation with the most failures is marked."""
    rows = programme_rows(counts)
    if not rows:
        return '<div class="lib"><p class="small">No generations counted.</p></div>'
    updated, longest = rows[0]["gcat_updated"], max(row["launched"] for row in rows) or 1
    worst = max(rows, key=failures)
    body, system = "", None
    for row in rows:
        if row["system"] != system:
            system = row["system"]
            body += f'<h4 class="gen-sys">{_who(system)}</h4>'
        label = row["programme"] if row["programme"] != OTHER_PROGRAMME else row["programme"] + " (not in the programme list)"
        marked = row is worst and failures(row)
        body += (f'<div class="gen-row{" worst" if marked else ""}"><div class="gen-name"><b>{escape(label)}</b>'
                 f'<span class="small">launched {_span(row["first_launch"], row["last_launch"])}</span>'
                 + (surfaces.chip("most failures", "bad") if marked else "") + "</div>"
                 + _outcome_bar(row, row["launched"] / longest * 100,
                               label if row["system"].lower() in label.lower() else f'{label} ({row["system"]})')
                 + f'<div class="gen-n"><b class="num">{row["launched"]}</b><span class="small">launched</span>'
                 + (f'<span class="small bad-count block">{failures(row)} failed</span>' if failures(row) else "") + "</div></div>")
    return (f'<div class="lib gen">{_parts_key(rows, updated)}{body}'
            f'<p class="gen-caption">Design generations as GCAT groups them. {_cited(updated)}</p></div>')


def _span(first, last):
    return first if first == last else f"{first} to {last}"


# ---- What do public sources say each cost? ----

def _number(text):
    """A stated number with thousands separators; text that is not a number is left as it is."""
    try:
        return f"{float(text):,.10g}"
    except ValueError:
        return text


def amount(figure):
    """(the stated amount with its scale word applied, its currency): ("1.6", "billion US dollars") gives
    (1.6e9, "US dollars"). The currency is never converted."""
    scale, _, currency = figure["unit"].partition(" ")
    value = float(str(figure["value"]).replace(",", "").strip())   # a hand-kept "1,420" reads as 1420
    if scale in AMOUNT_SCALES:
        return value * AMOUNT_SCALES[scale], currency or "currency not stated"
    return value, figure["unit"] or "currency not stated"


def grade_of(figure, grades):
    """The figure's publisher's reliability grade (A to F) from grades {domain: grade}, or "" when not graded."""
    host = urlparse(figure["source_link"]).netloc
    return grades.get(host) or grades.get(host.removeprefix("www.")) or grades.get("www." + host, "")


def costs_answer(figures):
    stated = [figure for figure in figures if figure["value"] != NOT_KNOWN]
    currencies = {amount(figure)[1] for figure in stated}
    missing = [figure["system"] for figure in figures if figure["value"] == NOT_KNOWN]
    return (f"{len(stated)} figures in {len(currencies)} currencies, each as its source states it"
            + (f" · {_and(missing)}: none found" if missing else ""))


def costs(figures, grades):
    """A tile per stated figure, grouped by constellation: the amount as its source states it, what it is, its year,
    and the source with its publisher's grade. No bars: the figures are in different currencies, years and scopes.
    Where a source states both a sanction and what was spent of it, the spent tile shows that share as a ring. A
    constellation no source states a figure for says so."""
    groups, source, sanctioned = {}, "", {}
    for figure in figures:
        # "Same as the line above" names the previous row's publisher
        source = source if figure["source_name"].startswith("Same as") else figure["source_name"].split(",")[0]
        groups.setdefault(figure["system"], []).append((figure, source))
        if figure["measure"] == "cost" and figure["value"] != NOT_KNOWN:
            sanctioned[(figure["system"], figure["programme"])] = figure
    body = ""
    for system, rows in groups.items():
        tiles = ""
        for at, (figure, source) in enumerate(rows):
            what = tooltip.tip_html(escape(figure["programme"]), tooltip.glance(
                figure["covers"], [("database", "Source", figure["source_name"])], f"Status: {figure['status']}"),
                key=f"cost_{system}_{at}")
            if figure["value"] == NOT_KNOWN:
                tiles += (f'<div class="cost"><div class="cost-what">{what}</div>'
                          f'<div class="cost-n">{surfaces.chip("no public figure found", "idle")}</div></div>')
                continue
            value, currency = amount(figure)
            grade = grade_of(figure, grades)
            link = (f'<a href="{escape(figure["source_link"], quote=True)}" target="_blank" rel="noopener noreferrer">'
                    f'{escape(source)}</a>' if figure["source_link"] else escape(source))
            said = TOO_LITTLE_EVIDENCE if grade == "F" else f"grade {grade}" if grade else "not graded"
            chip = surfaces.chip(said, GRADE_STATUS.get(grade, "idle"))
            grade_tip = tooltip.tip_html(chip, escape(f"Publisher's reliability grade {grade}: {RELIABILITY_GRADES[grade]}"
                                                      if grade else "This publisher has no reliability grade yet."),
                                         key=f"costgrade_{system}_{at}")
            part, whole = "", sanctioned.get((system, figure["programme"]))
            if figure["measure"] == "cost spent" and whole and amount(whole)[1] == currency:
                share = value / amount(whole)[0]
                part = (f'<div class="cost-part" role="img" aria-label="{share:.0%} of the sanction spent">'
                        f'<i style="background: conic-gradient(var(--accent) 0 {share * 100:.1f}%, var(--well) 0)"></i>'
                        f'<span><b class="num">{share:.0%}</b> of the {escape(_number(whole["value"]))} '
                        f'{escape(whole["unit"].split()[0])} sanctioned</span></div>')
            kind = "spent" if figure["measure"] == "cost spent" else "stated"
            tiles += (f'<div class="cost"><div class="cost-what">{what}</div>'
                      f'<div class="cost-n"><b class="num">{escape(_number(figure["value"]))}</b>'
                      f'<span>{escape(figure["unit"])}</span></div>'
                      f'<div class="small">{kind} {escape(figure["year_of_figure"])}</div>{part}'
                      f'<div class="cost-src">{grade_tip}{link}</div></div>')
        body += f'<h4 class="gen-sys">{_who(system)}</h4><div class="cost-grid">{tiles}</div>'
    return (f'<div class="lib">{body}<p class="gen-caption">Each figure in the currency and year its source states; '
            f'nothing converted, averaged or estimated by us. Each programme name opens what its figure covers.</p></div>')


def matching(rows):
    """How satellites were put in a system, in words, from registry/library_matching.csv."""
    n = {name: sum(int(row[name]) for row in rows) for name in rows[0] if name != "system"}
    gone = [f'{row["system"]} {row["registry_not_in_gcat"]}' for row in rows if int(row["registry_not_in_gcat"])]
    return (f'A satellite is put in a constellation by the IGS satellite metadata file when that file lists it (by catalogue '
            f'number); otherwise by its programme in GCAT, J. McDowell\'s catalogue of space objects. Of '
            f'{n["registry_satellites"]} satellites in the IGS satellite metadata file, {n["registry_found_in_gcat"]} are in GCAT '
            f'and {n["registry_not_in_gcat"]} are not ({", ".join(gone) or "none"}: GCAT does not list them yet, so they are not counted). '
            f'GCAT lists {n["found_by_programme_only"]} more by programme only, mostly early GLONASS and BeiDou-1 satellites that '
            f'the IGS satellite metadata file does not list. Where both say, the IGS satellite metadata file and the GCAT programme '
            + (f'disagree for {n["registry_and_programme_disagree"]}.' if n["registry_and_programme_disagree"]
               else 'agree on every satellite.'))


def registry_lag_note(matching_rows, registry_rows):
    """A short note when library_matching.csv was counted against an older registry."""
    listed = Counter(row["constellation"] for row in registry_rows)
    lagging = [(row["system"], int(row["registry_satellites"]), listed[row["system"]])
               for row in matching_rows if int(row["registry_satellites"]) < listed[row["system"]]]
    if not lagging:
        return ""
    return " ".join(f"These counts were made when the IGS satellite metadata file listed {counted} {system} satellites; "
                    f"it now lists {now}."
                    for system, counted, now in lagging)
