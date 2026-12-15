"""The UI in its own window (`podcastificator app`) and the launcher entry that opens it."""
from __future__ import annotations

import os
import shlex
import sys
import threading
from pathlib import Path

from . import portal
from .webui import APP, Workspace, server

APP_ID = "io.github.marcosfariasdevops.Podcastificator"
INSTALL_HINT = "the app window needs pywebview: pip install 'podcastificator[app]'"


def _webview():
    try:
        import webview
    except ImportError:
        raise ValueError(INSTALL_HINT) from None
    return webview


def _name_the_window() -> None:
    """GTK takes the window's app id (Wayland) and class (X11) from the program name; the launcher entry matches it."""
    try:
        from gi.repository import GLib
    except ImportError:
        return
    GLib.set_prgname(APP_ID)


APPEARANCE = "org.freedesktop.appearance"
SETTINGS = "org.freedesktop.portal.Settings"


def _follow_the_dark_style() -> None:
    """WebKitGTK, pywebview's GTK backend (the Flatpak), answers prefers-color-scheme from GTK 3's prefer-dark setting,
    and GTK 3 does not read the desktop's dark style, so the page came up light on a dark desktop (#81). Set the
    setting from the Settings portal's color-scheme (1: prefer dark) and follow it while the window is open. Qt's web
    engine reads the desktop's style itself, so without the GTK backend this does nothing."""
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("WebKit2", "4.1")
        from gi.repository import Gio, GLib, Gtk
    except (ImportError, ValueError):
        return
    settings = Gtk.Settings.get_default()
    if settings is None:   # no display
        return

    def apply(scheme) -> None:
        settings.props.gtk_application_prefer_dark_theme = scheme == 1

    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        try:
            reply = bus.call_sync(portal.BUS, portal.DESKTOP, SETTINGS, "ReadOne",
                                  GLib.Variant("(ss)", (APPEARANCE, "color-scheme")), GLib.VariantType("(v)"),
                                  Gio.DBusCallFlags.NONE, 2000, None)
            scheme = reply.unpack()[0]
        except GLib.Error:   # a portal before version 2 has only Read, which wraps the value once more
            reply = bus.call_sync(portal.BUS, portal.DESKTOP, SETTINGS, "Read",
                                  GLib.Variant("(ss)", (APPEARANCE, "color-scheme")), GLib.VariantType("(v)"),
                                  Gio.DBusCallFlags.NONE, 2000, None)
            scheme = reply.unpack()[0]
    except GLib.Error:   # no portal, or one without the appearance settings: keep GTK's own
        return
    apply(scheme)

    def changed(_bus, _sender, _path, _iface, _signal, params) -> None:
        namespace, key, value = params.unpack()
        if (namespace, key) == (APPEARANCE, "color-scheme"):
            apply(value)

    bus.signal_subscribe(portal.BUS, SETTINGS, "SettingChanged", portal.DESKTOP, None, Gio.DBusSignalFlags.NONE,
                         changed)


def run(root: Path, webview=None, fixed: str | None = None) -> None:
    """Serve the projects in root on a free port and show them in a window; closing the window stops the server."""
    webview = webview or _webview()
    srv = server(port=0, ws=Workspace(root, fixed=fixed))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        _name_the_window()
        _follow_the_dark_style()
        webview.create_window("Podcastificator", f"http://127.0.0.1:{srv.server_address[1]}/",
                              width=1280, height=860, min_size=(720, 480))
        webview.start(icon=str(APP / "icon-512.png"))
    finally:
        srv.shutdown()
        srv.server_close()


def _command() -> str:
    """How the launcher starts this install: the script that is running now, by full path, since a desktop
    session's PATH often lacks ~/.local/bin."""
    exe = Path(sys.argv[0]).resolve()
    if exe.name == "podcastificator" and exe.is_file():
        return shlex.quote(str(exe))
    return f"{shlex.quote(sys.executable)} -m podcastificator"


def _data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")


def desktop_entry(command: str) -> str:
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Name=Podcastificator",
        "Comment=Raw clips in, edited podcast out",
        f"Exec={command} app",
        f"Icon={APP_ID}",
        "Terminal=false",
        "Categories=AudioVideo;Audio;AudioVideoEditing;",
        "Keywords=podcast;audio;transcription;editing;",
        f"StartupWMClass={APP_ID}",
        "",
    ])


def install(data_home: Path | None = None, command: str | None = None) -> list[Path]:
    """Add the app to the user's launcher: a .desktop entry and the icon, under $XDG_DATA_HOME."""
    if os.environ.get("FLATPAK_ID"):
        raise ValueError("the Flatpak adds Podcastificator to the launcher itself")
    data = data_home or _data_home()
    entry = data / "applications" / f"{APP_ID}.desktop"
    icon = data / "icons/hicolor/scalable/apps" / f"{APP_ID}.svg"
    for f in (entry, icon):
        f.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text(desktop_entry(command or _command()))
    icon.write_bytes((APP / "icon.svg").read_bytes())
    return [entry, icon]


def uninstall(data_home: Path | None = None) -> list[Path]:
    data = data_home or _data_home()
    gone = []
    for f in (data / "applications" / f"{APP_ID}.desktop", data / "icons/hicolor/scalable/apps" / f"{APP_ID}.svg"):
        if f.exists():
            f.unlink()
            gone.append(f)
    return gone
