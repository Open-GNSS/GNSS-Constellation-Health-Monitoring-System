"""Fetch archived sources and keep a raw copy of whatever changed.

    python scripts/archive_sources.py --archive FOLDER                    # every group
    python scripts/archive_sources.py --archive FOLDER --group documents  # one group

Writes only when a source's content or availability changed. Tries every
source even if one fails, then exits with an error so the failure is noticed.
Every run, whatever happens, adds one line to the archive's run log, runs/archive.csv.
Waits between two requests to the same site, as long as MIN_GAP_BETWEEN_DOWNLOADS
in evidence/settings.py says, and does not ask a gated site (RUN_GATED_SITES: CelesTrak) that an earlier run asked
less than that gap ago; when the gap ends within RUN_EARLY_WAIT it waits, then asks. A site that refused us, or did not answer, is left
alone until its back-off has passed (limits.csv in the archive): that is shown,
but is not a new failure.
"""
import argparse
import datetime
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evidence.archive import (FetchFailed, ONE_MISS_WORDS, SKIPPED_WORDS, asked_lately, log_run, min_gap, note_answer, one_miss_allowed, pacer,
                              read_limits, record, site, thin, waiting_until, write_limits)
from evidence import recent_launches, x_reader
from evidence.settings import ARCHIVE_THIN_GROUPS, RUN_EARLY_WAIT, RUN_GATED_SITES
from evidence.sources import ARCHIVED_SOURCES, PROVISIONAL_GROUPS, archived_addresses

RUN_LOG = "archive"  # runs/archive.csv in the archive folder


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--archive", required=True, help="folder holding objects/ and versions.csv")
    parser.add_argument("--group", choices=sorted(ARCHIVED_SOURCES), help="fetch only this group (default: all)")
    args = parser.parse_args()

    started, changed, thinned, failures, graded_failures, waiting, gated = utc_now(), [], [], 0, 0, 0, 0
    allowed = None   # the orbital run's one CelesTrak miss allowed (ORBITAL_ONE_MISS_WITHIN): when its last good copy was asked
    asked_gated = set()   # the rate-limited sites this run really asked (read back by the gate and orbit-ages)
    addresses = archived_addresses(args.group)
    result = "stopped early"  # replaced below unless something unexpected ends the run
    paced_fetch, limits = pacer(), read_limits(args.archive)
    readers = {**{address: x_reader.fetch for address in ARCHIVED_SOURCES["x"]},   # read through the X reader, not fetched from x.com
               **{address: recent_launches.fetch for address in ARCHIVED_SOURCES["launches"]}}   # Space-Track needs a login
    if args.group:
        # A named group is either all graded or all provisional, so one flag covers every address in it.
        provisional_addresses, graded_group = set(), args.group not in PROVISIONAL_GROUPS
    else:
        # An "all" run can hold both: classify each address against the provisional news and social groups.
        provisional_addresses = {address for name in PROVISIONAL_GROUPS for address in ARCHIVED_SOURCES[name]}
        graded_group = None
    try:
        if not addresses:
            print(f"The group '{args.group}' has no sources yet. Nothing to fetch.")
        for address in addresses:
            now = datetime.datetime.now(datetime.timezone.utc)
            until = waiting_until(limits, address, now)
            if until:  # it refused us lately: not a new failure, and not asked again yet
                waiting += 1
                print(f"waiting    {address} (refused lately; asked again after {until:%Y-%m-%d %H:%M} UTC)")
                continue
            jobs = {"archive all", *(f"archive {name}" for name, group in ARCHIVED_SOURCES.items() if address in group)}
            last = asked_lately(args.archive, address, jobs, now)
            early = last + min_gap(address) - now if last else None
            if last and early <= RUN_EARLY_WAIT:
                print(f"waiting    {address} ({early.total_seconds():.0f} s before its minimum gap has passed)")
                time.sleep(early.total_seconds() + 1)   # + 1: the run log keeps whole seconds
                now = datetime.datetime.now(datetime.timezone.utc)
                started = utc_now()   # the next run measures its gap from here, when this one asks
                last = asked_lately(args.archive, address, jobs, now)
            if last:  # a run asked this site lately (CelesTrak: one download per 2 hours): not a failure, not asked now
                gated += 1
                print(f"skipped    {address} (asked at {last:%Y-%m-%d %H:%M} UTC, less than its minimum gap ago)")
                continue
            graded = graded_group if graded_group is not None else address not in provisional_addresses
            if site(address) in RUN_GATED_SITES:
                asked_gated.add(site(address))
            try:
                reply = readers[address](address) if address in readers else paced_fetch(address)
            except FetchFailed as error:
                note_answer(limits, address, "no answer", now)
                failures += 1
                graded_failures += graded
                print(f"FAILED     {error}")
                if args.group == "orbital" and len(addresses) == 1:   # read before this run's own line is logged
                    allowed = one_miss_allowed(args.archive, address, jobs, now)
                continue
            note_answer(limits, address, reply[0], now)
            try:
                row = record(args.archive, address, utc_now(), *reply)
            except FetchFailed as error:
                failures += 1
                graded_failures += graded
                print(f"FAILED     {error}")
                continue
            print(f"{'changed  ' if row else 'unchanged'}  {address}")
            if row:
                changed.append(address)
        now = datetime.datetime.now(datetime.timezone.utc)
        try:
            thinned = thin(args.archive, [address for group in ARCHIVE_THIN_GROUPS if args.group in (None, group)
                                          for address in archived_addresses(group)], now)
        except Exception as error:  # thinning must not fail a run
            print(f"WARNING    thinning failed: {error}")
        for row in thinned:
            print(f"thinned    {row['sha256']}  {row['address']}")
        result = f"failed: {failures} of {len(addresses)} sources" if failures else "ok"
        result += f"; {waiting} waiting out a refusal" if waiting else ""
        result += f"; {gated} {SKIPPED_WORDS}" if gated else ""
        if waiting or gated:   # only then is it unclear which rate-limited sites it asked (the gate and orbit-ages read this)
            result += f"; asked: {', '.join(sorted(asked_gated)) or 'none'}"
        if allowed:   # still "failed" in the run log; the run itself ends well, and archive.yml pings a log event
            result += f"; {ONE_MISS_WORDS} {allowed:%H:%M} UTC"
            print(f"::warning::CelesTrak missed once. {ONE_MISS_WORDS} {allowed:%Y-%m-%d %H:%M} UTC; "
                  "a second miss in a row fails the run")
    finally:
        write_limits(args.archive, limits)
        log_run(args.archive, RUN_LOG, f"archive {args.group or 'all'}", started, utc_now(), result,
                " ".join(changed + ([f"thinned {len(thinned)} old {'copy' if len(thinned) == 1 else 'copies'}"]
                                    if thinned else [])) or "nothing")
    attempted = len(addresses) - waiting - gated
    if failures and (graded_failures or (attempted and failures == attempted)) and not allowed:
        sys.exit(f"{failures} of {len(addresses)} sources could not be fetched.")


if __name__ == "__main__":
    main()
