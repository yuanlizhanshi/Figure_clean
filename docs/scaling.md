# Figure scaling and typography

Uniform scaling is available in the Python package, `scale-ai` CLI and **尺寸与字体** website entry. The production pipeline uses Scientific Inkscape and PROOF; it never calls Adobe. Each invocation starts from the original PDF and creates a fresh adapted SVG scene before native serialization. It does not scale a previously exported PDF.

```python
from figureclean import scale_ai, ScaleConfig, TypographyConfig, StrokeConfig

scale_ai(
    "figure.pdf", "figure_180mm.ai",
    scale=ScaleConfig(target_width_mm=180),
    typography=TypographyConfig(mode="preserve"),
    stroke=StrokeConfig(mode="proportional"),
    report="report.json",
)
```

```bash
figureclean scale-ai figure.pdf --width-mm 180 --output figure_180mm.ai --report report.json --log scaling.log
figureclean scale-ai figure.pdf --config preset.json --page 1 --output figure.ai
```

`--page` is one-based. A preset contains `scale`, `typography`, `stroke`, and optional `cleanup` sections, using the corresponding dataclass field names. Reuse the same preset for each input in a batch. Output, input, preset, report and log must be distinct files. AI publication is atomic after native-record and compatible-preview validation. Failed jobs do not expose an earlier result in the website.

## Configuration

| Area | Supported controls |
| --- | --- |
| Dimensions | `target_width_mm`, `target_height_mm`, or `percentage` (choose one); uniform aspect ratio only |
| Reference | `page` preserves the original margins; `artwork` reuses conservative white-border detection with its 1 mm safety area |
| Margins | `margin_mm` is included inside the requested final dimension, not added afterwards |
| Typography | `proportional`, `preserve`, `target`, `relative`, `mapping`, `preset` |
| Final size limits | `min_font_size_pt` / `max_font_size_pt`, applied after scaling to body size; scripts preserve ratios and in-range text is unchanged |
| Cleanup | `cleanup={"remove_duplicates": True, "remove_backgrounds": True, "release_text_clipping": True}`; no curve simplification |
| Font | `font_family`, optional `font_weight` (`normal` / `bold`), optional `text_color` (`#RRGGBB`) |
| Mapping | `font_size_mapping={20:10,16:8,12:6}`; applies to an object's body size, preserving internal size and baseline ratios |
| Roles | `roles={"text-id":"axis_label"}` and editable `role_font_sizes`; unmatched roles remain proportional |
| Anchors | `anchors={"text-id":"right"}`; choices: `left`, `center-baseline`, `right`, `center`, `top`, `bottom`; rotation is preserved |
| Filtering | `filters` can select `font`, `size`, `weight`, `color`, `text`, or `role` |
| Stroke | `proportional`, `preserve`, `target`, `mapping`; dash lengths, gaps and offsets use the same compensation |

Italic and mixed styles remain within the same native TextFrame. Scripts keep their original ratio, including original 70% scripts; no 65% replacement is introduced. Installed faces are discovered automatically. Missing faces use the locally authorized Arial fallback with an audit record; unsupported character coverage remains an error. Explicit strict policies reject missing faces. The writer dynamically generates new glyph caches. Installed families are listed through fontconfig; font files must also be accessible to the configured PROOF environment. Unsupported collection fonts are not silently substituted.

Independent typography uses a transformed reference point and a local compensation transform. Existing SI alignment is preferred; straight-axis geometry provides conservative tick/axis anchor inference. Unknown alignment retains the original baseline origin with low confidence. Manual overrides use IDs in the report. Role presets are editable defaults, not journal specifications.

## Validation and limits

The report records actual artboard dimensions, native frame count, exported character inventory, fonts, sizes, actual glyph positions, source-relative displacement for unchanged text, text bounds, inferred anchors and confidence. Strict-anchor mode warns about new text intersections and artboard overflow; it does not move text. Bounds use full-font outlines at the exported glyph positions. This adapter retains the existing writer contract with automatic kerning and ligatures disabled and explicit source tracking.

Line/small-graphic intersection checks are conservative candidates, not proof of semantic axis/legend overlap. Automatic legend roles and internal panel boundaries are not inferred. Unknown roles stay proportional; provide role IDs for a complete custom preset. Independent marker resizing, adaptive spacing, margin expansion, panel-specific and nonuniform scaling are not implemented. Markers scale proportionally. Increased stroke widths retain existing clipping and require visual review at clip edges. These limitations are not reported as successful checks.

The website offers parameter JSON save/reuse, fit-to-window or same-physical-scale previews, result bounds/anchor overlays, diagnostics and AI download. Preview rasterization does not rasterize the AI. Default preview rendering is 300 DPI, with a memory cap for large pages. Raster images already present in the PDF remain raster images.

## Open-source reuse

Scientific Inkscape commit `9abe53733c4de94bbabaea96b7fc1366ed147c8a`, GPL-2.0-or-later:

- Existing `flatten_plots.py`, `remove_kerning.py` and `inkex.text` continue to recover logical text.
- `scale_plots.py::ScalePlots.scale_plot` was read: global transforms, reference-point inverse scaling, plot-area detection, scale-free objects, tick correction and aspect locking.
- `dhelpers.py::global_transform` was read: composed-coordinate transform conversion and stroke/dash compensation.
- The uniform reference-point compensation and stroke/dash compensation are adapted in `figureclean.scaling`. The full extension is **not** invoked: its plot-area/margin corrections would move objects contrary to this feature's strict global-layout contract. No new text parser or clustering algorithm is introduced.

FigureClean remains AGPL-3.0-or-later. This adaptation is attributed to upstream, not represented as an independently invented scaling algorithm. PROOF and its existing glyph-cache patch remain unchanged.

---

# 图形缩放与字体标准化

Python 包、`scale-ai` CLI 和网页的 **尺寸与字体** 入口已支持整图等比例缩放。生产流程使用 Scientific Inkscape 和 PROOF，不调用 Adobe。每次从原 PDF 创建新的适配场景，在原生序列化之前处理，不会反复导出、重新导入 PDF。

上方 Python 和 CLI 示例可直接使用。页码从 1 开始；参数 JSON 包含 `scale`、`typography`、`stroke` 和可选的 `cleanup` 部分，字段与对应配置类一致。同一个参数文件可用于多个 PDF。原文件、输出、参数、报告和日志必须使用不同路径；验证通过后原子写入 AI，失败时网页不显示旧结果下载。

## 参数

- **尺寸**：宽度、高度或百分比三选一，锁定纵横比。网页支持 mm、cm、inch、pt。常用宽度只是可编辑默认值，不代表期刊要求。
- **基准和边距**：按页面缩放保留原白边；有效图形模式复用保守裁白边检测，保留 1 mm 安全区。自定义外边距包含在最终目标尺寸内。
- **字号**：等比例、保留原字号、指定字号、独立比例、原字号映射、角色预设。映射作用于文字对象主字号，上下标和混合字号随主字号保留比例，基线偏移同步调整。
- **最终字号范围**：`min_font_size_pt` / `max_font_size_pt` 在整图缩放后限制主字号；范围内不变，上下标保持原比例（主字号 5 pt 时原 70% 上标为 3.5 pt）。
- **路径清理**：`cleanup` 可控制重复路径、可安全移除的白背景及文字裁剪清理，不简化科研曲线。
- **字体**：保留或替换字体族，默认保留粗体和斜体；可强制普通/粗体及指定颜色。自动发现字体，缺失字体按本地授权使用 Arial 并记录替换；字符覆盖不足仍报错。PROOF 动态生成字形缓存。系统字体通过 fontconfig 列出；Writer 环境也必须能访问对应字体文件，暂不支持的字体集合不会被静默替换。
- **锚点**：优先保留 SI 的对齐属性；对明确的直线坐标轴保守推断刻度/标题锚点。无法确定时保留原基线起点，并记录低置信度。可按报告中的文字 ID 手动选择左/中/右基线、中心、顶部或底部，旋转保持不变。
- **角色与筛选**：可指定文字 ID 对应的角色、角色字号，或按字体、字号、字重、颜色、内容、角色筛选。未知角色保持等比例，不强行猜测。
- **描边**：等比例、保持原线宽、指定线宽、线宽映射；虚线长度、间距和偏移同步补偿。

## 验证与限制

报告包含实际画板尺寸、原生文字数、字符完整性、字体和字号、实际输出字形位置、未主动修改文字相对原图的位移、文字边界、锚点及置信度。严格锚点模式检测新增文字相交、画板溢出，仅报告，不自动移动文字。边界来自实际输出位置和完整字体轮廓；沿用现有适配器的显式字距及禁用自动 kerning/ligature 的契约。

文字与线段/小图元的相交是保守候选，不能视为已经识别坐标轴或图例。自动图例角色、内部 panel 边界暂不推断；完整自定义预设可手动提供角色 ID。独立 marker 大小、自适应间距、扩展边距、单 panel 和非等比缩放尚未实现，marker 随整图缩放。加粗描边保留原裁剪关系，裁剪边缘需要视觉检查；这些项目不会被标记为已通过。

网页支持保存/载入参数 JSON、适应窗口/相同物理比例对照、文字边界和锚点叠加、诊断报告与 AI 下载。预览默认 300 DPI，大页面有内存限制；预览栅格化不影响原生 AI，原 PDF 已有图像仍按图像保留。

## 开源复用

Scientific Inkscape 固定提交 `9abe53733c4de94bbabaea96b7fc1366ed147c8a`，许可证 GPL-2.0-or-later。继续调用已有 Flattener、`remove_kerning.py`、`inkex.text`，没有重新实现 parser 或文字聚类。

已阅读 `scale_plots.py::ScalePlots.scale_plot` 的全局变换、参考点补偿、坐标轴检测、scale-free 对象、刻度修正和比例锁定，以及 `dhelpers.py::global_transform` 的复合坐标系与描边/虚线补偿。新模块适配其等比例参考点补偿方法；未直接调用完整 Scale Plots 扩展，因为其自动边距修正会移动对象，不符合本功能保持全局布局的要求。

FigureClean 保持 AGPL-3.0-or-later，并明确标注算法来源；没有将适配描述为独立原创。PROOF 及其已有字形缓存补丁未改动。

Font discovery is enabled by default across export, scaling and composition. Missing faces use the audited Arial fallback; explicit strict policies remain strict. See [corpus reliability](nb4-project-fixes.md).

导出、缩放和拼图默认启用字体发现；缺失字体使用有审计记录的 Arial 替换，显式严格策略保持严格。详见[语料可靠性](nb4-project-fixes.md)。
