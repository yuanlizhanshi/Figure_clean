"""A single upload flow backed exclusively by the packaged export CLI."""

import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid
import zipfile

import pymupdf
import streamlit as st


@st.dialog("处理参数", width="large")
def parameters(count, sizes):
    st.caption("确认后开始处理；原始文件保持不变。")
    pages = st.multiselect("处理页面", range(1, count + 1), default=list(range(1, count + 1)))
    with st.expander("PDF 清理", expanded=True):
        a, b = st.columns(2)
        backgrounds = a.checkbox("清理白色背景", value=True)
        duplicates = b.checkbox("清理重复路径", value=True)
        clipping = a.checkbox("释放文字裁剪蒙版", value=True)
        st.caption("自动恢复连续文字和上下标；保留必要的图形裁剪。")
    with st.expander("字体与字号", expanded=True):
        family = st.text_input("全局字体（留空保留原字体）", placeholder="Arial")
        a, b = st.columns(2)
        low = a.checkbox("设置最小字号")
        high = b.checkbox("设置最大字号")
        minimum = a.number_input("最小字号（pt）", min_value=0.5, value=6.0, step=0.5, disabled=not low)
        maximum = b.number_input("最大字号（pt）", min_value=0.5, value=12.0, step=0.5, disabled=not high)
        st.caption("范围内字号不变；上下标保持相对大小。修改字体或字号会重新排版文字。")
    with st.expander("画板尺寸"):
        resize = st.checkbox("自定义画板尺寸")
        a, b = st.columns(2)
        width = a.number_input(
            "画板宽度（pt）", min_value=1.0, value=float(max(w for w, h in sizes)), disabled=not resize
        )
        height = b.number_input(
            "画板高度（pt）", min_value=1.0, value=float(max(h for w, h in sizes)), disabled=not resize
        )
        st.caption("只扩展画板，内容尺寸与左上角位置不变；不裁切、不拉伸。1 pt = 1/72 英寸。")
    errors = []
    if not pages:
        errors.append("请至少选择一页")
    if low and high and minimum > maximum:
        errors.append("最小字号不能大于最大字号")
    if resize and any(width < sizes[p - 1][0] or height < sizes[p - 1][1] for p in pages):
        errors.append("画板不能小于所选页面的原始尺寸")
    for error in errors:
        st.error(error)
    if st.button("确定并开始处理", type="primary", disabled=bool(errors), width="stretch"):
        st.session_state.job = dict(
            pages=pages,
            font=family.strip(),
            minimum=minimum if low else None,
            maximum=maximum if high else None,
            backgrounds=backgrounds,
            duplicates=duplicates,
            clipping=clipping,
            width=width if resize else None,
            height=height if resize else None,
        )
        st.session_state.pending = True
        st.rerun()


def process(data, name, job):
    log = Path(os.environ.get("FIGURECLEAN_LOG_DIR", "logs")).resolve() / ("web-" + uuid.uuid4().hex + ".log")
    st.session_state.log_path = str(log)
    options = ["--log", str(log), "--pages", ",".join(map(str, job["pages"]))]
    for option, key in [
        ("font", "font"),
        ("min-font-size", "minimum"),
        ("max-font-size", "maximum"),
        ("canvas-width", "width"),
        ("canvas-height", "height"),
    ]:
        if job[key] is not None and job[key] != "":
            options += ["--" + option, str(job[key])]
    for option, key in [
        ("remove-backgrounds", "backgrounds"),
        ("remove-duplicates", "duplicates"),
        ("release-text-clipping", "clipping"),
    ]:
        options.append("--" + ("" if job[key] else "no-") + option)
    with tempfile.TemporaryDirectory(prefix="figureclean-web-") as tmp:
        tmp = Path(tmp)
        source = tmp / "input.pdf"
        source.write_bytes(data)
        suffix = ".ai" if len(job["pages"]) == 1 else ".zip"
        target, report = tmp / ("result" + suffix), tmp / "report.json"
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "figureclean.cli",
                "export-ai",
                str(source),
                "--output",
                str(target),
                "--report",
                str(report),
                *options,
            ],
            capture_output=True,
            text=True,
            timeout=1800,
        )
        if result.returncode:
            raise RuntimeError((result.stderr or result.stdout)[-4000:])
        return dict(
            data=target.read_bytes(), report=report.read_bytes(), name=Path(name).stem + "_clean" + suffix
        )


def render():
    uploaded = st.file_uploader("上传 PDF", type=["pdf"], key="upload", label_visibility="collapsed")
    if uploaded is None:
        for key in ("upload_digest", "result", "error", "log_path", "pending"):
            st.session_state.pop(key, None)
        return
    data = uploaded.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            sizes = [(p.rect.width, p.rect.height) for p in doc]
    except Exception as exc:
        st.error(f"无法读取 PDF：{exc}")
        return
    new = st.session_state.get("upload_digest") != digest
    if new:
        for key in ("result", "error", "log_path", "pending"):
            st.session_state.pop(key, None)
        st.session_state.upload_digest = digest
    adjust = st.button("调整参数", icon="⚙️")
    if new or adjust:
        parameters(len(sizes), sizes)
    if st.session_state.pop("pending", False):
        st.session_state.pop("result", None)
        st.session_state.pop("error", None)
        try:
            with st.spinner("正在清理 PDF、恢复文字并生成 AI，请稍候…", show_time=True):
                st.session_state.result = process(data, uploaded.name, st.session_state.job)
        except Exception as exc:
            st.session_state.error = f"处理未完成：{exc}"
    if st.session_state.get("error"):
        st.error(st.session_state.error)
    result = st.session_state.get("result")
    if result:
        st.success("处理完成，请预览后下载。")
        report = json.loads(result["report"])
        page_index = st.selectbox(
            "预览页面",
            range(len(report["pages"])),
            format_func=lambda i: f"第 {report['pages'][i]['page']} 页",
        )
        rendered = result["data"]
        if result["name"].endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(rendered)) as archive:
                rendered = archive.read(report["pages"][page_index]["file"])
        with pymupdf.open(stream=rendered, filetype="pdf") as doc:
            dpi = 300
            # Bound preview allocation for large scientific canvases.
            scale = min(dpi / 72, (20_000_000 / (doc[0].rect.width * doc[0].rect.height)) ** 0.5)
            st.image(
                doc[0].get_pixmap(matrix=pymupdf.Matrix(scale, scale)).tobytes("png"),
                caption="处理结果 · PDF 兼容预览",
            )
        st.download_button(
            "下载 AI 文件包" if result["name"].endswith(".zip") else "下载结构化 AI",
            result["data"],
            result["name"],
            mime="application/octet-stream",
            type="primary",
            width="stretch",
        )
        with st.expander("转换报告"):
            st.caption("已检查原生编辑记录；本次处理未调用 Illustrator。")
            st.download_button("下载转换报告", result["report"], "report.json", mime="application/json")
    log = Path(st.session_state.log_path) if st.session_state.get("log_path") else None
    if log and log.exists():
        with st.expander("转换日志"):
            st.code(log.read_text(encoding="utf-8")[-12000:], language="text")
            st.download_button("下载完整日志", log.read_bytes(), log.name, mime="text/plain")
