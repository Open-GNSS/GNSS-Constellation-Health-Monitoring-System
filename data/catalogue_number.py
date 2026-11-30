"""The catalogue number in a TLE's line 1. Every reader of TLE text uses this, never int() on the field.

A catalogue number past 99999 is written in a TLE's five characters as Alpha-5: a letter for its first two digits
(A = 10 ... Z = 33, skipping I and O, which look like 1 and 0), then the last four. NVS-03's 101228 is "A1228".
"""

ALPHA5 = "ABCDEFGHJKLMNPQRSTUVWXYZ"


def tle_catalogue_number(field):
    """The catalogue number in a TLE's five-character field (digits, or Alpha-5), or None if it is neither."""
    field = field.strip()
    if field.isdigit():
        return int(field)
    if len(field) == 5 and field[0] in ALPHA5 and field[1:].isdigit():
        return (ALPHA5.index(field[0]) + 10) * 10000 + int(field[1:])
    return None


def line_one_number(line1):
    """The catalogue number on a TLE's line 1 (characters 3 to 7), or None."""
    return tle_catalogue_number(line1[2:7])
