"""Read the US Coast Guard Navigation Center's GPS operational advisory and its NANUs (no network here).

The advisory (ICD-GPS-240 format) lists the NANUs in force; each NANU text file gives its type, satellite (SVN and PRN)
and window. What each type says about now is in settings.NANU_TYPES; the contract is docs/almanac.md."""

from datetime import datetime
import hashlib
import re

from almanac import settings

_HEAD = re.compile(r"GPS OPERATIONAL ADVISORY\s+(\d{3})\.OA1")
_DATE = re.compile(r"SUBJ:\s*GPS STATUS\s+(\d{2} [A-Z]{3} \d{4})")
_LINE = re.compile(r"^(\d{7})\s+(\d{6}Z [A-Z]{3} \d{4})\s+(?:(\d{1,2})\s+)?([A-Z]+)\b")
_SVN = re.compile(r"^\d{1,3}$")
_PRN = re.compile(r"^\d{1,2}$")


def _iso(at):
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def _when(day, clock):
    """'03 DEC 2026' and '1600' in UTC, or None where the NANU gives none (UFN, N/A, CANCELLED)."""
    if not re.fullmatch(r"\d{2} [A-Z]{3} \d{4}", day or "") or not re.fullmatch(r"\d{4}", clock or ""):
        return None
    return _iso(datetime.strptime(f"{day} {clock}", "%d %b %Y %H%M"))


def _dtg(text):
    """A message date-time group, '251657Z NOV 2026', in UTC."""
    return _iso(datetime.strptime(text.title(), "%d%H%MZ %b %Y"))


def parse_advisory(raw):
    """{number, date, nanus: [{number, prn, type}]} from the advisory's sections 2A (forecasts) and 2B (advisories).
    A changed heading, an unknown NANU type or a line in 2A or 2B that cannot be read refuses the file."""
    text = raw.decode(errors="replace")
    head, date = _HEAD.search(text), _DATE.search(text)
    if not head or not date:
        raise ValueError("not a GPS operational advisory")
    lines = text.splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.strip().startswith("A. FORECASTS:"))
        end = next(i for i, line in enumerate(lines) if line.strip().startswith("C. GENERAL:"))
    except StopIteration:
        raise ValueError("advisory sections 2A to 2C not found") from None
    nanus = []
    for line in lines[start + 1:end]:
        words = line.strip()
        if not words or words.startswith(("NANU ", "B. ADVISORIES:")):
            continue
        got = _LINE.match(words)
        if not got:
            raise ValueError(f"unreadable advisory line {words!r}")
        number, _, prn, kind = got.groups()
        if kind not in settings.NANU_TYPES:
            raise ValueError(f"unknown NANU type {kind!r}")
        if not prn:
            if settings.NANU_TYPES[kind]:   # an outage that names no satellite must not be dropped silently
                raise ValueError(f"advisory line for NANU {number} ({kind}) names no PRN")
            continue   # a general notice states nothing about a satellite
        nanus.append({"number": number, "prn": f"{int(prn):02d}", "type": kind})
    return {"number": head.group(1), "date": _iso(datetime.strptime(date.group(1).title(), "%d %b %Y"))[:10],
            "nanus": nanus}


def _field(text, label):
    got = re.search(rf"^\s*(?:\d\.\s+)?{re.escape(label)}:\s*(.*?)\s*$", text, re.M)
    return got.group(1) if got else ""


def parse_nanu(raw, number=None):
    """One NANU text file's fields. A file that is not the NANU asked for, or a dated type without its start, is
    refused. svn is ours ('G067'), from the NANU's own SVN; None for a NANU that names no satellite (GENERAL)."""
    text = raw.decode(errors="replace")
    got = re.search(r"NOTICE ADVISORY TO NAVSTAR USERS \(NANU\)\s+(\d{7})", text)
    if not got or (number is not None and got.group(1) != str(number)):
        raise ValueError(f"the file read for NANU {number} is not that notice")
    kind = re.search(r"NANU TYPE:\s*([A-Z]+)", text)
    if not kind or kind.group(1) not in settings.NANU_TYPES:
        raise ValueError(f"NANU {got.group(1)}: unknown or missing type")
    kind = kind.group(1)
    svn, prn = _field(text, "SVN"), _field(text, "PRN")
    reference = _field(text, "REFERENCE NANU")
    out = {"number": got.group(1), "type": kind, "subject": _field(text, "SUBJ"),
           "dtg": _dtg(_field(text, "NANU DTG")) if _field(text, "NANU DTG") else None,
           "reference": reference if re.fullmatch(r"\d{7}", reference) else None,
           "svn": f"G{int(svn):03d}" if _SVN.match(svn) else None,
           "prn": f"{int(prn):02d}" if _PRN.match(prn) else None,
           "sha256": hashlib.sha256(raw).hexdigest()}
    if kind == "DECOM":
        out["start"] = _when(_field(text, "UNUSABLE START CALENDAR DATE"), _field(text, "UNUSABLE START TIME ZULU"))
        out["decom"] = _when(_field(text, "DECOMMISSIONING START CALENDAR DATE"),
                             _field(text, "DECOMMISSIONING START TIME ZULU"))
    else:
        out["start"] = _when(_field(text, "START CALENDAR DATE"), _field(text, "START TIME ZULU"))
        out["decom"] = None
    out["stop"] = _when(_field(text, "STOP CALENDAR DATE"), _field(text, "STOP TIME ZULU"))
    if settings.NANU_TYPES[kind] and (out["svn"] is None or out["start"] is None):
        raise ValueError(f"NANU {out['number']} ({kind}) gives no satellite or no start")
    return out


def stale(advisory, read_at):
    """True when the advisory is dated more than NANU_STALE_DAYS calendar days before the time read."""
    return (datetime.fromisoformat(read_at[:10]) - datetime.fromisoformat(advisory["date"])).days \
        > settings.NANU_STALE_DAYS


def _says(notice, now):
    """(value, valid_from) this NANU states about now, or None."""
    rule, start, stop = settings.NANU_TYPES[notice["type"]], notice["start"], notice["stop"]
    if rule is None or rule == "cancel" or start > now:
        return None
    if rule == "decom":
        return ("retired", notice["decom"]) if notice["decom"] and notice["decom"] <= now else ("not usable", start)
    if rule == "usable":
        return "in service", start
    if stop is None or now < stop:
        return "not usable", start
    # the window has ended: a report of what happened closes it; a forecast is not a report, so it says nothing
    return ("in service", stop) if rule == "closed" else None


def statuses(advisory, notices, current, now):
    """[{svn, value, valid_from, notice fields}] for the satellites the NANUs in force speak about now.

    In force: the advisory's 2A and 2B NANUs (notices {number: parsed file}), and current (the newest NANU) when it was
    issued on or after the advisory's day (the advisory is issued once a day). A NANU another one in force references
    is superseded; FCSTCANC drops its reference and says nothing. Per satellite, the highest-numbered NANU that says
    something about now decides."""
    force = []
    for line in advisory["nanus"]:
        notice = notices[line["number"]]
        if (notice["prn"], notice["type"]) != (line["prn"], line["type"]):
            raise ValueError(f"NANU {line['number']}: the advisory says PRN {line['prn']} {line['type']}, "
                             f"the file PRN {notice['prn']} {notice['type']}")
        force.append(notice)
    if current and current["svn"] and current["dtg"] and current["dtg"][:10] >= advisory["date"] \
            and current["number"] not in {notice["number"] for notice in force}:
        force.append(current)
    referenced = {notice["reference"] for notice in force if notice["reference"]}
    best = {}
    for notice in force:
        if notice["number"] in referenced or not notice["svn"]:
            continue
        said = _says(notice, now)
        if said and notice["number"] > best.get(notice["svn"], {}).get("number", ""):
            best[notice["svn"]] = {**notice, "value": said[0], "valid_from": said[1]}
    return [best[svn] for svn in sorted(best)]


def page(number):
    return settings.NANU_TEXT_URL.format(year=number[:4], number=number)


def evidence(row, advisory, read_at):
    subject = row["subject"].replace(";", ",")
    return (f"navcen.uscg.gov GPS operational advisory OA {advisory['number']} of {advisory['date']} "
            f"({settings.NANU_ADVISORY_URL}): svn={row['svn']}; prn={row['prn']}; nanu={row['number']}; "
            f"nanu_type={row['type']}; nanu_subject={subject}; nanu_start={row['start']}; "
            f"nanu_stop={row['stop'] or 'none'}; nanu_page={page(row['number'])}; read_at={read_at}")


def card_notice(evidence_text):
    """The card's operator notice from a decision's evidence written by evidence(), or None for any other source."""
    text = evidence_text or ""
    if not text.startswith("navcen.uscg.gov GPS operational advisory"):
        return None
    fields = dict(part.split("=", 1) for part in text.split("): ", 1)[1].split("; ") if "=" in part)
    words = re.sub(r"\s*JDAY.*$", "", re.sub(r"^SVN\d+\s*\(PRN\d+\)\s*", "", fields.get("nanu_subject", ""))).strip()
    stop = fields.get("nanu_stop", "")
    return {"number": f"NANU {fields.get('nanu', '')}", "type": fields.get("nanu_type", ""),
            "detail": " · ".join(part for part in (fields.get("nanu_type", ""), words.capitalize()) if part),
            "start": fields.get("nanu_start", ""), "end": "" if stop == "none" else stop,
            "address": fields.get("nanu_page", "")}

