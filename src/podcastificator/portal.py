"""Pick a folder through the desktop's file chooser portal (org.freedesktop.portal.FileChooser).

In the Flatpak the app sees only its own folders and Music/Podcastificator; a folder picked here comes back as a
document portal path (/run/user/<uid>/doc/<id>/<name>) that the app keeps access to across restarts, so the sandbox
needs no wider --filesystem. Outside the Flatpak the portal gives the folder's own path. Needs PyGObject (Gio) and a
running xdg-desktop-portal; available() says whether both are there.
"""

from __future__ import annotations

import secrets
from urllib.parse import unquote, urlparse

from . import i18n

BUS = "org.freedesktop.portal.Desktop"
DESKTOP = "/org/freedesktop/portal/desktop"
DOCUMENTS = ("org.freedesktop.portal.Documents", "/org/freedesktop/portal/documents")


class Unavailable(i18n.Failed):
    """No portal: raised with a catalogue key (err.portal_*, or err.detail with the portal's own message)."""


def _bus():
    try:
        from gi.repository import Gio, GLib
    except ImportError:
        raise Unavailable("err.portal_no_gobject") from None
    try:
        return Gio, GLib, Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error as e:
        raise Unavailable("err.portal_no_bus", detail=e.message) from None


def available() -> bool:
    """True when a FileChooser portal answers on the session bus."""
    try:
        Gio, GLib, bus = _bus()
        owner = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                              GLib.Variant("(s)", (BUS,)), GLib.VariantType("(b)"), Gio.DBusCallFlags.NONE, 2000, None)
        return bool(owner.unpack()[0])
    except Exception:   # noqa: BLE001 — any D-Bus trouble means no picker
        return False


def pick_folder(title: str | None = None) -> str | None:
    """Ask the user for a folder; its path, or None when they cancel. Blocks until they answer.
    Raises Unavailable when there is no portal."""
    title = title or i18n.t("portal.title")
    Gio, GLib, bus = _bus()
    token = "podcastificator_" + secrets.token_hex(8)
    sender = bus.get_unique_name()[1:].replace(".", "_")
    handle = f"{DESKTOP}/request/{sender}/{token}"   # subscribe before the call, so a fast answer is not lost
    ctx = GLib.MainContext.new()
    loop = GLib.MainLoop.new(ctx, False)
    answer: dict = {}

    def on_response(_bus, _sender, _path, _iface, _signal, params):
        code, results = params.unpack()
        answer.update(code=code, uris=results.get("uris") or [])
        loop.quit()

    ctx.push_thread_default()
    try:
        sub = bus.signal_subscribe(BUS, "org.freedesktop.portal.Request", "Response", handle, None,
                                   Gio.DBusSignalFlags.NONE, on_response)
        try:
            opts = {"handle_token": GLib.Variant("s", token), "directory": GLib.Variant("b", True),
                    "modal": GLib.Variant("b", True), "accept_label": GLib.Variant("s", i18n.t("portal.accept"))}
            bus.call_sync(BUS, DESKTOP, "org.freedesktop.portal.FileChooser", "OpenFile",
                          GLib.Variant("(ssa{sv})", ("", title, opts)), GLib.VariantType("(o)"),
                          Gio.DBusCallFlags.NONE, -1, None)
            loop.run()
        except GLib.Error as e:
            raise Unavailable("err.detail", detail=e.message) from None
        finally:
            bus.signal_unsubscribe(sub)
    finally:
        ctx.pop_thread_default()
    if answer.get("code") != 0 or not answer.get("uris"):
        return None   # 1: cancelled, 2: the portal failed
    return unquote(urlparse(answer["uris"][0]).path)


def is_document(path: str) -> bool:
    """True for a document portal path, /run/user/<uid>/doc/<id>/..."""
    parts = path.split("/")
    return len(parts) >= 6 and parts[1:3] == ["run", "user"] and parts[4] == "doc"


def host_path(path: str) -> str:
    """The folder a document portal path stands for, for showing to the user; any other path as it is."""
    if not is_document(path):
        return path
    parts = path.split("/")
    try:
        Gio, GLib, bus = _bus()
        r = bus.call_sync(*DOCUMENTS, "org.freedesktop.portal.Documents", "GetHostPaths",
                          GLib.Variant("(as)", ([parts[5]],)), GLib.VariantType("(a{say})"),
                          Gio.DBusCallFlags.NONE, 2000, None)
        raw = r.unpack()[0].get(parts[5])
    except Exception:   # noqa: BLE001 — an older document portal has no GetHostPaths
        return path
    if not raw:
        return path
    host = bytes(raw).rstrip(b"\0").decode(errors="replace")
    rest = "/".join(parts[7:])   # below the exported folder itself
    return f"{host}/{rest}" if rest else host
