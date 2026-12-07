"""Immediate progress feedback and recovery for preview and export requests."""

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
    page.locator("#work-overlay").wait_for(state="hidden")
    page.locator("#new").click()
    page.locator("#work-overlay").wait_for(state="hidden")
    page.locator("#pdf-input").set_input_files(str(pdf))
    page.locator("#work-overlay").wait_for(state="hidden")
    page.locator(".asset img").click()
    page.locator("#work-overlay").wait_for(state="hidden")
    assert page.locator("#optimize").is_checked()
    page.evaluate("""() => {
      const original = window.fetch;
      window.fetch = async (url, options) => {
        if (String(url).endsWith('/preview') && options?.method === 'POST') {
          await new Promise(r => setTimeout(r, 1200));
          return new Response(JSON.stringify({job_id:'busy-test'}));
        }
        if (String(url).endsWith('/jobs/busy-test')) {
          const p = composer.project.panels[0];
          return new Response(JSON.stringify({status:'done',result:{size:[p.width_pt,p.height_pt],preview:`/api/projects/${composer.pid}/sources/${p.source_id}/preview`}}));
        }
        if (String(url).endsWith('/export')) {
          await new Promise(r => setTimeout(r, 1200));
          return new Response(JSON.stringify({detail:'Simulated export failure'}),{status:500});
        }
        return original(url,options);
      };
    }""")
    page.locator("#apply").click()
    page.locator("#work-overlay").wait_for(state="visible")
    assert page.evaluate('document.querySelector("main").inert')
    page.keyboard.press("Delete")
    assert page.evaluate("composer.project.panels.length") == 1
    page.locator("#work-overlay").wait_for(state="hidden")
    assert page.evaluate("composer.project.panels[0].layout_config.mode") == "flexible_height"
    page.locator("#export").click()
    page.locator("#work-overlay").wait_for(state="visible")
    page.locator("#work-overlay").wait_for(state="hidden")
    page.locator("#operation-error[open]").wait_for()
    assert "Simulated export failure" in page.locator("#operation-error-message").inner_text()
    assert "Simulated export failure" in page.locator("#status").inner_text()
    assert not page.evaluate('document.querySelector("main").inert')
    assert page.locator("#export").is_enabled()
    print("PASS: default optimization, immediate Apply/export spinner, editing blocked, success/error unlock")
    browser.close()
