"""Exercise the isolated preview/export pipeline through the Composer UI."""

import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

base = os.environ.get("FIGURECLEAN_TEST_URL", "http://127.0.0.1:8766")
pdf = Path(
    "archive/2026-12-04/test_pdf/nb4_real_v2_baseline/inputs/Figure2/Day0_Protein_vs_TE_highlight.pdf"
).resolve()
out = Path(".figureclean-work/browser-worker-validation")
out.mkdir(parents=True, exist_ok=True)
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1600, "height": 1050}, accept_downloads=True)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(base)
    page.wait_for_load_state("networkidle")
    page.wait_for_function("window.composer?.project")
    page.locator("#work-overlay").wait_for(state="hidden")
    page.locator("#pdf-input").set_input_files(str(pdf))
    page.locator("#work-overlay").wait_for(state="hidden")
    page.locator(".asset img").click()
    page.locator("#work-overlay").wait_for(state="hidden")
    page.locator("#mode").select_option("scientific")
    page.locator("#font-min").fill("5")
    page.locator("#font-max").fill("8")
    page.locator("#apply").click()
    page.locator("#work-overlay").wait_for(state="visible")
    page.locator("#work-overlay").wait_for(state="hidden", timeout=240000)
    assert page.locator("#status").inner_text().startswith("Panel ready"), page.locator(
        "#status"
    ).inner_text()
    with page.expect_response(
        lambda response: response.request.method == "POST" and response.url.endswith("/export")
    ) as submitted:
        page.locator("#export").click()
    cancelled_job = submitted.value.json()["job_id"]
    page.locator("#cancel-work").wait_for(state="visible")
    page.locator("#cancel-work").click()
    page.locator("#work-overlay").wait_for(state="hidden", timeout=30000)
    page.locator("#operation-error[open]").wait_for()
    assert "cancel" in page.locator("#operation-error-message").inner_text().lower()
    cancelled = page.request.get(f"{base}/api/jobs/{cancelled_job}").json()
    assert cancelled["status"] == "cancelled", cancelled
    assert "result" not in cancelled
    assert page.locator("#result[open]").count() == 0
    page.locator("#operation-error button").click()
    page.locator("#export").click()
    page.locator("#work-overlay").wait_for(state="visible")
    page.locator("#result[open]").wait_for(timeout=240000)
    link = page.get_by_text("Download AI", exact=True)
    url = link.get_attribute("href")
    with page.expect_download() as pending:
        link.click()
    pending.value.save_as(out / "worker-export.ai")
    pid = page.evaluate("composer.pid")
    project = page.evaluate("composer.project")
    project["panels"][0]["x_pt"] += 1
    response = page.request.put(f"{base}/api/projects/{pid}", data=project)
    assert response.ok, response.text()
    response = page.request.get(base + url if url.startswith("/") else url)
    assert response.status == 422, response.text()[:200]
    assert "Project changed" in response.text()
    assert not errors, errors
    page.screenshot(path=str(out / "composer.png"), full_page=True)
    (out / "result.json").write_text(
        json.dumps(
            dict(
                passed=True,
                project_id=pid,
                checks=[
                    "real worker preview",
                    "real native export",
                    "busy feedback",
                    "real export cancellation without result publication",
                    "successful retry after cancellation",
                    "validated AI download",
                    "stale download rejected",
                ],
                errors=errors,
            ),
            indent=2,
        )
    )
    browser.close()
