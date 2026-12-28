"""What an article says happened, read from it: the one place that turns an article into claims.

read_claims() is the only function the rest of the code calls. Today our keyword rules on the headline stand behind it; a
language model can take their place without a change anywhere else, as long as it returns the same Claim.
"""
import re
import unicodedata
from datetime import date, timedelta
from typing import NamedTuple

from evidence import news_stories
from evidence.news_settings import CORROBORATION_DAYS, IMPACT_LABELS, LAUNCH_DAYS_AFTER, LAUNCH_DAYS_BEFORE, LAUNCH_LIST_AUTHOR, SHARED_PLATFORMS
from evidence.registry_tables import registry_name

CLAIM_CATEGORIES = {"launch": "launch", "satellite status and outages": "status"}
# Words of a launch still to come, of a report about one, or of a question: none of them says that a launch happened.
_NOT_YET = re.compile(
    r"\b(to be (?:\w+ )?(?:launched|plac\w+|put|lifted|deployed|injected)|to (?:launch|lift|take|complete|plac\w+|put|send|deliver|blast|haul|deploy)|"
    r"will|history|wraps? up|(?:is|are) (?:vital|crucial|key)|"
    r"set to|set for|ahead of|preview|ready|prepar\w*|countdown|upcoming|schedul\w*|"
    r"plans?|planned|planning|before|last step|postpone\w*|delay\w*|scrub\w*|reassign\w*|wins|shifts?|soon|why|what|how|"
    r"explained|live|available|could|may|might|awaits?|eyes|gears|registration|to boost|to revive|to strengthen|next month|"
    r"faces?|heads? for|failed bid|launch day|when|watch|stress-tests?)\b", re.I)
# Words that say it plainly, whatever else the headline adds ("... to boost NavIC"); not "scheduled to be launched".
_PLAINLY_DONE = re.compile(
    r"(?<!\bbe )\b(successfully (?:launche[sd]|plac\w+|lift\w*|deploy\w+|inject\w+)|launche[sd] successfully|"
    r"(?<!be successfully )launched|lifted off)\b",
    re.I)
# Words that turn "launched" into a launch that has not happened: "not yet launched", "should be launched", "launched?".
_NOT_DONE = re.compile(
    r"\b(?:not|never|\w+n['’]t|be|being|getting|get|if|once|until|unless|(?:to|will|would|should|could) have)\s+"
    r"(?:(?:yet|been|be|being|successfully)\s+)*launche[sd]\b|\blaunche[sd]\?", re.I)
_DONE = re.compile(
    r"\b(launched|launches|successful(?:ly)?|lifts? off|lifted off|lift-?off|(?:in|into|to|reaches) (?:\w+ ){0,2}orbit|hauls?|"
    r"delivers?|sends?|blasts? off)\b", re.I)
_SPACECRAFT = re.compile(
    r"\b(satellites?|spacecraft|sats?|space vehicle|GPS III|GPS IIF|NVS-?0\d|IRNSS|QZS|Michibiki|GLONASS-?[MK]\w*|H3|GSLV|"
    r"PSLV|Soyuz|Ariane|Falcon)\b", re.I)
# The rest of the name, and the name right after it: "launches QZS" + "-7", "launched satellite NVS-01", "H3 rocket carrying
# QZS-7", but not "satellite after NVS-02 setback" or "satellite with NVS-02 still stranded".
_ITS_NAME = re.compile(r"[-\w]*(?:[\s,:(“\"']+(?:(?i:rocket|satellite|carrying|(?<!satellite )with|the)\s+)*(?:GPS|III|[A-Z][A-Za-z]*-?\d\w*))*")
# "India's own GPS": the headline says GPS and means another constellation.
_NOT_GPS = re.compile(
    r"\b(India\w*|ISRO|desi|homegrown|Japan\w*|China\w*|Chinese|Russia\w*|Korea\w*|Pakistan|Europe\w*|own GPS|version of GPS|"
    r"rival|GPS-like|alternative|NavIC|IRNSS|NVS|BeiDou|Galileo|GLONASS|QZSS|Michibiki|KASS|Britain|UK)\b", re.I)
# "BeiDou-based satellite": it uses the constellation and is not one of its satellites.
_ONLY_USES_IT = re.compile(r"-(based|enabled|compatible|guided|aided)\b", re.I)

_MONTH = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"   # capitals: "3 may be late" is no day
_A_DAY = re.compile(rf"\b{_MONTH}\.? (\d{{1,2}})(?:st|nd|rd|th)?\b|\b(\d{{1,2}})(?:st|nd|rd|th)? {_MONTH}\b")
_A_YEAR = re.compile(r"\b(?:19[6-9]\d|20[0-4]\d)\b")
_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


class Claim(NamedTuple):
    """One thing an article says about one constellation."""
    constellation: str   # the registry's name: BeiDou, not the page's BeiDou-3
    satellite: str       # as the registry's IDs write it (NVS-03), or "" when none is named
    event: str           # "launch" or "status"
    date: str            # YYYY-MM-DD, the day the article puts it on, or "" when it gives none or another than its own
    happened: bool       # False: planned, or not said plainly
    words: str           # the exact words this rests on


def read_claims(item):
    """[Claim] an article makes. item is a news item: title, category, constellations (the page's names), published_at.

    An item read by AI is counted by what our keyword rules list it under (named), as the weekly job counts it.

    ponytail: keyword rules on the headline, which misread at least 4 of 194 launch reports in the trial of 28 Dec 2026, and
    take the article's own day as the event's; a model that reads the text can return the day it states."""
    title = unicodedata.normalize("NFKC", item.get("title") or "")
    event = CLAIM_CATEGORIES.get(item.get("category", ""))
    claims, day = [], _own_day(title, (item.get("published_at") or "")[:10])
    for name in dict.fromkeys(registry_name(page) for page in item.get("named", item.get("constellations", [])) if page) if event else ():
        if name == "GPS" and _NOT_GPS.search(title):
            continue
        if event == "status":
            happened, words = True, title
        else:
            craft, waits = _SPACECRAFT.search(title), _NOT_DONE.search(title)
            plain = None if waits else _PLAINLY_DONE.search(title)
            waits = waits or (None if plain else _NOT_YET.search(title))
            said = plain or waits or _DONE.search(title)
            if not craft or not said or _ONLY_USES_IT.search(title):
                continue
            happened = not waits
            words = title[min(craft.start(), said.start()):_ITS_NAME.match(title, max(craft.end(), said.end())).end()]
        claims.append(Claim(name, _satellite(title), event, day, happened, words))
    return claims


def _own_day(title, published):
    """The article's own day, or "" when its headline states a day or a year too far from it: an article of today about a
    launch in 2016 is no report of a launch today."""
    try:
        day = date.fromisoformat(published)
    except ValueError:
        return ""
    near = [day + timedelta(days=apart) for apart in range(-LAUNCH_DAYS_AFTER, LAUNCH_DAYS_BEFORE + 1)]
    days = [(_MONTHS.index(first or second) + 1, int(before or after))
            for first, before, after, second in _A_DAY.findall(title)]
    fits = (all(any((one.month, one.day) == said for one in near) for said in days)
            and all(any(one.year == int(year) for one in near) for year in _A_YEAR.findall(title)))
    return published if fits else ""


def _satellite(title):
    """The one satellite a headline names, or ""; a headline naming two says nothing sure about either."""
    named = news_stories.words(title) & news_stories.satellite_ids()
    return named.pop().upper() if len(named) == 1 else ""


def shared_platform(source_id):
    """Whether many publishers post there (m.facebook.com, finance.yahoo.com): what it holds is no one source's record."""
    return any(source_id == site or source_id.endswith(f".{site}") for site in SHARED_PLATFORMS)


def taken_from(item, source_name):
    """Plain lines saying what the dashboard took from this item."""
    systems = item.get("constellations", [])
    impact_of, word = news_stories.impact(item)
    under = f"Under “{IMPACT_LABELS[impact_of]}”"
    read = "impact" in item   # by AI (evidence/news_reader.py); else by our keyword rules
    lines = [f'{under}: it says "{word}".' if word else f"{under}." if read else f"{under}: no impact word matched."]
    if systems and read:
        lines.append(f"Listed under {', '.join(systems)}: the report is about {'it' if len(systems) == 1 else 'them'}.")
    elif systems:
        lines.append(f"Listed under {', '.join(systems)}: the headline names {'it' if len(systems) == 1 else 'them'}.")
    claims = read_claims(item)
    if not claims:
        lines.append("No claim is taken from it: only a launch that happened or a satellite's status counts toward a "
                     "source's grade.")
    elif not claims[0].date:
        lines.append(f"Its headline gives another date than the article's, so it does not count toward {source_name}'s grade.")
    elif not claims[0].happened:
        lines.append(f"Its headline does not say plainly that a launch happened (“{claims[0].words}”), so it does not count "
                     f"toward {source_name}'s grade.")
    elif shared_platform(item.get("source_id", "")):
        lines.append(f"{source_name} carries posts of many publishers, so none counts toward a grade for it.")
    elif claims[0].event == "launch" and item.get("source_id") in LAUNCH_LIST_AUTHOR:
        lines.append(f"{source_name} wrote the list of launches this would be checked against, so it does not count toward "
                     "the grade.")
    elif claims[0].event == "launch":
        lines.append(f"Taken as a report that a launch happened (“{claims[0].words}”) and checked against the list of launches. "
                     f"If the list has it, that launch counts once toward {source_name}'s grade, however many articles report "
                     "it; a copy of another source's headline does not count.")
    elif not claims[0].satellite:
        lines.append(f"Taken as a status report. It names no one satellite, so it does not count toward {source_name}'s grade.")
    else:
        lines.append(f"Taken as a status report. It counts toward {source_name}'s grade when a different source graded A or "
                     f"B reports the same satellite within {CORROBORATION_DAYS} days.")
    return lines
