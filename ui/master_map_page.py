"""Which source says what about each spacecraft and how fresh it is (drawn in the Library), and how to read the Master
map (its help). Every builder returns HTML.
"""
from datetime import date
from html import escape

from evidence import jobs
from evidence.console_settings import WORKFLOWS_DIR
from ui import icons, surfaces, tooltip
from ui.age_rule import orbit_age_status
from ui.master_map_settings import HOW, REGISTRY_WORKFLOW
from ui.pages_data import live_feed_time


def spacecraft(n):
    return f"{n} spacecraft"


def _day(text):
    """'2026-10-20' -> '20 Oct 2026'; anything else as it is."""
    try:
        day = date.fromisoformat(text[:10])
    except (TypeError, ValueError):
        return text or "not known"
    return f"{day.day} {day:%b %Y}"


def _registry_schedule(now):
    """('Sundays 01:00 UTC', 'next about 22 Nov') from the registry job's workflow file; ('weekly', '') if unreadable."""
    try:
        text = (WORKFLOWS_DIR / REGISTRY_WORKFLOW).read_text(encoding="utf-8")
        crons = [cron for group in jobs.schedules(text).values() for cron in group]
        upcoming = jobs.next_run(crons, now) if crons else None
    except (OSError, ValueError, IndexError):
        return "weekly", ""
    if not crons:
        return "weekly", ""
    words = " and ".join(jobs.schedule_words(cron) for cron in crons) + " UTC"
    return words, (f"next about {upcoming.day} {upcoming:%b}" if upcoming else "")


def freshness(data, live, now):
    """Where each thing on the page comes from and how fresh it is: {what, source, when, how, status}, one per input
    the page reads. live is data.celestrak.state; now is an aware UTC datetime."""
    schedule, upcoming = _registry_schedule(now)
    approval = "A change waits for a person's approval."
    weekly = f"We update it from this file {schedule}" + (f", {upcoming}" if upcoming else "") + f". {approval}"
    changes = [row[key][:10] for row in data["signal_ids"] for key in ("valid_from", "valid_to") if row[key]]
    added = [row["added"] for row in data["tracked"] if row.get("added")]
    taken = live_feed_time(live)
    if taken:
        age = (now - taken).total_seconds() / 86400
        feed = {"when": f"copy taken {_day(taken.isoformat())} {taken:%H:%M} UTC",
                "how": "We copy CelesTrak's GNSS group every two hours and read it from that copy.",
                "status": orbit_age_status(age)}
    else:
        feed = {"when": f"weekly copy of {_day(max(data['feed_checked'].values(), default=''))}",
                "how": "The two-hourly copy of CelesTrak's orbit feed could not be read, so this dashboard's weekly copy of "
                       "CelesTrak's orbit feed stands in. It holds NavIC, QZSS and BeiDou-3's IGSO and GEO "
                       "satellites only.", "status": "warn"}
    seen = [row["note"].split(";")[-1].strip() for row in data["sightings"]]
    return [
        {"what": "Which spacecraft exist, and each one's signal ID", "source": "IGS satellite metadata file",
         "when": f"newest signal-ID change in it: {_day(max(changes, default=''))}", "how": weekly, "status": "idle"},
        {"what": "Owner, and whether it still works", "source": "GCAT, J. McDowell's catalogue of space objects",
         "when": f"GCAT dated {_day(data.get('gcat_updated', ''))}",
         "how": f"We rebuild it from GCAT in the same weekly update. {approval}", "status": "idle"},
        {"what": "The name its orbit is published under", "source": "CelesTrak's orbit feed", **feed},
        {"what": "The name the dashboard uses", "source": "this dashboard's list of the satellites it follows",
         "when": f"last satellite added {_day(max(added, default=''))}",
         "how": "Chosen by the team (registry/dashboard_satellites.csv); adding or removing one is approved by pull request.", "status": "idle"},
        {"what": "Spacecraft seen before the IGS satellite metadata file lists them", "source": "CelesTrak's GNSS group",
         "when": spacecraft(len(seen)) + (": " + ", ".join(seen) if seen else ""), "how": weekly, "status": "idle"},
    ]


def sources(facts):
    """The freshness facts as one raised card, a line each: what, from where, how fresh (words and colour), how often."""
    lines = "".join(
        f'<div class="mm-src"><div class="mm-src-what"><b>{escape(fact["what"])}</b>'
        f'<span class="small">{tooltip.link_sources(escape(fact["source"]))}</span></div>'
        f'<div class="mm-src-when">{surfaces.chip(fact["when"], fact["status"])}</div>'
        f'<div class="small mm-src-how">{escape(fact["how"])}</div></div>' for fact in facts)
    return f'<div class="raised mm-sources">{lines}</div>'


def how():
    """Four cards, as on Home: an icon and a heading, then each point led by its term."""
    return '<div class="how-grid">' + "".join(
        f'<div class="how well"><div class="how-h">{icons.mask(icon)}<span>{escape(title)}</span></div>'
        + "".join(f"<p><b>{escape(term)}.</b> {escape(words)}</p>" for term, words in points) + "</div>"
        for icon, title, points in HOW) + "</div>"
