"""Run state-preservation regressions against an isolated Composer server."""

import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("COMPOSER_TEST_URL", "http://127.0.0.1:8803")


def main():
    import tempfile
    import pymupdf

    with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
        source = Path(folder) / "figure.pdf"
        doc = pymupdf.open()
        doc.new_page(width=180, height=120).insert_text((30, 40), "Example")
        doc.save(source)
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1100})
        page.goto(BASE, wait_until="networkidle")
        page.wait_for_function("window.composer && composer.pid")
        page.set_input_files("#pdf-input", str(source))
        page.wait_for_function("Object.keys(composer.project.sources).length === 1")
        page.evaluate("composer.addPanel(Object.keys(composer.project.sources)[0], 20, 20)")
        page.wait_for_function("composer.project.panels.length === 1")
        page.select_option("#mode", "proportional")
        page.click("#apply")
        page.wait_for_function("document.body.getAttribute('aria-busy') !== 'true'", timeout=120000)
        page.evaluate("document.querySelector('#tick-warning').close()")
        assert not page.locator("#operation-error").evaluate("e => e.open"), page.locator(
            "#operation-error-message"
        ).inner_text()
        assert page.evaluate("composer.project.panels[0].mode") == "proportional"
        page.evaluate("""() => {const p=composer.project.panels[0];
            p.layout_config={mode:'flexible_height',annotations:{mode:'smart',locked:['label'],positions:{label:[1,2]},targets:{label:[3,4]}}};
            composer.commit();} """)
        assert not page.locator("#operation-error").evaluate("e => e.open"), page.locator(
            "#operation-error-message"
        ).inner_text()
        page.uncheck("#optimize")
        page.click("#apply")
        page.wait_for_function("document.body.getAttribute('aria-busy') !== 'true'", timeout=120000)
        page.evaluate("document.querySelector('#tick-warning').close()")
        config = page.evaluate("composer.project.panels[0].layout_config")
        assert config["mode"] == "fixed"
        assert config["annotations"]["locked"] == ["label"]
        assert config["annotations"]["positions"] == {"label": [1, 2]}
        assert config["annotations"]["targets"] == {"label": [3, 4]}
        page.evaluate("composer.project.panels[0].locked=true;composer.commit()")
        before = page.evaluate("JSON.stringify(composer.project.panels[0])")
        page.evaluate("composer.addPanel(Object.keys(composer.project.sources)[0], 100, 100)")
        page.fill("#font-min", "6")
        page.click("#apply-all")
        page.wait_for_function("document.body.getAttribute('aria-busy') !== 'true'", timeout=120000)
        page.evaluate("document.querySelector('#tick-warning').close()")
        assert page.evaluate("JSON.stringify(composer.project.panels[0])") == before
        page.fill("#rotation", "12")
        page.press("#rotation", "Tab")
        page.wait_for_function("composer.project.panels[1].rotation_deg === 12")
        center = page.evaluate(
            "[composer.project.panels[1].x_pt+composer.project.panels[1].width_pt/2,composer.project.panels[1].y_pt+composer.project.panels[1].height_pt/2]"
        )
        page.fill("#w", "60")
        page.press("#w", "Tab")
        page.wait_for_function("Math.abs(composer.project.panels[1].width_pt-60*72/25.4)<0.001")
        after = page.evaluate(
            "[composer.project.panels[1].x_pt+composer.project.panels[1].width_pt/2,composer.project.panels[1].y_pt+composer.project.panels[1].height_pt/2]"
        )
        assert max(abs(a - b) for a, b in zip(center, after)) < 1e-8
        print(
            json.dumps(
                {"proportional": "PASS", "annotations": "PASS", "locked": "PASS", "resize_center": "PASS"}
            )
        )
        browser.close()


if __name__ == "__main__":
    main()
