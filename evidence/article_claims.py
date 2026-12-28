"""What an article says happened, read from it: the one place that turns an article into claims.

read_claims() is the only function the rest of the code calls. Today word rules on the headline stand behind it; a
language model can take their place without a change anywhere else, as long as it returns the same Claim.
"""
import re
import unicodedata
from typing import NamedTuple

from evidence import news_stories
from evidence.news_settings import CORROBORATION_DAYS, IMPACT_LABELS
from evidence.registry_tables import registry_name

CLAIM_CATEGORIES = {"launch": "launch", "satellite status and outages": "status"}
# Words of a launch still to come, of a report about one, or of a question: none of them says that a launch happened.
_NOT_YET = re.compile(
    r"\b(to launch|to lift|to take|to complete|will|set to|set for|ahead of|ready|prepar\w*|countdown|upcoming|schedul\w*|"
    r"plans?|planned|planning|before|last step|postpone\w*|delay\w*|scrub\w*|reassign\w*|wins|shifts?|soon|why|what|how|"
    r"explained|live|available|could|may|might|awaits?|eyes|gears|registration|to boost|to revive|to strengthen|next month|"
    r"faces?|heads? for|failed bid|launch day|when|watch|stress-tests?)\b", re.I)
# Words that say it plainly, whatever else the headline adds ("... to boost NavIC"); not "scheduled to be launched".
_PLAINLY_DONE = re.compile(
    r"\b(successfully (?:launche[sd]|plac\w+|lift\w*|deploy\w+|inject\w+)|launche[sd] successfully|(?<!be )launched|lifted off)\b",
    re.I)
_DONE = re.compile(
    r"\b(launched|launches|successful(?:ly)?|lifts? off|lifted off|lift-?off|(?:in|into|to|reaches) (?:\w+ ){0,2}orbit|hauls?|"
    r"delivers?|sends?|blasts? off)\b", re.I)
_SPACECRAFT = re.compile(
    r"\b(satellites?|spacecraft|sats?|space vehicle|GPS III|GPS IIF|NVS-?0\d|IRNSS|QZS|Michibiki|GLONASS-?[MK]\w*|H3|GSLV|"
    r"PSLV|Soyuz|Ariane|Falcon)\b", re.I)
# "India's own GPS": the headline says GPS and means another constellation.
_NOT_GPS = re.compile(
    r"\b(India\w*|ISRO|desi|homegrown|Japan\w*|China\w*|Chinese|Russia\w*|Korea\w*|Pakistan|Europe\w*|own GPS|version of GPS|"
    r"rival|GPS-like|alternative|NavIC|IRNSS|NVS|BeiDou|Galileo|GLONASS|QZSS|Michibiki|KASS|Britain|UK)\b", re.I)
# "BeiDou-based satellite": it uses the constellation and is not one of its satellites.
_ONLY_USES_IT = re.compile(r"-(based|enabled|compatible|guided|aided)\b", re.I)


class Claim(NamedTuple):
    """One thing an article says about one constellation."""
    constellation: str   # the registry's name: BeiDou, not the page's BeiDou-3
    satellite: str       # as the registry's IDs write it (NVS-03), or "" when none is named
    event: str           # "launch" or "status"
    date: str            # YYYY-MM-DD, the day the article puts it on, or "" when there is none
    happened: bool       # False: planned, still to come
    words: str           # the exact words this rests on


def read_claims(item):
    """[Claim] an article makes. item is a news item: title, category, constellations (the page's names), published_at.

    ponytail: word rules on the headline, which misread at least 4 of 194 launch reports in the trial of 28 Dec 2026, and
    take the article's own day as the event's; a model that reads the text can return the day it states."""
    title = unicodedata.normalize("NFKC", item.get("title") or "")
    event = CLAIM_CATEGORIES.get(item.get("category", ""))
    claims = []
    for name in dict.fromkeys(registry_name(page) for page in item.get("constellations", []) if page) if event else ():
        if name == "GPS" and _NOT_GPS.search(title):
            continue
        if event == "status":
            happened, words = True, title
        else:
            craft, plain = _SPACECRAFT.search(title), _PLAINLY_DONE.search(title)
            waits = None if plain else _NOT_YET.search(title)
            said = plain or waits or _DONE.search(title)
            if not craft or not said or _ONLY_USES_IT.search(title):
                continue
            happened = not waits
            words = title[min(craft.start(), said.start()):max(craft.end(), said.end())]
        claims.append(Claim(name, _satellite(title), event, (item.get("published_at") or "")[:10], happened, words))
    return claims


def _satellite(title):
    """The one satellite a headline names, or ""; a headline naming two says nothing sure about either."""
    named = news_stories.words(title) & news_stories.satellite_ids()
    return named.pop().upper() if len(named) == 1 else ""


def taken_from(item, source_name):
    """Plain lines saying what the dashboard took from this item."""
    systems = item.get("constellations", [])
    impact_of, word = news_stories.impact(item)
    under = f"Under “{IMPACT_LABELS[impact_of]}”"
    lines = [f'{under}: it says "{word}".' if word else f"{under}: no impact word matched."]
    if systems:
        lines.append(f"Listed under {', '.join(systems)}: the headline names {'it' if len(systems) == 1 else 'them'}.")
    claims = read_claims(item)
    if not claims:
        lines.append("No claim is taken from it: only a launch that happened or a satellite's status counts toward a "
                     "source's grade.")
    elif not claims[0].happened:
        lines.append(f"It says a launch is still to come (“{claims[0].words}”), so it does not count toward "
                     f"{source_name}'s grade.")
    elif claims[0].event == "launch":
        lines.append(f"Taken as a report that a launch happened (“{claims[0].words}”). It is checked against the list of "
                     f"launches, and that launch counts once toward {source_name}'s grade, however many articles report it.")
    else:
        lines.append(f"Taken as a status report. It counts toward {source_name}'s grade when a different source graded A or "
                     f"B reports the same satellite within {CORROBORATION_DAYS} days.")
    return lines
