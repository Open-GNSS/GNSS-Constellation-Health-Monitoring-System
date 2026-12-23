"""scripts/open_home.py against a small server that speaks the dashboard's connection."""
import asyncio

import pytest
from streamlit.proto.BackMsg_pb2 import BackMsg
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from tornado.httpserver import HTTPServer
from tornado.testing import bind_unused_port
from tornado.web import Application
from tornado.websocket import WebSocketHandler

from scripts import open_home


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(open_home, "RETRY_SECONDS", 0.01)


def test_home_is_opened_again_each_time_the_connection_closes_and_only_so_often(capsys):
    asked = []

    class Dashboard(WebSocketHandler):
        def on_message(self, message):
            asked.append(BackMsg.FromString(message).WhichOneof("type"))
            done = ForwardMsg()
            done.script_finished = ForwardMsg.FINISHED_SUCCESSFULLY
            self.write_message(done.SerializeToString(), binary=True)
            self.close()   # as a restart does

    async def scene():
        listening, port = bind_unused_port()
        server = HTTPServer(Application([("/_stcore/stream", Dashboard)]))
        server.add_sockets([listening])
        await open_home.watch(f"http://127.0.0.1:{port}/", 20)
        server.stop()

    asyncio.run(scene())
    assert asked == ["rerun_script"] * open_home.MOST_VISITS
    assert capsys.readouterr().out.count("Home ready after") == open_home.MOST_VISITS


def test_a_dashboard_that_does_not_answer_ends_quietly_when_the_time_is_up(capsys):
    listening, port = bind_unused_port()
    listening.close()
    asyncio.run(open_home.watch(f"http://127.0.0.1:{port}", 0.2))
    assert "No answer yet" in capsys.readouterr().out
