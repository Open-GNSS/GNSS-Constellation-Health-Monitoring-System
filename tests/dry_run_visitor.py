"""Visitors for tests/server_dry_run.sh, through the stand-in tunnel.
title: open Home as a new visitor and print the page's title.   read: open Home and stay until the connection closes.
watch: ask for the dashboard five times a second and write every refusal to /tmp/visitor.log."""
import asyncio
import sys
import time
import urllib.request

ADDRESS = "http://127.0.0.1:9000"


async def visit(stay):
    from streamlit.proto.BackMsg_pb2 import BackMsg
    from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
    from tornado.websocket import websocket_connect

    link = await websocket_connect(ADDRESS.replace("http", "ws") + "/_stcore/stream", max_message_size=100 * 2**20)
    ask = BackMsg()
    ask.rerun_script.page_name = ""
    await link.write_message(ask.SerializeToString(), binary=True)
    while (message := await link.read_message()) is not None:
        reply = ForwardMsg.FromString(message)
        if reply.WhichOneof("type") == "page_config_changed" and not stay:
            print(reply.page_config_changed.title)
            return


def watch():
    asked = 0
    while True:
        started = time.time()
        try:
            urllib.request.urlopen(ADDRESS + "/_stcore/health", timeout=20).read()
            said = "" if time.time() - started < 2 else f"slow {time.time() - started:.1f} s"
        except Exception as error:
            said = f"refused {error}"
        asked += 1
        if said or asked % 25 == 1:
            with open("/tmp/visitor.log", "a") as log:
                log.write(f"{time.strftime('%T')} {asked} {said}\n")
        time.sleep(0.2)


watch() if sys.argv[1] == "watch" else asyncio.run(visit(sys.argv[1] == "read"))
