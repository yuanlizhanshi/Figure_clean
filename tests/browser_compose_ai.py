"""Optional browser integration with installed native engines and synthetic PDFs.

Run against figureclean web with FIGURECLEAN_TEST_URL and FIGURECLEAN_TEST_FONT.
"""

import json
import os
import re
from pathlib import Path
import tempfile

import pymupdf
from playwright.sync_api import sync_playwright, expect
from figureclean.validation.browser import launch_chromium
from figureclean.backends.proof_export import native_check

font = Path(os.environ.get("FIGURECLEAN_TEST_FONT", "/mnt/c/Windows/Fonts/arial.ttf"))
with tempfile.TemporaryDirectory() as temp, sync_playwright() as p:
    temp = Path(temp)
    files = []
    for i in range(2):
        source = temp / f"synthetic{i}.pdf"
        with pymupdf.open() as doc:
            for j in range(i + 1):
                page = doc.new_page(width=180 + i * 40, height=120 + j * 30)
                page.insert_font(fontname="F1", fontfile=str(font))
                page.insert_text((20, 40), f"Panel {i + 1} page {j + 1}", fontname="F1", fontsize=12)
            doc.save(source)
        files.append(str(source))
    browser = launch_chromium(p)
    page = browser.new_page()
    page.goto(os.environ.get("FIGURECLEAN_TEST_URL", "http://127.0.0.1:8501"))
    page.get_by_role("heading", name="保留图形，理清结构。").wait_for()
    page.get_by_text("PDF 拼图", exact=True).click()
    page.locator("input[type=file][multiple]").set_input_files(files)
    expect(page.get_by_role("button", name="移除", exact=True)).to_have_count(3)
    page.get_by_role("button", name="↑", exact=True).nth(2).click()
    expect(page.get_by_text("2. synthetic1.pdf · 第 2 页", exact=True)).to_be_visible()
    page.get_by_role("button", name="移除", exact=True).nth(1).click()
    expect(page.get_by_role("button", name="移除", exact=True)).to_have_count(2)
    page.get_by_role("button", name="排版与处理参数").click()
    dialog = page.get_by_role("dialog")
    confirm = dialog.get_by_role("button", name="确定并开始拼图")
    expect(confirm).to_be_enabled(timeout=30000)
    dialog.get_by_label("列数", exact=True).fill("1")
    dialog.get_by_label("列数", exact=True).press("Enter")
    expect(dialog.get_by_text(re.compile(r"排版草图 · 87\.6"))).to_be_visible(timeout=30000)
    expect(confirm).to_be_enabled(timeout=30000)
    confirm.click()
    expect(dialog).not_to_be_visible(timeout=30000)
    download_button = page.get_by_role("button", name="下载拼图 AI", exact=True)
    download_button.wait_for(timeout=180000)
    assert not page.locator('[data-testid="stException"]').count()
    with page.expect_download() as download:
        download_button.click()
    output = temp / "composed.ai"
    download.value.save_as(output)
    native_check(output, 4)
    with pymupdf.open(output) as doc:
        assert len(doc) == 1
        text = doc[0].get_text().replace("\u00a0", " ")
        assert "Panel 1 page 1" in text and "Panel 2 page 1" in text
    if not page.get_by_role("button", name="下载拼图报告").is_visible():
        page.get_by_text("拼图报告", exact=True).click()
    with page.expect_download() as download:
        page.get_by_role("button", name="下载拼图报告").click()
    report = temp / "report.json"
    download.value.save_as(report)
    assert json.loads(report.read_text())["config"]["columns"] == 1
    page.get_by_role("button", name="排版与处理参数").click()
    expect(confirm).to_be_enabled(timeout=30000)
    dialog.get_by_label("列数", exact=True).fill("2")
    dialog.get_by_label("列数", exact=True).press("Enter")
    expect(dialog.get_by_text(re.compile(r"排版草图 · 156\.1"))).to_be_visible(timeout=30000)
    confirm.click()
    expect(dialog).not_to_be_visible(timeout=30000)
    download_button.wait_for(timeout=180000)
    if not page.get_by_role("button", name="下载拼图报告").is_visible():
        page.get_by_text("拼图报告", exact=True).click()
    with page.expect_download() as download:
        page.get_by_role("button", name="下载拼图报告").click()
    download.value.save_as(report)
    assert all(panel["cached"] for panel in json.loads(report.read_text())["layout"]["panels"])
    assert json.loads(report.read_text())["config"]["columns"] == 2
    page.get_by_role("button", name="移除", exact=True).first.click()
    expect(download_button).to_have_count(0)
    broken = temp / "broken.pdf"
    broken.write_bytes(b"not a PDF")
    page.locator("input[type=file][multiple]").set_input_files([files[0], str(broken)])
    expect(page.get_by_text(re.compile("broken.pdf: PDF inspection failed"))).to_be_visible()
    expect(download_button).to_have_count(0)
    page.reload()
    page.get_by_role("heading", name="保留图形，理清结构。").wait_for()
    print(
        "PASS: multi-page upload, order/remove, dialog, CLI export, native AI, layout cache reuse, stale result removal, reload"
    )
    browser.close()
