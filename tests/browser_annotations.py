"""Exercise annotation modes, lock controls and transactional drag in Composer."""

import json
from pathlib import Path
from playwright.sync_api import sync_playwright

base = "http://127.0.0.1:8767"
out = Path(".figureclean-work/annotation-browser")
out.mkdir(exist_ok=True)
with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1600, "height": 1100})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base)
    page.wait_for_load_state("networkidle")
    page.wait_for_function("window.composer?.project")
    page.locator("#work-overlay").wait_for(state="hidden")
    page.locator("#pdf-input").set_input_files(
        str(Path(".figureclean-work/annotation-silac/original.pdf").resolve())
    )
    page.locator("#work-overlay").wait_for(state="hidden")
    page.locator(".asset img").click()
    page.locator("#work-overlay").wait_for(state="hidden")
    page.evaluate(
        """() => {const p=composer.project.panels[0];p.width_pt=50*72/25.4;p.height_pt=p.width_pt;composer.commit();composer.selected([p.id]);}"""
    )
    page.locator("#work-overlay").wait_for(state="hidden")
    page.locator("#mode").select_option("scientific")
    page.locator("#font-mode").select_option("proportional")
    page.locator("#font-min").fill("5")
    page.locator("#annotation-mode").select_option("smart")
    page.locator("#apply").click()
    page.locator("#work-overlay").wait_for(state="visible")
    page.locator("#work-overlay").wait_for(state="hidden", timeout=240000)
    assert page.locator("#status").inner_text().startswith("Panel ready"), page.locator(
        "#status"
    ).inner_text()
    page.get_by_text("Annotation controls", exact=True).click()
    page.locator("#annotation-id").select_option("text40")
    page.locator("#annotation-lock").click()
    page.locator("#work-overlay").wait_for(state="hidden")
    assert "text40" in page.evaluate("composer.project.panels[0].layout_config.annotations.locked")
    page.locator("#annotation-lock").click()
    page.locator("#work-overlay").wait_for(state="hidden")
    page.locator("#annotation-handles").check()
    page.locator("#work-overlay").wait_for(state="hidden")
    count = page.evaluate("composer.canvas.getObjects().filter(o=>o.annotationId).length")
    assert count == 9, count
    page.evaluate(
        """() => {const o=composer.canvas.getObjects().find(o=>o.annotationId==='text40');o.left+=1;composer.canvas.fire('object:modified',{target:o});}"""
    )
    page.locator("#work-overlay").wait_for(state="visible")
    page.locator("#work-overlay").wait_for(state="hidden", timeout=240000)
    assert page.locator("#status").inner_text().startswith("Panel ready"), page.locator(
        "#status"
    ).inner_text()
    assert "text40" in page.evaluate("composer.project.panels[0].layout_config.annotations.positions")
    assert not errors, errors
    page.screenshot(path=str(out / "composer.png"), full_page=True)
    (out / "report.json").write_text(
        json.dumps(
            dict(
                passed=True,
                annotation_handles=count,
                errors=errors,
                project=page.evaluate("composer.project"),
            ),
            indent=2,
        )
    )
    browser.close()
