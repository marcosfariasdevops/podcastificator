"""`podcastificator app`: the web UI in a GTK 4 + libadwaita window with WebKitGTK 6.0, as the Flatpak runs it.

The window serves the projects on a free port of 127.0.0.1 while it is open; closing it, or Quit on the page, stops
the server. libadwaita follows the desktop's light or dark style and accent colour, and WebKitGTK hands the style
to the page as prefers-color-scheme. Links that leave the local server open in the default browser; a download (an
exported episode) asks where to save it through the file chooser portal.
"""
from __future__ import annotations

import json
import threading
from importlib.metadata import version
from pathlib import Path

from . import settings
from .webui import Workspace, server

APP_ID = "io.github.marcosfariasdevops.Podcastificator"
NEEDS = "the app window needs GTK 4, libadwaita and WebKitGTK 6.0 with PyGObject: run it as the Flatpak"
STATE = "window.json"
DEFAULT_SIZE = (1280, 860)
MIN_SIZE = (720, 480)


def run(root: Path, fixed: str | None = None, window=None) -> None:
    """Serve the projects in root on a free port and show them in a window; closing the window stops the server.
    window(url, stopped) shows the page and returns when it closes; stopped is set once the server stops."""
    window = window or _window
    srv = server(port=0, ws=Workspace(root, fixed=fixed))
    stopped = threading.Event()

    def serve() -> None:
        try:
            srv.serve_forever()
        finally:
            stopped.set()

    threading.Thread(target=serve, daemon=True).start()
    try:
        window(f"http://127.0.0.1:{srv.server_address[1]}/", stopped)
    finally:
        srv.shutdown()
        srv.server_close()


def is_local(uri: str, base: str) -> bool:
    """A page of our own server (or WebKit's about:blank), which the window shows; anything else goes to the browser."""
    return uri.startswith(base) or uri == "about:blank"


def load_state(path: Path | None = None) -> dict:
    """The saved window size and maximized flag, else the defaults; a broken file counts as none."""
    path = path or settings.CONFIG / STATE
    state = {"width": DEFAULT_SIZE[0], "height": DEFAULT_SIZE[1], "maximized": False}
    try:
        saved = json.loads(path.read_text())
    except (OSError, ValueError):
        return state
    if isinstance(saved, dict):
        for key in ("width", "height"):
            if isinstance(saved.get(key), int) and saved[key] >= MIN_SIZE[key == "height"]:
                state[key] = saved[key]
        state["maximized"] = saved.get("maximized") is True
    return state


def save_state(width: int, height: int, maximized: bool, path: Path | None = None) -> None:
    path = path or settings.CONFIG / STATE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"width": width, "height": height, "maximized": maximized}) + "\n")


def _gi():
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        gi.require_version("WebKit", "6.0")
        from gi.repository import Adw, Gio, GLib, Gtk, WebKit
    except (ImportError, ValueError):
        raise ValueError(NEEDS) from None
    return Adw, Gio, GLib, Gtk, WebKit


def _window(url: str, stopped: threading.Event) -> None:   # pragma: no cover - needs a display; the Flatpak CI imports it
    Adw, Gio, GLib, Gtk, WebKit = _gi()
    app = Adw.Application(application_id=APP_ID)

    def activate(app) -> None:
        if win := app.get_active_window():   # a second launch raises the open window
            win.present()
            return
        _build(app, url, Adw, Gio, GLib, Gtk, WebKit).present()

    app.connect("activate", activate)

    def watch() -> bool:   # Quit on the page stops the server: close the window with it
        if stopped.is_set():
            app.quit()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    GLib.timeout_add(500, watch)
    app.run([])


def _build(app, url, Adw, Gio, GLib, Gtk, WebKit):   # pragma: no cover - needs a display
    state = load_state()
    win = Adw.ApplicationWindow(application=app, title="Podcastificator",
                                default_width=state["width"], default_height=state["height"])
    win.set_size_request(*MIN_SIZE)
    if state["maximized"]:
        win.maximize()

    view = WebKit.WebView(vexpand=True, hexpand=True)
    view.get_settings().set_enable_developer_extras(False)
    toasts = Adw.ToastOverlay(child=view)

    title = Adw.WindowTitle(title="Podcastificator")
    view.connect("notify::title", lambda v, _p: title.set_title(v.get_title() or "Podcastificator"))
    back = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="Back", action_name="win.back")
    menu = Gio.Menu()
    menu.append("_Settings", "app.settings")
    menu.append("_About Podcastificator", "app.about")
    menu.append("_Quit", "app.quit")
    header = Adw.HeaderBar(title_widget=title)
    header.pack_start(back)
    header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, primary=True,
                                   tooltip_text="Main Menu"))
    body = Adw.ToolbarView(content=toasts)
    body.add_top_bar(header)
    win.set_content(body)

    def action(owner, name, callback, accels=()):
        a = Gio.SimpleAction.new(name, None)
        a.connect("activate", lambda *_: callback())
        owner.add_action(a)
        if accels:
            app.set_accels_for_action(f"{'app' if owner is app else 'win'}.{name}", list(accels))
        return a

    go_back = action(win, "back", view.go_back, ["<Alt>Left"])
    go_back.set_enabled(False)
    view.connect("notify::uri", lambda v, _p: go_back.set_enabled(v.can_go_back()))
    action(win, "reload", view.reload, ["F5", "<Control>r"])
    action(app, "settings", lambda: view.load_uri(url + "#settings"), ["<Control>comma"])
    action(app, "quit", app.quit, ["<Control>q"])
    action(win, "close", win.close, ["<Control>w"])

    def about() -> None:
        Adw.AboutDialog(application_name="Podcastificator", application_icon=APP_ID, version=version("podcastificator"),
                        developer_name="Marcos Farias", license_type=Gtk.License.GPL_3_0,
                        comments="Raw clips in, edited podcast out",
                        website="https://github.com/marcosfariasdevops/podcastificator",
                        issue_url="https://github.com/marcosfariasdevops/podcastificator/issues").present(win)

    action(app, "about", about)

    def outside(uri: str) -> None:
        Gtk.UriLauncher.new(uri).launch(win, None, None, None)

    def decide(_view, decision, kind) -> bool:
        if kind in (WebKit.PolicyDecisionType.NAVIGATION_ACTION, WebKit.PolicyDecisionType.NEW_WINDOW_ACTION):
            uri = decision.get_navigation_action().get_request().get_uri()
            if not is_local(uri, url):
                decision.ignore()
                outside(uri)
                return True
            if kind == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION:   # target=_blank on our own page: stay here
                decision.ignore()
                view.load_uri(uri)
                return True
        return False

    view.connect("decide-policy", decide)

    def destination(download, suggested: str) -> bool:
        dialog = Gtk.FileDialog(title="Save Episode", initial_name=suggested)

        def chosen(dialog, result) -> None:
            try:
                download.set_destination(dialog.save_finish(result).get_path())
            except GLib.Error:   # cancelled
                download.cancel()

        dialog.save(win, None, chosen)
        return True

    def started(_session, download) -> None:
        download.set_allow_overwrite(True)   # the file chooser already asked
        download.connect("decide-destination", destination)
        download.connect("finished", lambda d: d.get_destination() and toasts.add_toast(
            Adw.Toast(title=f"Saved {Path(d.get_destination()).name}")))

    view.get_network_session().connect("download-started", started)

    def closing(win) -> bool:
        save_state(win.get_width(), win.get_height(), win.is_maximized())
        return False

    win.connect("close-request", closing)
    view.load_uri(url)
    return win
