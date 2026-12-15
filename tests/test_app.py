"""The app icon is the pages' favicon, served under /app/ and nothing else there."""

from test_workspace import web  # noqa: F401  (fixture)


def test_home_links_the_icon_and_it_is_served(web):
    call, _, _ = web
    code, page = call("/")
    assert code == 200 and b'rel="icon" href="/app/icon.svg"' in page
    code, svg = call("/app/icon.svg")
    assert code == 200 and svg.startswith(b"<svg")


def test_the_installable_web_app_is_gone(web):
    call, _, _ = web
    for gone in ("/app/manifest.webmanifest", "/app/offline.html"):
        assert call(gone)[0] == 404


def test_the_old_service_worker_is_replaced_by_one_that_unregisters(web):
    call, _, _ = web
    code, sw = call("/sw.js")
    assert code == 200 and b"unregister()" in sw and b"fetch" not in sw


def test_only_the_app_files_are_served_under_app(web):
    call, _, _ = web
    for bad in ("/app/", "/app/../webui.py", "/app/..%2Fwebui.py", "/app/nope.png"):
        assert call(bad)[0] == 404
