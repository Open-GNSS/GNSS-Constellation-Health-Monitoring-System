#!/usr/bin/env python3
"""Compares what scripts/open_pages.py printed for two copies of the dashboard. Installed by server/setup.sh as
/usr/local/sbin/opengnss-compare-copies, so a version is never judged by a script of its own (server/update.sh).

    opengnss-compare-copies scores <new> <visitors' copy>    do their Homes show about the same scores?
    opengnss-compare-copies signs <new> [<the one before> <new, a minute earlier>]
                                                             which pages speak against the new copy: a line each, page, tab, why

"scores" ends with 1, and prints why, when they differ. The limits are first guesses: they are to be
set again from what the first releases show.
"""
import re
import sys
from pathlib import Path

SCORE_MOVES = 5      # points one constellation's score may not move by, on the same data
STATUS_MOVES = 15    # more satellites than this may not change between healthy and not. Home shows only counts, so two
                     # opposite changes in one constellation are not seen
SLOW_SECONDS = 10    # a page this slow is looked at
SLOWER_TIMES = 2     # and speaks against the copy when the one before it draws it more than this many times faster

_SCORE = re.compile(r"^SCORE: (\d+(?:\.\d+)?), (\d+) of \d+ healthy, (.+)$", re.M)
_PAGE = re.compile(r"^OK: (\S+) (\d+(?:\.\d+)?) s$", re.M)
_BAD = re.compile(r"^(?:ERROR: (\S+) .*(?:\n  - (.*))?|TOO SLOW: (\S+) (.*))$", re.M)


def scores(new, now):
    """Why the scores in `new` are not those in `now`, or "". A constellation only one of them scores is not compared:
    open_pages.py --beside looks for a lost one."""
    new, now = ({name: (float(score), int(healthy)) for score, healthy, name in _SCORE.findall(text)} for text in (new, now))
    both = [name for name in now if name in new]
    says = [f"{name} from {now[name][0]:g} to {new[name][0]:g}" for name in both if abs(new[name][0] - now[name][0]) >= SCORE_MOVES]
    changed = sum(abs(new[name][1] - now[name][1]) for name in both)
    if changed > STATUS_MOVES:
        says.append(f"{changed} more or fewer satellites are healthy")
    return "; ".join(says)


def signs(new, before=None, earlier=""):
    """[(page, why it speaks against `new`)]. With `before`, a page that fails there too does not count, and a slow one only
    if that one drew it much faster than `new` did at the faster of its two looks."""
    found = [(page or late, f"{page or late}: {error or how or 'an error'}") for page, error, late, how in _BAD.findall(new)]
    if before is not None:
        bad = _BAD.findall(before)
        fails_too, cut_short = {page or late for page, _, late, _ in bad}, any(late for _, _, late, _ in bad)
        before = {page: float(took) for page, took in _PAGE.findall(before)}
        # open_pages.py stops at a page that is not drawn: then only what that copy did draw says anything
        found = [(page, why) for page, why in found if page in before or not (cut_short or page in fails_too)]
    earlier = dict(_PAGE.findall(earlier))
    for page, took in _PAGE.findall(new):
        took = min(took, earlier.get(page, took), key=float)
        if float(took) > SLOW_SECONDS and before is None:
            found.append((page, f"{page} took {took} s"))
        elif float(took) > SLOW_SECONDS and page in before and float(took) > SLOWER_TIMES * before[page]:
            found.append((page, f"{page} took {took} s, {before[page]:g} s in the version before"))
    return found


if __name__ == "__main__":
    texts = [Path(name).read_text() for name in sys.argv[2:]]
    if sys.argv[1] == "signs":
        print("".join(f"{page}\t{why}\n" for page, why in signs(*texts)), end="")
    elif says := scores(*texts):
        print(says)
        sys.exit(1)
