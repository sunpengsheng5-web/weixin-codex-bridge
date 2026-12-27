"""Check the public Pages output in a temporary directory, without a network."""
import re
import struct
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from website.build import PROD, REPO, RELEASES, ROOT, build


class Page(HTMLParser):
    def __init__(self, file):
        super().__init__()
        self.tags = []
        self.ids = []
        self.feed(file.read_text("utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        info = dict(attrs)
        self.tags.append((tag, info))
        if "id" in info:
            self.ids.append(info["id"])

    def values(self, tag, attr):
        return [info[attr] for key, info in self.tags if key == tag and attr in info]


class SiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        build(cls.root)
        cls.pages = {route: Page(cls.root / route / "index.html")
                     for route in ("", "en/", "download/", "en/download/")}

    def test_navigation_assets_and_anchors(self):
        for route, page in self.pages.items():
            with self.subTest(route=route):
                self.assertEqual(len(page.ids), len(set(page.ids)))
                self.assertEqual(page.values("html", "lang"), ["en" if route.startswith("en/") else "zh-CN"])
                self.assertIn(PROD + route, page.values("link", "href"))
                for tag, info in page.tags:
                    for name in ("href", "src", "srcset"):
                        if name not in info:
                            continue
                        url = urlsplit(urljoin(PROD + route, info[name]))
                        self.assertEqual(url.scheme, "https")
                        if url.hostname == "github.com":
                            self.assertTrue(url.path.startswith(urlsplit(REPO).path), url)
                            continue
                        self.assertEqual(url.hostname, urlsplit(PROD).hostname)
                        self.assertTrue(url.path.startswith(urlsplit(PROD).path))
                        dest = url.path.removeprefix(urlsplit(PROD).path)
                        if dest in self.pages:
                            if url.fragment:
                                self.assertIn(url.fragment, self.pages[dest].ids)
                        else:
                            self.assertTrue((self.root / dest).is_file(), dest)

    def test_release_prompts_and_hashes_match_documentation(self):
        install = (ROOT / "install.ps1").read_text("utf-8-sig")
        self.assertIn(RELEASES["stable"].sha, install.lower())
        self.assertIn(RELEASES["stable"].tag, install)
        self.assertIn(RELEASES["preview"].sha, (ROOT / "docs/preview.md").read_text("utf-8").lower())
        for en, prefix, readme in [(False, "", "README.md"), (True, "en/", "README.en.md")]:
            text = (ROOT / readme).read_text("utf-8")
            page = self.pages[prefix + "download/"]
            for release in RELEASES.values():
                self.assertIn(release.package, text)
                self.assertIn(release.prompt(en), text)
                self.assertIn(release.prompt(False), (ROOT / release.doc).read_text("utf-8"))
                self.assertEqual(page.values("a", "href").count(release.package), 1)
                self.assertEqual(page.values("button", "data-copy").count(release.prompt(en)), 1)
                self.assertEqual(page.values("button", "data-copy").count(release.sha), 1)
                self.assertRegex(release.sha, r"^[a-f0-9]{64}$")

    def test_materials_are_public_assets_only(self):
        self.assertTrue((self.root / ".nojekyll").is_file())
        for file in self.root.rglob("*"):
            self.assertFalse(file.is_symlink())
            if file.is_file() and file.name != ".nojekyll":
                self.assertIn(file.suffix, {".html", ".js", ".css", ".svg", ".ico", ".png", ".mp4", ".xml", ".txt"})
        social = (self.root / "assets/social.png").read_bytes()
        self.assertEqual(struct.unpack(">II", social[16:24]), (1280, 640))
        self.assertLess(len(social), 1_000_000)
        for en in ("", "en/"):
            page = self.pages[en]
            self.assertCountEqual(page.values("a", "data-film"), ["desktop", "progress"])
            for tag, info in page.tags:
                if tag == "a" and "data-film" in info:
                    self.assertEqual(info["id"], info["data-film"])
                    self.assertTrue(info["href"].endswith(".mp4"))

    def test_local_file_verification_uses_exact_sizes_and_never_submits_a_form(self):
        for locale in ("","en/"):
            page=self.pages[locale+"download/"]
            self.assertEqual(set(page.values("article","data-bytes")),
                             {str(r.size) for r in RELEASES.values()})
            inputs=[attrs for tag,attrs in page.tags if tag=="input" and attrs.get("type")=="file"]
            self.assertEqual(len(inputs),2)
            self.assertTrue(all("hidden" in item and item["accept"]==".zip" and "name" not in item
                                for item in inputs))
            self.assertFalse(page.values("form","action"))
            self.assertEqual(page.values("output","aria-live"),["polite","polite"])

    def test_readme_links_and_local_documentation(self):
        for name in ("README.md", "README.en.md", "website/README.md"):
            src = ROOT / name
            for link in re.findall(r"\]\(([^)\s]+)\)", src.read_text("utf-8")):
                url = urlsplit(link)
                if link.startswith(PROD):
                    route = url.path.removeprefix(urlsplit(PROD).path)
                    self.assertIn(route, self.pages)
                    if url.fragment:
                        self.assertIn(url.fragment, self.pages[route].ids)
                elif not url.scheme and url.path:
                    self.assertTrue((src.parent / url.path).is_file(), (name, link))

    def test_build_refuses_nonempty_output(self):
        with self.assertRaises(ValueError):
            build(self.root)
