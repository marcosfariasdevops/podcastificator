"""The web UI installs as an app: a manifest with icons, a service worker at the root, a page for a stopped server."""

import json

from test_workspace import web  # noqa: F401  (fixture)


def test_home_links_the_manifest_and_registers_the_service_worker(web):
    call, _, _ = web
    code, page = call("/")
    assert code == 200
    assert b'rel="manifest" href="/app/manifest.webmanifest"' in page and b'register("/sw.js")' in page


def test_manifest_icons_and_offline_page_are_served(web):
    call, _, _ = web
    code, raw = call("/app/manifest.webmanifest")
    assert code == 200
    m = json.loads(raw)
    assert m["display"] == "standalone" and m["start_url"] == "/"
    sizes = {i["sizes"] for i in m["icons"] if i["type"] == "image/png"}
    assert {"192x192", "512x512"} <= sizes
    for icon in m["icons"]:
        assert call(icon["src"])[0] == 200
    assert call("/app/offline.html")[0] == 200


def test_service_worker_is_served_from_the_root(web):
    call, _, _ = web
    code, body = call("/sw.js")
    assert code == 200 and b"offline.html" in body


def test_only_the_app_files_are_served_under_app(web):
    call, _, _ = web
    for bad in ("/app/", "/app/../webui.py", "/app/..%2Fwebui.py", "/app/nope.png"):
        assert call(bad)[0] == 404
