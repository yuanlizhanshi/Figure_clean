# Layout acceptance / 布局验收

## English

Tested locally on 2026-12-06. Input: the user's unmodified desktop
`D1-D5_RNA_vs_Protein_highlight.pdf`, five panels, approximately 499.886 × 111.831 mm.
All delivered variants are 180 mm wide, minimum body size 5 pt; script sizes retain their
ratios. Illustrator 30.0.0 opened and closed independent copies of each delivered AI.
Existing user documents were saved and left open.

| Variant | Height mm | Text collisions | Overflow | Minimum data area retained |
|---|---:|---:|---:|---:|
| Typography only, corrected source anchors | 40.268 | 25 | 5 | 100% |
| Adaptive | 40.268 | 0 | 0 | 61.54% |
| Flexible height | 42.196 | 0 | 0 | 71.24% |

All three: 75 native TextFrames, 564 editable characters, 680 native paths and 5 original
raster images. Native text contents, fonts, sizes and baseline shifts match between variants.
Body text is 5 pt; script quantization is unchanged. Image RGB pixel digests match the source,
and the five alpha-mask pixel digests match as a multiset. No whole-page rasterization.

Adaptive measured output: maximum glyph serialization error 0.000065 pt; maximum one-to-one
graphic-bounds error 0.000204 pt; minimum text gap approximately 1.5000 pt; maximum intended
text movement 17.476 pt. Flexible height: glyph error 0.000068 pt and graphic-bounds error
0.000166 pt. Width error is below 0.000006 mm. Glyph error compares the export with the new
layout, not the original positions. Data aspect and normalized-coordinate equality are
analytical consequences of the shared uniform affine; bounding-box matching and unchanged
image pixels provide independent output checks, not a full control-point proof.

Artifacts in the local ignored `benchmarks/layout_optimization/` directory:
`unoptimized.ai`, `adaptive.ai`, `flexible_height.ai`, corresponding `*-report.json`,
`*.ai.json` (actual Illustrator observations), `delivery-summary.json`, 150/300 DPI full
previews and 600 DPI first-panel crops. Three descriptive AI copies are also on the desktop.
Synthetic-only reproduction scripts are in that directory; private PDFs/AI are not published.

Additional experiments:

* Matplotlib source PDFs, 400 mm → 183 mm at 8 pt: 1×1, 2×2 and 3×3 all exported successfully,
  with 50/200/450 characters and zero final text collisions; maximum glyph error ≤0.000072 pt.
  Illustrator reopened these AI files with 9/36/81 native TextFrames, 12/48/108 paths and zero raster images.
  Independently regenerated 183 mm Matplotlib constrained-layout PDFs are retained as references.
* A bounded 24-case real-five-panel sweep: widths 183/89 mm, sizes 6/8/10/12 pt, three modes.
  At 183 mm, 6 pt with flexible height was feasible. Other adaptive/flexible combinations
  were infeasible under the declared constraints. Fixed modes retained geometry and reported
  unresolved warnings. This is a diagnostic feasibility sweep, not 24 Illustrator acceptances.
* Unmodified SI Scaler correction (`figuremode=2`) was executed on the same panel grouping,
  with target 5 pt text. Its rendered SVG had 75 measured logical text objects, 56 intersecting
  object-bound pairs and no artboard overflow. These are Inkscape object bounds, not the same
  full-font export measurement used above. Its diagnostic PDF exposed 559 characters in
  text extraction; the discrepancy was not resolved, and it is **not** an accepted native AI
  baseline. SI plot-area detection separately selected the correct border for all five panels.
* Full package regression: 139 passed, 2 skipped. Browser acceptance exercised upload,
  dialog settings (180 mm/minimum 5 pt/adaptive), CLI, actual AI/report download, preview
  and overlays. Production module lint passed. Tests include grid/tick association,
  fixed-mode warning, impossible constraints, flexible height and cross-panel rejection.

This first implementation does not complete the requested UMAP/heatmap/volcano/long-label/
multiline-legend benchmark matrix or general legend/gene-label layout. Those capabilities
remain explicitly unsupported or unvalidated; see [limits](layout.md).

## 中文

本地测试日期 2026-12-06。输入为用户桌面的原始 D1-D5 PDF，原文件未修改。
三份交付 AI 均为 180 mm 宽、正文最小 5 pt，上下标保留比例。Illustrator 30.0.0
实际重新打开独立测试副本；用户原有文档保持打开，未修改。

上表依次为：仅改字号并修正源对齐、固定尺寸自动布局、允许增加高度。
文字碰撞从 25 降至 0，溢出从 5 降至 0。自适应版高度 40.268 mm，数据区保留
等比缩放后面积的 61.54%；增高版高度 42.196 mm、保留 71.24%。

三份文件均实际读到 75 个原生文字框、564 个可编辑字符、680 条路径、5 张原有图像。
逐字内容、字体、字号和基线偏移保持一致；RGB 像素 hash 与原图一致，5 个透明蒙版
像素 hash 的集合也一致，没有整页栅格化。自适应版导出字形误差最大约 0.000065 pt，
图形范围匹配误差约 0.000204 pt，实际最小文字间距约 1.5 pt，主动重排位移最大
17.476 pt。增高版分别约 0.000068/0.000166 pt。宽度误差小于 0.000006 mm。
字形误差相对于新布局，不把主动位移说成保留原位置；数据坐标的数学约束、实际图形
范围和图像像素校验各自提供不同证据，不声称已逐控制点证明所有路径相同。

本地 `benchmarks/layout_optimization/` 保存三份 AI、处理报告、真实 Illustrator 报告、
150/300 DPI 全页预览、600 DPI 局部。桌面也有三份描述性命名的 AI。科研数据不发布。

补充测试：Matplotlib 生成的单图、2×2、3×3 PDF 从 400 mm 缩至 183 mm，固定 8 pt，
全部成功导出且无最终文字碰撞；分别有 50/200/450 字符，最大导出误差 ≤0.000072 pt。
Illustrator 实测分别有 9/36/81 个原生文字框、12/48/108 条路径、0 张栅格图。
同时保存重新绘制的 183 mm constrained-layout 参考图。
真实五联图进行了 24 组有限测试（183/89 mm、6/8/10/12 pt、三模式）：183 mm、6 pt
增高模式可行，其余自动/增高组合在给定约束下不可行；固定模式保留数据区并报告警告。
这些是求解实测，不冒称全部完成了 Illustrator 验收。

SI Scaler correction 也实际运行了：75 个 SVG 逻辑文字对象，56 对范围相交，无溢出；
其边界测量方法与上述导出字形测量不同，不能直接等同。诊断 PDF 提取到 559 字符，
差异尚未定位，因此不算通过的原生 AI 基线。SI 独立区域检测正确找到了五个边框。

全包回归 139 通过、2 跳过；浏览器已实测上传、参数弹窗、180 mm/最小 5 pt/自动布局、
CLI、AI/报告下载、预览和覆盖层。代码 lint 通过。
本阶段尚未完成完整 UMAP、heatmap、volcano、长基因标签、多行图例 benchmark，
也未实现这些场景的通用避让；具体限制见 [layout.md](layout.md)。
