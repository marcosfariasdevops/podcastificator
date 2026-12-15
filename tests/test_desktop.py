import socket
import threading
import urllib.request
from pathlib import Path

import pytest

from podcastificator import desktop


class FakeWindow:
    """Stands in for the GTK window: while it is "open" the page is fetched."""

    def __init__(self):
        self.page = self.url = self.stopped = None

    def __call__(self, url, stopped):
        self.url, self.stopped = url, stopped
        with urllib.request.urlopen(url) as r:
            self.page = r.read().decode()


def _port(url):
    return int(url.rsplit(":", 1)[1].strip("/"))


def test_run_serves_the_projects_while_the_window_is_open_then_stops(tmp_path):
    win = FakeWindow()
    desktop.run(tmp_path, window=win)
    assert win.url.startswith("http://127.0.0.1:")
    assert "<title>Podcastificator</title>" in win.page
    assert win.stopped.is_set()
    with pytest.raises(OSError), socket.create_connection(("127.0.0.1", _port(win.url)), timeout=1):
        pass


def test_quit_on_the_page_tells_the_window_the_server_stopped(tmp_path):
    seen = []

    def window(url, stopped):
        req = urllib.request.Request(url + "api/quit", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json", "Origin": url.rstrip("/")})
        urllib.request.urlopen(req).read()
        seen.append(stopped.wait(5))

    desktop.run(tmp_path, window=window)
    assert seen == [True]


def test_without_gtk_4_the_error_says_to_run_the_flatpak(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "gi", None)
    with pytest.raises(ValueError, match="Flatpak"):
        desktop._gi()


@pytest.mark.parametrize("uri, local", [
    ("http://127.0.0.1:4000/", True),
    ("http://127.0.0.1:4000/p/show/#x", True),
    ("about:blank", True),
    ("https://github.com/marcosfariasdevops/podcastificator", False),
    ("http://127.0.0.1:40001/", False),
    ("http://127.0.0.1:4000.evil/", False),
])
def test_only_pages_of_the_local_server_stay_in_the_window(uri, local):
    assert desktop.is_local(uri, "http://127.0.0.1:4000/") is local


def test_window_size_is_saved_and_restored(tmp_path):
    f = tmp_path / "window.json"
    assert desktop.load_state(f) == {"width": 1280, "height": 860, "maximized": False}
    desktop.save_state(1500, 900, True, f)
    assert desktop.load_state(f) == {"width": 1500, "height": 900, "maximized": True}


@pytest.mark.parametrize("text", ["not json", "[]", '{"width": 10, "height": "x", "maximized": 1}'])
def test_a_broken_or_odd_state_file_falls_back_to_the_defaults(tmp_path, text):
    f = tmp_path / "window.json"
    f.write_text(text)
    assert desktop.load_state(f) == {"width": 1280, "height": 860, "maximized": False}


def test_the_window_runs_in_the_main_thread_and_the_server_beside_it(tmp_path):
    threads = []
    desktop.run(tmp_path, window=lambda url, stopped: threads.append(threading.current_thread()))
    assert threads == [threading.main_thread()]


def test_a_project_name_is_quoted_the_way_webkit_reports_it():
    base = "http://127.0.0.1:1/"
    name = "Ep (1) it's! *new*"
    here = base + "p/Ep%20(1)%20it's!%20*new*/"   # encodeURIComponent leaves !'()* unescaped
    assert desktop.episode_url(base, name, editor=True) == here
    assert desktop.target(here, base, name, True) is None


def test_the_quit_question_is_the_pages_askquit_for_the_window_too():
    assert "askQuit()" in desktop.ask_quit()
    assert "function askQuit(" in (Path(desktop.__file__).parent / "webui.html").read_text()   # the page defines it


def test_every_appearance_has_a_colour_scheme_and_the_odd_ones_follow_the_system():
    assert {desktop.color_scheme(a) for a in ("system", "light", "dark")} == set(desktop.SCHEMES.values())
    assert desktop.color_scheme("sepia") == "DEFAULT"
