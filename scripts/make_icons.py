"""Render icon.svg to every PNG the repo and the web app need.
Run: python scripts/make_icons.py   (needs Playwright's Chromium)"""
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
SVG = (ROOT / "icon.svg").read_text()
OUT = ROOT / "soundpost" / "static" / "icons"


def shot(page, size: int, path: Path, pad: float = 0.0, bg: str = "transparent") -> None:
    inner = int(size * (1 - 2 * pad))
    page.set_viewport_size({"width": size, "height": size})
    page.set_content(
        f'<body style="margin:0;background:{bg};display:grid;place-items:center;width:{size}px;height:{size}px">'
        f'<div style="width:{inner}px;height:{inner}px">{SVG.replace("<svg ", "<svg width=100% height=100% ", 1)}</div></body>'
    )
    page.screenshot(path=str(path), omit_background=True)


with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page()
    OUT.mkdir(parents=True, exist_ok=True)
    shot(page, 512, ROOT / "icon.png")
    shot(page, 192, OUT / "icon-192.png")
    shot(page, 512, OUT / "icon-512.png")
    # Maskable: full-bleed background colour with the art inside the safe zone.
    shot(page, 512, OUT / "icon-maskable-512.png", pad=0.1, bg="#1f2d36")
    b.close()
