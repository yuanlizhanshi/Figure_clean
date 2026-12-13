"""Browser crop, batch trim, project round trip and native mask regression."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
from playwright.sync_api import sync_playwright

from figureclean.backends.proof_export import native_structure


def main():
    with TemporaryDirectory() as directory, sync_playwright() as pw:
        folder = Path(directory)
        source = folder / "crop.pdf"
        with pymupdf.open() as doc:
            page = doc.new_page(width=200, height=100)
            page.insert_text((8, 20), "Hidden", fontsize=9)
            page.insert_text((84, 40), "Visible", fontsize=9)
            page.draw_rect((10, 55, 190, 80), color=None, fill=(1, 0, 0))
            doc.save(source)
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1500, "height": 980})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(os.environ["COMPOSER_TEST_URL"])
        page.wait_for_function("window.composer?.pid")
        page.set_input_files("#pdf-input", str(source))
        page.click(".asset img")
        page.wait_for_function("composer.canvas.getObjects().some(o=>o.panelId)")

        def panel():
            return page.evaluate("composer.project.panels[0]")

        initial = panel()
        page.click("#crop-auto")
        assert float(page.input_value("#crop-top")) > 2
        page.fill("#crop-pad", "2")
        assert float(page.input_value("#crop-top")) < 3
        page.click("#crop-cancel")
        assert panel() == initial
        page.click("#crop-edit")
        box = page.locator("#crop-view").bounding_box()
        page.keyboard.down("Shift")
        page.mouse.move(box["x"] + box["width"] * 0.25, box["y"] + box["height"] * 0.1)
        page.mouse.down()
        page.mouse.move(box["x"] + box["width"] * 0.75, box["y"] + box["height"] * 0.9, steps=6)
        page.mouse.up()
        page.keyboard.up("Shift")
        page.click("#crop-apply")
        cropped = panel()
        assert abs(cropped["width_pt"] - 100) < 1
        assert abs(cropped["x_pt"] - initial["x_pt"] - 50) < 1
        page.click("#undo")
        assert panel() == initial
        page.click("#redo")
        assert panel() == cropped
        page.click("#crop-reset")
        for key in ("width_pt", "height_pt", "x_pt", "y_pt"):
            assert abs(panel()[key] - initial[key]) < 1e-6
        page.click("#duplicate")
        page.evaluate("composer.selected(composer.project.panels.map(p=>p.id))")
        page.click("#crop-auto")
        page.click("#crop-next")
        page.click("#crop-full")
        page.click("#crop-apply")
        assert panel().get("crop")
        assert not page.evaluate("composer.project.panels[1].crop")
        page.click("#undo")
        page.click("#undo")
        page.click("#undo")
        assert panel() == cropped
        with page.expect_download() as download:
            page.click("#save")
        saved = folder / "saved.figureclean"
        download.value.save_as(saved)
        old = page.evaluate("composer.pid")
        page.set_input_files("#project-input", str(saved))
        page.wait_for_function("id=>composer.pid!==id && !document.querySelector('main').inert", arg=old)
        assert panel() == cropped
        page.evaluate("composer.selected([composer.project.panels[0].id])")
        page.select_option("#mode", "scientific")
        page.uncheck("#optimize")
        page.click("#apply")
        page.wait_for_function("!document.querySelector('main').inert", timeout=120000)
        assert not page.is_visible("#operation-error"), page.inner_text("#operation-error-message")
        assert abs(panel()["width_pt"] - cropped["width_pt"]) < 0.01
        if page.is_visible("#tick-warning"):
            page.click("#tick-warning button")
        page.click("#export")
        page.wait_for_selector("#result[open],#operation-error[open]", timeout=180000)
        assert page.is_visible("#result"), page.inner_text("#operation-error-message")
        with page.expect_download() as download:
            page.get_by_text("Download AI", exact=True).click()
        ai = folder / "crop.ai"
        download.value.save_as(ai)
        assert native_structure(ai)["clipping_mask_count"] == 1
        with pymupdf.open(ai) as pdf:
            pixels = pdf[0].get_pixmap()
            assert pixels.pixel(30, 80) == (255, 255, 255)
            assert pixels.pixel(100, 80) == (255, 0, 0)
            assert pixels.pixel(180, 80) == (255, 255, 255)
            assert "Visible" in pdf[0].get_text()
            assert "Hidden" not in pdf[0].get_text()
        assert not errors, errors
        browser.close()
        print("PASS: crop, reset, undo, batch, save/reopen, scientific preview and native AI")


if __name__ == "__main__":
    main()
