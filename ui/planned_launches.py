"""The planned launches under Overview's risk: what is planned, on which rocket, when, and how the date has moved.

Each row of registry/planned_launches.csv is one statement by one source, so a launch is several rows: its date is the
newest one said, its rocket the newest one named, and the older dates are how it moved. No risk rule reads them: the
risk word above is the same with or without a plan. No row means we found no plan, so nothing is said of it.
"""
from collections import namedtuple
from datetime import date, timedelta
from html import escape

from evidence.registry_settings import REGISTRY_PLANNED_LAUNCHES_FILE, REGISTRY_ROCKETS_FILE, ROCKET_OF_A_FLIGHT
from evidence.registry_tables import read_table, registry_name
from ui import calm

YEARS = 4   # the time axis: from today to the end of the YEARS-th year ahead, or later when no date starts within it
Launch = namedtuple("Launch", "key satellites count plane rocket dates said")   # dates: newest first; said: its newest row


def _newest(rows, *columns):
    """The newest row that says any of the columns, or None. Rows are newest first."""
    return next((row for row in rows if any(row[column] for column in columns)), None)


def plans(view_name):
    """[Launch] of one page's constellation, the soonest first, those with no calendar date last."""
    by_key = {}
    for row in read_table(REGISTRY_PLANNED_LAUNCHES_FILE):
        if row["constellation"] == registry_name(view_name):
            by_key.setdefault(row["launch_key"], []).append(row)
    found = []
    for key, rows in by_key.items():
        rows.sort(key=lambda row: row["said_on"], reverse=True)
        if rows[0]["state"] != "planned":
            continue
        found.append(Launch(key, rows[0]["satellites"], (_newest(rows, "satellite_count") or {}).get("satellite_count", ""),
                            (_newest(rows, "plane") or {}).get("plane", ""), _newest(rows, "launch_vehicle", "launch_provider"),
                            [row for row in rows if row["date_words"]], rows[0]))
    return sorted(found, key=lambda plan: (not _dated(plan), _dated(plan) and plan.dates[0]["date_to"]))


def _dated(plan):
    return bool(plan.dates and plan.dates[0]["date_from"])


def line(found):
    """What the plans come to, in a few words for the finding above: the next date said, or that none is."""
    if not found:
        return ""
    if _dated(found[0]):
        return f"The next planned launch: {found[0].dates[0]['date_words']}"
    return f"{'Its one planned launch has' if len(found) == 1 else f'Its {len(found)} planned launches have'} no calendar date"


def _day(text):
    day = date.fromisoformat(text)
    return f"{day.day} {day:%b %Y}"


def _axis(found, today):
    """(first day, last day) of the time axis, or None when no launch has a calendar date."""
    dates = [date.fromisoformat(row["date_from"]) for plan in found for row in plan.dates if row["date_from"]]
    return (today, date(max(today.year + YEARS, *(day.year + 1 for day in dates)), 12, 31)) if dates else None


def _share(day, axis):
    """Where a day falls on the time axis, in percent of its width."""
    start, end = axis
    return 100 * min(max((day - start).days / (end - start).days, 0), 1)


def _grid(axis):
    """The first day of each year, a line through every launch's row, so each bar is read against its years."""
    return "".join(f'<i class="pl-line" style="left:{_share(date(year, 1, 1), axis):.1f}%"></i>'
                   for year in range(axis[0].year + 1, axis[1].year + 1)) if axis else ""


def _years(axis):
    """The axis over the rows: each year named in the middle of its own span, from today."""
    named = [(year, _share(date(year, 1, 1), axis), _share(date(year + 1, 1, 1), axis))
             for year in range(axis[0].year + 1, axis[1].year + 1)]
    every = -(-len(named) // 7)   # a far date makes many years: name every other one, or fewer, so the names never touch
    names = "".join(f'<span style="left:{(left + right) / 2:.1f}%">{year}</span>' for year, left, right in named[::every])
    return (f'<div class="pl-row pl-years" aria-hidden="true"><div></div><div class="pl-axis"><span class="now">today</span>{names}</div></div>')


def _said(row, axis, today, past=False):
    """One statement of a launch's date: its words and the day it was said, over the days those words allow on the time
    axis. past: said before a newer one, dashed."""
    words = f'<b>{escape(row["date_words"])}</b> said {_day(row["said_on"])}'
    if not past and row["date_to"] and date.fromisoformat(row["date_to"]) < today:
        words += " · no launch found"
    if not (axis and row["date_from"]):
        return f'<div class="pl-said">{words}</div>'
    left, right = _share(date.fromisoformat(row["date_from"]), axis), _share(date.fromisoformat(row["date_to"]) + timedelta(days=1), axis)
    on = " on" if date.fromisoformat(row["date_to"]) > axis[1] else ""   # it runs past the last year drawn: it fades, it does not end
    side = f"padding-left:{left:.1f}%" if left < 55 else f"padding-right:{max(100 - right, 0):.1f}%;text-align:right"   # beside its bar
    return (f'<div class="pl-said" style="{side}">{words}</div><div class="pl-track" aria-hidden="true"><i class="{"past" if past else ""}{on}" '
            f'style="left:{left:.1f}%;width:{max(right - left, 1.5):.1f}%"></i></div>')


def _source(row):
    """Who said it and when; the words are the link to where we read it."""
    where = "" if row["source_name"] == row["said_by"] else f", in {row['source_name']}"
    return (f'<a class="tt-src" href="{escape(row["link"], quote=True)}" target="_blank" rel="noopener noreferrer">'
            f'{escape(row["said_by"] + where)}</a>, {_day(row["said_on"])}')


def _record(rocket):
    """(a dot a launch, "4 of 5 launches succeeded", the last one that did not and where it was counted) for a rocket whose
    launches are counted, else three blanks."""
    name = next((held for start, held in ROCKET_OF_A_FLIGHT.items() if rocket.startswith(start)), rocket)
    row = next((row for row in read_table(REGISTRY_ROCKETS_FILE) if row["rocket"] == name), None)
    if not row:
        return "", "", ""
    results = row["results"]
    dots = "".join(f'<i class="{ {"S": "ok", "P": "warn", "F": "bad"}[said]}"></i>' for said in results)
    words, last = f"{results.count('S')} of {len(results)}{'' if name == rocket else f' {name}'} launches succeeded", ""
    if row["last_missed_on"]:
        missed = "fell short" if results.rstrip("S")[-1] == "P" else "failed"
        last = (f"the last {missed}, {_day(row['last_missed_on'])}. " if results[-1] != "S" else
                f"the last that {missed}, {_day(row['last_missed_on'])}. ")
    return (f'<span class="pl-dots" aria-hidden="true">{dots}</span>', escape(words),
            f'{escape(last)}<a class="tt-src" href="https://planet4589.org/space/gcat/" target="_blank" '
            f'rel="noopener noreferrer">GCAT</a>, {_day(row["counted_on"])}')


def _row(plan, axis, today):
    """One launch: closed, what flies on which rocket, and its dates on the time axis, the oldest first, so a slip reads
    downwards; open, who said each thing and when. Its name is the risk card's (ui/almanac_risk.py ONE_OPEN): one row open at a time."""
    rocket, named = plan.rocket, "no rocket stated"
    said = []
    if rocket:
        dots, record, last = _record(rocket["launch_vehicle"])
        named = (f'{escape(rocket["launch_vehicle"])} {dots}<br>{record}' if rocket["launch_vehicle"] else
                 f'{escape(rocket["launch_provider"])}, rocket not named')
        said = [calm.row("Rocket", f'named by {_source(rocket)}', value_html=True)] + [calm.row("Its launches", f"{record}; {last}", value_html=True)] * bool(record)
    dates = [_said(row, axis, today, past=row is not plan.dates[0]) for row in reversed(plan.dates)] or ['<div class="pl-said">no date stated</div>']
    said += [calm.row(row["date_words"], _source(row), value_html=True) for row in plan.dates] or [calm.row("No date", _source(plan.said), value_html=True)]
    where = ", ".join(filter(None, [plan.count and f"{plan.count} satellite" + "s" * (plan.count != "1"), f"plane {plan.plane}" if plan.plane else "plane not stated"]))
    said.append(calm.row("Flies", where))
    return (f'<details class="opens pl-launch" name="risk-open"><summary class="pl-row"><div><b>{escape(plan.satellites)}</b><small>{named}</small></div>'
            f'<div class="pl-when">{_grid(axis)}{"".join(dates)}</div></summary><div class="pl-more">{"".join(said)}</div></details>')


def html(view_name, today):
    """The panel, or "" when we hold no plan for the constellation."""
    found = plans(view_name)
    if not found:
        return ""
    axis = _axis(found, today)
    moved = any(row["date_from"] for plan in found for row in plan.dates[1:])
    key = ('<ul class="sg-key"><li><i class="pl-key"></i>latest date given</li>'
           + '<li><i class="pl-key past"></i>earlier date, since changed</li>' * moved + "</ul>") if axis else ""
    return (f'<section class="pl" aria-label="Planned launches"><h4>Planned launches<span class="pl-new">new</span></h4>'
            f'{_years(axis) if axis else ""}{"".join(_row(plan, axis, today) for plan in found)}{key}</section>')
