"""Independent browser checks for Composer audit findings. Use an isolated server."""

import os
import tempfile
import unittest
from pathlib import Path

import pymupdf
from playwright.sync_api import sync_playwright


class ComposerAudit(unittest.TestCase):
    def setUp(self):
        driver = sync_playwright().start()
        self.addCleanup(driver.stop)
        browser = driver.chromium.launch()
        self.addCleanup(browser.close)
        self.page = browser.new_page(viewport={"width": 1500, "height": 1100})
        self.page.goto(os.environ["COMPOSER_TEST_URL"])
        self.page.wait_for_function("window.composer?.pid && !document.querySelector('main').inert")

    def test_partial_import_is_visible(self):
        with tempfile.TemporaryDirectory() as folder:
            good = Path(folder) / "two.pdf"
            bad = Path(folder) / "bad.pdf"
            with pymupdf.open() as doc:
                doc.new_page()
                doc.new_page()
                doc.save(good)
            bad.write_bytes(b"bad")
            self.page.set_input_files("#pdf-input", [str(good), str(bad)])
            self.page.wait_for_selector("#operation-error[open]")
            self.assertEqual(self.page.locator(".asset").count(), 2)
            self.assertIn("bad.pdf", self.page.inner_text("#operation-error-message"))
            self.assertEqual(self.page.input_value("#pdf-input"), "")
            self.page.reload()
            self.page.wait_for_function("document.querySelectorAll('.asset').length === 2")

    def test_label_draft_survives_size_change(self):
        page = self.page
        page.click('[data-shape="text"]')
        page.fill("#label-text", "R = 10−4")
        page.fill("#label-size", "10")
        page.click("#label-edit")
        self.assertEqual(page.evaluate("composer.project.shapes[0].text"), "R = 10−4")

    def test_import_waits_for_new_project(self):
        page = self.page
        old = page.evaluate("composer.pid")
        page.evaluate("""() => {
            const original = window.fetch;
            window.fetch = async (url, options) => {
                if (url === "/api/projects" && options?.method === "POST")
                    await new Promise(resolve => setTimeout(resolve, 500));
                return original(url, options);
            };
        }""")
        page.click("#new")
        with pymupdf.open() as doc:
            doc.new_page()
            page.set_input_files(
                "#pdf-input", {"name": "new.pdf", "mimeType": "application/pdf", "buffer": doc.tobytes()}
            )
        page.wait_for_function("!document.querySelector('main').inert")
        self.assertNotEqual(old, page.evaluate("composer.pid"))
        self.assertEqual(page.locator(".asset").count(), 1)
        self.assertEqual(
            page.request.get(f"{os.environ['COMPOSER_TEST_URL']}/api/projects/{old}").json()["project"][
                "sources"
            ],
            {},
        )

    def test_batch_reuses_only_matching_previews(self):
        page = self.page
        with pymupdf.open() as doc:
            doc.new_page(width=180, height=120).insert_text((30, 40), "Example")
            page.set_input_files(
                "#pdf-input", {"name": "example.pdf", "mimeType": "application/pdf", "buffer": doc.tobytes()}
            )
        page.wait_for_selector(".asset")
        page.evaluate("""async () => {
            const sid = Object.keys(composer.project.sources)[0];
            for (const x of [10, 200, 390]) composer.addPanel(sid, x, 10);
            const last = composer.project.panels[2];
            last.width_pt /= 2;
            last.height_pt /= 2;
            composer.commit();
            await composer.render();
        }""")
        requests = []
        page.on(
            "request",
            lambda r: requests.append(r) if r.method == "POST" and r.url.endswith("/preview") else None,
        )
        page.select_option("#mode", "proportional")
        page.click("#apply-all")
        page.wait_for_function("!document.querySelector('main').inert", timeout=120000)
        self.assertFalse(
            page.locator("#operation-error").is_visible(),
            page.locator("#operation-error-message").text_content(),
        )
        self.assertEqual(len(requests), 2)
        self.assertEqual(page.evaluate("composer.project.panels.map(p => p.width_pt)"), [180, 180, 90])
        self.assertEqual(page.evaluate("composer.project.panels.map(p => p.x_pt)"), [10, 200, 390])

    def test_immediate_export(self):
        page = self.page
        page.click('[data-shape="text"]')
        page.fill("#label-text", "ABCDEF")
        page.click("#label-edit")
        page.click("#export")
        page.wait_for_selector("#operation-error[open], #result[open]", timeout=180000)
        self.assertTrue(
            page.locator("#result").is_visible(), page.locator("#operation-error-message").text_content()
        )


if __name__ == "__main__":
    unittest.main()
