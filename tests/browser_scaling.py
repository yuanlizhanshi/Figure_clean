"""Optional real-backend browser acceptance: run against a local test server."""

import argparse
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

parser = argparse.ArgumentParser()
parser.add_argument("--url", default="http://127.0.0.1:8510")
parser.add_argument("--pdf", required=True)
parser.add_argument("--width-mm", type=float, default=183)
parser.add_argument("--min-font-size", type=float)
parser.add_argument("--layout", action="store_true")
args = parser.parse_args()
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    page.goto(args.url)
    page.wait_for_load_state("networkidle")
    page.get_by_text("尺寸与字体", exact=True).click()
    page.get_by_test_id("stFileUploader").filter(has_text="上传 PDF").wait_for()
    page.locator('.st-key-scale_upload input[type="file"]').set_input_files(args.pdf)
    dialog = page.get_by_role("dialog")
    dialog.wait_for()
    assert "原始页面" in dialog.inner_text()
    dialog.get_by_label("目标宽度", exact=True).fill(str(args.width_mm))
    dialog.get_by_label("目标宽度", exact=True).press("Tab")
    if args.min_font_size is not None:
        dialog.get_by_text("限制最终最小主字号", exact=True).click()
        dialog.get_by_label("最小主字号（pt）", exact=True).fill(str(args.min_font_size))
        dialog.get_by_label("最小主字号（pt）", exact=True).press("Tab")
    if args.layout:
        dialog.get_by_text("启用科研图约束布局", exact=True).click()
    dialog.get_by_role("button", name="确定并开始处理", exact=True).click()
    page.get_by_role("button", name="下载结构化 AI", exact=True).wait_for(timeout=180000)
    assert page.locator('[data-testid="stException"]').count() == 0
    with page.expect_download() as info:
        page.get_by_role("button", name="下载结构化 AI", exact=True).click()
    output = Path("tests/artifacts/scaling-browser.ai")
    output.parent.mkdir(parents=True, exist_ok=True)
    info.value.save_as(output)
    page.get_by_text("实际处理报告", exact=True).click()
    with page.expect_download() as info:
        page.get_by_role("button", name="下载诊断报告", exact=True).click()
    report = output.with_suffix(".json")
    info.value.save_as(report)
    result = json.loads(report.read_text())
    assert abs(result["actual_size_mm"][0] - args.width_mm) < 0.01
    assert result["native"]["private_records_valid"]
    if args.min_font_size is not None:
        assert min(t["final_body_size_pt"] for t in result["texts"]) >= args.min_font_size
        assert result["cleanup"]["options"]["remove_duplicates"]
    if args.layout:
        assert result["optimization"]["status"] == "feasible"
        assert not result["optimization"]["export_validation"]["collisions"]
    page.get_by_text("相同物理比例", exact=True).click()
    page.get_by_text("显示结果文字边界、锚点和画板", exact=True).click()
    page.screenshot(path="tests/artifacts/scaling-browser.png", full_page=True)
    assert page.locator('[data-testid="stException"]').count() == 0
    browser.close()
    print("Scaling upload/dialog/CLI/preview/AI/report/overlay acceptance passed")
