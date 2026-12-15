"""The app icon is the pages' favicon, served under /app/ and nothing else there."""

import pytest
from test_workspace import web  # noqa: F401  (fixture)

from podcastificator import desktop, settings, webui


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


def test_system_leaves_the_scheme_to_the_css_and_sets_both_theme_colors(web):
    call, _, _ = web
    _, page = call("/")
    assert b"<html lang=\"pt-BR\">" in page and b"data-theme" not in page.split(b"<style>")[0]
    assert b'content="#eef1ea" media="(prefers-color-scheme: light)"' in page
    assert b'content="#151a1b" media="(prefers-color-scheme: dark)"' in page


@pytest.mark.parametrize("choice, color, other", [("light", b"#eef1ea", b"#151a1b"), ("dark", b"#151a1b", b"#eef1ea")])
def test_light_or_dark_is_in_the_page_before_its_first_paint(web, choice, color, other):
    call, _, _ = web
    settings.save({"appearance": choice})
    _, page = call("/")   # no script has run: the server wrote it
    head = page.split(b"<style>")[0]
    assert f'<html lang="pt-BR" data-theme="{choice}">'.encode() in head
    assert b'<meta name="theme-color" content="' + color + b'">' in head and other not in head
    settings.save({"appearance": "system"})
    assert b"data-theme" not in call("/")[1].split(b"<style>")[0]   # applies without a restart


def test_the_editor_page_is_themed_too():
    page = webui.themed(webui.PAGE.read_bytes(), "dark")
    assert b'<html lang="pt-BR" data-theme="dark">' in page and b'name="theme-color" content="#151a1b"' in page


def test_the_theme_follows_the_setting_over_the_api(web):
    call, _, _ = web
    from test_workspace import ws_base
    import json, urllib.request
    req = urllib.request.Request(ws_base(call) + "/api/settings", json.dumps({"appearance": "dark"}).encode(), method="PUT")
    assert json.load(urllib.request.urlopen(req))["saved"]["appearance"] == "dark"
    assert b'data-theme="dark"' in call("/")[1]


@pytest.mark.parametrize("value, name", [("system", "DEFAULT"), (None, "DEFAULT"), ("light", "FORCE_LIGHT"),
                                         ("dark", "FORCE_DARK"), ("sepia", "DEFAULT")])
def test_the_window_maps_the_setting_to_an_adwaita_color_scheme(value, name):
    assert desktop.color_scheme(value) == name
