"""Optional pre-release checks. Use two local Windows ZIPs and an isolated Chromium."""
from argparse import ArgumentParser
from functools import partial
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from website.build import RELEASES, ROOT, build


class LocalSite(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def packages(dist):
    result = {}
    for key, release in RELEASES.items():
        file = dist / ("release-" + release.tag) / release.package.rsplit("/", 1)[1]
        with file.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if file.stat().st_size != release.size or digest != release.sha:
            raise ValueError(f"Check release metadata for {release.tag}")
        result[key] = file
    return result


def check_browser(browser, url, files, locale, width):
    from playwright.sync_api import expect

    with browser.new_context(viewport={"width": width, "height": 900}, service_workers="block") as context:
        # Only serve the generated site. Treat every request after load as a failure.
        requests = []
        errors = []

        def local_only(route):
            if route.request.url.startswith(url):
                route.continue_()
            else:
                errors.append("Unexpected external request")
                route.abort()

        context.route("**/*", local_only)
        page = context.new_page()
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("console", lambda entry: errors.append(entry.text) if entry.type == "error" else None)
        page.goto(url + locale + "download/", wait_until="networkidle")
        page.on("request", lambda req: requests.append(req.method))
        page.set_default_timeout(10000)

        def check(key, file, state, message):
            panel = page.locator("#" + key)
            page.locator(f'[data-track="{key}"]').click()
            with page.expect_file_chooser() as chooser:
                panel.locator(".verify").click()
            chooser.value.set_files(file)
            result = panel.locator("output")
            expect(result).to_have_attribute("data-state", state)
            expect(result).to_contain_text(message)
            expect(result).not_to_contain_text("private-filename")
            expect(panel.locator("input")).to_have_value("")
            if not page.evaluate("document.documentElement.scrollWidth <= innerWidth"):
                raise AssertionError("Overflow on download page")

        check("stable", files["stable"], "ok", RELEASES["stable"].tag)
        check("preview", files["preview"], "ok", RELEASES["preview"].tag)
        check("preview", files["stable"], "error", RELEASES["stable"].tag)
        page.locator(".switch-verified").click()
        expect(page.locator("#stable output")).to_have_attribute("data-state", "ok")
        expect(page.locator("#preview output")).to_have_text("")
        check("preview", files["corrupt"], "error", "SHA-256")
        check("preview", {"name": "private-filename.zip", "mimeType": "application/zip",
                          "buffer": b"zip"}, "error", "size" if locale else "大小")

        # A slower digest must never override the result of a later selection.
        page.evaluate("""() => {
            crypto.subtle.digest = () => new Promise(resolve => { window.finishCheck = resolve });
        }""")
        panel = page.locator("#preview")
        panel.locator("input").set_input_files(files["preview"])
        page.wait_for_function("() => Boolean(window.finishCheck)")
        check("preview", {"name": "part.zip", "mimeType": "application/zip",
                          "buffer": b"zip"}, "error", "size" if locale else "大小")
        page.evaluate("""() => {
            window.finishCheck(new Uint8Array(32).buffer);
            crypto.subtle.digest = async () => { throw Error("Unavailable") };
        }""")
        expect(panel.locator("output")).to_contain_text("size" if locale else "大小")
        check("stable", files["stable"], "error", "PowerShell")
        if requests or errors:
            raise AssertionError((requests, errors))
        print(f"{locale or 'zh'} {width}px passed, no network requests during file checks")


def verify(dist):
    from playwright.sync_api import sync_playwright

    files = packages(dist)
    with TemporaryDirectory() as tmp:
        site = Path(tmp) / "pages"
        build(site)
        damaged = bytearray(files["preview"].read_bytes())
        damaged[-1] ^= 1
        files["corrupt"] = Path(tmp) / "private-filename.zip"
        files["corrupt"].write_bytes(damaged)
        with ThreadingHTTPServer(("127.0.0.1", 0), partial(LocalSite, directory=site)) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                with sync_playwright() as runner:
                    browser = runner.chromium.launch(headless=True)
                    for locale in ("", "en/"):
                        for width in (320, 1280):
                            check_browser(browser, f"http://127.0.0.1:{server.server_port}/",
                                          files, locale, width)
                    browser.close()
            finally:
                server.shutdown()


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    verify(parser.parse_args().dist)
