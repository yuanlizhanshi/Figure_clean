# Layout Engine V2 — implementation status

This branch is experimental. AI export success alone is not automatic layout acceptance. The legacy engine remains selectable; V2 is selected explicitly with `layout_config.engine = "v2"`.

## Implemented and independently tested

- Evidence-based structure recovery without requiring frames or a regular grid: combined rectangle/clip/image, text-tick, bar-series, aligned-cell, legend-swatch and nested-frame cues. Marker-sized clips, contained cell fragments and tick-pair unions are suppressed; facets and insets are represented as hierarchy, not flattened into one grid.
- Semantic scene graph with stable source IDs, original/current bounds, role evidence, confidence, containment, anchors, scale groups and unknown locked groups.
- Scenario A/B/C comparison. A is the source glyph footprint under target scaling, B is measured typography, C is measured after committed transactions. Export uses the same A when deciding whether a text overlap is new.
- Bounded local separation transactions with STRtree components, HiGHS LP minimum displacement, actual SVG remeasurement and rollback. The component budget is 96 (bounded ≤128); a 56-text component now commits instead of falling back.
- Componentwise annotation association and repair; more than 60 active labels no longer disable all optimization. Separate transaction acceptance requires no new text conflict, no unexplained graphic edit, no leader/text conflict and no new leader crossings.
- Independent validator for conflicts, overflow, dimensions, character inventory, graphic payloads, plot ownership, displacement budgets and annotation endpoints. Export validation independently checks glyph positions and font outlines.
- V2 Composer path, semantic boundaries/inspection/overrides and no implicit width expansion. Repeated Apply re-runs typography at the requested width.
- Best-effort layout contract: a layout-stage exception restores the typography-only scene, records `FALLBACK`, and export continues. Scaling, typography and scientific integrity are mandatory; residual overlap is a warning.
- Tick-specific typography: preferred/min tick sizes, authorized axis-uniform reduction with re-anchoring to the tick, required-size estimation, and warnings at the configured minimum. Non-tick text is never reduced.
- Export quality (`PASS`/`PASS_WITH_WARNINGS`/`FAILED`), layout status (`OPTIMIZED`/`PARTIALLY_OPTIMIZED`/`UNCHANGED`/`FALLBACK`) and contract sections are independent.
- Single-threaded HiGHS and host-AppImage read-only measurement keep bounded workers within CPU/memory limits on large scenes.
- V2 clipping policy retains every editable character. Clip release is a warning (`PASS_WITH_WARNINGS`); a ≤0.2 % sliver is treated as rounding.

## Measured results

- Synthetic ground truth (Matplotlib ×6, ggplot2, ComplexHeatmap): **8/8** export pass, semantic `COMPLETE`, layouts `OPTIMIZED`/`UNCHANGED`; axes recall/precision **1.00** where rectangles are known; text-role accuracy 1.00 except one legend title (scatter) and one colorbar title (ComplexHeatmap).
- Development corpus (100 original NB4 PDFs, 80 mm fixed width): **96/100 export pass**, **57** clean `PASS`, **39** `PASS_WITH_WARNINGS`, **0** layout fallbacks, **4** deterministic export failures (three large-SVG writer failures under the bounded 4 GiB writer, one unsupported DejaVu oblique style). Layout status: 86 `UNCHANGED`, 10 `OPTIMIZED`, 0 `PARTIALLY_OPTIMIZED`, 0 `FALLBACK`. All 96 exports passed scaling/typography/scientific compliance; width exact in all V2 reports. Semantic `COMPLETE` 88/100; text ownership **97.8 %**. Layout conflicts/overflow 4→0.
- Timing: P50 13.3 s, P95 83.1 s, max 117.5 s. Median 5 regions, maximum 61.
- Paired legacy comparison on the first 51 samples: legacy **0** full passes (48 partial, 3 export failures); V2 **49** full passes (2 shared export failures). All 48 legacy partials became V2 full passes.
- Independent holdout (24 single-page PDFs from other projects, no tuning): **20/24 export pass** (1 clean `PASS`, 19 `PASS_WITH_WARNINGS`), **0** layout fallbacks, **4** Scientific Inkscape membership export failures; all exported layouts `UNCHANGED`. Text ownership 89.7 %. Export success 83.3 %, below the 85 % target because of the four pre-writer failures.
- 89 mm conditions: with body 6 pt/ticks 6→5 pt and body 5 pt/ticks 5 pt, each **10/12 export pass**, all `PASS_WITH_WARNINGS`, **0 fallbacks**, 2 known export failures. Layout conflicts fell 2108→1826 (6 pt) and 1645→1452 (5 pt); 47/32 tick groups adjusted or limited. Remaining dense-panel overlaps are real and warned with required sizes.
- 60 mm with body/tick 4 pt: **10/12 export pass**, **0 fallbacks**, exact 60.000 mm and 4.0 pt body/tick sizes, scaling/typography/scientific compliance 10/10; conflicts 2074→1848 (−10.9 %). Ticks needing ~0.9–1.6 pt remain overlapped and warn against the configured 4 pt floor.
- Repeated Apply 183↔89 mm: exact widths and exact 6.0 pt body/tick sizes across four cycles; layout status `UNCHANGED`/`PARTIALLY_OPTIMIZED`, never fallback. Residual visual overlaps are warnings, not constraint drift.

The 12 semantic partials are rich-text axis/legend fragments adjacent to panel boundaries (`ψp,i`, `dm,i+λ`, `F8`, `ED`, `EC`). They remain locked and are counted as unknown; they are not assigned by nearest-panel guessing.

## Not complete

- Independent per-plot resizing exists and is unit-tested (`solvers/hierarchy.py`) but is not yet connected to arbitrary SVG transforms. Data geometry currently changes only by the global reference scaling.
- Matrix/dendrogram correspondence, arbitrary custom legends/colorbars and shared-axis discovery have structured representations but not authoritative real-world ground truth.
- Freeform Cellchat contribution diagrams now export without fallback, but V2 recovers no data region for them, so their layout remains `UNCHANGED` with warnings. No optimization success is claimed.
- Three large-SVG exports fail in the bounded writer; one font-style substitution fails. Four holdout exports fail Scientific Inkscape membership before the writer. These are pipeline limits, not layout successes.
- Dense 89 mm panels retain real visual overlap after the tick minimum (e.g. axis titles/annotations); warnings report object IDs, actual sizes and approximate required tick sizes.
- Illustrator reopen remains a development-only manual check. Production does not depend on Adobe.
- Legacy comparison and the independent holdout are reported in `V2-ENGINE.md`; no holdout-driven tuning is performed.

# 中文摘要

V2 已实现不依赖边框/规则网格的证据化结构恢复、独立语义场景图、A/B/C 最小改动比较、有界局部事务求解、分量标注修复和独立验证。布局已改为 best-effort：缩放、用户字体和科学完整性为硬约束，局部优化失败不会回退排版场景，也不会阻断导出。新增刻度独立字号策略（首用期望字号，允许时按轴统一缩到下限并重新对齐刻度锚点，达到下限仍重叠则保留并报告所需字号）。

100 个真实开发样本：96 个导出成功，57 个无警告 PASS、39 个 PASS_WITH_WARNINGS，0 个布局回退；4 个为确定性导出失败（三例大 SVG 写入、一例字体样式）。96 个成功导出全部满足尺寸、字体和科学完整性要求，宽度 100% 精确。布局冲突/溢出 4→0。合成真值 8/8 通过。独立 holdout 20/24 导出成功（83.3%，4 例 SI membership 失败），0 回退。89 mm + 6/5 pt 条件均从此前 0 通过、6 回退改善为 10/12 导出成功、0 回退，冲突分别下降 13.4%/11.7%。

仍有 12 个开发样本存在富文本片段语义归属不完整（97.8% 文本已归属），这些对象保持锁定；自由网络示意图（Cellchat）可导出但布局为 UNCHANGED 并带警告；独立绘图区缩放尚未接入任意 SVG 渲染；矩阵/树状图对应关系缺少真实真值验证。不得把回退、UNCHANGED 或导出警告计为完美排版。

## Resource incident and safe testing

The earlier three-way benchmark bypassed production worker limits and remains disabled. Use `scripts/benchmark_layout_v2.py` with a JSON list of original source PDFs. It uses a global single-runner lock, serial bounded workers, two CPU cores, single-threaded numerical libraries, a 4 GiB process-group budget, a 240-second wall limit and a 180-second CPU limit. It refuses new samples below 8 GiB available memory. Original PDFs are never modified.

2026-12-11 Windows logs recorded two unexpected shutdowns; no OOM kill was proven from WSL logs. This work used the bounded serial runner only.
