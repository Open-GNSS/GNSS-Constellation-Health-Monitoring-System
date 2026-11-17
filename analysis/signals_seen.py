"""Which bands each NavIC satellite is heard on, from IGS observation files, against the bands its operator declares.

A navigation file cannot say this: every NavIC record in it is LNAV, whatever band carried it. An observation file
can. Its header lists, per constellation, the codes the station records (C5A is a pseudorange, band 5, attribute A),
and each epoch line then holds one value per code. A band counts for a satellite at an epoch when one of its
pseudorange codes holds a real value: not blank, not zero, not a receiver's out-of-range placeholder.

A band is "seen" when any station has a valid value for it that day. It is "not seen" only when a station that records
that band's code has the satellite in view (a valid value on another band) and still has none on it. Otherwise no
station could have shown it: "not tracked by any station". A band seen but not in the declared table is
"seen, not declared", so the table can be checked too.

Pure functions over text; scripts/signals_check.py fetches and decodes the files.
"""
from evidence.signals_settings import NAVIC_BAND_DIGITS, PLACEHOLDER_PSEUDORANGES_M, PLACEHOLDER_WITHIN_M

NAVIC = "I"
SEEN = "seen"
NOT_SEEN = "not seen"
NOT_TRACKED = "not tracked by any station"
UNDECLARED = "seen, not declared"
_FIELD = 16   # each observation: F14.3, then the loss-of-lock and signal-strength digits
_VALUE = 14


def signal_id(text):
    """'I02' from 'I02' or 'I 2' (some receivers write the number unpadded)."""
    return text[0] + text[1:3].strip().zfill(2)


def _split(text):
    head, found, body = text.partition("END OF HEADER")
    if not found:
        raise ValueError("no END OF HEADER line: not a RINEX observation file")
    return head.splitlines(), body.splitlines()[1:]


def _navic_codes(head):
    """The NavIC codes in the header's SYS / # / OBS TYPES lines, continuation lines included."""
    codes, reading = [], False
    for line in head:
        if line[60:].strip() != "SYS / # / OBS TYPES":
            continue
        if line[:1] != " ":
            reading = line[0] == NAVIC
        if reading:
            codes += line[7:58].split()
    return codes


def _pseudorange_fields(codes):
    """[(field index, band)] for the pseudorange codes of a band the settings name."""
    return [(i, NAVIC_BAND_DIGITS[code[1]]) for i, code in enumerate(codes)
            if code[0] == "C" and code[1:2] in NAVIC_BAND_DIGITS]


def _valid(field):
    try:
        value = float(field)
    except ValueError:   # blank, or the line ends before this field
        return False
    return value > 0 and all(abs(value - pinned) > PLACEHOLDER_WITHIN_M for pinned in PLACEHOLDER_PSEUDORANGES_M)


def bands_recorded(text):
    """The NavIC bands whose pseudorange the station records, by its header: ['L1', 'L5']."""
    head, _ = _split(text)
    return sorted({band for _, band in _pseudorange_fields(_navic_codes(head))})


def bands_seen(text):
    """{signal ID: {band: epochs with a valid pseudorange}} for every NavIC satellite in the file."""
    head, body = _split(text)
    fields = _pseudorange_fields(_navic_codes(head))
    seen, skip = {}, 0
    for line in body:
        if skip:
            skip -= 1
            continue
        if line.startswith(">"):
            flag = line[31:32].strip()
            if flag and int(flag) > 1:   # a special event: that many records follow, none of them observations
                skip = int(line[32:35] or 0)
            continue
        if line[:1] != NAVIC:
            continue
        bands = {band for i, band in fields if _valid(line[3 + _FIELD * i:3 + _FIELD * i + _VALUE])}
        if bands:
            counts = seen.setdefault(signal_id(line[:3]), {})
            for band in bands:
                counts[band] = counts.get(band, 0) + 1
    return seen


def compare(declared, stations):
    """{signal ID: {band: verdict}}.

    declared: {signal ID: [bands]}, as registry_tables.declared_signals() gives it.
    stations: [(bands recorded, bands_seen result)], one per station read that day.
    """
    verdicts = {}
    for sid in sorted(set(declared) | {sid for _, seen in stations for sid in seen}):
        heard = {band for _, seen in stations for band in seen.get(sid, {})}
        words = {}
        for band in declared.get(sid, []):
            if band in heard:
                words[band] = SEEN
            elif any(band in recorded and seen.get(sid) for recorded, seen in stations):
                words[band] = NOT_SEEN
            else:
                words[band] = NOT_TRACKED
        for band in sorted(heard - set(declared.get(sid, []))):
            words[band] = UNDECLARED
        verdicts[sid] = words
    return verdicts
