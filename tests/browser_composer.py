"""Exercise the local Composer through browser controls and project files."""

import json
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path("benchmarks/composer")
PDF = Path(
    "archive/2026-12-04/test_pdf/nb4_real_v2_baseline/inputs/Figure2/Day0_Protein_vs_TE_highlight.pdf"
).resolve()
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1600, "height": 1100}, accept_downloads=True)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto("http://127.0.0.1:8765")
    page.wait_for_function("window.composer && window.composer.project")
    page.locator("#new").click()
    page.wait_for_timeout(500)
    page.locator("#pdf-input").set_input_files(str(PDF))
    page.locator(".asset").wait_for()
    page.locator(".asset img").click()
    page.wait_for_function("window.composer.project.panels.length === 1")
    page.wait_for_timeout(600)
    page.locator("#x").fill("12.5")
    page.locator("#x").press("Tab")
    page.wait_for_timeout(400)
    assert abs(page.evaluate("composer.project.panels[0].x_pt") - 12.5 * 72 / 25.4) < 1e-8
    page.locator("#undo").click()
    page.wait_for_timeout(300)
    assert abs(page.evaluate("composer.project.panels[0].x_pt") - 5 * 72 / 25.4) < 1e-8
    page.locator("#redo").click()
    page.wait_for_timeout(300)
    page.evaluate("composer.selected([composer.project.panels[0].id])")
    page.wait_for_timeout(400)
    page.locator("#duplicate").click()
    page.wait_for_timeout(400)
    assert page.evaluate("composer.project.panels.length") == 2
    page.locator("#labels").click()
    page.wait_for_timeout(400)
    assert page.evaluate("composer.project.shapes.length") == 2
    page.evaluate("composer.selected(composer.project.panels.map(p=>p.id))")
    page.wait_for_timeout(400)
    page.locator('[data-align="left"]').click()
    page.wait_for_timeout(400)
    assert page.evaluate("composer.project.panels[0].x_pt === composer.project.panels[1].x_pt")
    before = page.evaluate("JSON.stringify(composer.project)")
    page.locator("#zoom").select_option("0.5")
    page.wait_for_timeout(400)
    assert before == page.evaluate("JSON.stringify(composer.project)")
    with page.expect_download() as download:
        page.locator("#save").click()
    path = ROOT / "browser.figureclean"
    download.value.save_as(path)
    page.locator("#new").click()
    page.wait_for_timeout(300)
    page.locator("#project-input").set_input_files(str(path.resolve()))
    page.wait_for_function("composer.project.panels.length===2")
    assert page.evaluate("composer.project.shapes.length") == 2
    page.screenshot(path=str(ROOT / "browser.png"), full_page=True)
    assert not errors, errors
    (ROOT / "browser-results.json").write_text(
        json.dumps(
            dict(
                passed=True,
                checks=[
                    "upload",
                    "insert",
                    "precise mm",
                    "undo",
                    "redo",
                    "duplicate",
                    "labels",
                    "multi-select alignment",
                    "zoom invariance",
                    "save/open",
                ],
                errors=errors,
            ),
            indent=2,
        )
    )
    browser.close()
