"""Take the README screenshots against the two seeded demo figures.

Run with the server up:  python scripts/screenshots.py [http://127.0.0.1:8440]
Writes docs/screenshots/desktop-*.jpg and mobile-*.jpg.
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8440").rstrip("/")
OUT = Path(__file__).resolve().parent.parent / "docs" / "screenshots"
GL = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]


def demo(page, kind: str) -> str:
    r = page.request.post(f"{BASE}/api/demo/{kind}").json()
    for _ in range(600):
        j = page.request.get(f"{BASE}/api/jobs/{r['job']['id']}").json()
        if j["state"] in ("done", "error"):
            break
        time.sleep(0.2)
    return r["model"]["id"]


def open_model(page, mid: str) -> None:
    page.goto(f"{BASE}/#{mid}")
    page.reload()
    page.wait_for_selector("#verdict h2")
    page.wait_for_selector("#busy", state="hidden", timeout=120_000)
    page.wait_for_timeout(700)


def shoot(page, name: str) -> None:
    page.wait_for_timeout(350)
    page.screenshot(path=str(OUT / f"{name}.jpg"), type="jpeg", quality=88)
    print("wrote", name)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(args=GL)
        for label, ctx_args in (
            ("desktop", {"viewport": {"width": 1380, "height": 860}, "device_scale_factor": 1}),
            ("mobile", {"viewport": {"width": 390, "height": 800}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}),
        ):
            ctx = browser.new_context(color_scheme="light", **ctx_args)
            page = ctx.new_page()
            page.goto(BASE)
            shoot(page, f"{label}-start")
            robot, pine = demo(page, "robot"), demo(page, "pine")
            open_model(page, robot)
            shoot(page, f"{label}-ready")
            page.click('[data-tab="pockets"]')
            if label == "desktop":
                page.click('[data-look="cut"]')
                page.click('[data-cam="front"]')
            shoot(page, f"{label}-pockets")
            open_model(page, pine)
            if label == "desktop":
                page.click('[data-cam="side"]')
            shoot(page, f"{label}-problem")
            page.click('[data-tab="setup"]')
            shoot(page, f"{label}-setup")
            ctx.close()
        browser.close()


if __name__ == "__main__":
    main()
