"""Auxiliary rich-text editing must survive native export without losing spaces."""

import os
from pathlib import Path
from playwright.sync_api import sync_playwright

root = Path("benchmarks/composer")
with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    page = b.new_page(viewport={"width": 1500, "height": 1100}, accept_downloads=True)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(os.environ.get("COMPOSER_TEST_URL", "http://127.0.0.1:8765"))
    page.wait_for_function("window.composer?.project")
    page.locator("#new").click()
    page.wait_for_timeout(300)
    page.locator('[data-shape="text"]').click()
    page.wait_for_timeout(300)
    page.locator("#label-text").fill("R = 10−4")
    page.locator("#label-size").fill("10")
    page.locator("#label-edit").click()
    page.wait_for_timeout(300)
    page.locator("#label-text").evaluate("(e)=>e.setSelectionRange(0,1)")
    page.locator('[data-text-style="italic"]').click()
    page.wait_for_timeout(300)
    page.locator("#label-text").evaluate("(e)=>e.setSelectionRange(6,8)")
    page.locator('[data-text-style="super"]').click()
    page.wait_for_timeout(300)
    assert page.evaluate("composer.project.shapes[0].runs[0].style") == "italic"
    page.locator("#export").click()
    page.locator("#result[open]").wait_for(timeout=120000)
    with page.expect_download() as d:
        page.get_by_text("Download AI", exact=True).click()
    d.value.save_as(root / "browser-richtext.ai")
    assert not errors, errors
    print("Auxiliary rich text browser → native AI passed")
    b.close()
