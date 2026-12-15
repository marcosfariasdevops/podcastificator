"""The UI in its own window (`podcastificator app`) and the launcher entry that opens it."""
from __future__ import annotations

import os
import shlex
import sys
import threading
from pathlib import Path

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


def run(root: Path, webview=None, fixed: str | None = None) -> None:
    """Serve the projects in root on a free port and show them in a window; closing the window stops the server."""
    webview = webview or _webview()
    srv = server(port=0, ws=Workspace(root, fixed=fixed))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        _name_the_window()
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
