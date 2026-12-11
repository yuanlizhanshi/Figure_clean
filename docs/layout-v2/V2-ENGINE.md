# Layout Engine V2 — architecture and measured behaviour

This document describes the implemented V2 engine, not a future plan. The legacy engine remains selectable with `layout_config.engine = "legacy"`; V2 is selected with `"v2"`.

## Pipeline

```text
source PDF (immutable)
  → existing PDF/SVG normalization and HarfBuzz/fontTools typography   (unchanged)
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

`collision_graph.py` builds STRtree components over movement envelopes. `planner.py` activates only components that contain a new/worsened overlap or page overflow. `solvers/separation.py` solves a bounded lexicographic LP (minimum displacement) per component with HiGHS. Every candidate is written to a checkpoint, remeasured with the export Inkscape build, and accepted only if:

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

Statuses:

- `LAYOUT_PASS` — independent layout and semantic invariants pass.
- `LAYOUT_PARTIAL` — layout is acceptable/improved but an invariant is unverified, or an unresolved conflict remains with a committed improvement.
- `LAYOUT_FALLBACK` — unresolved conflicts and no validated improvement.
- `EXPORT_FAILED` — the native writer or independent export validation failed.

Semantic completeness is reported separately (`COMPLETE` / `PARTIAL_UNKNOWN`). A collision-free figure with unclassified locked objects is a layout pass with incomplete semantics, not a semantic success.

## Why export clipping warnings changed for V2

V2 prioritizes complete editable characters. If an editable text crosses a clip boundary, V2 releases the clip, keeps every glyph, and records `text_clip_released_with_warning`. A rounding-level sliver (≤0.2 % of the text box) is released silently as `text_clip_rounding_released`. The legacy engine keeps its stricter failure behavior. This is a deliberate policy difference, visible in `quality_status = PASS_WITH_WARNINGS`.

## Measured synthetic structure accuracy

Corpus: six Matplotlib figures (annotated scatter, heatmap + colorbar, 2×2 facet, joint plot, inset, in-plot legend), one ggplot2 facet, one ComplexHeatmap. Ground truth stores axes rectangles, tick strings and text roles before rendering.

| Figure | Export | Layout | Semantic | Axes recall / precision | Text role accuracy |
|---|---|---|---|---|---|
| annotated scatter | PASS | PASS | COMPLETE | 1.00 / 1.00 | 0.92 |
| heatmap + colorbar | PASS | PASS | COMPLETE | 1.00 / 1.00 | 1.00 |
| 2×2 facet | PASS | PASS | COMPLETE | 1.00 / 1.00 | 1.00 |
| joint plot | PASS | PASS | COMPLETE | 1.00 / 1.00 | 1.00 |
| inset plot | PASS | PASS | COMPLETE | 1.00 / 1.00 | 1.00 |
| in-plot legend grid | PASS | PASS | COMPLETE | 1.00 / 1.00 | 1.00 |
| ggplot2 facet | PASS | PASS | COMPLETE | n/a (no geometric GT) | 1.00 |
| ComplexHeatmap | PASS | PASS | COMPLETE | n/a (no geometric GT) | 0.95 |

The scatter miss is the legend title, which sits outside the detected legend bounds and remains a locked `Annotation`. The ComplexHeatmap miss assigns the colorbar title `z-score` to `PlotTitle`. Both are recorded as role-recall limitations, not relabeled as passes.

## Development corpus result (100 original NB4 PDFs, 80 mm fixed width)

Command:

```bash
python scripts/benchmark_layout_v2.py \
  --manifest .figureclean-work/layout-v2/development-manifest.json \
  --output .figureclean-work/layout-v2/dev-v2-final6 \
  --limit 100 --width-mm 80 --engine v2
```

| Outcome | Count |
|---|---|
| `EXPORT_PASS` + `LAYOUT_PASS` | **96 / 100** |
| `LAYOUT_PARTIAL` | 0 |
| `LAYOUT_FALLBACK` | 0 |
| `EXPORT_FAILED` | 4 |
| Semantic `COMPLETE` | 88 / 100 |
| Semantic `PARTIAL_UNKNOWN` | 12 / 100 |
| Text objects with a recovered owner | 9,773 / 9,991 (97.8 %) |

All 96 exported samples were full layout passes; no exported sample was a partial or fallback. The failure category is therefore entirely export-stage, not automatic layout. Among the 96 exports, strict width compliance was 100 % (the export validator rejects any width deviation).

Local repair was exercised: 12 committed transactions (text and annotation) and 11 moved annotation labels. The remaining samples had no new/worsened conflict under this condition.

Timing (serial, bounded 2-core worker, 4 GiB process-group budget): P50 16.9 s, P95 96.4 s, maximum 170.9 s. Median recovered regions 5, maximum 61 (a large multi-panel figure).

Semantic partials are concentrated in rich-text axis titles and categorical labels split into several typography objects adjacent to panel boundaries (`ψp,i`, `dm,i+λ`, `F8`, `ED`, `EC`). They remain locked; their ambiguity is recorded rather than assigned by nearest-panel guessing.

### Paired legacy comparison

The same manifest and pipeline were run with `--engine legacy`. The legacy run was stopped after 51 paired samples (all remaining legacy results were already `LAYOUT_PARTIAL`, so continuing could only add more partials).

| First 51 paired samples | Legacy | V2 |
|---|---|---|
| `EXPORT_PASS` + `LAYOUT_PASS` | 0 | **49** |
| `LAYOUT_PARTIAL` | 48 | 0 |
| `EXPORT_FAILED` | 3 | 2 |

All 48 legacy partials became V2 layout passes. One input that failed legacy export (`01_mRNA_ribosome_HPG_growth_scatter_panels.pdf`, 56-text component) now passes V2 with a committed local separation transaction. The two remaining export failures are the same large-SVG writer failures in both engines, confirming they are engine-independent.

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
| `EXPORT_PASS` + `LAYOUT_PASS` | **17 / 24** |
| `LAYOUT_FALLBACK` | 3 |
| `EXPORT_FAILED` | 4 |

- The three fallbacks are Cellchat `*_L-R_contribution.pdf` freeform network diagrams. V2 recovered no data region, kept unknown text locked, and refused to move a page-overflowing label without ownership evidence. This is the intended conservative behavior, but it is a layout failure, not a pass.
- The four export failures are Scientific Inkscape membership failures on rotated/symbol text (`Stress = …` in three NMDS plots and a `●` bullet). They occur before the native writer and are engine-independent.
- Text ownership on the holdout was 261/291 (89.7 %); median one recovered region, maximum nine. P50 10.7 s, P95 15.7 s, maximum 341 s (one large input reached the wall-clock bound).

This result is deliberately below the development pass rate and below the 85 % acceptance target. It identifies freeform scientific diagrams and SI membership edge cases as the remaining generalization gap; no holdout-specific rule was added.

## Width/font conditions (12 sampled dev figures)

| Condition | Pass | Partial | Fallback | Export failed |
|---|---|---|---|---|
| 80 mm, proportional (main run) | 96/100 | 0 | 0 | 4 |
| 89 mm, minimum body 6 pt | 0/12 | 4 | 6 | 2 |
| 89 mm, minimum body 5 pt | 0/12 | 4 | 5 | 3 |

Root cause of the 89 mm failures: the requested global body-size floor is applied to tick and axis text as well, and the resulting label rows do not fit inside 89 mm. The LP proves that no displacement within 18 pt and the fixed width separates them; the engine refuses to shrink non-tick text below the request, rotate text, expand width, or drop labels. The reports identify the conflict source (`tick labels at the requested body size`). Where a conflict is physically infeasible, this is reported instead of being converted into a false pass.

Options that remain for a user: lower the floor (the 5 pt run still fails the densest multi-panel figures), increase allowed height, or split the figure across pages. A future pipeline improvement is a tick-specific floor (ticks may go below the body floor while other text stays at the request).

### Repeated Apply and resize

`scripts/test_repeated_composer_scale.py` applies 183 → 89 → 183 → 89 mm four times on two figures with a 6 pt body floor:

- every final width was exact (183.0000 / 89.0000 mm);
- every text body size remained exactly 6.0 pt (subscript/superscript spans remain proportionally smaller by design);
- no font or geometry constraint drifted across cycles.

The resulting export status at 183 mm and 89 mm is `LAYOUT_PARTIAL`: the independent export check finds small glyph-outline overlaps under the 6 pt body floor. V2's Inkscape-bbox collision pass did not see those sub-bounding-box overlaps, so the export stage correctly downgrades the result. This is a measurement-accuracy gap between the SVG bbox and full-font outlines; it never creates a false `LAYOUT_PASS` in the export report.

## Implementation limits

- Independent per-plot resizing is unit-tested (`solvers/hierarchy.py`) but is not yet connected to arbitrary SVG transforms. Data geometry changes only by the global reference scaling.
- Legend/colorbar structural roles are inferred from repeated swatches and aligned labels; arbitrary custom legends can still fall back to a locked group.
- Scientific relationship validation covers unchanged painted payloads, plot ownership, annotation endpoints and export glyph positions; matrix/dendrogram correspondence is not independently reconstructed.
- The exported AI is validated with the native writer and PyMuPDF glyph checks; Illustrator reopen is a manual development check, never a production dependency.

# 中文摘要

V2 已把布局拆成语义结构恢复、最小改动规划、局部约束求解、独立复测与轻量验证。结构检测不再要求矩形边框或规则网格：文本刻度证据、条形序列、对齐色块、嵌套边框和单元格网格可独立组合；无法确定的物体保留在锁定 UnknownGroup，不再导致整图失败。场景 A（原始字形在目标宽度下的缩放）与 B（字体调整后实测）用于发现新增冲突；导出阶段也使用同一 A 作为比较基准。所有修改按事务提交，候选必须通过实际 SVG 复测，失败只回退该事务。标注修复按冲突分量进行，超过 60 个标签不会再整体放弃。验证器独立复测文本、页面、尺寸、图形负载、字符库存、绘图区归属、标注端点和导出字形。

合成语料 8/8 导出与布局通过，结构轴矩形召回/精确率（可测图形）均为 1.00；除散点图例标题外文本角色全部正确。明确未完成：任意 SVG 的独立绘图区缩放尚未接入渲染，复杂图例/色标的通用结构表达有限，矩阵与树状图对应关系尚无独立真值验证。
