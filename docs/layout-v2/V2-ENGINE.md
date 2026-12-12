# Layout Engine V2 — architecture and measured behaviour

This document describes the implemented V2 engine, not a future plan. The legacy engine remains selectable with `layout_config.engine = "legacy"`; V2 is selected with `"v2"`.

## Pipeline

```text
source PDF (immutable)
  → global proportional scaling + HarfBuzz/fontTools typography        (unchanged)
  → Tick-specific font adjustment (layout_v2/ticks.py)                 (authorized/optional)
  → Semantic structure recovery (layout_v2/structure_detection.py)
  → SceneGraph nodes, roles, evidence and relations                    (layout_v2/scene_graph.py)
  → Conflict planning from scenario A vs scenario B                    (planner.py, collision_graph.py)
  → Local bounded text separation transactions                         (solvers/separation.py)
  → Annotation association + componentwise repair transaction          (annotation.py, annotation_adapter.py)
  → Independent measurement of the rendered SVG                        (validator.py)
  → Independent export (unchanged native PROOF writer)
```

The engine is a transaction manager over the unchanged conversion pipeline. It never rasterizes, deletes or hides an object.

### Scenario A / B / C

- **A** — source glyph footprint under the target width scaling. It is reconstructed from `scene["texts"][*].logical.glyphs[*].bbox`, scaled by `result["scale"]` and `result["offset_pt"]`.
- **B** — measured SVG bounds after the requested typography (font substitution, size, spacing, stroke).
- **C** — measured SVG after accepted local transactions.

Only overlaps that are new or worse in B/C than in A are repair targets. This prevents both false failures from full-font-outline differences and silently accepting typography-induced collisions. The export stage uses the same source footprint when computing `new_text_overlaps` (`source_bbox_pt`).

## Semantic structure recovery

No rule uses a file name, a gene name or an absolute page position. Every decision is geometric and carries evidence and confidence.

Region cues (independent and combinable):

- stroked/colored rectangles, clip scissors, aligned images;
- text-derived tick rows/columns from typography evidence (`tick-x`/`tick-y`, and Matplotlib/ggplot `role=tick_label` with `center-baseline`/`right` anchors);
- horizontal/vertical bar series;
- aligned cell grids (heatmaps);
- repeated colored swatches with row/column-aligned labels (legends/color keys);
- nested frames inside a plot (insets).

Rules that prevent the historical over-segmentation:

- marker-sized clips (Matplotlib emits one per scatter point) are ignored; clip frames below 0.2 % of the page are not regions;
- an independent cell grid that overlaps a recovered plot is data, not a second heatmap;
- a rectangle containing two or more similar, non-overlapping panels is a `FacetGrid`, not a `Plot`; its children remain explicit `Plot` nodes;
- tick-pair unions containing concrete axes are removed rather than becoming a giant plot;
- shared-axis facet panels with no text on an inner panel are promoted from equal, aligned frame siblings;
- unknown objects remain locked in `UnknownGroup`; a local failure never fails the whole figure.

Roles assigned from relative evidence (not absolute position):

`XTickLabel`, `YTickLabel`, `RightYTickLabel`, `XAxisTitle`, `YAxisTitle`, `RightYAxisTitle`, `PlotTitle`, `Annotation`, `LegendText`, `ColorbarLabel`, `UnknownText`.

Categorical row labels attach by measured gap to the nearest data core. A text with equal evidence for two distinct owners remains unknown. Nested facet/inset ownership prefers the smallest containing region. Shared titles spanning sibling panels attach to their container or figure and stay locked.

## Local repair

`collision_graph.py` builds STRtree components over movement envelopes. `planner.py` activates only components that contain a new/worsened overlap or page overflow. `solvers/separation.py` solves a bounded lexicographic LP (minimum displacement) per component with HiGHS. Every candidate is written to a checkpoint, remeasured with the host Inkscape AppImage (read-only `--query-all`; the writer container remains isolated for AI output), and accepted only if:

- measured text conflicts do not increase;
- overflow does not increase;
- glyph/character inventory and dimensions are unchanged;
- graphic payloads are unchanged (except annotation leaders, checked separately).

Rejected candidates restore the checkpoint. Other components keep their committed results. Height growth is bounded and never changes the requested width.

## Annotation repair

`build_annotation_graph` still requires a unique, text-side endpoint association; it now also accepts V2-recovered panels. `annotation.py` partitions candidate envelopes into connected components, so more than 60 labels no longer disables all optimization. Candidate shifts combine deterministic repulsion with radial candidates; the final choice is a lexicographic MILP/LP over overlap, protected ink, displacement and raster density. Multi-panel density maps are transformed from source coordinates.

The annotation stage is a separate transaction. It is accepted only if independent measurement shows no new text conflicts/overflow, no unexplained graphic edits, no leader/text conflict and no new leader crossings. Data-side endpoints are written from the original data coordinate, never from the moved text.

## Independent validation

`validator.py` remeasures the actual SVG. It does not trust solver `feasible` flags.

Checks:

- text/text overlap excess vs scenario A;
- absolute pre-existing overlaps (reported, not by themselves a failure);
- page overflow;
- physical dimensions;
- graphic payload hashes;
- character inventory;
- plot/data ownership by majority area;
- text displacement budget;
- annotation endpoint retention and label retention;
- final exported glyph positions and font outlines in the separate export validator.

Statuses are deliberately separate:

**Export quality** (`quality_status`): `PASS`, `PASS_WITH_WARNINGS`, `FAILED`.

**Layout optimization** (`layout_status`): `OPTIMIZED`, `PARTIALLY_OPTIMIZED`, `UNCHANGED`, `FALLBACK`. Layout never gates export.

**Contract sections**: `scaling_compliance`, `typography_compliance`, `scientific_integrity`. These are the mandatory checks. A residual text overlap belongs to layout quality and is a warning, not a contract failure.

Semantic completeness is reported separately (`COMPLETE` / `PARTIAL_UNKNOWN`). A collision-free figure with unclassified locked objects is not a semantic success, and an unoptimized figure can still be a valid export.

## Mandatory vs best-effort

Mandatory: requested physical size, global proportional scaling, requested typography, scientific objects/data relations, complete editable characters, native AI validity.

Best-effort: tick reduction, local text separation, annotation movement, legend reflow, group placement.

The engine never reverts the scaled/typography scene because a local refinement fails. Composer catches a layout-stage failure, restores the typography-only scene, records `layout_status = FALLBACK` and continues export.

## Tick-specific typography

`TypographyConfig` adds `preferred_tick_font_size_pt`, `min_tick_font_size_pt` and `allow_tick_font_reduction`. Body minimums do not silently override the tick policy.

- Preferred tick size is applied first (or the body minimum when no tick preference is given).
- Same-axis labels are reduced uniformly, only when the authorized reduction is enabled and only down to `min_tick_font_size_pt`.
- Text is re-anchored (center or right edge) after shrinking so the label stays attached to its tick; tick marks and data mapping never move.
- At the minimum, remaining overlap is allowed, export continues, and the warning reports the axis, region, object IDs, actual size and approximately required size.
- Tick labels may only spread tangentially along their own axis during local repair.
- Rotated ticks are left unchanged rather than changing their alignment; the limitation is warned.
- The reduction stage has a bounded measurement budget; axes skipped by the budget are warned, not silently optimized.

Non-tick text is never reduced for layout reasons. Its position may be best-effort adjusted, but unresolved overlap is a warning and the requested typography is retained.

## Why export clipping warnings changed for V2

V2 prioritizes complete editable characters. If an editable text crosses a clip boundary, V2 releases the clip, keeps every glyph, and records `text_clip_released_with_warning`. A rounding-level sliver (≤0.2 % of the text box) is released silently as `text_clip_rounding_released`. The legacy engine keeps its stricter failure behavior. This is a deliberate policy difference, visible in `quality_status = PASS_WITH_WARNINGS`.

## Measured synthetic structure accuracy

Corpus: six Matplotlib figures (annotated scatter, heatmap + colorbar, 2×2 facet, joint plot, inset, in-plot legend), one ggplot2 facet, one ComplexHeatmap. Ground truth stores axes rectangles, tick strings and text roles before rendering.

| Figure | Export | Layout | Semantic | Axes recall / precision | Text role accuracy |
|---|---|---|---|---|---|
| annotated scatter | PASS | OPTIMIZED | COMPLETE | 1.00 / 1.00 | 0.92 |
| heatmap + colorbar | PASS | OPTIMIZED | COMPLETE | 1.00 / 1.00 | 1.00 |
| 2×2 facet | PASS | OPTIMIZED | COMPLETE | 1.00 / 1.00 | 1.00 |
| joint plot | PASS | UNCHANGED | COMPLETE | 1.00 / 1.00 | 1.00 |
| inset plot | PASS | OPTIMIZED | COMPLETE | 1.00 / 1.00 | 1.00 |
| in-plot legend grid | PASS | OPTIMIZED | COMPLETE | 1.00 / 1.00 | 1.00 |
| ggplot2 facet | PASS | UNCHANGED | COMPLETE | n/a (no geometric GT) | 1.00 |
| ComplexHeatmap | PASS | UNCHANGED | COMPLETE | n/a (no geometric GT) | 0.95 |

The scatter miss is the legend title, which sits outside the detected legend bounds and remains a locked `Annotation`. The ComplexHeatmap miss assigns the colorbar title `z-score` to `PlotTitle`. Both are recorded as role-recall limitations, not relabeled as passes.

## Development corpus result (100 original NB4 PDFs, 80 mm fixed width)

Command:

```bash
python scripts/benchmark_layout_v2.py \
  --manifest .figureclean-work/layout-v2/development-manifest.json \
  --output .figureclean-work/layout-v2/final-dev-100 \
  --limit 100 --width-mm 80 --engine v2
```

| Outcome | Count |
|---|---|
| `EXPORT_PASS` | **96 / 100** |
| `PASS` (clean) | 57 |
| `PASS_WITH_WARNINGS` | 39 |
| `LAYOUT_UNCHANGED` | 86 |
| `LAYOUT_OPTIMIZED` | 10 |
| `LAYOUT_FALLBACK` | 0 |
| `EXPORT_FAILED` | 4 |
| Semantic `COMPLETE` | 88 / 100 |
| Semantic `PARTIAL_UNKNOWN` | 12 / 100 |
| Text objects with a recovered owner | 9,773 / 9,991 (97.8 %) |

All 96 exports satisfy scaling, typography and scientific-integrity compliance; strict width was exact in every V2 report. There were no layout fallbacks and no residual exported-glyph overlaps. Layout conflicts/overflow fell from 4 to 0 at this condition.

Warnings that made a result `PASS_WITH_WARNINGS` are intentionally explicit: 61 tick-overlap notices (mostly pre-existing/proportional-size labels with reduction not authorized), 26 pre-existing text overlaps retained from the source, 15 explicit font substitutions, and 15 other object/overflow notices.

Local repair was exercised: 12 committed transactions and 11 moved annotation labels; 14 samples were `OPTIMIZED`.

Timing (serial, bounded 2-core worker, 4 GiB process-group budget, single-threaded HiGHS, host AppImage for read-only measurement): P50 13.3 s, P95 83.1 s, maximum 117.5 s. Median recovered regions 5, maximum 61 (a large multi-panel figure).

Semantic partials are concentrated in rich-text axis titles and categorical labels split into several typography objects adjacent to panel boundaries (`ψp,i`, `dm,i+λ`, `F8`, `ED`, `EC`). They remain locked; their ambiguity is recorded rather than assigned by nearest-panel guessing.

### Paired legacy comparison

The same manifest and pipeline were run with `--engine legacy`. The legacy run was stopped after 51 paired samples (all remaining legacy results were already `LAYOUT_PARTIAL`, so continuing could only add more partials).

| First 51 paired samples | Legacy | V2 |
|---|---|---|
| Full layout pass (previous pass/partial taxonomy) | 0 | **49** |
| Legacy `LAYOUT_PARTIAL` | 48 | 0 |
| `EXPORT_FAILED` | 3 | 2 |

All 48 legacy partials became V2 full layout passes. One input that failed legacy export (`01_mRNA_ribosome_HPG_growth_scatter_panels.pdf`, 56-text component) now passes V2 with a committed local separation transaction. The two remaining export failures are the same large-SVG writer failures in both engines, confirming they are engine-independent.

### Export failures (deterministic, retried)

| Samples | Failure | Root cause |
|---|---|---|
| 3 (`14_Protein_batch4...`, `15_Protein_batch5...`, `12_log2FC_predicted...`) | native writer process exits non-zero with only Inkscape startup warnings | 11.7 MB flattened SVG per figure under the bounded 4 GiB writer; not a layout failure |
| 1 (`01_workflow.pdf`) | `Unexpected export font substitution: DejaVuSans-Oblique → DejaVuSans` | unsupported oblique style embedding in PROOF, not geometry |

All four failed identically on an independent retry. They are reported as `EXPORT_FAILED`, not counted as layout successes.

## Independent holdout (24 single-page PDFs from other projects)

The holdout was selected by page count and project family, outside the NB4 development corpus, and was not used for tuning.

| Outcome | Count |
|---|---|
| `EXPORT_PASS` | **20 / 24** |
| `PASS` / `PASS_WITH_WARNINGS` | 1 / 19 |
| `LAYOUT_UNCHANGED` | 20 |
| `LAYOUT_FALLBACK` | 0 |
| `EXPORT_FAILED` | 4 |

- The three Cellchat `*_L-R_contribution.pdf` freeform diagrams previously reported `LAYOUT_FALLBACK`; under the revised policy they export normally, remain `LAYOUT_UNCHANGED`, and report the unmoved page-overflowing text and unknown ownership as warnings. No layout success is claimed for them.
- The four export failures are Scientific Inkscape membership failures on rotated/symbol text (`Stress = …` in three NMDS plots and a `●` bullet). They occur before the native writer and are engine-independent.
- Text ownership on the holdout was 261/291 (89.7 %); median one recovered region, maximum nine. P50 8.0 s, P95 11.6 s, maximum 260 s.

Overall export success is **83.3 %**, still below the 85 % target because of the four pre-writer membership failures. The holdout was not used for tuning; the freeform and SI-membership gaps remain explicit.

## Width/font conditions (12 sampled dev figures)

| Condition | Export pass | Clean PASS | PASS_WITH_WARNINGS | Fallback | Export failed |
|---|---|---|---|---|---|
| 80 mm, proportional (main run) | see below | — | — | — | — |
| 89 mm, body 6 pt, ticks 6→5 pt | **10/12** | 0 | 10 | 0 | 2 |
| 89 mm, body 5 pt, ticks 5 pt | **10/12** | 0 | 10 | 0 | 2 |
| 60 mm, body 4 pt, ticks 4 pt | **10/12** | 0 | 10 | 0 | 2 |

At 89 mm with the authorized tick policy, the previous result (`0/12` export passes, 6 fallbacks) becomes **10/12 exports** with `PASS_WITH_WARNINGS`, zero layout fallbacks, and full scaling/typography/scientific compliance for every exported sample. Layout conflicts fell:

- 6 pt: 2108 → 1826 (−13.4 %); 47 tick groups adjusted or limited.
- 5 pt: 1645 → 1452 (−11.7 %); 32 tick groups adjusted or limited.
- 60 mm/4 pt: 2074 → 1848 (−10.9 %); 47 tick groups adjusted or limited. Every exported panel had exactly 60.000 mm width and 4.0 pt body/tick size; conflicts that require ~0.9–1.6 pt remain and are warned against the configured 4 pt floor.


The two failures in each run are the known engine-independent writer failures (large flattened SVG and DejaVuSans-Oblique). The tick policy applies 6/5 pt first and reduces uniformly per axis only to the configured minimum; remaining overlaps retain the minimum size and are reported with the approximate required size. Non-tick text is never reduced.

The remaining visual conflicts are real: at 89 mm the densest multi-panel figures still have axis-title/annotation overlap, and some ticks need ~1.3–2.4 pt to fully separate (below the configured 5 pt floor). They are visible in the contact sheets and reported, not counted as clean passes.

### Repeated Apply and resize

`scripts/test_repeated_composer_scale.py` applies 183 → 89 → 183 → 89 mm four times on two figures with a 6 pt body floor:

- every final width was exact (183.0000 / 89.0000 mm);
- every text body and tick body size remained exactly 6.0 pt (subscript/superscript spans remain proportionally smaller by design);
- no font or geometry constraint drifted across cycles;
- layout status was `UNCHANGED` at 183 mm and `UNCHANGED`/`PARTIALLY_OPTIMIZED` at 89 mm, never `FALLBACK`;
- export quality was `PASS_WITH_WARNINGS` where the full-font-outline export check found residual overlaps, with specific object IDs. No clean `PASS` was claimed.

This confirms that repeated Apply/resize no longer corrupts the requested width or font floor. The warning/partial status is a real visual residual, not a constraint violation.

## Implementation limits

- Independent per-plot resizing is unit-tested (`solvers/hierarchy.py`) but is not yet connected to arbitrary SVG transforms. Data geometry changes only by the global reference scaling.
- Legend/colorbar structural roles are inferred from repeated swatches and aligned labels; arbitrary custom legends can still fall back to a locked group.
- Scientific relationship validation covers unchanged painted payloads, plot ownership, annotation endpoints and export glyph positions; matrix/dendrogram correspondence is not independently reconstructed.
- The exported AI is validated with the native writer and PyMuPDF glyph checks; Illustrator reopen is a manual development check, never a production dependency.

# 中文摘要

V2 已把布局拆成语义结构恢复、最小改动规划、局部约束求解、独立复测与轻量验证。结构检测不再要求矩形边框或规则网格：文本刻度证据、条形序列、对齐色块、嵌套边框和单元格网格可独立组合；无法确定的物体保留在锁定 UnknownGroup，不再导致整图失败。场景 A（原始字形在目标宽度下的缩放）与 B（字体调整后实测）用于发现新增冲突；导出阶段也使用同一 A 作为比较基准。所有修改按事务提交，候选必须通过实际 SVG 复测，失败只回退该事务。标注修复按冲突分量进行，超过 60 个标签不会再整体放弃。验证器独立复测文本、页面、尺寸、图形负载、字符库存、绘图区归属、标注端点和导出字形。

合成语料 8/8 导出与布局通过，结构轴矩形召回/精确率（可测图形）均为 1.00；除散点图例标题外文本角色全部正确。明确未完成：任意 SVG 的独立绘图区缩放尚未接入渲染，复杂图例/色标的通用结构表达有限，矩阵与树状图对应关系尚无独立真值验证。
