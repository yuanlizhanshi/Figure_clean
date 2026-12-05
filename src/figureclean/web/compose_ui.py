"""Composition UI: draft layouts locally, export only through the package CLI."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

import pymupdf
import streamlit as st

from figureclean.compose import ComposeConfig, expire_jobs, inputs_info, preview_composition


def clear_result():
    for key in ("compose_result", "compose_error"):
        st.session_state.pop(key, None)


def move_panel(index, delta):
    panels = st.session_state.compose_panels
    panels[index], panels[index + delta] = panels[index + delta], panels[index]
    clear_result()


def remove_panel(index):
    st.session_state.compose_panels.pop(index)
    clear_result()


def get_config():
    config = dict(st.session_state.get("compose_options", {}))
    config["panels"] = st.session_state.compose_panels
    return config


@st.cache_data(show_spinner=False, max_entries=8, ttl=3600)
def draft(paths, signature, config_json):
    return preview_composition(paths, json.loads(config_json))


@st.dialog("拼图参数", width="large")
def options_dialog():
    old = ComposeConfig(**get_config())
    cols = st.columns(4)
    columns = cols[0].number_input("列数", min_value=1, max_value=100, value=old.columns, step=1)
    gx = cols[1].number_input("横向间距（mm）", min_value=0.0, value=float(old.gap_x_mm))
    gy = cols[2].number_input("纵向间距（mm）", min_value=0.0, value=float(old.gap_y_mm))
    margin = cols[3].number_input("外边距（mm）", min_value=0.0, value=float(old.margin_mm))
    trim = st.checkbox("裁去外围白边", value=old.trim)
    st.caption("各图保持原始尺寸；左上对齐，自动计算画板大小。裁白边保留 1 mm 安全边距。")
    with st.expander("子图编号", expanded=True):
        labels = st.checkbox("显示子图编号", value=old.labels)
        a, b, c = st.columns(3)
        family = a.text_input("编号字体", value=old.label_font)
        size = b.number_input("编号字号（pt）", min_value=0.5, max_value=1296.0, value=float(old.label_size))
        case = c.selectbox(
            "编号大小写",
            ["lower", "upper"],
            index=0 if old.label_case == "lower" else 1,
            format_func=lambda x: "小写 a, b, c" if x == "lower" else "大写 A, B, C",
        )
        a, b = st.columns(2)
        bold = a.checkbox("编号粗体", value=old.label_bold)
        italic = b.checkbox("编号斜体", value=old.label_italic)
        st.caption("编号位于子图上方，与图中文字的字体和字号设置相互独立。")
    with st.expander("整组清理与字体"):
        clean = old.cleanup
        a, b = st.columns(2)
        backgrounds = a.checkbox("清理白色背景", value=clean.get("remove_backgrounds", True))
        duplicates = b.checkbox("清理重复路径", value=clean.get("remove_duplicates", True))
        clips = a.checkbox("释放文字裁剪蒙版", value=clean.get("release_text_clipping", True))
        font = st.text_input("图内全局字体（留空保留）", value=clean.get("font") or "")
        a, b = st.columns(2)
        low = a.checkbox("限制图内最小字号", value=bool(clean.get("min_font_size")))
        high = b.checkbox("限制图内最大字号", value=bool(clean.get("max_font_size")))
        minimum = a.number_input(
            "图内最小字号（pt）",
            min_value=0.5,
            value=float(clean.get("min_font_size") or 6),
            disabled=not low,
        )
        maximum = b.number_input(
            "图内最大字号（pt）",
            min_value=0.5,
            value=float(clean.get("max_font_size") or 12),
            disabled=not high,
        )
        st.caption("范围内字号不变，上下标保留比例；修改字体或字号会重新排版文字。")
    config = dict(
        columns=columns,
        gap_x_mm=gx,
        gap_y_mm=gy,
        margin_mm=margin,
        trim=trim,
        labels=labels,
        label_font=family,
        label_size=size,
        label_bold=bold,
        label_italic=italic,
        label_case=case,
        panels=st.session_state.compose_panels,
        cleanup=dict(
            font=font or None,
            min_font_size=minimum if low else None,
            max_font_size=maximum if high else None,
            remove_backgrounds=backgrounds,
            remove_duplicates=duplicates,
            release_text_clipping=clips,
        ),
    )
    valid = True
    try:
        ComposeConfig(**config)
        png, plan = draft(
            st.session_state.compose_paths,
            st.session_state.compose_digest,
            json.dumps(config, sort_keys=True),
        )
        st.image(
            png, caption=f"排版草图 · {plan['width'] / 72 * 25.4:.1f} × {plan['height'] / 72 * 25.4:.1f} mm"
        )
        st.caption("草图用于检查布局；文字清理与字体修改以处理完成后的预览为准。")
    except Exception as exc:
        st.error(str(exc))
        valid = False
    a, b = st.columns(2)
    if a.button("保存排版设置", disabled=not valid, width="stretch"):
        st.session_state.compose_options = config
        clear_result()
        st.rerun()
    if b.button("确定并开始拼图", type="primary", disabled=not valid, width="stretch"):
        st.session_state.compose_options = config
        st.session_state.compose_pending = True
        clear_result()
        st.rerun()


def execute():
    folder = Path(st.session_state.compose_folder)
    (folder / "owned.json").touch()
    config = get_config()
    job = folder / "job.json"
    job.write_text(json.dumps(dict(inputs=st.session_state.compose_paths, config=config)), encoding="utf-8")
    target, report = folder / "composed.ai", folder / "report.json"
    # Never expose a previous file after a failed attempt.
    for path in (target, report):
        path.unlink(missing_ok=True)
    logroot = Path(os.environ.get("FIGURECLEAN_LOG_DIR", "logs")).resolve()
    logroot.mkdir(parents=True, exist_ok=True)
    log = logroot / ("compose-web-" + uuid.uuid4().hex + ".log")
    st.session_state.compose_log = str(log)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "figureclean.cli",
            "compose-ai",
            "--job",
            str(job),
            "--output",
            str(target),
            "--report",
            str(report),
            "--log",
            str(log),
            "--cache-dir",
            str(folder / "cache"),
        ],
        capture_output=True,
        text=True,
        timeout=3600,
    )
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout)[-5000:])
    st.session_state.compose_result = dict(data=target.read_bytes(), report=report.read_bytes())


def render():
    uploads = st.file_uploader("上传多个 PDF", type=["pdf"], accept_multiple_files=True, key="compose_upload")
    if not uploads:
        if st.session_state.get("compose_folder"):
            shutil.rmtree(st.session_state.compose_folder, ignore_errors=True)
        for key in list(st.session_state):
            if key.startswith("compose_") and key != "compose_upload":
                del st.session_state[key]
        st.info("选择多个 PDF，全部页面会自动加入；每张图保持原始大小。")
        return
    signature = hashlib.sha256(
        b"".join(hashlib.sha256(u.getvalue()).digest() + u.name.encode() for u in uploads)
    ).hexdigest()
    if signature != st.session_state.get("compose_digest"):
        root = Path(os.environ.get("FIGURECLEAN_ROOT", Path.cwd())).resolve()
        work = Path(os.environ.get("FIGURECLEAN_WORKDIR", root / ".figureclean-work"))
        work.mkdir(parents=True, exist_ok=True)
        expire_jobs(work)
        if st.session_state.get("compose_folder"):
            shutil.rmtree(st.session_state.compose_folder, ignore_errors=True)
        folder = work / ("compose-job-" + uuid.uuid4().hex)
        folder.mkdir()
        (folder / "owned.json").write_text("{}")
        paths = []
        for i, upload in enumerate(uploads):
            sub = folder / str(i)
            sub.mkdir()
            path = sub / Path(upload.name).name
            path.write_bytes(upload.getvalue())
            paths.append(str(path))
        st.session_state.compose_folder = str(folder)
        st.session_state.compose_digest = signature
        st.session_state.compose_paths = paths
        st.session_state.compose_options = {}
        st.session_state.pop("compose_log", None)
        st.session_state.pop("compose_pending", None)
        clear_result()
        try:
            _, info = inputs_info(paths, ComposeConfig())
            st.session_state.compose_panels = [dict(source=p["source"], page=p["page"]) for p in info]
        except Exception as exc:
            st.session_state.compose_panels = []
            st.session_state.compose_error = str(exc)
    if st.session_state.get("compose_error"):
        st.error(st.session_state.compose_error)
    panels = st.session_state.compose_panels
    st.subheader("排列子图")
    for i, panel in enumerate(panels):
        name = Path(st.session_state.compose_paths[panel["source"]]).name
        text, up, down, remove = st.columns([7, 1, 1, 1])
        text.text(f"{i + 1}. {name} · 第 {panel['page']} 页")
        up.button("↑", key=f"up{i}", help="上移", disabled=i == 0, on_click=move_panel, args=(i, -1))
        down.button(
            "↓", key=f"down{i}", help="下移", disabled=i == len(panels) - 1, on_click=move_panel, args=(i, 1)
        )
        remove.button("移除", key=f"remove{i}", on_click=remove_panel, args=(i,))
    if panels and st.button("排版与处理参数", type="primary"):
        options_dialog()
    progress = st.empty()
    output_area = st.empty()
    if panels and st.session_state.pop("compose_pending", False):
        clear_result()
        output_area.empty()
        try:
            with progress.container():
                with st.spinner("正在逐页恢复文字并生成拼图 AI，请稍候…", show_time=True):
                    execute()
        except Exception as exc:
            st.session_state.compose_error = f"拼图未完成：{exc}"
            st.error(st.session_state.compose_error)
    with output_area.container():
        render_output(panels, signature)


def render_output(panels, signature):
    if panels and not st.session_state.get("compose_result"):
        try:
            png, plan = draft(
                st.session_state.compose_paths, signature, json.dumps(get_config(), sort_keys=True)
            )
            st.image(
                png,
                caption=f"排版草图 · {plan['width'] / 72 * 25.4:.1f} × {plan['height'] / 72 * 25.4:.1f} mm",
            )
            for panel in plan["panels"]:
                for warning in panel["warnings"]:
                    st.warning(f"{panel['name']} / {panel['page']}: {warning}")
        except Exception as exc:
            st.error(f"预排版不可用，请检查参数：{exc}")
    result = st.session_state.get("compose_result")
    if result:
        st.success("拼图完成：一个画板，每张子图为独立可编辑分组。")
        with pymupdf.open(stream=result["data"], filetype="pdf") as doc:
            page = doc[0]
            scale = min(300 / 72, (20_000_000 / (page.rect.width * page.rect.height)) ** 0.5)
            st.image(
                page.get_pixmap(matrix=pymupdf.Matrix(scale, scale)).tobytes("png"),
                caption="最终拼图 · PDF 兼容预览",
            )
        st.download_button(
            "下载拼图 AI",
            result["data"],
            "figure_composed.ai",
            mime="application/octet-stream",
            type="primary",
            width="stretch",
        )
        with st.expander("拼图报告"):
            st.caption("结构检查来自生成记录；生产转换不调用 Illustrator。")
            st.download_button(
                "下载拼图报告", result["report"], "compose_report.json", mime="application/json"
            )
    log = Path(st.session_state.compose_log) if st.session_state.get("compose_log") else None
    if log and log.exists():
        with st.expander("拼图日志"):
            st.code(log.read_text(encoding="utf-8")[-12000:], language="text")
            st.download_button("下载拼图日志", log.read_bytes(), log.name, mime="text/plain")
