# Composer validation and dependency audit

## English

Tested locally on 2026-12-06. This is the first usable panel-level Composer, not complete Illustrator parity. No benchmark PDFs or user research data are included in the distributable wheel.

### Reuse and selection

- Existing `NativeRuntime.prepare` retains Scientific Inkscape logical text recovery, original PDF glyph geometry, fontTools metrics and supported mask adaptations.
- Existing `normalize_scene`, `optimize_scene`, `native_cleanup` and repaired PROOF writer handle scientific formatting, cleanup and native output. No replacement clustering/parser/writer was introduced.
- Fabric.js 7.4.0, npm commit `ce64f450bad811750cb5a75aa749fc1502c644be`, MIT: actual source inspected in `SelectableCanvas.ts`, `ActiveSelection.ts`, and `controls/commonControls.ts`. Selection, modifier multiselection, transform controls, rotation, serialization and viewport transforms support the panel-only editor. Its unmodified bundle is vendored for offline local use.
- Konva's `src/shapes/Transformer.ts` was inspected: aspect constraints, rotation snaps and bounded transforms are suitable alternatives, but require a separate selection/editor abstraction. No second canvas library was added.
- svg.js `src/types/Matrix.js` supplies SVG affine operations, not a complete panel-selection interface. Existing lxml scene assembly remains in the backend.
- PDF.js `src/display/api.js` provides `getViewport`/`render`, but the existing PyMuPDF/Inkscape preview path already renders both original PDFs and adapted scenes. Adding a second PDF renderer was unnecessary.

Primary sources: [Fabric.js](https://github.com/fabricjs/fabric.js), [Konva Transformer](https://github.com/konvajs/konva/blob/master/src/shapes/Transformer.ts), [svg.js Matrix](https://github.com/svgdotjs/svg.js/blob/master/src/types/Matrix.js), [PDF.js display API](https://github.com/mozilla/pdf.js/blob/master/src/display/api.js). Local copies and SHA-256 records are under the ignored `benchmarks/composer/research` directory.

### Irregular NB4 figure

Original PDF copies: correlation (A), PCA (B), RNA degradation (C), heatmap (D). A occupies the large upper-left area; B/C occupy the upper-right; D spans the lower width. The artboard is **183 × 250 mm**. Height accommodates original panel proportions; no scientific data aspect ratios were changed. PCA/RNA remained held-out: no layout parameters were fitted to them. This benchmark uses proportional scaling.

The final `Figure1.ai` was closed/reopened in Illustrator 30.0.0 using the development observer. It measured:

| Check | Actual result |
|---|---:|
| Artboards | 1 |
| Maximum artboard dimension error | 0.0000104 mm |
| Native TextFrames | 112 |
| Editable characters | 515 |
| Logical text inventory | Exact |
| Per-character font/size inventory | Exact (size comparison rounded to 0.001 pt) |
| Unexpected font substitutions | 0 |
| Maximum glyph displacement from assembled scene | 0.000216 pt |
| Maximum glyph displacement from scaled original glyphs | 0.002800 pt |
| Paths | 662 |
| Original raster images | 4 retained |
| Clipping paths retained | 86 |
| Named layers | Panel A, B, C, D; Panel labels |

There is no extra screenshot image in the export. Native record validation and character positioning are required before atomic publication. The SVG resource namespace is unique per panel and PROOF regenerates all native text references together.

Rendering comparisons against independently placed/scaled original PDF panels:

| Panel | SSIM 150 DPI | SSIM 300 DPI |
|---|---:|---:|
| A correlation | 0.99636 | 0.99830 |
| B PCA | 0.96840 | 0.98720 |
| C degradation | 0.98488 | 0.99212 |
| D heatmap | 0.99598 | 0.99659 |

These are measured differences, **not pixel-identical visual acceptance**. PCA shows the largest difference. Glyph origin/font checks passed, but these SSIM values alone do not prove every path, stroke and transparency is identical. Necessary/unsupported clips remain rather than being destructively released. Complete per-path equivalence remains unverified.

### Interactive and supplementary checks

Browser automation passed: PDF resource workflow, insertion, exact millimeter input, actual pointer drag/corner resize, 12-degree rotation with native export, duplicate, undo/redo, multiselection alignment, zoom invariance, automatic labels, project ZIP save/reopen, four-panel AI download, and asynchronous scientific preserve-size previews. Tests include project-path traversal rejection, input immutability, independent instance settings, invalid numeric geometry and failed-export atomicity.

A separate original D1–D5 PDF was converted through Composer at **183 mm**, minimum body font **5 pt**, flexible height. The resulting panel is **42.796 mm** high; native/glyph validation passed. The browser auxiliary rich-text test also exported italic R and a true superscript in one native text record. Synthetic auxiliary text combines the same styles; native/glyph validation passed, alongside line/arrow/rectangle/ellipse/bracket export. The tests caught and fixed discarded leading spaces across SVG spans by preserving XML whitespace; auxiliary text is serialized as one continuous anchored story.

Further Illustrator checks for these supplementary files were stopped because user documents `20261130_Figure2.ai` and `FigS5.pdf` had unsaved changes. They were not closed or modified. These additional outputs therefore have static/PDF-compatible validation, **not fresh Illustrator acceptance**. The irregular four-panel figure's Illustrator report was completed earlier.

Full regression at this stage: **161 passed, 2 skipped**. Wheel build includes HTML/CSS/JS, Fabric bundle/license, and the CLI entry. Additional limitations are listed in [Composer guide](composer.md).

Artifacts (local, ignored): `benchmarks/composer/Figure1.ai`, `Figure1.figureclean`, `Figure1.report.json`, `Figure1.ai.json`, `validation.json`, browser screenshots/logs, synthetic auxiliary and scientific test outputs. The production package does not import the archived COM/JSX observer.

## 中文

2026-12-06 本地验证。这是可用的 panel 级 Composer 首版，不代表已实现完整 Illustrator。发行包不包含用户科研 PDF 或 benchmark 数据。

复用了现有 Scientific Inkscape 文字恢复、原始 glyph geometry、fontTools、缩放/字体/布局优化、清理及修复后的 PROOF Writer。没有重写 parser、文字聚类或 AI Writer。实际阅读了 Fabric.js 7.4.0 的选择、多选、控件源码，以及 Konva Transformer、svg.js Matrix、PDF.js display API；最终仅集成 Fabric.js，原样附带 MIT 许可证，预览继续复用现有后端。源码链接与版本见英文部分。

真实 NB4 拼图使用原始 PDF 副本：A correlation 左上大图，B PCA、C degradation 位于右上，D heatmap 横跨下方；画板 **183 × 250 mm**。保持原始比例，没有针对 held-out PCA/RNA 调整算法。

Illustrator 30.0.0 实际重新打开后确认：**1 个画板、112 个原生文字对象、515 个可编辑字符、662 个路径、4 个原始图像**；逻辑文字及字符字体/字号清单一致，未检测到字体替换。画板最大尺寸误差约 **0.0000104 mm**，相对组装场景的最大字形偏移 **0.000216 pt**，相对缩放后原 PDF 字形偏移 **0.002800 pt**。具备 Panel A–D 和 Panel labels 命名图层。

仍保留 **86 个必要或暂不支持清理的裁剪路径**。表中的 150/300 DPI SSIM 是实际测量结果，不代表像素完全一致；PCA 差异最大。文字位置检查通过不等于每条路径、透明度都已证明无损，逐路径完整等价仍未验证。没有把画布截图作为 AI 内容。

浏览器通过实际拖动、角点缩放、12° 旋转后原生导出、毫米输入、复制、多选对齐、撤销重做、缩放不改变物理尺寸、标签、项目保存重开、四图 AI 下载和异步科研字号预览等测试。单元测试覆盖实例隔离、原始文件不修改、危险 ZIP 路径拒绝、非法尺寸和失败导出的原子性。

另用原始 D1–D5 PDF 测试 **183 mm、最小 5 pt、允许增高**，实际高度 **42.796 mm**，原生结构和字形位置检查通过。浏览器辅助富文本端到端导出以及合成辅助文字均保留同一对象中的斜体和真实上标，线段、箭头、矩形、椭圆、括号也通过静态导出检查。测试发现并修复了 SVG 跨 span 前导空格丢失问题。

补充样本准备进入 Illustrator 验证时，检测到用户 `20261130_Figure2.ai` 和 `FigS5.pdf` 有未保存修改，已停止附加测试，未关闭或修改它们。因此补充样本只有静态/PDF 兼容层验证，不能宣称已完成新的 Illustrator 验收；四图 Figure1 的 Illustrator 验收此前已完成。

本阶段回归 **161 通过、2 跳过**，wheel 已包含网页静态资源、Fabric 许可证及 CLI。其余边界见 [Composer 操作说明](composer.md)。验收文件和截图位于本地忽略目录 `benchmarks/composer/`；生产包不调用 COM/JSX 或 Adobe。

### Drag redraw regression / 拖动重绘回归

`tests/browser_composer_redraw.py` reproduces an empty canvas after a real mouse drag when preview requests fail. It fails before the fix and passes after it. Redraw now prepares all images before replacing the visible canvas and reuses a bounded image cache. Failed image loads retain the previous frame. The existing real-PDF drag/drop regression also passes.

`tests/browser_composer_redraw.py` 使用真实鼠标拖动及失败的预览请求复现白屏：修复前失败，修复后通过。现在先准备好全部预览再替换画布，并通过有容量限制的图片缓存复用预览；图片加载失败时保留原画面。已有真实 PDF 拖动与拖放回归测试也通过。

### Keyboard deletion / 键盘删除

`tests/browser_composer_delete.py` verifies Delete after canvas selection, undo, Backspace, locked-selection feedback, and safe editing in font inputs. Clicking the canvas explicitly transfers keyboard focus. The selection-frame lock button displays its state and disables movement, resizing and rotation. Explicit Delete also removes locked selections; undo restores them.

`tests/browser_composer_delete.py` 验证画布选中后 Delete 删除、撤销、Backspace 删除、锁定提示及字体输入框编辑保护。点击画布会明确转移键盘焦点。选中框上的锁按钮显示当前状态，并禁用移动、缩放和旋转。明确按 Delete 时也可删除锁定的选中对象，撤销可恢复。

### Processing feedback / 处理提示

`tests/browser_composer_busy.py` uses delayed preview/export responses to verify immediate progress display, default layout optimization, keyboard-edit protection, successful preview completion and control recovery after export failure. Network replies are simulated in this UI regression; it does not constitute a new native AI compatibility benchmark.

`tests/browser_composer_busy.py` 通过延迟的预览/导出响应验证即时提示、默认布局优化、键盘编辑保护、预览完成及导出失败后的控件恢复。本项界面回归使用模拟网络响应，不代表新增原生 AI 兼容性验收。

### Split axis titles and visible failures / 分段轴标题与错误反馈

A three-panel project exposed a layout bug: two editable fragments of a ratio axis title were individually centered, while its outlined slash followed the data geometry. The layout adapter now positions same-baseline, consistently scaled X-axis title fragments as a group and transforms vector symbols enclosed by the original title bounds with that group. It rejects incompatible scales or multiline cases. A synthetic regression checks both fragment separation and the intervening vector symbol. Preview errors and blocked exports now display a modal with the panel/file name; failed layers are marked explicitly, and the previous preview is identified as unapplied output.

三图项目暴露了布局错误：比值轴标题的两段可编辑文字分别居中，而路径斜杠跟随数据图形变换。现在对于同基线、字号缩放比例一致的分段横轴标题统一定位，并让原标题范围内的矢量符号一起变换；不兼容比例和多行情况仍明确报错。合成回归测试验证两段文字间距及中间符号的位置。预览失败和导出被拦截时弹窗显示具体子图、文件名；图层列表标记失败，明确提示旧预览不代表已应用修改。

The isolated copy of the reported three-PDF project now exports `benchmarks/composer/three-panel-debug/three_panels_fixed.ai`: 230 native text records, 1,724 validated characters, zero font substitutions, maximum glyph-origin error 0.000250 pt versus the adapted scene. All three layout reports have zero remaining text collisions. The 5–8 pt body-size limits retain smaller proportional script text. This run validates native records and embedded PDF glyph geometry without a fresh Illustrator import; original PDFs and the active user project were not modified.

该三 PDF 项目的独立副本已成功导出 `benchmarks/composer/three-panel-debug/three_panels_fixed.ai`：230 个原生文字记录，校验 1,724 个字符，字体替换为零，相对适配场景的最大字形原点误差为 0.000250 pt。三个布局报告的剩余文字碰撞均为零。正文 5–8 pt 限制保留按比例缩小的上下标。本轮校验原生记录及嵌入 PDF 字形几何，未重新进行 Illustrator 导入；原始 PDF 和用户正在使用的项目均未修改。

### Asymmetric panel boundary regression / 非对称子图边界回归

The ribosome/synthesis figure exposed inferred equal-cell boundaries that cut inside a detected data frame. Boundaries are now constrained to the actual gap between adjacent detected data frames; true cross-panel graphics still fail conservatively. The real five-panel PDF passes layout with zero remaining text collisions and exports 61 native text records / 407 validated characters, retaining all five source image objects. Maximum glyph-origin error is 0.000105 pt, with zero font substitutions. Validation uses an isolated project copy and native/PDF checks, without a new Illustrator import.

核糖体/合成图暴露了等宽网格分界线切进真实绘图区的问题。现在把分界线限制在相邻检测绘图区之间的实际空隙内；真正跨子图的对象仍保守报错。该真实五子图 PDF 的剩余文字碰撞为零，成功导出 61 个原生文字记录并校验 407 个字符，保留全部 5 个原始图像对象。最大字形原点误差为 0.000105 pt，字体替换为零。测试使用独立项目副本及原生记录/PDF 校验，未重新进行 Illustrator 导入。
