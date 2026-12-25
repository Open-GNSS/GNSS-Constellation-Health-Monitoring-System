"""scripts/open_pages.py against a small server that speaks the dashboard's connection, on a socket file."""
import asyncio
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

from streamlit.proto.BackMsg_pb2 import BackMsg
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from tornado.httpserver import HTTPServer
from tornado.netutil import bind_unix_socket
from tornado.web import Application
from tornado.websocket import WebSocketHandler

from scripts import open_pages
from ui import marks, shell


def _message(**parts):
    message = ForwardMsg()
    if "finished" in parts:
        message.script_finished = parts["finished"]
    if "card" in parts:
        message.delta.new_element.html.body = parts["card"]
    if "error" in parts:
        message.delta.new_element.exception.type = "RuntimeError"
        message.delta.new_element.exception.message = parts["error"]
    for name in parts.get("pages", ()):
        message.navigation.app_pages.add(url_pathname=name, is_default=not name)
    return message.SerializeToString()


def _open(replies, **options):
    """What open_all makes of a dashboard that answers each page with these messages: (failures, pages asked for)."""
    asked = []

    class Dashboard(WebSocketHandler):
        def on_message(self, message):
            request = BackMsg.FromString(message).rerun_script
            page = request.page_name
            asked.append("?".join(filter(None, [page, request.query_string])))
            for reply in replies(page):
                self.write_message(reply, binary=True) if reply else self.close()

    async def scene(path):
        server = HTTPServer(Application([("/_stcore/stream", Dashboard)]))
        server.add_socket(bind_unix_socket(path))
        failed = await open_pages.open_all(path, options.pop("page_timeout", 5), **options)
        server.stop()
        return failed

    with tempfile.TemporaryDirectory(dir="/tmp") as folder:   # a socket's path may be only about 100 letters long
        return asyncio.run(scene(f"{folder}/app.sock")), asked


DONE = _message(finished=ForwardMsg.FINISHED_SUCCESSFULLY)
PAGES = _message(pages=("", "overview", "news"))


EVERY = ["", "overview", "news"] + [
    f"overview?{shell.IN_ADDRESS}={name}" for name in ("NavIC", "QZSS", "BeiDou-3", "BeiDou-3+MEO", "GPS", "GLONASS", "Galileo")]


def test_every_page_the_dashboard_lists_is_opened_and_every_constellation():
    assert _open(lambda page: (PAGES, DONE)) == (0, EVERY)
    assert _open(lambda page: (PAGES, DONE), home_only=True) == (0, [""])


def test_a_page_that_shows_an_error_fails_and_the_others_are_still_opened(capsys):
    replies = lambda page: (PAGES, _message(error="broken"), DONE) if page == "overview" else (PAGES, DONE)
    assert _open(replies) == (8, EVERY)   # the page, and it again for each of the seven constellations
    assert "ERROR: overview" in (said := capsys.readouterr().out) and "RuntimeError: broken" in said


def test_a_page_that_is_never_drawn_fails():
    assert _open(lambda page: (PAGES, None), home_only=True)[0] == 1   # the connection closes
    assert _open(lambda page: (PAGES, _message(finished=ForwardMsg.FINISHED_WITH_COMPILE_ERROR)), home_only=True)[0] == 1


def test_a_page_that_is_too_slow_is_not_a_failed_one(capsys):
    """25 Dec: Home took over 120 s on the server just after a restart, and a good version would have been skipped."""
    assert _open(lambda page: (PAGES, DONE) if page != "news" else (), page_timeout=0.3) == (None, ["", "overview", "news"])
    assert "TOO SLOW: news" in capsys.readouterr().out
    broken_then_slow = lambda page: (PAGES, _message(error="broken"), DONE) if not page else ()
    assert _open(broken_then_slow, page_timeout=0.3)[0] == 1   # a failure stays one


def test_the_updater_is_told_too_slow_apart_from_failed():
    """What server/update.sh acts on is the exit code: 0 would send visitors to a copy that is not ready."""
    def told(path):
        script = Path(__file__).parent.parent / "scripts/open_pages.py"
        return subprocess.run([sys.executable, script, path, "--page-timeout", "1"], capture_output=True).returncode

    with tempfile.TemporaryDirectory(dir="/tmp") as folder, socket.socket(socket.AF_UNIX) as silent:
        silent.bind(f"{folder}/app.sock")
        silent.listen()   # it takes the connection and never says a word
        assert told(f"{folder}/app.sock") == open_pages.NOT_READY
        assert told(f"{folder}/nothing.sock") == 1


def test_a_run_begun_again_is_waited_for():
    again = _message(finished=ForwardMsg.FINISHED_EARLY_FOR_RERUN)
    assert _open(lambda page: (PAGES, again, _message(error="late"), DONE), home_only=True)[0] == 1


def test_a_dashboard_that_lists_no_pages_or_does_not_answer_fails():
    assert _open(lambda page: (DONE,))[0] == 1
    assert asyncio.run(open_pages.open_all("/tmp/no-such-socket", 2)) == 1


def _card(name, score):
    """A card of Home as the dashboard draws it (views/home.py), its score None when it has no data for one."""
    from views import home   # a page draws itself when it is imported: never at the top of a test file
    system = {"name": name, "sats": [], "healthy": 1, "total": 2, "settling": 0, "checked": 2, "score": score, "score_parts": {}}
    return _message(card=f'<div class="sys-id"><b>{marks.mark(name)}{name}</b></div>' + home._gauge(system, []))


def test_a_new_copy_that_lost_a_score_visitors_can_see_is_not_ready():
    def lost(new, now):
        async def scene(folder):
            for file, cards in served.items():
                class Dashboard(WebSocketHandler):
                    def on_message(self, message, cards=cards):
                        for reply in (PAGES, *cards, DONE):
                            self.write_message(reply, binary=True)
                HTTPServer(Application([("/_stcore/stream", Dashboard)])).add_socket(bind_unix_socket(f"{folder}/{file}"))
            return await open_pages.lost_scores(f"{folder}/new", f"{folder}/now", 5)

        served = {"new": [_card(*card) for card in new], "now": [_card(*card) for card in now]}
        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            return asyncio.run(scene(folder))

    assert lost([("GPS", 90), ("Galileo", None)], [("GPS", 94), ("Galileo", 84)]) == ["Galileo"]
    assert lost([("GPS", 0), ("Galileo", 100)], [("GPS", 94), ("Galileo", None)]) == []   # another value, or one more, is no loss
    assert lost([], [("BeiDou-3", 87)]) == ["BeiDou-3"]


def test_nothing_is_lost_when_the_copy_visitors_are_on_does_not_answer():
    assert asyncio.run(open_pages.lost_scores("/tmp/no-such-socket", "/tmp/no-such-socket", 2)) == []
