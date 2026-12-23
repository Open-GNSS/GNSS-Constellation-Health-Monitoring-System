"""Open the dashboard's Home page each time the dashboard restarts, so the first visitor does not wait while Home works
out what every page shares (run by .github/workflows/open-home.yml after a merge).

    python scripts/open_home.py https://dashboard.opengnss.org --minutes 25

Streamlit runs no page until a browser connects, so the dashboard cannot do this for itself, and the server's updater
only asks whether it answers. This connects as a browser does, asks for Home and keeps the connection: when it closes,
the dashboard has restarted, and Home is opened again. It never fails the job: the first visitor then waits, as before.
"""
import argparse
import asyncio
import sys
import time

from streamlit.proto.BackMsg_pb2 import BackMsg
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from tornado.httpclient import HTTPRequest
from tornado.websocket import websocket_connect

RETRY_SECONDS = 5
MOST_VISITS = 5   # a connection that keeps dropping is not worth more of the server's time


async def visit(address):
    """Open Home once, then wait for the connection to close."""
    socket = await websocket_connect(HTTPRequest(address.replace("http", "ws", 1).rstrip("/") + "/_stcore/stream",
                                                 connect_timeout=20), max_message_size=100 * 2**20)
    try:
        ask, started = BackMsg(), time.monotonic()
        ask.rerun_script.SetInParent()   # the default page: Home
        await socket.write_message(ask.SerializeToString(), binary=True)
        while (reply := await socket.read_message()) is not None:
            if ForwardMsg.FromString(reply).WhichOneof("type") == "script_finished":
                print(f"Home ready after {time.monotonic() - started:.1f} s", flush=True)
    finally:
        socket.close()


async def watch(address, seconds):
    """Visit, and visit again after each restart, for this long."""
    visits, until = 0, time.monotonic() + seconds
    while visits < MOST_VISITS and (left := until - time.monotonic()) > 0:
        try:
            await asyncio.wait_for(visit(address), left)
            visits += 1
            print("The dashboard closed the connection", flush=True)
        except TimeoutError:
            pass   # the time is up, or the dashboard did not answer
        except Exception as error:   # restarting: the tunnel answers 502, or nothing does
            print(f"No answer yet: {error}", flush=True)
        await asyncio.sleep(RETRY_SECONDS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address")
    parser.add_argument("--minutes", type=float, default=25)
    asked = parser.parse_args()
    asyncio.run(watch(asked.address, asked.minutes * 60))
    sys.exit(0)
