# PDF panel composition

English first · 简体中文见下方。

## Website

Choose **PDF 拼图** on the main page. Upload multiple PDFs; all pages join the
panel list in upload/page order. Use the up/down/remove buttons, then open
**排版与处理参数**. The dialog updates a thumbnail draft without running native
conversion. Save the layout or confirm conversion. A spinner remains visible
while the website invokes the package CLI. The final preview uses 300 DPI
(with a 20-million-pixel cap); download one structured AI and diagnostic logs.
There is no preview-PDF download or sidebar.

Each panel keeps its physical page size. Only translation is applied: no
normalization of widths, font sizes or line widths. Defaults are two columns,
5 mm horizontal/vertical gaps and 5 mm outer margins. Column widths and row
heights are their respective maxima. Panels are top-left aligned on one
automatically sized artboard. Each panel and its label share a native group.
A viewport clip prevents content spilling into adjacent panels.

Labels default to Arial Regular, 8 pt, lowercase a…z, aa, ab…; their settings
are independent of body typography. Labels sit above panels, with 2 mm between
the reserved label area and the panel. Font outline bounds determine this area.
An unavailable exact label family/style fails explicitly.

Trimming defaults off. When enabled, rendered white margins are checked against
original text, image and conservative stroke bounds; 1 mm of safety space is
retained within the original page. Uncertain bounds keep the full page and warn.
Blank pages remain and can be removed manually. If body font/size changes are
requested, trimming conservatively retains the original boundary with a warning.
Rendering is used only for detection and preview, never to rasterize the export.
The draft shows source typography; the final preview shows requested changes.

## Python API

```python
from figureclean import compose_ai

report = compose_ai(
    ["first.pdf", "second.pdf"],
    "figure.ai",
    {
        "columns": 2,
        "gap_x_mm": 5,
        "gap_y_mm": 5,
        "margin_mm": 5,
        "trim": False,
        "labels": True,
        "label_font": "Arial",
        "label_size": 8,
        "label_bold": False,
        "label_italic": False,
        "label_case": "lower",
        "cleanup": {},
    },
    report="report.json",
)
```

`figureclean.compose.ComposeConfig` is the optional typed configuration. Without
`panels`, all pages are selected. An explicit list sets ordering and selection:
`[{"source": 1, "page": 2}, {"source": 0, "page": 1}]`. **Source indices are
zero-based; page numbers are one-based.** Duplicate selections are allowed.
Cleanup accepts `font`, `min_font_size`, `max_font_size`, `remove_backgrounds`,
`remove_duplicates`, and `release_text_clipping`. Font changes are off by default;
all three cleanup flags default to true. Script sizes retain their relative
proportions. Font/size changes intentionally reflow text and are marked in the
report; they must not be counted as preserving original glyph positions.
`font_files` accepts exact font paths, as in the existing native backend.

## CLI and job format

```bash
figureclean compose-ai --job job.json --output figure.ai --report report.json \
  --log logs/compose.log
```

```json
{
  "inputs": ["first.pdf", "second.pdf"],
  "config": {
    "panels": [{"source": 0, "page": 1}, {"source": 1, "page": 2}],
    "columns": 2,
    "gap_x_mm": 5,
    "gap_y_mm": 5,
    "margin_mm": 5,
    "labels": true
  }
}
```

Input paths are relative to the job file or absolute. Output/report/log paths
follow the process working directory. Logs default to `logs/compose-ai-<ID>.log`.
Input PDFs and the job cannot be overwritten by outputs. Only a validated native
AI is atomically published; an API/CLI failure leaves an existing output intact
and returns an error, so callers must check success before using that path. The
website clears stale downloads before every attempt and after layout changes.

Successful page scenes are reusable with `--cache-dir PATH` or the API keyword
`cache_dir=PATH`. Keys include input bytes, page number, conversion options,
SI/adapter sources, font files, and the PROOF engine identity. Layout changes do
not rerun text restoration. External PROOF wrappers are hashed and queried for
version: set `FIGURECLEAN_BACKEND_VERSION` to the real build identity when updating
a binary behind an unchanged wrapper. Never share a mutable cache between jobs.
The web app uses owned per-task directories, retains successful scenes for retries,
and removes the workspace on clearing/changing uploads. Abandoned jobs older than
24 hours are cleaned when a new job starts. CLI-managed persistent caches must be
removed by their caller. Default API caches are temporary.

See [local validation and pending acceptance](composition-validation.md).

## Dependencies and limits

Uses the same [external native engines and fonts](backends.md) as `export-ai`.
No Adobe runtime is imported or called. Scientific Inkscape determines logical
text membership; this feature does not introduce a second text clustering engine.
IDs, URL/href references and stylesheet selectors are isolated per panel. Unsupported
objects or incomplete text recovery fail the whole job rather than disappear.
Per-page failures report source file, page and stage. If combined serialization
fails, bounded per-page writer diagnostics try to identify the offending panel.

Current limits: 50 MB per input, 100 selected pages, no dragging, spanning cells,
fixed canvas auto-fit or figure scaling. Complex shaping and soft-hyphen encoding
can be refused by the pinned native writer; some PDFs are refused when SI membership
cannot be matched unambiguously to original glyphs. Such failures do not imply
that all rich text is unsupported. Existing raster images remain raster; vectors
and editable text are never converted to paths or page images to hide failures.
Static native-record validation is distinct from actual Illustrator reopening.

---

## 中文：多个 PDF 拼成一个 AI

主页选择 **PDF 拼图**，上传多个 PDF 后，所有页面按文件及页码顺序加入。
使用上移、下移和移除按钮调整，再打开 **排版与处理参数** 弹窗。
弹窗实时更新缩略草图，不运行原生转换；可保存设置或确认处理。
处理时显示等待动画，网站调用包内 CLI。最终默认 300 DPI 预览（上限 2000 万像素），
下载一个结构化 AI，并提供诊断日志。不使用侧栏，不下载预览 PDF。

每页保持原始物理尺寸，只平移，不统一图宽、字号或线宽。
默认两列，横纵间距及外边距均为 5 mm。列宽、行高分别取该列、该行最大值，
左上对齐，自动计算单画板尺寸。每张子图和编号组成独立原生分组，页面裁剪防止越界。

编号默认 Arial Regular、8 pt、小写 a…z、aa、ab…，与正文设置独立。
编号位于子图上方，按照真实字体轮廓预留区域，与图之间留 2 mm。
编号字体或样式不存在时明确报错，不静默替换。

默认保留白边。开启裁白边时结合渲染与原始文字、图像及保守描边边界，
保留原页面内的 1 mm 安全边距；不确定时保留整页并提示。空白页保留，可手动移除。
修改正文字体或字号时，为保护新文字边界，裁白边保守退回原页面并提示。
渲染只用于检测和预览，不将导出内容栅格化。草图保留原文字，最终预览显示字体修改。

### API 与 CLI

上方 Python 和 JSON 示例可以直接使用。公开入口为
`from figureclean import compose_ai`，也可使用 `figureclean.compose.ComposeConfig`。
不指定 `panels` 时加入全部页面；指定后按列表顺序处理。
**`source` 文件索引从 0 开始，`page` 页码从 1 开始**，允许重复选择。

`cleanup` 支持 `font`、`min_font_size`、`max_font_size`、`remove_backgrounds`、
`remove_duplicates`、`release_text_clipping`。默认不改字体字号，三个清理开关默认开启。
上下标保留比例；用户修改字体字号的对象会重新排版，报告单独标记，不能宣称保持原始字形位置。
`font_files` 可传入原始字体文件路径。

CLI 为 `figureclean compose-ai --job job.json --output figure.ai --report report.json`。
输入路径相对任务 JSON 所在目录，或使用绝对路径；输出、报告及日志路径相对工作目录。
默认日志为 `logs/compose-ai-<ID>.log`。禁止覆盖输入及任务文件。
导出验证通过后原子写入；API/CLI 失败会保留原先已有输出，因此调用方必须检查是否成功，
不能直接使用路径上的旧文件。网站处理前和改布局后都会隐藏旧下载结果。

详见[本地验证与待完成验收](composition-validation.md)。

### 缓存、错误与限制

CLI 的 `--cache-dir` 或 API 的 `cache_dir` 可复用成功页面。缓存键包含输入内容、页码、
转换参数、SI/适配器源码、字体及 PROOF 身份；只调整布局不重复恢复文字。
外部 PROOF 包装脚本按文件和版本识别；包装脚本不变但内部程序更新时，请同步设置
`FIGURECLEAN_BACKEND_VERSION`。不同任务不要共用可写缓存。
网站按任务隔离，失败时保留成功页面；清空或更换上传文件时清理目录，新任务会清理超过
24 小时的遗留任务。CLI 持久缓存由调用方清理；默认 API 缓存自动删除。

依赖与原有单文件导出一致，见[后端配置](backends.md)。生产流程不导入或调用 Adobe。
继续由 Scientific Inkscape 恢复逻辑文字，不另写聚类算法。
各页 ID、资源引用及样式选择器隔离。任何不支持对象或文字恢复失败都会停止整组输出，
显示文件、页码和阶段；组合写入失败时通过有限逐页诊断定位问题图。

第一版限制：单文件 50 MB、最多选择 100 页，不提供拖动、跨格、固定画板适配或整图缩放。
固定后端可能拒绝复杂 shaping、软连字符编码及无法与原始 glyph 明确匹配的 SI 文字结果。
原有栅格图保留；不会将矢量或文字转成轮廓、整页位图来掩盖失败。
静态原生记录检查与真实 Illustrator 重新打开验收是不同的验证步骤。
