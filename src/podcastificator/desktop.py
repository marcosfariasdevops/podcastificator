"""`podcastificator app`: the web UI in a GTK 4 + libadwaita window with WebKitGTK 6.0, as the Flatpak runs it.

The window serves the projects on a free port of 127.0.0.1 while it is open. Closing it, Quit in the menu or Quit on
the page ask first while there are unsaved edits or a job runs, then stop the server and close the window. libadwaita
follows the desktop's light or dark style and accent colour while Settings -> Appearance is System (Light or Dark
force the scheme, SCHEMES), and WebKitGTK hands the style to the page as prefers-color-scheme. Links that leave the
local server open in the default browser; a download (an exported episode) asks where to save it through the file
chooser portal. A job that ends while the window is not the active one shows a desktop notification
(Gio.Notification, through the Notification portal in the Flatpak); clicking it raises the window on that episode (notices.py, Settings -> Notifications). The window's own strings go through gettext
(po.py, po/pt_BR.po), in the language of Settings -> Language, else of the window's environment.
"""
from __future__ import annotations

import json
import threading
from importlib.metadata import version
from pathlib import Path
from urllib.parse import quote

from . import notices, settings
from .po import gettext as _
from .webui import Workspace, server

APP_ID = "io.github.marcosfariasdevops.Podcastificator"
# for the terminal, in English
NEEDS = "the app window needs GTK 4, libadwaita and WebKitGTK 6.0 with PyGObject: run it as the Flatpak"
STATE = "window.json"


def ask_quit() -> str:
    """The script run in the page when the window closes: the editor's askQuit() (unsaved edits or an open split
    dialog, worded by the page), then /api/quit, which answers 409 while a job runs. Returns "stopped", "kept" (the
    user said no) or "failed". The running-jobs question is the window's own string, in the window's language."""
    running = json.dumps(_("Still running: {jobs}. Quitting stops it. Quit anyway?"))
    return f"""
if (typeof askQuit === 'function' && !askQuit()) return 'kept';
const go = force => fetch('/api/quit', {{ method: 'POST', body: JSON.stringify({{ force }}) }});
let r = await go(false);
if (r.status === 409) {{
  if (!confirm({running}.replace('{{jobs}}', (await r.json()).running.join(', ')))) return 'kept';
  r = await go(true);
}}
return r.ok ? 'stopped' : 'failed';
"""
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


SCHEMES = {"system": "DEFAULT", "light": "FORCE_LIGHT", "dark": "FORCE_DARK"}   # Adw.ColorScheme members


def color_scheme(appearance: str | None) -> str:
    """The name of the Adw.ColorScheme member for the Appearance setting; anything unknown follows the system."""
    return SCHEMES.get(appearance or "system", "DEFAULT")


def _quote(name: str) -> str:
    """The name as WebKit writes it in a URL: encodeURIComponent leaves !'()* alone, quote() would not."""
    return quote(name, safe="!'()*")


def is_local(uri: str, base: str) -> bool:
    """A page of our own server (or WebKit's about:blank), which the window shows; anything else goes to the browser."""
    return uri.startswith(base) or uri == "about:blank"


def episode_url(base: str, project: str | None, editor: bool = False) -> str:
    """The page that shows a project's job: its editor (/p/<name>/) for an editor job, whose result only that page
    holds, else the projects page with the folder name as the hash."""
    if project and editor:
        return f"{base}p/{_quote(project)}/"
    return base + (f"#{_quote(project)}" if project else "")


def target(current: str | None, base: str, project: str | None, editor: bool) -> str | None:
    """Where a clicked notification takes the window: None when the page it shows already is that episode (the
    editor, or the projects page on it), so nothing is lost by reloading; else episode_url."""
    if project and current:
        here = current.split("#")[0]
        if here == f"{base}p/{_quote(project)}/":
            return None
        if not editor and current == episode_url(base, project):
            return None
    return episode_url(base, project, editor)


def to_show(found: list, focused: bool) -> list:
    """The notices to show now: none while the window is the active one (the page shows the job itself)."""
    return [] if focused else found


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
    GLib.set_prgname(APP_ID)   # the X11 WM_CLASS, which the desktop file's StartupWMClass matches
    app = Adw.Application(application_id=APP_ID)
    notices.BUS.attached = True   # jobs that end now queue a notice for the window (see _build)

    def activate(app) -> None:
        if win := app.get_active_window():   # a second launch raises the open window
            win.present()
            return
        _build(app, url, stopped, Adw, Gio, GLib, Gtk, WebKit).present()

    app.connect("activate", activate)

    def watch() -> bool:   # the page's quit stops the server: close the window with it, which saves its size
        if stopped.is_set():
            for win in app.get_windows():
                win.close()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    GLib.timeout_add(500, watch)

    seen = []

    def appearance() -> bool:   # Settings > Appearance: the header bar and the page change together, no restart
        if (now := settings.appearance()) != (seen[-1] if seen else None):
            seen.append(now)
            Adw.StyleManager.get_default().set_color_scheme(getattr(Adw.ColorScheme, color_scheme(now)))
        return GLib.SOURCE_CONTINUE

    appearance()   # before the window shows, so it opens in the chosen scheme
    GLib.timeout_add(1000, appearance)
    app.run([])


def _build(app, url, stopped, Adw, Gio, GLib, Gtk, WebKit):   # pragma: no cover - needs a display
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
    back = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text=_("Back"), action_name="win.back")
    menu = Gio.Menu()
    menu.append(_("_Settings"), "app.settings")
    menu.append(_("_About Podcastificator"), "app.about")
    menu.append(_("_Quit"), "app.quit")
    header = Adw.HeaderBar(title_widget=title)
    header.pack_start(back)
    header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, primary=True,
                                   tooltip_text=_("Main Menu")))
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
    action(app, "quit", win.close, ["<Control>q"])
    action(win, "close", win.close, ["<Control>w"])

    def about() -> None:
        Adw.AboutDialog(application_name="Podcastificator", application_icon=APP_ID, version=version("podcastificator"),
                        developer_name="Marcos Farias", license_type=Gtk.License.GPL_3_0,
                        comments=_("Raw clips in, edited podcast out"),
                        translator_credits=_("translator-credits"),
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

    def show_episode(spec: str) -> None:   # a notification was clicked: raise the window on that episode
        win.present()
        if to := target(view.get_uri(), url, spec[1:] or None, spec[:1] == "e"):
            view.load_uri(to)

    show = Gio.SimpleAction.new("show-episode", GLib.VariantType.new("s"))
    show.connect("activate", lambda _a, target: show_episode(target.get_string()))
    app.add_action(show)

    def notify() -> bool:
        for notice in to_show(notices.BUS.drain(), win.is_active()):
            n = Gio.Notification.new(notice.title)
            n.set_body(notice.body)
            n.set_priority(Gio.NotificationPriority.NORMAL if notice.ok else Gio.NotificationPriority.HIGH)
            n.set_default_action_and_target_value("app.show-episode", GLib.Variant.new_string(("e" if notice.editor else "p") + (notice.project or "")))
            app.send_notification(None, n)   # each one stands alone: a later job does not replace an earlier result
        return GLib.SOURCE_CONTINUE

    GLib.timeout_add(1000, notify)

    def destination(download, suggested: str) -> bool:
        dialog = Gtk.FileDialog(title=_("Save Episode"), initial_name=suggested)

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
        failed = []
        download.connect("failed", lambda _d, error: failed.append(error))   # "finished" follows "failed" too

        def finished(d) -> None:
            if d.get_destination() and not failed:
                toasts.add_toast(Adw.Toast(title=_("Saved {name}").format(name=Path(d.get_destination()).name), use_markup=False))

        download.connect("finished", finished)

    view.get_network_session().connect("download-started", started)

    forced = []

    def closing(win) -> bool:
        if stopped.is_set() or forced:   # the server is down, or would not stop: close, keeping the unmaximized size
            width, height = win.get_default_size()
            save_state(width, height, win.is_maximized())
            return False

        def asked(view, result) -> None:   # "stopped": watch() closes the window; "kept": the user said no
            try:
                answer = view.call_async_javascript_function_finish(result).to_string()
            except GLib.Error:   # not our page (it failed to load)
                answer = "failed"
            if answer == "failed":   # close anyway; run() stops the server
                forced.append(True)
                win.close()

        view.call_async_javascript_function(ask_quit(), -1, None, None, None, None, asked)
        return True

    win.connect("close-request", closing)
    view.load_uri(url)
    return win
