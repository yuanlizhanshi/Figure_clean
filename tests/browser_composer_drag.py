"""Resource selection, native HTML drop and pan-mode drag regressions."""

import argparse
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

parser = argparse.ArgumentParser()
parser.add_argument("--pdf", type=Path, required=True)
pdf = parser.parse_args().pdf
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1600, "height": 1050})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(os.environ.get("COMPOSER_TEST_URL", "http://127.0.0.1:8765"))
    page.wait_for_load_state("networkidle")
    page.wait_for_function("window.composer?.project")
    page.locator("#new").click()
    page.wait_for_function("!document.querySelector('main').inert")
    page.locator("#pdf-input").set_input_files(str(pdf))
    page.locator(".asset img").wait_for()
    page.locator('[data-tool="pan"]').click()
    page.locator(".asset img").click()
    page.wait_for_function("composer.canvas.getObjects().some(o=>o.panelId)")
    assert page.evaluate("composer.project.panels.length") == 1
    assert page.locator('[data-tool="select"]').get_attribute("aria-pressed") == "true"
    # Repeated resource clicks select the existing instance without duplicating it.
    page.locator(".asset img").click(click_count=3)
    page.wait_for_timeout(400)
    assert page.evaluate("composer.project.panels.length") == 1
    bounds = page.locator(".upper-canvas").bounding_box()
    old = page.evaluate("({...composer.project.panels[0]})")
    page.mouse.move(bounds["x"] + 160, bounds["y"] + 60)
    page.mouse.down()
    page.mouse.move(bounds["x"] + 205, bounds["y"] + 90, steps=8)
    page.mouse.up()
    page.wait_for_function(f"composer.project.panels[0].x_pt > {old['x_pt'] + 10}")
    assert "Moved Panel" in page.locator("#status").inner_text()
    # Explicit insertion creates a separate, offset instance.
    page.get_by_role("button", name="+ Insert", exact=True).click()
    page.wait_for_function("composer.project.panels.length===2")
    assert page.evaluate("composer.project.panels[0].y_pt !== composer.project.panels[1].y_pt")
    # Native drag starts on the thumbnail and drops at live canvas coordinates.
    page.locator(".asset img").drag_to(page.locator(".upper-canvas"), target_position={"x": 210, "y": 230})
    page.wait_for_function("composer.project.panels.length===3")
    dropped = page.evaluate("composer.project.panels[2]")
    assert abs(dropped["x_pt"] - 140) < 2, dropped
    assert abs(dropped["y_pt"] - 230 / 1.5) < 2, dropped
    page.locator('[data-tool="pan"]').click()
    page.keyboard.press("v")
    assert page.locator('[data-tool="select"]').get_attribute("aria-pressed") == "true"
    assert not errors, errors
    page.screenshot(path="benchmarks/composer/drag-fixed.png")
    print(
        "PASS: pan reset, repeat-click selection, actual canvas drag, explicit insert, HTML thumbnail drop, V shortcut"
    )
    browser.close()
