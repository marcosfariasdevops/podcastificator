import socket
import sys
import urllib.request

import pytest
from typer.testing import CliRunner

from podcastificator import cli, desktop


class FakeWebview:
    """Stands in for pywebview: start() is where the window would be open, so the page is fetched there."""

    def __init__(self):
        self.page = None

    def create_window(self, title, url, **kw):
        self.title, self.url = title, url

    def start(self, **kw):
        self.icon = kw.get("icon")
        with urllib.request.urlopen(self.url) as r:
            self.page = r.read().decode()


def test_run_serves_the_projects_while_the_window_is_open_then_stops(tmp_path):
    wv = FakeWebview()
    desktop.run(tmp_path, webview=wv)
    assert wv.title == "Podcastificator"
    assert wv.url.startswith("http://127.0.0.1:")
    assert "manifest.webmanifest" in wv.page
    assert wv.icon.endswith("icon-512.png")
    port = int(wv.url.rsplit(":", 1)[1].strip("/"))
    with pytest.raises(OSError), socket.create_connection(("127.0.0.1", port), timeout=1):
        pass


def test_without_pywebview_the_error_says_how_to_install_it(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "webview", None)
    with pytest.raises(ValueError, match=r"podcastificator\[app\]"):
        desktop.run(tmp_path)


def test_install_adds_a_launcher_entry_and_icon_that_uninstall_removes(tmp_path):
    entry, icon = desktop.install(tmp_path, command="/opt/bin/podcastificator")
    assert entry == tmp_path / "applications" / f"{desktop.APP_ID}.desktop"
    text = entry.read_text()
    assert "Exec=/opt/bin/podcastificator app\n" in text
    assert f"Icon={desktop.APP_ID}\n" in text
    assert icon.read_text().startswith("<svg")
    assert desktop.uninstall(tmp_path) == [entry, icon]
    assert not entry.exists() and not icon.exists()


def test_the_cli_installs_under_xdg_data_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    r = CliRunner().invoke(cli.app, ["app", "--install"])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "applications" / f"{desktop.APP_ID}.desktop").exists()


def test_the_flatpak_does_not_install_a_second_launcher_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("FLATPAK_ID", desktop.APP_ID)
    with pytest.raises(ValueError, match="Flatpak"):
        desktop.install(tmp_path)
