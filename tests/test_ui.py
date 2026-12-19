"""Drive the real web app in a browser, at desktop and phone sizes."""
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
ROOT = Path(__file__).resolve().parent.parent
GL = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
SIZES = {
    "desktop": {"viewport": {"width": 1380, "height": 860}},
    "phone": {"viewport": {"width": 390, "height": 800}, "is_mobile": True, "has_touch": True, "device_scale_factor": 2},
}


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    env = dict(os.environ, PORT=str(port), HOST="127.0.0.1", SOUNDPOST_DATA=str(tmp_path_factory.mktemp("ui")), LOG_LEVEL="warning")
    proc = subprocess.Popen([sys.executable, "-m", "soundpost"], cwd=ROOT, env=env)
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(base + "/api/health", timeout=1)
            break
        except OSError:
            time.sleep(0.2)
    yield base
    proc.terminate()
    proc.wait(10)


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as p:
        b = p.chromium.launch(args=GL)
        yield b
        b.close()


def ready(page):
    page.wait_for_selector("#verdict h2")
    page.wait_for_selector("#busy", state="hidden", timeout=120_000)


@pytest.mark.parametrize("size", list(SIZES))
def test_demo_figure_from_drop_to_download(server, browser, size):
    ctx = browser.new_context(**SIZES[size])
    page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(server)
    assert page.is_visible("text=Drop a figure here")
    page.click("#demoBtn")
    ready(page)
    assert page.inner_text("#verdict h2") == "Ready to print"
    with page.expect_download() as dl:
        page.click("text=Download STL")
    assert dl.value.suggested_filename == "demo-robot-tonie.stl"
    # Nothing important is pushed off-screen sideways, and the bar's buttons all fit.
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    box = page.locator("#settingsBtn").bounding_box()
    assert box["x"] + box["width"] <= SIZES[size]["viewport"]["width"]
    # The panel is tabbed, not one long page: the pockets table is one tap away.
    page.click('[data-tab="pockets"]')
    assert page.is_visible("text=Chip-to-magnet gap") and page.is_visible("text=after layer 37")
    assert page.locator(".sec svg").count() == 3
    # The 3-D view actually drew something.
    assert page.evaluate("""() => { const c = document.getElementById('canvas'); const g = c.getContext('webgl2') || c.getContext('webgl');
        const px = new Uint8Array(4); g.readPixels(c.width >> 1, c.height >> 1, 1, 1, g.RGBA, g.UNSIGNED_BYTE, px); return px[3] > 0; }""")
    for look in ("solid", "cut", "xray"):
        page.click(f'[data-look="{look}"]')
    page.click('[data-cam="front"]')
    assert not errors, errors
    ctx.close()


def test_problem_figure_explains_itself_and_the_scale_button_fixes_it(server, browser):
    ctx = browser.new_context(**SIZES["phone"])
    page = ctx.new_page()
    page.goto(server)
    mid = page.request.post(server + "/api/demo/pine").json()["model"]["id"]
    page.goto(f"{server}/#{mid}")
    page.reload()
    ready(page)
    page.locator("#verdict h2", has_text="fit").wait_for(timeout=120_000)
    assert "5.6 mm thick front to back" in page.inner_text("#tab-checks")
    assert not page.is_visible("text=Download STL")
    page.click("text=/Scale to \\d+% \\(full/")
    page.locator("#verdict h2", has_text="Ready to print").wait_for(timeout=120_000)
    assert page.is_visible("text=Download STL")
    ctx.close()


def test_setup_turns_and_resizes(server, browser):
    ctx = browser.new_context(**SIZES["desktop"])
    page = ctx.new_page()
    page.goto(server)
    page.click("#demoBtn")
    ready(page)
    page.click('[data-tab="setup"]')
    page.fill("#setHeight", "80")
    assert page.input_value("#setScale") == "117.8"
    page.click("text=Turn left")
    page.click("#applySetup")
    page.locator("#verdict .sub", has_text="118%").wait_for(timeout=120_000)
    assert "80.0 mm" in page.inner_text("#verdict .sub")
    ctx.close()


def test_settings_validate_and_save(server, browser):
    ctx = browser.new_context(**SIZES["desktop"])
    page = ctx.new_page()
    page.goto(server)
    page.click("#settingsBtn")
    page.fill("#set-chip_diameter", "450")
    page.click("#settingsSave")
    page.locator("#settingsError", has_text="between 1 and 40 mm").wait_for()
    page.fill("#set-chip_diameter", "4.5")
    page.fill("#set-layer_height", "0.16")
    page.click("#settingsSave")
    page.wait_for_selector("#settingsDlg", state="hidden")
    assert page.request.get(server + "/api/settings").json()["spec"]["layer_height"] == 0.16
    ctx.close()


def test_wrong_file_type_is_refused_on_the_start_screen(server, browser):
    ctx = browser.new_context(**SIZES["desktop"])
    page = ctx.new_page()
    page.goto(server)
    page.set_input_files("#file", {"name": "part.step", "mimeType": "application/octet-stream", "buffer": b"ISO-10303-21;"})
    page.wait_for_selector("#welcomeError:not([hidden])")
    assert "STL, 3MF and OBJ" in page.inner_text("#welcomeError")
    ctx.close()
