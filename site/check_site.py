"""Check HTML structure, language navigation and local links in the exact Pages artifact."""
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from build import DIST, build


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.ids = set()
        self.links = []
        self.tags = []
        self.lang = None
        self.parse(path)

    def parse(self, path):
        self.feed(path.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append(tag)
        if tag == "html":
            self.lang = attrs.get("lang")
        if "id" in attrs:
            if attrs["id"] in self.ids:
                raise AssertionError(f"Duplicate id: {attrs['id']}")
            self.ids.add(attrs["id"])
        for attr in ("href", "src"):
            if attr in attrs:
                self.links.append(attrs[attr])
        if tag == "img" and "alt" not in attrs:
            raise AssertionError("Missing image alt")


class SiteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build()

    def test_artifact_contains_only_intended_files(self):
        expected = {"index.html", "pt-br/index.html", "style.css", "assets/icon.svg", ".nojekyll"}
        self.assertEqual({str(p.relative_to(DIST)) for p in DIST.rglob("*") if p.is_file()}, expected)

    def test_pages_and_links(self):
        for name, lang in (("index.html", "en"), ("pt-br/index.html", "pt-BR")):
            with self.subTest(page=name):
                path = DIST / name
                page = Page(path)
                self.assertEqual(page.lang, lang)
                self.assertEqual(page.tags.count("h1"), 1)
                self.assertEqual(page.tags.count("main"), 1)
                self.assertNotIn("script", page.tags)
                self.assertIn("#main", page.links)
                self.assertIn("https://github.com/marcosfariasdevops/podcastificator/releases/latest", page.links)
                self.assertIn("https://github.com/marcosfariasdevops/podcastificator/releases/tag/v0.9.0rc1", page.links)
                self.assertIn("pt-br/" if lang == "en" else "../", page.links)
                html = path.read_text(encoding="utf-8")
                for asset in ("podcastificator-kde.flatpak", "Podcastificator-Windows-native-x64.zip",
                              "podcastificator.flatpak", "Podcastificator-Windows-x64.zip"):
                    self.assertIn(asset, html)
                self.assertNotIn("coming soon", html)
                self.assertNotIn("chegam em breve", html)
                for link in page.links:
                    url = urlsplit(link)
                    if url.scheme:
                        self.assertEqual(url.scheme, "https")
                        continue
                    self.assertFalse(url.netloc or url.path.startswith("/"), link)
                    target = (path.parent / unquote(url.path)).resolve() if url.path else path.resolve()
                    self.assertTrue(target.is_relative_to(DIST.resolve()), link)
                    if target.is_dir():
                        target /= "index.html"
                    self.assertTrue(target.is_file(), f"{name}: {link}")
                    if url.fragment:
                        self.assertIn(unquote(url.fragment), Page(target).ids, link)


if __name__ == "__main__":
    unittest.main()
