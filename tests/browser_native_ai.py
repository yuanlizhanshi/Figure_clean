"""Optional installed-backend smoke test using synthetic text only.

Run against `figureclean web`: FIGURECLEAN_TEST_FONT=/path/to/arial.ttf python tests/browser_native_ai.py
Requires configured native backends, a licensed Arial font and Playwright Chromium.
"""

import os
from pathlib import Path
import tempfile
import pymupdf
from playwright.sync_api import sync_playwright, expect
from figureclean.validation.browser import launch_chromium
from figureclean.backends.proof_export import native_check

font = Path(os.environ.get("FIGURECLEAN_TEST_FONT", "/mnt/c/Windows/Fonts/arial.ttf"))
with tempfile.TemporaryDirectory() as temp, sync_playwright() as p:
    temp = Path(temp)
    source = temp / "synthetic.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=250, height=150)
        page.insert_font(fontname="F1", fontfile=str(font))
        page.insert_text((30, 70), "Hello world", fontname="F1", fontsize=12)
        doc.save(source)
    browser = launch_chromium(p)
    page = browser.new_page()
    page.goto(os.environ.get("FIGURECLEAN_TEST_URL", "http://127.0.0.1:8501"))
    page.get_by_role("heading", name="保留图形，理清结构。").wait_for()
    assert page.locator('[data-testid="stSidebar"]').count() == 0
    page.locator("input[type=file]").set_input_files(str(source))
    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible()
    assert not dialog.get_by_text("预览清晰度（DPI）").count()
    dialog.get_by_role("button", name="确定并开始处理").click()
    button = page.get_by_role("button", name="下载结构化 AI", exact=True)
    button.wait_for(timeout=180000)
    assert not page.get_by_role("button", name="下载当前页预览 PDF").count()
    with page.expect_download() as download:
        button.click()
    output = temp / "synthetic.ai"
    download.value.save_as(output)
    native_check(output, 1)
    assert not page.locator('[data-testid="stException"]').count()
    print("PASS: synthetic PDF -> dialog -> packaged CLI -> native AI download")
    browser.close()
