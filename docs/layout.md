# Scientific layout optimization / 科研图布局优化

## English

### API and CLI

```python
from figureclean import scale_ai, LayoutConfig

scale_ai(
    "input.pdf", "optimized.ai",
    scale={"target_width_mm": 180},
    typography={"min_font_size_pt": 5},
    layout=LayoutConfig(mode="adaptive"),
    report="report.json",
)
```

The existing single-page API remains compatible: omitting `layout` performs typography
normalization without rearranging data regions. Each call starts from the original PDF.

```json
{
  "scale": {"target_width_mm": 180},
  "typography": {"min_font_size_pt": 5},
  "layout": {
    "mode": "adaptive",
    "min_text_gap_pt": 1.5,
    "min_panel_gap_mm": 2,
    "min_data_size_pt": 24,
    "min_area_retention": 0.35
  }
}
```

```bash
figureclean scale-ai input.pdf --config preset.json --output optimized.ai --report report.json --log run.log
```

`fixed` preserves the scaled data geometry and reports unresolved decorations.
`adaptive` keeps both target dimensions. `flexible_height` keeps width and may increase
height. All modes preserve data aspect ratios and requested font sizes. Minimum area
retention is relative to the data area after proportional page scaling, not the original
physical area. Manual `panels` are data-region rectangles `[x0,y0,x1,y1]` in original PDF
points, with a top-left origin. Unknown layouts can be rejected even with manual rectangles.
No tick deletion, font reduction or automatic tick rotation is implemented.

The website uses the same CLI. Its parameter dialog includes enable/mode/gap/minimum-area
controls and optional manual rectangles. Results show original/processed previews, actual
font sizes, collision counts, area retention, text movement, feasibility and diagnostic downloads.
The original preview is not an independently resized, unoptimized comparison; the benchmark
provides that separate AI. Production does not import or invoke Illustrator.

### Implementation and upstream reuse

* `layout.py`: structured panel margins and required/soft Kiwi constraints; STRtree collision
  indexing; role-specific tick/title/header/annotation placement. Tick positions remain bound
  to their original axis. Paths, images and their attached clips receive one panel affine transform.
* `scientific_layout_worker.py`: invokes the unmodified Scientific Inkscape
  `scale_plots.find_plot_area` as an independent plot-boundary cross-check. PDF clip rectangles,
  repeated ticks and aligned images supply additional detection evidence. Detection does not
  depend solely on the longest line. The Scaler correction API was also executed as a benchmark.
* Typography uses existing full-font outlines and the PROOF shaping/serialization pipeline.
  Source alignment is captured before Flattener: its generated center alignment is not treated
  as original PDF design intent. Font changes and layout moves are reported separately from
  export error.
* Matplotlib `_layoutgrid.py` and `_constrained_layout.py` were read for their separation of
  decoration margins and inner axes, measured margins, shared row/column variables and Kiwi
  priorities. No Matplotlib solver source was copied. Kiwi is the actual solver; Shapely is
  the actual collision index. SciPy assignment validates exported object bounds and glyphs.
* Scientific Inkscape commit `9abe53733c4de94bbabaea96b7fc1366ed147c8a`, GPL-2.0-or-later;
  FigureClean remains AGPL-3.0-or-later. Kiwi is BSD-3-Clause, Shapely BSD-3-Clause (GEOS LGPL),
  Matplotlib PSF-based. `adjustText` and `ggrepel` were evaluated as free-label approaches but
  are not used to repel axis labels or added as production dependencies.

### Acceptance and limits

Actual exported glyphs, font sizes and graphic bounds are validated before atomic AI delivery.
A required-constraint conflict raises `LayoutInfeasible`; a layout-stage failure writes its
reason into the requested report and log. Fixed mode may export with unresolved warnings.
A previous output file is not deleted on failure; callers must check CLI exit status. The
website clears previous download state before a new job.

Implemented: reliably detected single panels and complete regular grids; bottom/left ticks,
axis titles, stacked top decorations and in-panel annotations; fixed data aspect ratios;
original raster images and clipping; three layout modes. Unknown/cross-panel geometry is
rejected rather than deleted. A regular cell inference protects asymmetric marginal histograms.

Not implemented: arbitrary facet spans, shared axes/legends, movable multi-line legends,
colorbar-aware allocation, free gene-label repulsion, leader-line editing, user-approved tick
rotation/staggering, nonuniform data scaling or marker-size preservation independent of panel
scale. Ambiguous borderless UMAP/PCA layouts require manual geometry and may still be rejected.
Annotations preserve normalized baseline position, with a bounded inset of at most one em if enlarged ink crosses a data border; they are not moved by a force simulation.
The final collision gate uses complete logical-frame outline AABBs, so arbitrary-angle text
can produce conservative false positives. Minimum-gap constraints cover structured decorations
and adjacent ticks; the report measures the global actual minimum gap, but does not guarantee
that all unrelated annotations meet that gap. The graphic check is one-to-one bounding-box
matching, not a proof of equality of every path control point. These limits are explicit;
this is not a general replacement for the original plotting program.

## 中文

### 使用与行为

上面的 Python、JSON 和 CLI 示例可以直接使用。省略 `layout` 时保持原来的缩放行为；
每次都从原始 PDF 重新计算，不累积上一次的位置变化。

- `fixed`：保留缩放后数据区的位置和大小，无法处理的装饰文字产生警告。
- `adaptive`：固定目标宽、高，重新分配边距和数据区。
- `flexible_height`：固定宽度，必要时增加高度。

始终保留数据区纵横比和用户字号。最小面积保留率相对于“整页等比缩放后的数据区”，
不是原始物理面积。手动 `panels` 表示原 PDF 的数据区矩形，单位 pt，原点在左上角。
手动边界不能保证复杂布局一定可处理。尚未实现删除刻度、降低字号或自动旋转刻度。

网站调用同一个 CLI，参数弹窗中可设置启用、模式、间距、最小数据区及手动矩形。
页面展示原图/处理结果、真实字号、碰撞数、面积保留率、文字位移、可行性及日志下载。
页面左侧是原图，不是相同尺寸的未优化图；本次 benchmark 单独提供未优化 AI。
生产流程不导入或调用 Illustrator。

### 实现和复用

`layout.py` 使用 Kiwi 的硬/软约束分配结构化边距，使用 Shapely STRtree 检测碰撞。
刻度标签绑定原 tick，标题绑定原轴，图形、图像及附属裁剪执行同一个 panel 变换。
`scientific_layout_worker.py` 直接调用未修改的 Scientific Inkscape plot-area detector 做独立核验；
同时使用 PDF 裁剪矩形、刻度序列和图像范围，不能只靠最长直线判断。
已实际执行 SI Scaler correction 基线。文字继续复用既有字体度量和 PROOF 原生写入。
修复了把 Flattener 生成的居中样式误认为原设计对齐的问题。

实际阅读了 Matplotlib 的网格、约束布局源码，借鉴“先测装饰、再分配数据区”和行列共享边距，
没有复制其求解器源码。实际求解器为 Kiwi；SciPy 匹配用于验证导出字形和图元。
SI 固定 commit、许可证及依赖许可证见英文部分；FigureClean 仍为 AGPL-3.0-or-later。
adjustText/ggrepel 仅调研自由标签场景，没有用于任意推移刻度，也没有成为生产依赖。

### 验收与限制

原生 AI 原子交付前检查实际导出字形、字号及图形范围。硬约束不可行时抛出
`LayoutInfeasible`，布局阶段失败原因写入指定报告和日志。固定模式可以带警告导出。
失败不会删除调用者已有输出文件，CLI 调用方须检查退出码；网站会先清除旧下载状态。

已支持可靠识别的单 panel、完整规则网格、下/左坐标轴、顶部说明、图内 annotation、
等比例数据区、原始图像及裁剪、三种布局模式。跨 panel 或未知图形会拒绝自动重排，
不删除；规则单元边界会保护不对称的边缘直方图。

尚不支持不规则跨格、共享轴/图例、可移动多行图例、colorbar 专项布局、自由基因标签避让、
引导线编辑、刻度旋转/交错、非等比数据区变形及独立 marker 大小。无边框 UMAP/PCA
可能需要手动范围，仍可能被拒绝。Annotation 保持归一化基线位置；放大后的字形越过数据边框时允许最多一个 em 的内移，不做力导向移动。
最终碰撞检测使用完整逻辑文字的字形轴对齐范围，任意角度旋转可能保守误报。
最小间距约束覆盖结构化装饰和相邻刻度，不保证所有独立 annotation 都满足同样间距；
报告给出实际全局最小值。图形校验为一对一范围匹配，不等于逐控制点完全一致证明。
本阶段并未实现通用绘图软件的全部重排能力。

### Final background and clip cleanup / 最终背景与裁剪清理

Native export now runs a final paint-order cleanup after layout/composition. Empty white
rectangles are removed only when they do not cover earlier ink. This also catches backgrounds
in later panels that the earlier PDF-stage pass could not prove safe because image bounds
were unknown. Group viewport clips are removed only when all visible children fit.

Supported rectangular clips on polygonal strokes are resolved into editable vector fills;
these specific borders/lines consequently use fill outlines rather than live strokes.
No text is outlined and no vector is rasterized. Clips on existing PNG images are removed
when transparent edge pixels already satisfy the boundary, or absorbed into their alpha
channel using pixel-area coverage. RGB and resolution are unchanged. For the tested two-row
figure, **all ten image alpha channels were already empty outside their clips**, so no image
pixel was changed. Unknown curves, winding, styles or necessary unsupported clips are retained
and listed in the native cleanup report. White objects masking earlier ink are retained.

The tested two-row 183 mm + 183 mm composition changed from 53 clipping paths and 21 white
filled backgrounds to zero of each in Illustrator, while preserving 151 native TextFrames,
1141 editable characters and ten original images. At 150/300/600 DPI the full-page SSIM was
0.99483/0.99686/0.99820 versus the preceding export; stroke/clip antialiasing is not pixel-identical.
Text positions and fonts are unchanged; cropped scatter interiors were separately checked.

原生导出现在在布局/拼图后再执行最终清理：只有不遮挡先前图元的白色矩形才会删除，
解决了早期清理因图像范围未知而遗漏后续子图背景的问题。拼图 viewport 仅在所有
可见子对象都位于范围内时移除。

支持的矩形裁剪与折线描边会合并成可编辑矢量填充轮廓；这些特定边框/线条不再是
独立可调线宽的描边。文字不会转曲，矢量不会栅格化。原有 PNG 图像若边缘透明度
已经满足裁剪，则直接移除冗余裁剪；否则通过像素覆盖率合并到透明通道，保留 RGB
和分辨率。本次两行拼图的十张图像边缘本来就是透明的，**没有修改任何图像像素**。
不支持的曲线、填充规则、样式或必要裁剪会保留并记录；遮挡已有图元的白色对象不会盲删。

本次 Illustrator 实测：53 个裁剪路径、21 个白色背景均降至 0；151 个原生文字框、
1141 字符、10 张原始图像保留。150/300/600 DPI 全页 SSIM 分别为
0.99483/0.99686/0.99820，描边与裁剪边缘的抗锯齿不是像素级完全一致；
文字位置和字体不变，并另外检查了散点图内部区域。

### Dual-axis titles between facets

Vertical titles are attached to nearby, evidenced left/right axes before assigning inferred grid cells. This prevents a facet's right-axis title from becoming the next facet's left-axis title. Text inside a data region and ambiguous associations retain the existing ownership policy. Failure diagnostics distinguish a PDF's internal columns from Composer panels and record binding tick-spacing constraints. Fixed-width mode already permits height growth; it does not currently stagger tick labels into multiple rows.

### 分面之间的双 Y 轴标题

竖排标题先根据附近真实左右坐标轴的证据确定归属，再使用推断网格单元，避免把前一分面的右轴标题误算为后一分面的左轴标题。数据区域内部的文字及归属不明确的情况仍保留原有策略。失败报告区分 PDF 内部分列与 Composer 子图，并记录达到边界的刻度间距约束。固定宽度模式已经允许增高；当前不支持将坐标轴刻度自动错行排列。

### Automatic spacing compaction

When no minimum text gap is explicitly supplied, layout first tries 1.5 pt, then 1.0, 0.5 and 0.25 pt only after a linear-model conflict. The first collision-free solution is used. Width, font sizes, tick content and data aspect ratios are not relaxed. Explicit `min_text_gap_pt` remains a hard constraint. Reports record preferred and applied spacing under `spacing_adjustment`. Attempts are transactional: a failed attempt cannot alter the source SVG or caller's scene. Horizontal tick constraints use final font glyph ink bounds, including superscript tiers, rather than treating each label's entire bounding rectangle as painted.

### 自动收紧留白

未显式指定文字最小间距时，布局先尝试 1.5 pt；只有线性模型发生冲突才依次尝试 1.0、0.5、0.25 pt，并采用首个无文字碰撞的解。不会放宽宽度、字号、刻度内容或数据纵横比。显式设置的 `min_text_gap_pt` 仍是硬约束。报告通过 `spacing_adjustment` 记录首选和实际留白。各次尝试以事务方式执行，失败不会修改源 SVG 或调用方场景。横轴刻度使用最终字体的逐字形墨迹边界，包含上下标层次，不再把整个文字包围矩形都当成墨迹。
