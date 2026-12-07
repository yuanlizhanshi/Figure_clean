"""Canvas selection owns keyboard shortcuts without deleting during text input."""

from pathlib import Path
from playwright.sync_api import sync_playwright

pdf = Path(
    "archive/2026-12-04/test_pdf/nb4_real_v2_baseline/inputs/Figure2/Day0_Protein_vs_TE_highlight.pdf"
).resolve()
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1600, "height": 1050})
    page.goto("http://127.0.0.1:8765")
    page.wait_for_function("window.composer?.project")
    page.locator("#new").click()
    page.wait_for_timeout(250)
    page.locator("#pdf-input").set_input_files(str(pdf))
    page.locator(".asset img").wait_for()
    page.locator(".asset img").click()
    page.wait_for_function("composer.canvas.getObjects().some(o=>o.panelId)")
    page.locator("#font").focus()
    page.keyboard.press("Delete")
    assert page.evaluate("composer.project.panels.length") == 1
    rect = page.locator(".upper-canvas").bounding_box()
    center = page.evaluate("composer.canvas.getActiveObject().getCenterPoint()")
    page.mouse.click(rect["x"] + center["x"] * 1.5, rect["y"] + center["y"] * 1.5)
    page.keyboard.press("Delete")
    page.wait_for_function("composer.project.panels.length === 0", timeout=3000)
    page.keyboard.press("Control+z")
    page.wait_for_function("composer.project.panels.length === 1")
    page.locator(".asset img").click()
    page.wait_for_function("composer.canvas.getActiveObject()")
    page.locator("#selection-lock").wait_for(state="visible")
    page.locator("#selection-lock").click()
    page.wait_for_function("composer.project.panels[0].locked === true")
    page.wait_for_function("composer.canvas.getActiveObject().lockMovementX === true")
    page.wait_for_function('document.querySelector("#selection-lock").textContent.includes("Locked")')
    before = page.evaluate("JSON.stringify(composer.project.panels[0])")
    rect = page.locator(".upper-canvas").bounding_box()
    center = page.evaluate("composer.canvas.getActiveObject().getCenterPoint()")
    x, y = rect["x"] + center["x"] * 1.5, rect["y"] + center["y"] * 1.5
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 40, y + 30, steps=5)
    page.mouse.up()
    assert page.evaluate("JSON.stringify(composer.project.panels[0])") == before
    page.locator("#selection-lock").click()
    page.wait_for_function("composer.canvas.getActiveObject().lockMovementX === false")
    page.wait_for_function('document.querySelector("#selection-lock").textContent.includes("Unlocked")')
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 40, y + 30, steps=5)
    page.mouse.up()
    page.wait_for_function("JSON.stringify(composer.project.panels[0]) !== " + repr(before))
    page.locator("#selection-lock").click()
    page.wait_for_function("composer.project.panels[0].locked === true")
    page.keyboard.press("Delete")
    page.wait_for_function("composer.project.panels.length === 0")
    print("PASS: input Delete is safe, canvas Delete removes panel, undo restores panel")
    browser.close()
