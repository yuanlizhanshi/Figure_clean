"""Keep visible panels on screen while drag redraw images are unavailable."""

from pathlib import Path
from playwright.sync_api import sync_playwright

pdf = Path(
    "archive/2026-12-04/test_pdf/nb4_real_v2_baseline/inputs/Figure2/Day0_Protein_vs_TE_highlight.pdf"
).resolve()
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1600, "height": 1050})
    page.goto("http://127.0.0.1:8765")
    page.wait_for_load_state("networkidle")
    page.wait_for_function("window.composer?.project")
    page.locator("#new").click()
    page.wait_for_timeout(300)
    page.locator("#pdf-input").set_input_files(str(pdf))
    page.locator(".asset img").wait_for()
    page.locator(".asset img").click()
    page.wait_for_function("composer.canvas.getObjects().some(o=>o.panelId)")
    # Simulate an unavailable preview during a real mouse drag.
    page.route("**/sources/*/preview", lambda route: route.abort())
    rect = page.locator(".upper-canvas").bounding_box()
    center = page.evaluate("composer.canvas.getActiveObject().getCenterPoint()")
    x, y = rect["x"] + center["x"] * 1.5, rect["y"] + center["y"] * 1.5
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 30, y + 20, steps=5)
    page.mouse.up()
    page.wait_for_timeout(800)
    assert page.evaluate("composer.canvas.getObjects().filter(o=>o.panelId).length") == 1, (
        "Drag cleared the entire canvas"
    )
    page.screenshot(path="benchmarks/composer/redraw-preserved.png")
    print("PASS: panel remains visible after dragging with preview requests unavailable")
    browser.close()
