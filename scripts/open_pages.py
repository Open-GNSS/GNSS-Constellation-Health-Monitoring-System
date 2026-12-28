#!/usr/bin/env python3
"""Open every page of a running dashboard as a browser does, and fail if one shows an error.

    python scripts/open_pages.py /run/opengnss-dashboard-a/app.sock        every page, over the copy's socket
    python scripts/open_pages.py http://127.0.0.1:8501 --home-only
    python scripts/open_pages.py <new copy> --beside <the copy visitors are on>

It ends with 1 when a page fails, and with 3, "not ready", when none fails but
- one is not drawn in time: the server is busy, which says nothing against the version; the pages after it are left; or,
- with --beside, Home has no score for a constellation that the other copy scores: a file it needs could not be read just
  then, and visitors would lose what they can see.
The server's updater (server/update.sh) runs it on a new copy before any visitor is sent there. What the pages share is
then already worked out in that copy, so the first visitor does not wait for it. The pages are those the dashboard
itself lists when it opens; the Overview, where choosing a constellation leads, is opened for each of them.
What it prints is read by server/compare_copies.py, of a later version too: "OK: <page> <seconds> s" for a page, and
"SCORE: <score>, <x> of <y> healthy, <constellation>" for each card of Home that has a score.
"""
import argparse
import asyncio
import re
import socket
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

from streamlit.proto.BackMsg_pb2 import BackMsg
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from tornado.httpclient import HTTPRequest
from tornado.netutil import Resolver
from tornado.websocket import websocket_connect

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from evidence.registry_tables import dashboard_systems  # noqa: E402


NOT_READY = 3   # the exit code; 1 is a page that failed, 2 is argparse's own
_NAME = re.compile(r'class="sys-id"><b>(?:<[^>]*>)*([^<]+)')
_SCORE = re.compile(r'aria-label="Score (\d[\d.]*)(?:[^"]*?(\d+ of \d+) satellites healthy)?')


def connection(address):
    """(websocket address, resolver) for a socket file or an http address."""
    if not address.startswith("/"):
        return address.replace("http", "ws", 1).rstrip("/"), None

    class SocketFile(Resolver):
        def initialize(self):
            pass

        async def resolve(self, host, port, family=socket.AF_UNSPEC):
            return [(socket.AF_UNIX, address)]

    return "ws://dashboard", SocketFile()


async def open_page(link, name):
    """Ask for one page ("" is Home) and read until it is drawn: (the errors it shows, the names of all the pages, the
    constellations with a score on a card of theirs: {name: "84, 27 of 31 healthy"})."""
    ask = BackMsg()
    ask.rerun_script.page_name, _, ask.rerun_script.query_string = name.partition("?")
    await link.write_message(ask.SerializeToString(), binary=True)
    errors, pages, scored = [], [], {}
    while (message := await link.read_message()) is not None:
        reply = ForwardMsg.FromString(message)
        kind = reply.WhichOneof("type")
        if kind == "navigation":
            pages = [page.url_pathname for page in reply.navigation.app_pages if not page.is_default]
        elif kind == "page_not_found":
            errors.append("the dashboard has no such page")
        elif kind == "delta" and reply.delta.new_element.WhichOneof("type") == "exception":
            shown = reply.delta.new_element.exception
            errors.append(f"{shown.type}: {shown.message}")
        elif kind == "delta" and (score := _SCORE.search(card := reply.delta.new_element.html.body)):
            scored.update({name: f"{score[1]}, {score[2]} healthy" for name in _NAME.findall(card)})
        elif kind == "script_finished" and reply.script_finished != ForwardMsg.FINISHED_EARLY_FOR_RERUN:
            if reply.script_finished != ForwardMsg.FINISHED_SUCCESSFULLY:
                errors.append("the page did not run to its end")
            return errors, pages, scored
    return errors + ["the connection closed before the page was drawn"], pages, scored


async def visit(address, name, page_timeout):
    """open_page on a connection of its own, as a new visitor would. TimeoutError if it is not drawn in time."""
    url, resolver = connection(address)
    try:
        async with asyncio.timeout(page_timeout):
            link = await websocket_connect(   # its own limits are 20 s; the page's is the only one here
                HTTPRequest(url + "/_stcore/stream", connect_timeout=2 * page_timeout, request_timeout=2 * page_timeout),
                resolver=resolver, max_message_size=100 * 2**20)
            try:
                return await open_page(link, name)
            finally:
                link.close()
    except TimeoutError:
        raise
    except Exception as error:   # nothing answers, or what answers is not the dashboard
        return [f"no answer: {error}"], [], {}


async def lost_scores(address, beside, page_timeout):
    """The constellations Home scores at `beside` and not at `address`: none if nothing answers at `beside`."""
    async def scored(where):
        try:
            return set((await visit(where, "", page_timeout))[2])
        except TimeoutError:
            return set()

    return sorted(await scored(beside) - await scored(address))


async def open_all(address, page_timeout, home_only=False):
    """How many pages failed; None if none did, but one was not drawn in time."""
    names, failed = [""], 0
    for name in names:   # Home's reply adds the others
        started = time.monotonic()
        try:
            errors, pages, scored = await visit(address, name, page_timeout)
        except TimeoutError:
            print(f"TOO SLOW: {name or 'home'} was not drawn within {page_timeout} s", flush=True)
            return failed or None
        if not name and not pages and not errors:
            errors.append("the dashboard listed no other pages")
        if not name and not home_only:
            names += pages
            if "overview" in pages:
                names += ["overview?" + urlencode({"c": row["page_name"]}) for row in dashboard_systems()]
        failed += bool(errors)
        print(f"{'ERROR' if errors else 'OK'}: {name or 'home'} {time.monotonic() - started:.1f} s"
              + "".join(f"\n  - {error}" for error in errors)
              + "".join(f"\nSCORE: {score}, {constellation}" for constellation, score in scored.items() if not name), flush=True)
    return failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("address")
    parser.add_argument("--page-timeout", type=int, default=1800,
                        help="seconds allowed for one page (default: 1800; nobody waits for a page opened here)")
    parser.add_argument("--home-only", action="store_true")
    parser.add_argument("--beside", metavar="ADDRESS", help="the copy visitors are on: fail with 3 if Home lost a score it has")
    asked = parser.parse_args()
    failed = asyncio.run(open_all(asked.address, asked.page_timeout, asked.home_only))
    if failed is None:
        sys.exit(NOT_READY)
    if failed:
        sys.exit(1)
    if asked.beside and (lost := asyncio.run(lost_scores(asked.address, asked.beside, asked.page_timeout))):
        print(f"NOT READY: Home has no score for {', '.join(lost)}; the copy visitors are on has one")
        sys.exit(NOT_READY)
