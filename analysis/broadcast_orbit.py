"""Where a navigation satellite is, from the orbit it broadcasts (a RINEX 3 navigation file).

Every navigation satellite broadcasts its own orbit as a set of numbers (its ephemeris),
good to metres, so receivers can work out position. GPS, Galileo, BeiDou, QZSS and NavIC
use one formula (IS-GPS-200, table 20-IV) with their own constants; BeiDou's geostationary
satellites add one rotation (BeiDou ICD, section 5.2.4.12). GLONASS broadcasts a position and
velocity instead; its positions at the record times are read here, but there is still no
integrator between them.

Nothing here downloads or reads the clock. Positions are Earth-fixed, in km.
"""
import math
from datetime import datetime, timedelta, timezone

# System letter -> (gravitational constant m^3/s^2, Earth's rotation rad/s, from each system's interface document.
NOT_IN_FILE = "not in the day's broadcast file"   # the daily check's note on a satellite its file holds no message from
SYSTEMS = {
    "G": (3.986005e14, 7.2921151467e-5),     # GPS
    "J": (3.986005e14, 7.2921151467e-5),     # QZSS, as GPS
    "I": (3.986005e14, 7.2921151467e-5),     # NavIC, as GPS
    "E": (3.986004418e14, 7.2921151467e-5),  # Galileo
    "C": (3.986004418e14, 7.292115e-5),      # BeiDou (CGCS2000)
}
BEIDOU_GEO = {f"C{n:02d}" for n in [*range(1, 6), *range(59, 64)]}   # signal IDs of BeiDou's geostationary satellites
BEIDOU_BEHIND_GPS = 14       # seconds: BeiDou time started 14 s after GPS time and has no leap seconds
GEO_TILT = math.radians(-5)  # the BeiDou geostationary rotation
FIT = 4 * 3600               # seconds either side of a record's reference time it is used for
# A satellite unheard for this long, while its constellation is heard, is silent. Over 9 to 24 Dec 2026 the longest a
# working satellite went unheard in BKG's two files together was 14.5 hours (R30; NavIC's I10 14.0).
HEARD_WITHIN = timedelta(hours=24)
# Only a file that heard the constellation at least this often through those 24 hours can say a satellite is silent.
COVERED_EVERY = timedelta(hours=4)
# How long before its clock reference time a message is first sent; the others are sent at it or minutes after.
SENT_BEFORE = {"G": timedelta(hours=2), "J": timedelta(hours=1), "R": timedelta(minutes=15)}


def _number(field):
    field = field.strip().replace("D", "E")
    return float(field) if field else 0.0


def read_navigation(text):
    """{signal ID: [record, ...]} for the systems in SYSTEMS, from a RINEX 3 navigation file's text.

    A record is a dict: "toc" (a naive datetime in the satellite's own time), the 3 clock terms,
    and the broadcast orbit values by name. Records of other systems (GLONASS, SBAS) are skipped.
    """
    lines = text.splitlines()
    body = lines[next(i for i, line in enumerate(lines) if "END OF HEADER" in line) + 1:]
    starts = [i for i, line in enumerate(body) if line[:1].strip()]
    records = {}
    for start, end in zip(starts, [*starts[1:], len(body)]):
        first = body[start]
        if first[0] not in SYSTEMS:
            continue
        values = [_number(first[c:c + 19]) for c in (23, 42, 61)]
        for line in body[start + 1:end]:
            values += [_number(line[c:c + 19]) for c in (4, 23, 42, 61)]
        year, month, day, hour, minute, second = (int(x) for x in first[4:23].split())
        record = dict(zip(_NAMES, values), toc=datetime(year, month, day, hour, minute, second), id=first[:3])
        records.setdefault(first[:3], []).append(record)
    return records


def read_glonass(text):
    """{signal ID: {utc (aware datetime): (x, y, z) km}} from a RINEX 3 navigation file's text.

    A GLONASS record's first line carries the epoch in UTC; the next three lines carry its
    X, Y and Z position in km in columns 4:23. Several records can share an epoch: one is kept.
    """
    lines = text.splitlines()
    body = lines[next(i for i, line in enumerate(lines) if "END OF HEADER" in line) + 1:]
    starts = [i for i, line in enumerate(body) if line[:1].strip()]
    positions = {}
    for start, end in zip(starts, [*starts[1:], len(body)]):
        first = body[start]
        if first[:1] != "R":
            continue
        signal_id = first[:3]
        year, month, day, hour, minute, second = (int(x) for x in first[4:23].split())
        utc = datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
        xyz = [body[start + 1 + line][4:23] for line in range(3)]
        positions.setdefault(signal_id, {})[utc] = tuple(_number(field) for field in xyz)
    return positions


_NAMES = ["af0", "af1", "af2",
          "iode", "crs", "delta_n", "m0",
          "cuc", "e", "cus", "sqrt_a",
          "toe", "cic", "omega0", "cis",
          "i0", "crc", "omega", "omega_dot",
          "idot", "codes", "week", "l2p",
          "accuracy", "health", "tgd", "iodc",
          "sent", "fit"]


def toc(first):
    """The satellite's own time (a naive datetime) from a record's first line."""
    year, month, day, hour, minute, second = (int(x) for x in first[4:23].split())
    return datetime(year, month, day, hour, minute, second)


def known(field):
    """A field's number, or None when it is blank (RINEX's "not known")."""
    return _number(field) if field.strip() else None


def _records_from_lines(lines):
    """Raw records for every system from the navigation body, including GLONASS."""
    body = lines[next(i for i, line in enumerate(lines) if "END OF HEADER" in line) + 1:]
    starts = [i for i, line in enumerate(body) if line[:1].strip()]
    records = {}
    for start, end in zip(starts, [*starts[1:], len(body)]):
        first = body[start]
        if first[0] not in "GECJIR":
            continue
        signal_id = first[:3]
        at = toc(first)
        if first[0] == "R":
            health = known(body[start + 1][61:80])
            records.setdefault(signal_id, []).append(
                {"toc": at, "health": None if health is None else int(health), "accuracy": None, "iode": None,
                 "extra": body[start + 4] if end - start > 4 else ""})
            continue
        fields = [first[c:c + 19] for c in (23, 42, 61)]
        for line in body[start + 1:end]:
            fields += [line[c:c + 19] for c in (4, 23, 42, 61)]
        record = {name: known(field) for name, field in zip(_NAMES, fields)}
        health, accuracy, iode = record.get("health"), record.get("accuracy"), record.get("iode")
        records.setdefault(signal_id, []).append(
            {"toc": at, "health": None if health is None else int(health),
             # Galileo sends -1 for "no accuracy prediction available"
             "accuracy": accuracy if accuracy is not None and accuracy >= 0 else None,
             "iode": None if iode is None else int(iode)})
    return records


def read_status(text):
    """{signal ID: {"health", "accuracy_m", "iod", "newest"}} from a RINEX 3 navigation file's text.

    G, E, C, J and I use the fields read_navigation already reads; GLONASS records carry only a health
    value. Newest means the record with the latest toc (the satellite's own time); where several records
    share that toc, the largest health wins.
    """
    lines = text.splitlines()
    out = {}
    for signal_id, records in _records_from_lines(lines).items():
        newest = max(records, key=lambda record: record["toc"])
        tied = [record for record in records if record["toc"] == newest["toc"]]
        chosen = max(tied, key=lambda record: -1 if record["health"] is None else record["health"])
        out[signal_id] = {"health": chosen["health"], "accuracy_m": chosen["accuracy"],
                          "iod": chosen["iode"], "newest": chosen["toc"]}
    return out


def glonass_word(value, extra=""):
    """(health, clear) of one GLONASS record: health 1 when the satellite says "do not use me", else 0.

    Of the 3-bit word Bn only the top bit says so (GLONASS ICD, section 4.4). Receivers write that word into RINEX
    three ways: whole (0 to 7), its top bit alone, or 1 for any bit set. So 4 or more is the top bit; 0, 2 and 3 are
    not; and a 1 is the top bit only where the satellite's second health bit agrees: l(3), bit 2 of the health flags
    on the record's fifth line (RINEX 3.05, table A10). A 1 without that is not clear."""
    if value != 1:
        return int(value >= 4), True
    flags = known(extra[61:80]) if extra else None
    return 1, bool(flags and int(flags) & 4)


def read_messages(text):
    """{signal ID: {toc: {"health", "word", "accuracy_m", "iod", "clear"}}}: every navigation message in a RINEX 3
    file, one per clock reference time (toc, in the satellite's own time). Where several stations' records share one, a
    clear health word beats one that is not (glonass_word), then the largest wins, as in read_status. "word" is the
    health as the file writes it."""
    lines = text.splitlines()
    out = {}
    for signal_id, records in _records_from_lines(lines).items():
        for record in records:
            if record["health"] is None:
                continue
            health, clear = glonass_word(record["health"], record["extra"]) if signal_id[0] == "R" \
                else (record["health"], True)
            messages = out.setdefault(signal_id, {})
            held = messages.get(record["toc"])
            if held is None or (clear, health) > (held["clear"], held["health"]):
                messages[record["toc"]] = {"health": health, "word": record["health"],
                                           "accuracy_m": record["accuracy"], "iod": record["iode"], "clear": clear}
    return out


def says(signal_id, health):
    """What a health word says, so two can be compared: 0 usable, 1 not, or in part. QZSS sends 1 or 16 when healthy (which
    of two signals it sends) and sets 32 when unhealthy (ui/orbit_age.py words the same bits)."""
    if signal_id[0] == "J":
        return 2 if health & 32 else int(health not in (0, 1, 16))
    return int(bool(health))


def newest_health(files, now, whole=()):
    """({signal ID: {"health", "word", "accuracy_m", "iod", "newest", "file"}}, judged) from several files of the same
    broadcast messages: {file name: read_messages()}.

    A satellite's own newest message decides, whichever file carries it. Its file's date never does, so an old record
    in a new file stays old. Two rules keep one odd message from changing a satellite's health:
    - the message before it must say the same (usable or not), so a change shows from its second message on;
    - it must be from the 24 hours before its constellation's newest message (HEARD_WITHIN).
    A satellite that was heard, but with no two clear messages in a row that agree, has health None: we heard it, and it
    has not told us its health.
    A message dated after `now` (naive UTC) is a wrong date, and is left out: it would make every other look old.
    judged holds the constellation letters in which a satellite missing from the answer really was not heard: those the
    `whole` files (every station's messages) heard at least every COVERED_EVERY through the 24 hours to `now`. In the
    others a missing satellite only means that a file is thin, late or stopped."""
    found, ends, whole_ends, whole_heard = {}, {}, {}, {}   # ends: {constellation letter: its newest reference time}
    for name, satellites in files.items():
        for signal_id, messages in satellites.items():
            letter, held = signal_id[0], found.setdefault(signal_id, {})
            for at, message in messages.items():
                if broadcast_at(at, signal_id, 0) > now + timedelta(seconds=18):   # the leap seconds left out here
                    continue
                ends[letter] = max(ends.get(letter, at), at)
                if name in whole:
                    whole_ends[letter] = max(whole_ends.get(letter, at), at)
                    if now - HEARD_WITHIN < at < now:
                        whole_heard.setdefault(letter, {now - HEARD_WITHIN, now}).add(at)
                if at not in held or (message["clear"], message["health"]) > (held[at]["clear"], held[at]["health"]):
                    held[at] = {**message, "file": name}
    out = {}
    for signal_id, messages in found.items():
        # Late or silent is told by the constellation, never by the clock, and by a whole file's own newest message
        # where there is one: the real-time copy may be hours ahead of it.
        end = whole_ends.get(signal_id[0]) or ends.get(signal_id[0])
        recent = sorted((at for at in messages if at > end - HEARD_WITHIN), reverse=True)
        clear = [at for at in recent if messages[at]["clear"]]
        if recent:   # heard, whatever its messages say
            out[signal_id] = {**dict.fromkeys(("health", "word", "accuracy_m", "iod", "file")), "newest": recent[0]}
        for at, before in zip(clear, clear[1:]):
            if says(signal_id, messages[at]["health"]) == says(signal_id, messages[before]["health"]):
                out[signal_id] = {key: messages[at][key] for key in ("health", "word", "accuracy_m", "iod", "file")}
                out[signal_id]["newest"] = at
                break
    judged = [letter for letter, times in sorted(whole_heard.items())
              if all(b - a <= COVERED_EVERY for a, b in zip(sorted(times), sorted(times)[1:]))]
    return out, judged


def day_health(files, day):
    """What one UTC day's messages say of each satellite, from several files of the same messages (read_messages()):

    - "heard": every signal ID with a message of that day.
    - "unhealthy": {signal ID: [first, last]}, the times "HH:MM" between which two messages in a row or more said do not
      use, however the day ended. One odd message changes nothing, as in newest_health. A QZSS satellite with some
      of its signals off is not unhealthy. A day is cut on the satellite's own clock, so two messages either side of
      midnight are not a pair: an outage that short counts on neither day.
    - "unclear": heard, but no two clear messages in a row agree, so the day says nothing about its health.
    - "gaps": the constellation letters not heard for more than COVERED_EVERY at some point of the day: a satellite
      missing from those was not necessarily silent."""
    held = {}
    for satellites in files:
        for signal_id, messages in satellites.items():
            for at, message in messages.items():
                if at.date() != day:
                    continue
                before = held.setdefault(signal_id, {}).get(at)
                if before is None or (message["clear"], message["health"]) > (before["clear"], before["health"]):
                    held[signal_id][at] = message
    unhealthy, unclear, letters = {}, [], {}
    for signal_id, messages in sorted(held.items()):
        letters.setdefault(signal_id[0], set()).update(messages)
        bad = 2 if signal_id[0] == "J" else 1
        said = [(at, says(signal_id, message["health"])) for at, message in sorted(messages.items()) if message["clear"]]
        agreed = [(a, b, says) for (a, says), (b, after) in zip(said, said[1:]) if says == after]
        out = [(a, b) for a, b, says in agreed if says == bad]
        if out:
            unhealthy[signal_id] = [f"{out[0][0]:%H:%M}", f"{out[-1][1]:%H:%M}"]
        elif not agreed:
            unclear.append(signal_id)
    start = datetime.combine(day, datetime.min.time())
    gaps = [letter for letter, times in sorted(letters.items())
            for times in [sorted({start, start + timedelta(days=1), *times})]
            if any(b - a > COVERED_EVERY for a, b in zip(times, times[1:]))]
    return {"heard": sorted(held), "unhealthy": unhealthy, "unclear": unclear, "gaps": gaps}


def time_corrections(text):
    """{code: a0 in seconds} from the header's TIME SYSTEM CORR lines."""
    out = {}
    for line in text.splitlines():
        if "TIME SYSTEM CORR" in line:
            out[line[:4].strip()] = _number(line[5:22])
    return out


def system_time(utc, signal_id, leap_seconds):
    """The satellite system's own clock reading at `utc` (naive datetimes)."""
    ahead = leap_seconds - (BEIDOU_BEHIND_GPS if signal_id[0] == "C" else 0)
    return utc + timedelta(seconds=ahead)


def broadcast_at(toc, signal_id, leap_seconds):
    """The earliest UTC time (naive) a message with this clock reference time was sent: what we can date it by without
    calling it newer than it is."""
    utc = toc if signal_id[0] == "R" else toc - (system_time(toc, signal_id, leap_seconds) - toc)
    return utc - SENT_BEFORE.get(signal_id[0], timedelta(0))


def seconds_from_toe(record, when):
    """Seconds from the record's reference time (toe) to `when`, both in the satellite's own time."""
    sunday = (record["toc"] - timedelta(days=(record["toc"].weekday() + 1) % 7)).replace(hour=0, minute=0, second=0)
    toe = sunday + timedelta(seconds=record["toe"])
    if (toe - record["toc"]).total_seconds() > 302400:      # the week rolled over between toe and toc
        toe -= timedelta(weeks=1)
    elif (record["toc"] - toe).total_seconds() > 302400:
        toe += timedelta(weeks=1)
    return (when - toe).total_seconds()


def nearest(records, when):
    """The record whose reference time is closest to `when` (the satellite's own time)."""
    return min(records, key=lambda record: abs(seconds_from_toe(record, when)))


def position(record, when):
    """Earth-fixed (x, y, z) in km at `when`, a naive datetime in the satellite's own time."""
    gm, spin = SYSTEMS[record["id"][0]]
    tk = seconds_from_toe(record, when)
    a = record["sqrt_a"] ** 2
    mean_anomaly = record["m0"] + (math.sqrt(gm / a ** 3) + record["delta_n"]) * tk
    eccentric = mean_anomaly
    for _ in range(12):                                     # Kepler's equation; e is below 0.01 here
        eccentric = mean_anomaly + record["e"] * math.sin(eccentric)
    e = record["e"]
    true_anomaly = math.atan2(math.sqrt(1 - e * e) * math.sin(eccentric), math.cos(eccentric) - e)
    phi = true_anomaly + record["omega"]
    sin2, cos2 = math.sin(2 * phi), math.cos(2 * phi)
    u = phi + record["cus"] * sin2 + record["cuc"] * cos2
    r = a * (1 - e * math.cos(eccentric)) + record["crs"] * sin2 + record["crc"] * cos2
    incl = record["i0"] + record["idot"] * tk + record["cis"] * sin2 + record["cic"] * cos2
    x_plane, y_plane = r * math.cos(u), r * math.sin(u)

    geo = record["id"] in BEIDOU_GEO
    node = record["omega0"] + (record["omega_dot"] - (0 if geo else spin)) * tk - spin * record["toe"]
    x = x_plane * math.cos(node) - y_plane * math.cos(incl) * math.sin(node)
    y = x_plane * math.sin(node) + y_plane * math.cos(incl) * math.cos(node)
    z = y_plane * math.sin(incl)
    if geo:                                                 # tilt by -5 degrees about x, then turn with the Earth
        y, z = math.cos(GEO_TILT) * y + math.sin(GEO_TILT) * z, -math.sin(GEO_TILT) * y + math.cos(GEO_TILT) * z
        turn = spin * tk
        x, y = math.cos(turn) * x + math.sin(turn) * y, -math.sin(turn) * x + math.cos(turn) * y
    return x / 1000, y / 1000, z / 1000
