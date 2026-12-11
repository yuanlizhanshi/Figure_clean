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
- V2 clipping policy retains every editable character. Clip release is a warning (`PASS_WITH_WARNINGS`); a ≤0.2 % sliver is treated as rounding.

## Measured results

- Synthetic ground truth (Matplotlib ×6, ggplot2, ComplexHeatmap): **8/8** `EXPORT_PASS` + `LAYOUT_PASS`, semantic `COMPLETE`; axes recall/precision **1.00** where rectangles are known; text-role accuracy **1.00** except one legend title in the annotated-scatter figure.
- Development corpus (100 original NB4 PDFs, 80 mm fixed width): **96/100** `EXPORT_PASS` + `LAYOUT_PASS`, **0** layout partial and **0** layout fallback among exported samples, **4** deterministic export failures (three large-SVG writer failures under the bounded 4 GiB worker, one unsupported DejaVu oblique style). Strict width compliance **100/100**. Semantic `COMPLETE` 88/100; text ownership **97.8 %**.
- Timing: P50 16.9 s, P95 96.4 s, max 170.9 s (serial bounded worker). Median 5 regions, maximum 61.
- Paired legacy comparison on the first 51 samples: legacy **0** full passes (48 partial, 3 export failures); V2 **49** full passes (2 shared export failures). All 48 legacy partials became V2 passes, including one sample where legacy export failed.
- Independent holdout (24 single-page PDFs from other projects, no tuning): **17** pass, **3** freeform-network fallbacks, **4** Scientific Inkscape membership export failures; text ownership 89.7 %. This is below the 85 % target and is reported as such.
- 89 mm with a 6 pt body floor (12 samples): 0 full passes (4 partial, 6 fallback, 2 export failures). 5 pt does not rescue the dense multi-panel figures. Root cause is the global body floor applied to tick/axis rows while width is fixed; the engine reports infeasibility instead of illegal shrink/expand/drop.
- Repeated Apply 183↔89 mm: exact widths and exact 6.0 pt body sizes across four cycles; export status is partial where full-font outlines reveal small overlaps that the Inkscape bbox did not.

The 12 semantic partials are rich-text axis/legend fragments adjacent to panel boundaries (`ψp,i`, `dm,i+λ`, `F8`, `ED`, `EC`). They remain locked and are counted as unknown; they are not assigned by nearest-panel guessing.

## Not complete

- Independent per-plot resizing exists and is unit-tested (`solvers/hierarchy.py`) but is not yet connected to arbitrary SVG transforms. Data geometry currently changes only by the global reference scaling.
- Matrix/dendrogram correspondence, arbitrary custom legends/colorbars and shared-axis discovery have structured representations but not authoritative real-world ground truth.
- Three large-SVG exports fail in the bounded writer; one font-style substitution fails. These are export-pipeline limits, not layout successes.
- Illustrator reopen remains a development-only manual check. Production does not depend on Adobe.
- Legacy comparison and the independent holdout are reported in `V2-ENGINE.md`; no holdout-driven tuning is performed.

# 中文摘要

V2 已实现不依赖边框/规则网格的证据化结构恢复、独立语义场景图、A/B/C 最小改动比较、有界局部事务求解、分量标注修复和独立验证。100 个真实开发样本中 96 个同时通过导出与完整排版；所有成功导出样本均为完整排版通过，无局部回退；严格宽度符合 100/100。其余 4 个为确定性导出失败（三例大 SVG 写入、一例字体样式），不计为排版成功。合成真值 8/8 通过，可测结构召回/精确率 1.00。

仍有 12 个样本存在富文本片段语义归属不完整（97.8% 文本已归属），这些对象保持锁定；独立绘图区缩放尚未接入任意 SVG 渲染；矩阵/树状图对应关系缺少真实真值验证。不得把回退或导出警告计为自动排版成功。

## Resource incident and safe testing

The earlier three-way benchmark bypassed production worker limits and remains disabled. Use `scripts/benchmark_layout_v2.py` with a JSON list of original source PDFs. It uses a global single-runner lock, serial bounded workers, two CPU cores, single-threaded numerical libraries, a 4 GiB process-group budget, a 240-second wall limit and a 180-second CPU limit. It refuses new samples below 8 GiB available memory. Original PDFs are never modified.

2026-12-11 Windows logs recorded two unexpected shutdowns; no OOM kill was proven from WSL logs. This work used the bounded serial runner only.
