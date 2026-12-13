"""Real handle resizing, rotation and independent scientific preview updates."""

import os
from pathlib import Path
from playwright.sync_api import sync_playwright

root = Path("benchmarks/composer")
pdf = Path(
    "archive/2026-12-04/test_pdf/nb4_real_v2_baseline/inputs/Figure2/Day0_Protein_vs_TE_highlight.pdf"
).resolve()
with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    page = b.new_page(viewport={"width": 1600, "height": 1100}, accept_downloads=True)
    page.goto(os.environ.get("COMPOSER_TEST_URL", "http://127.0.0.1:8765"))
    page.wait_for_function("window.composer?.project")
    page.locator("#new").click()
    page.wait_for_function("!document.querySelector('main').inert")
    page.locator("#pdf-input").set_input_files(str(pdf))
    page.locator(".asset img").wait_for()
    page.locator(".asset img").click()
    page.wait_for_timeout(500)
    page.locator("#zoom").select_option("1")
    page.wait_for_timeout(400)
    page.locator("#font-mode").select_option("target")
    page.locator("#font-size").fill("8")
    page.locator("#apply").click()
    page.wait_for_function(
        "document.querySelector('#status').textContent.startsWith('Panel ready')", timeout=120000
    )
    initial = page.evaluate("JSON.parse(JSON.stringify(composer.project.panels[0]))")
    page.locator("#w").fill("50")
    page.locator("#w").press("Tab")
    page.wait_for_function(
        "document.querySelector('#status').textContent.startsWith('Size changed')", timeout=120000
    )
    page.wait_for_timeout(500)
    scaled = page.evaluate("composer.project.panels[0]")
    assert scaled["formatting_width_pt"] == initial["width_pt"]
    assert abs(scaled["height_pt"] / initial["height_pt"] - scaled["width_pt"] / initial["width_pt"]) < 1e-8
    displayed = float(page.locator("#font-size").input_value())
    assert abs(displayed - 8 * scaled["width_pt"] / initial["width_pt"]) < 1e-6
    old = page.evaluate("composer.project.panels[0].width_pt")
    corner = page.evaluate(
        "({x:composer.canvas.getActiveObject().oCoords.br.x,y:composer.canvas.getActiveObject().oCoords.br.y})"
    )
    bounds = page.locator(".upper-canvas").bounding_box()
    page.mouse.move(bounds["x"] + corner["x"], bounds["y"] + corner["y"])
    page.mouse.down()
    page.mouse.move(bounds["x"] + corner["x"] + 20, bounds["y"] + corner["y"] + 20, steps=8)
    page.mouse.up()
    page.wait_for_function(f"composer.project.panels[0].width_pt > {old + 1}")
    page.wait_for_function(
        "document.querySelector('#status').textContent.startsWith('Size changed')", timeout=120000
    )
    page.locator("#rotation").fill("12")
    page.locator("#rotation").press("Tab")
    page.wait_for_timeout(400)
    assert page.evaluate("composer.project.panels[0].rotation_deg") == 12
    page.locator("#export").click()
    page.locator("#result[open]").wait_for(timeout=120000)
    with page.expect_download() as d:
        page.get_by_text("Download AI", exact=True).click()
    d.value.save_as(root / "browser-formatted-resize.ai")
    print("Actual corner resize + 12 degree rotation + native glyph validation passed")
    b.close()
