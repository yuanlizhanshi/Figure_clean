"""Browser-native export and scientific resize integration checks."""

import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path("benchmarks/composer")
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1600, "height": 1100}, accept_downloads=True)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(os.environ.get("COMPOSER_TEST_URL", "http://127.0.0.1:8765"))
    page.wait_for_function("window.composer?.project")
    page.locator("#project-input").set_input_files(str((ROOT / "Figure1.figureclean").resolve()))
    page.wait_for_function("composer.project.panels.length===4")
    page.locator("#zoom").select_option("1")
    page.wait_for_timeout(700)
    # Actual drag on a panel interior, followed by undo, restores canonical geometry.
    page.locator("#snap").uncheck()
    before = page.evaluate("JSON.stringify(composer.project.panels)")
    canvas = page.locator(".upper-canvas").bounding_box()
    page.mouse.move(canvas["x"] + 80, canvas["y"] + 100)
    page.mouse.down()
    page.mouse.move(canvas["x"] + 95, canvas["y"] + 110, steps=6)
    page.mouse.up()
    page.wait_for_timeout(500)
    assert before != page.evaluate("JSON.stringify(composer.project.panels)")
    page.locator("#undo").click()
    page.wait_for_timeout(400)
    assert before == page.evaluate("JSON.stringify(composer.project.panels)")
    page.locator("#export").click()
    page.locator("#result[open]").wait_for(timeout=240000)
    with page.expect_download() as download:
        page.get_by_text("Download AI", exact=True).click()
    download.value.save_as(ROOT / "browser-Figure1.ai")
    page.locator("#result button").click()
    # A scientific request must return a new preview from original PDF geometry.
    page.evaluate("composer.selected([composer.project.panels[0].id])")
    page.wait_for_timeout(400)
    page.locator("#mode").select_option("scientific")
    page.locator("#font-mode").select_option("preserve")
    page.locator("#apply").click()
    page.wait_for_function(
        "document.querySelector('#status').textContent.startsWith('Panel ready') || document.querySelector('#status').classList.contains('error')",
        timeout=180000,
    )
    assert page.locator("#status").inner_text().startswith("Panel ready"), page.locator(
        "#status"
    ).inner_text()
    assert page.evaluate("composer.project.panels[0].mode") == "scientific"
    page.screenshot(path=str(ROOT / "scientific-editor.png"), full_page=True)
    assert not errors, errors
    (ROOT / "browser-native-results.json").write_text(
        json.dumps(
            dict(
                passed=True,
                checks=[
                    "actual pointer drag",
                    "undo geometry",
                    "four-panel native AI download",
                    "scientific preserve-size preview",
                ],
                errors=errors,
            ),
            indent=2,
        )
    )
    browser.close()
