import socket
import sys
import types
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


def test_the_dark_style_is_followed_before_the_window_opens(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(desktop, "_follow_the_dark_style", lambda: calls.append("dark style"))
    wv = FakeWebview()
    wv.create_window = lambda *a, **kw: calls.append("window")
    wv.start = lambda **kw: None
    desktop.run(tmp_path, webview=wv)
    assert calls == ["dark style", "window"]


def test_without_the_gtk_backend_the_dark_style_is_left_to_the_web_engine(monkeypatch):
    monkeypatch.setitem(sys.modules, "gi", None)
    assert desktop._follow_the_dark_style() is None


class FakeGi(types.ModuleType):
    """PyGObject with GTK's settings and a Settings portal whose color-scheme is scheme; emit() sends SettingChanged."""

    def __init__(self, scheme, read_one=True):
        super().__init__("gi")
        self.require_version = lambda ns, v: None
        self.settings = types.SimpleNamespace(props=types.SimpleNamespace(gtk_application_prefer_dark_theme=False))
        self.subscribed = []
        fake = self

        class Error(Exception):
            pass

        class Bus:
            def call_sync(self, bus, path, iface, method, params, *rest):
                if method == "ReadOne" and not read_one:
                    raise Error("no ReadOne")
                return types.SimpleNamespace(unpack=lambda: (scheme,))

            def signal_subscribe(self, bus, iface, signal, path, arg0, flags, callback):
                fake.subscribed.append((iface, signal, callback))

        self.repository = types.SimpleNamespace(
            Gtk=types.SimpleNamespace(Settings=types.SimpleNamespace(get_default=lambda: self.settings)),
            GLib=types.SimpleNamespace(Error=Error, Variant=lambda *a: a, VariantType=lambda *a: a),
            Gio=types.SimpleNamespace(bus_get_sync=lambda *a: Bus(), BusType=types.SimpleNamespace(SESSION=0),
                                      DBusCallFlags=types.SimpleNamespace(NONE=0),
                                      DBusSignalFlags=types.SimpleNamespace(NONE=0)))

    @property
    def dark(self):
        return self.settings.props.gtk_application_prefer_dark_theme

    def emit(self, namespace, key, value):
        for _iface, _signal, callback in self.subscribed:
            callback(None, None, None, None, None, types.SimpleNamespace(unpack=lambda: (namespace, key, value)))


def _with_gi(monkeypatch, gi):
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", gi.repository)


@pytest.mark.parametrize("read_one", [True, False])
def test_a_dark_desktop_makes_gtk_prefer_dark_and_a_change_follows(monkeypatch, read_one):
    gi = FakeGi(scheme=1, read_one=read_one)
    _with_gi(monkeypatch, gi)
    desktop._follow_the_dark_style()
    assert gi.dark
    assert [s[:2] for s in gi.subscribed] == [("org.freedesktop.portal.Settings", "SettingChanged")]
    gi.emit("org.freedesktop.appearance", "accent-color", 1)
    assert gi.dark
    gi.emit("org.freedesktop.appearance", "color-scheme", 2)   # prefer light
    assert not gi.dark
    gi.emit("org.freedesktop.appearance", "color-scheme", 1)
    assert gi.dark


def test_a_desktop_with_no_preference_stays_light(monkeypatch):
    gi = FakeGi(scheme=0)
    _with_gi(monkeypatch, gi)
    desktop._follow_the_dark_style()
    assert not gi.dark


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
