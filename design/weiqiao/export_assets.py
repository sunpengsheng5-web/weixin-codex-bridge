"""Export original SVGs using Chromium's renderer. Only needed by designers."""
from pathlib import Path
import os
import struct

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "assets"
BRAND = HERE / "brand"


def draw(page, source, width, height):
    page.set_viewport_size({"width": width, "height": height})
    page.set_content('<style>body{margin:0}svg{display:block;width:100%;height:100%}</style>'
                     + source.read_text(encoding="utf8"))
    return page.screenshot(omit_background=True)


def build():
    OUT.mkdir(exist_ok=True)
    with sync_playwright() as api:
        chrome = Path(os.environ.get("ProgramFiles", "")) / "Google/Chrome/Application/chrome.exe"
        browser = api.chromium.launch(executable_path=str(chrome) if chrome.exists() else None)
        page = browser.new_page()
        sizes = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
        entries = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
        bits = bytearray()
        for size in sizes:
            svg = "tray.svg" if size <= 24 else "weiqiao.svg"
            png = draw(page, BRAND / svg, size, size)
            offset = 6 + len(sizes) * 16 + len(bits)
            entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset)
            bits += png
        (OUT / "weiqiao.ico").write_bytes(entries + bits)
        (BRAND / "weiqiao.png").write_bytes(draw(page, BRAND / "weiqiao.svg", 1024, 1024))
        # The retired splash illustration is kept only as a design source.
        browser.close()


if __name__ == "__main__":
    build()
