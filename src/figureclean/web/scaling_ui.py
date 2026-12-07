"""Scaling UI delegates conversion to the packaged CLI."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import pymupdf
import streamlit as st

from figureclean.scaling import UNITS, PT_PER_MM


@st.cache_data(ttl=300)
def installed_families():
    env = os.environ.copy()
    conf = Path.home() / ".local/opt/figureclean/fonts.conf"
    if conf.exists():
        env.setdefault("FONTCONFIG_FILE", str(conf))
    result = subprocess.run(
        ["fc-list", "-f", "%{family}\n"], capture_output=True, text=True, env=env, timeout=20
    )
    return sorted({f.strip() for line in result.stdout.splitlines() for f in line.split(",") if f.strip()})


def json_object(value):
    """Keep incomplete advanced JSON edits inside the dialog."""
    try:
        parsed = json.loads(value)
        if not isinstance(parsed, dict):
            raise ValueError("Expected a JSON object")
        return parsed
    except (ValueError, TypeError) as exc:
        st.error(f"JSON 参数无效：{exc}")
        st.stop()


@st.dialog("Figure scaling & typography / 尺寸与字体", width="large")
def settings(data):
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        page = st.selectbox("页面", range(1, len(doc) + 1), key="scale_page")
        w, h = doc[page - 1].rect.width, doc[page - 1].rect.height
        spans = doc[page - 1].get_texttrace()
        sizes = sorted({round(s["size"], 2) for s in spans}, reverse=True)
    st.caption(f"原始页面：{w / PT_PER_MM:.3f} × {h / PT_PER_MM:.3f} mm · 等比例锁定")
    imported = st.file_uploader("载入本地参数 JSON", type=["json"], key="scale_preset_upload")
    if imported:
        try:
            preset = json.loads(imported.getvalue())
            st.json(preset, expanded=False)
            if st.button("使用此参数处理", type="primary"):
                st.session_state.scale_job = dict(config=preset, page=page)
                st.session_state.scale_pending = True
                st.rerun()
        except Exception as exc:
            st.error(str(exc))
    dimension = st.radio("目标尺寸", ["宽度", "高度", "百分比"], horizontal=True)
    unit = st.selectbox("单位", list(UNITS))
    if dimension == "宽度":
        preset_width = st.selectbox("常用宽度（mm，可在下方修改）", [183, 180, 170, 120, 90, 89, 85])
        target = st.number_input(
            "目标宽度",
            min_value=0.01,
            value=float(preset_width * PT_PER_MM / UNITS[unit]),
            key=f"sw_{unit}_{preset_width}",
        )
        scale = dict(target_width_mm=target * UNITS[unit] / PT_PER_MM)
    elif dimension == "高度":
        target = st.number_input("目标高度", min_value=0.01, value=float(h / UNITS[unit]))
        scale = dict(target_height_mm=target * UNITS[unit] / PT_PER_MM)
    else:
        scale = dict(percentage=st.number_input("比例（%）", min_value=0.01, value=100.0))
    reference = st.selectbox("尺寸基准", ["页面（保留原白边）", "有效图形（保守裁白边，含 1 mm 安全区）"])
    scale["reference"] = "page" if reference.startswith("页面") else "artwork"
    scale["margin_mm"] = st.number_input("额外外边距（mm，包含在目标尺寸内）", min_value=0.0, value=0.0)
    if scale["reference"] == "page":
        from figureclean.scaling import ScaleConfig

        try:
            factor, _, final = ScaleConfig(**scale).geometry((0, 0, w, h))
            st.info(f"目标：{final[0] / PT_PER_MM:.3f} × {final[1] / PT_PER_MM:.3f} mm · {factor * 100:.3f}%")
        except ValueError as exc:
            st.error(str(exc))
    with st.expander("Typography / 字体与字号", expanded=True):
        modes = {
            "等比例": "proportional",
            "保留原字号": "preserve",
            "指定字号": "target",
            "独立比例": "relative",
            "原始字号映射": "mapping",
            "角色预设": "preset",
        }
        mode = modes[st.selectbox("字号模式", list(modes))]
        typography = dict(mode=mode)
        lower, upper = st.columns(2)
        if lower.checkbox("限制最终最小主字号", key="scale_min_on"):
            typography["min_font_size_pt"] = lower.number_input("最小主字号（pt）", min_value=0.1, value=5.0)
        if upper.checkbox("限制最终最大主字号", key="scale_max_on"):
            typography["max_font_size_pt"] = upper.number_input("最大主字号（pt）", min_value=0.1, value=12.0)
        st.caption("上下限在整图缩放后生效；范围内不改动，上下标跟随主字号保留比例。")
        st.caption("原始字号（包含上下标）：" + ", ".join(f"{v:g} pt" for v in sizes))
        if mode == "target":
            typography["target_font_size_pt"] = st.number_input("主字号（pt）", min_value=0.1, value=8.0)
        if mode == "relative":
            typography["font_scale"] = st.number_input("独立字体比例", min_value=0.01, value=1.0)
        if mode == "mapping":
            mapping = {}
            for size in sizes:
                if st.checkbox(f"映射 {size:g} pt 主字号", key=f"map_on_{size}"):
                    mapping[str(size)] = st.number_input(
                        f"{size:g} pt →", min_value=0.1, value=float(size), key=f"map_size_{size}"
                    )
            typography["font_size_mapping"] = mapping
        if mode == "preset":
            st.caption("角色不确定时不自动猜测；通过处理报告中的文字 ID 指定角色。")
            typography["roles"] = json_object(st.text_area("文字 ID → 角色 JSON", value="{}"))
            typography["role_font_sizes"] = json_object(
                st.text_area(
                    "角色字号 JSON",
                    value=json.dumps(
                        dict(
                            panel_label=10,
                            axis_label=8,
                            tick_label=6,
                            legend_title=8,
                            legend_label=7,
                            annotation=7,
                        )
                    ),
                )
            )
        family = st.selectbox("字体族", ["保留原字体"] + installed_families())
        typography["font_family"] = None if family == "保留原字体" else family
        weight = st.selectbox("字重", ["保留粗体与斜体", "normal", "bold"])
        typography["font_weight"] = None if weight.startswith("保留") else weight
        if st.checkbox("统一文字颜色"):
            typography["text_color"] = st.color_picker("文字颜色", "#000000")
        st.caption("上下标、混合字号与基线偏移始终保留原比例。未知对齐保留原始基线起点。")
        with st.expander("锚点和筛选（高级）"):
            typography["anchors"] = json_object(st.text_area("文字 ID → 锚点 JSON", value="{}"))
            typography["filters"] = json_object(
                st.text_area("筛选 JSON（font / size / weight / color / text / role）", value="{}")
            )
    with st.expander("Stroke / 描边"):
        modes = {
            "等比例": "proportional",
            "保留原线宽": "preserve",
            "指定线宽": "target",
            "线宽映射": "mapping",
        }
        stroke = dict(mode=modes[st.selectbox("线宽模式", list(modes))])
        if stroke["mode"] == "target":
            stroke["target_width_pt"] = st.number_input("最终线宽（pt）", min_value=0.01, value=0.5)
        if stroke["mode"] == "mapping":
            stroke["width_mapping"] = json_object(st.text_area("原线宽 → 最终线宽 JSON", value='{"1": 0.5}'))
        st.caption("虚线长度、间隔和偏移同步调整；散点和 marker 本版随整体缩放。")
    with st.expander("路径与背景清理"):
        cleanup = dict(
            remove_duplicates=st.checkbox("清理重复路径", value=True, key="scale_clean_duplicates"),
            remove_backgrounds=st.checkbox(
                "清理可安全移除的白色背景", value=True, key="scale_clean_backgrounds"
            ),
            release_text_clipping=st.checkbox("释放文字裁剪", value=True, key="scale_clean_clipping"),
        )
        st.caption("保留数据路径和必要裁剪，不简化科研曲线。")
    layout = None
    with st.expander("Automatic layout optimization / 自动布局", expanded=True):
        if st.checkbox("启用科研图约束布局", value=False, key="scale_layout_enabled"):
            modes = {
                "Adaptive layout / 固定尺寸自动布局": "adaptive",
                "Flexible height / 允许增加高度": "flexible_height",
                "Fixed geometry / 固定数据区": "fixed",
            }
            layout = dict(
                mode=modes[st.selectbox("布局模式", list(modes))],
                min_text_gap_pt=st.number_input("最小文字间距（pt）", min_value=0.0, value=1.5),
                min_panel_gap_mm=st.number_input("最小子图间距（mm）", min_value=0.0, value=2.0),
                min_data_size_pt=st.number_input("数据区最短边（pt）", min_value=1.0, value=24.0),
                min_area_retention=st.number_input(
                    "最小数据区面积保留率", min_value=0.05, max_value=1.0, value=0.35
                ),
            )
            st.checkbox("保持数据区纵横比", value=True, disabled=True)
            st.checkbox("允许旋转刻度（暂不支持）", value=False, disabled=True)
            st.caption(
                "支持可确认坐标轴的单图和规则网格。未知图例、共享轴及复杂布局会拒绝自动重排；不会删除刻度或降低字号。"
            )
            manual = st.text_area("手动数据区边界 JSON（原 PDF pt，可选）", value="[]")
            try:
                layout["panels"] = json.loads(manual)
                from figureclean.layout import LayoutConfig

                LayoutConfig(**layout)
            except (ValueError, TypeError) as exc:
                st.error(str(exc))
                return
    config = dict(scale=scale, typography=typography, stroke=stroke, cleanup=cleanup)
    if layout is not None:
        config["layout"] = layout
    st.download_button(
        "保存参数 JSON",
        json.dumps(config, ensure_ascii=False, indent=2),
        "scaling-preset.json",
        mime="application/json",
    )
    if st.button("确定并开始处理", type="primary", key="scale_confirm"):
        from figureclean.scaling import ScaleConfig, TypographyConfig, StrokeConfig

        try:
            ScaleConfig(**scale)
            TypographyConfig(**typography)
            StrokeConfig(**stroke)
        except ValueError as exc:
            st.error(str(exc))
            return
        st.session_state.scale_job = dict(config=config, page=page)
        st.session_state.scale_pending = True
        st.rerun()


def process(data, job):
    with tempfile.TemporaryDirectory(prefix="figureclean-scale-web-") as folder:
        folder = Path(folder)
        (folder / "input.pdf").write_bytes(data)
        (folder / "config.json").write_text(json.dumps(job["config"]), encoding="utf-8")
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "figureclean.cli",
                    "scale-ai",
                    str(folder / "input.pdf"),
                    "--output",
                    str(folder / "result.ai"),
                    "--config",
                    str(folder / "config.json"),
                    "--page",
                    str(job["page"]),
                    "--report",
                    str(folder / "report.json"),
                    "--log",
                    str(folder / "run.log"),
                ],
                capture_output=True,
                text=True,
                timeout=1800,
            )
        finally:
            st.session_state.scale_log = (
                (folder / "run.log").read_text()
                if (folder / "run.log").exists()
                else "CLI ended before a log was created."
            )
        if result.returncode:
            raise RuntimeError(result.stderr[-4000:] or result.stdout[-4000:])
        return dict(
            data=(folder / "result.ai").read_bytes(),
            report=json.loads((folder / "report.json").read_text()),
            page=job["page"],
        )


def render():
    upload = st.file_uploader("上传 PDF", type=["pdf"], key="scale_upload")
    if upload is None:
        for key in ("scale_digest", "scale_result", "scale_error", "scale_pending", "scale_log"):
            st.session_state.pop(key, None)
        return
    data = upload.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    new = digest != st.session_state.get("scale_digest")
    if new:
        for key in ("scale_result", "scale_error", "scale_pending", "scale_log"):
            st.session_state.pop(key, None)
        st.session_state.scale_digest = digest
    adjust = st.button("调整尺寸与字体参数")
    if new or adjust:
        try:
            settings(data)
        except Exception as exc:
            st.error(f"参数或 PDF 无效：{exc}")
    result_area = st.empty()
    if st.session_state.pop("scale_pending", False):
        result_area.empty()
        st.session_state.pop("scale_result", None)
        st.session_state.pop("scale_error", None)
        try:
            with st.spinner("正在恢复文字、缩放并生成原生 AI…", show_time=True):
                st.session_state.scale_result = process(data, st.session_state.scale_job)
        except Exception as exc:
            st.session_state.scale_error = str(exc)
    if st.session_state.get("scale_error"):
        st.error(st.session_state.scale_error)
    result = st.session_state.get("scale_result")
    if result:
        with result_area.container():
            report = result["report"]
            st.success(f"实际画板：{report['actual_size_mm'][0]:.3f} × {report['actual_size_mm'][1]:.3f} mm")
            same = st.radio("预览方式", ["适应窗口", "相同物理比例"], horizontal=True) == "相同物理比例"
            overlays = st.checkbox("显示结果文字边界、锚点和画板")
            columns = st.columns(2)
            max_width = max(report["original_size_pt"][0], report["final_size_pt"][0])
            for column, content, index, label in [
                (columns[0], data, result["page"] - 1, "Original / 原始"),
                (columns[1], result["data"], 0, "Resized / 处理结果"),
            ]:
                with pymupdf.open(stream=content, filetype="pdf") as doc:
                    p = doc[index]
                    if overlays and index == 0 and content is result["data"]:
                        for t in report["texts"]:
                            p.draw_rect(pymupdf.Rect(t["bbox_pt"]), color=(1, 0, 0), width=0.2)
                            p.draw_circle(pymupdf.Point(t["anchor_pt"]), 1, color=(0, 0, 1), width=0.3)
                        p.draw_rect(p.rect, color=(0, 0, 1), width=0.3)
                    zoom = min(300 / 72, (20_000_000 / (p.rect.width * p.rect.height)) ** 0.5)
                    image = p.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")
                    column.image(
                        image,
                        caption=label,
                        width=max(1, round(460 * p.rect.width / max_width)) if same else "stretch",
                    )
            optimization = report.get("optimization")
            if optimization:
                st.write(
                    {
                        "布局状态": optimization["status"],
                        "优化前碰撞": len(optimization["collisions_before"]),
                        "已解决碰撞": optimization["resolved_collisions"],
                        "剩余碰撞": optimization["remaining_collisions"],
                        "最小数据区面积保留率": optimization["minimum_data_area_retention"],
                        "最大文字位移 pt": optimization["maximum_text_displacement_pt"],
                        "实际最小文字间距 pt": optimization.get("export_validation", {}).get(
                            "minimum_text_gap_pt"
                        ),
                    }
                )
                for limitation in optimization["limitations"]:
                    st.caption(limitation)
            for message in report["layout"]["limitations"]:
                st.caption(message)
            if (
                report["layout"]["new_text_overlaps"]
                or report["layout"]["artboard_overflow"]
                or report["layout"].get("new_text_graphic_intersections")
            ):
                st.warning("检测到新增文字重叠、图元相交或画板溢出；详见报告中的布局状态与对象明细。")
            st.download_button(
                "下载结构化 AI", result["data"], Path(upload.name).stem + "_scaled.ai", type="primary"
            )
            with st.expander("实际处理报告"):
                st.dataframe(
                    [
                        {
                            k: t[k]
                            for k in (
                                "id",
                                "text",
                                "original_body_size_pt",
                                "final_body_size_pt",
                                "anchor_kind",
                                "anchor_confidence",
                            )
                        }
                        for t in report["texts"]
                    ]
                )
                st.download_button(
                    "下载诊断报告", json.dumps(report, ensure_ascii=False, indent=2), "scaling-report.json"
                )
    if st.session_state.get("scale_log"):
        with st.expander("诊断日志"):
            st.code(st.session_state.scale_log[-10000:])
            st.download_button("下载完整日志", st.session_state.scale_log, "scaling.log")
