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


def _bar(row, axis, past=False):
    """The days a date's words allow, on the time axis; past: a date said before, dashed."""
    start, end = axis
    share = lambda day: 100 * min(max((day - start).days / (end - start).days, 0), 1)   # noqa: E731
    left, right = share(date.fromisoformat(row["date_from"])), share(date.fromisoformat(row["date_to"]) + timedelta(days=1))
    return (f'<div class="pl-track" aria-hidden="true"><i{" class=past" if past else ""} '
            f'style="left:{left:.1f}%;width:{max(right - left, 1.5):.1f}%"></i></div>')


def _source(row):
    """Who said it and when; the words are the link to where we read it."""
    where = "" if row["source_name"] == row["said_by"] else f", in {row['source_name']}"
    return (f'<a class="tt-src" href="{escape(row["link"], quote=True)}" target="_blank" rel="noopener noreferrer">'
            f'{escape(row["said_by"] + where)}</a>, {_day(row["said_on"])}')


def _record(rocket):
    """(a dot a launch, "4 of 5 launches succeeded; ...") for a rocket whose launches are counted, else two blanks."""
    name = next((held for start, held in ROCKET_OF_A_FLIGHT.items() if rocket.startswith(start)), rocket)
    row = next((row for row in read_table(REGISTRY_ROCKETS_FILE) if row["rocket"] == name), None)
    if not row:
        return "", ""
    results = row["results"]
    dots = "".join(f'<i class="{ {"S": "ok", "P": "warn", "F": "bad"}[said]}"></i>' for said in results)
    words = f"{results.count('S')} of {len(results)}{'' if name == rocket else f' {name}'} launches succeeded"
    if row["last_missed_on"]:
        missed = "fell short" if results.rstrip("S")[-1] == "P" else "failed"
        words += (f"; the last {missed}, {_day(row['last_missed_on'])}" if results[-1] != "S" else
                  f"; the last that {missed}, {_day(row['last_missed_on'])}")
    return (f'<span class="pl-dots" aria-hidden="true">{dots}</span>',
            f'{escape(words)}. <a class="tt-src" href="https://planet4589.org/space/gcat/" target="_blank" '
            f'rel="noopener noreferrer">GCAT</a>, {_day(row["counted_on"])}')


def _rocket(plan):
    row = plan.rocket
    if not row:
        return '<small>no rocket stated</small>'
    if not row["launch_vehicle"]:
        return f'<b>{escape(row["launch_provider"])}</b><small>rocket not named · {_source(row)}</small>'
    dots, words = _record(row["launch_vehicle"])
    return f'<b>{escape(row["launch_vehicle"])}{dots}</b><small>{words}{"<br>" if words else ""}named by {_source(row)}</small>'


def _when(plan, axis, today):
    if not plan.dates:
        return f'<small>no date stated · {_source(plan.said)}</small>'
    newest, *older = plan.dates
    bar = _bar(newest, axis) if axis and newest["date_from"] else ""
    said = f'<b>{escape(newest["date_words"])}</b> · {_source(newest)}'
    if newest["date_to"] and date.fromisoformat(newest["date_to"]) < today:
        said += " · no launch found"
    if not older:
        return f'{bar}<small>{said}</small>'
    moved = "".join(f'<div>{_bar(row, axis, past=True) if axis and row["date_from"] else ""}'
                    f'<small><b>{escape(row["date_words"])}</b> · {_source(row)}</small></div>' for row in older)
    return (f'{bar}<small>{said}</small><details class="pl-moved"><summary>how the date moved</summary>'
            f'<small>Said before:</small>{moved}</details>')


def html(view_name, today):
    """The panel, or "" when we hold no plan for the constellation."""
    found = plans(view_name)
    if not found:
        return ""
    axis = _axis(found, today)
    rows = "".join(
        f'<div class="pl-row"><div><b>{escape(plan.satellites)}</b><small>'
        f'{escape(", ".join(filter(None, [plan.count and f"{plan.count} satellite" + "s" * (plan.count != "1"), f"plane {plan.plane}" if plan.plane else "plane not stated"])))}'
        f'</small></div><div>{_rocket(plan)}</div><div>{_when(plan, axis, today)}</div></div>' for plan in found)
    years = ""
    if axis:
        start, end = axis
        ticks = "".join(f'<span style="left:{100 * (date(year, 1, 1) - start).days / (end - start).days:.1f}%">{year}</span>'
                        for year in range(start.year + 1, end.year + 1))
        years = f'<div class="pl-row pl-years" aria-hidden="true"><div></div><div></div><div class="pl-axis">{ticks}</div></div>'
    return (f'<section class="pl" aria-label="Planned launches"><h4>Planned launches<span class="pl-new">new</span></h4>'
            f'{rows}{years}</section>')
