# Baseline audit and reuse decisions

Baseline: local checkpoint `7c64cb4`, including the previously uncommitted reliability repairs. No original research PDF was modified.

| Failure class | Code evidence | Consequence / V2 response |
|---|---|---|
| Structure recovery | `layout.detect_panels` requires supported rectangular regions and rejects nesting | UnknownGroup contains unclassified objects; general detector remains a gap |
| Object association | `owner` / `build_graph` use positional thresholds; spanning graphic raises | Per-object failure isolation; whole-footprint graphic containment |
| Role recovery | `build_graph` uses numeric content, rotation and absolute position | Keep evidence/confidence; accept explicit overrides; do not claim universal semantics |
| Model capacity | one `uniform_data_scale` and row/column arrays in `_optimize_scene` | Separate plot-scale solver; rendering integration still pending |
| Failure coupling | one `LayoutInfeasible` restores the entire scene | Small text repair transactions preserve other committed components |
| Measurement | constraints use predicted geometry; validation occurs after reflow | Remeasure SVG for each accepted candidate; export glyph checks remain |
| Annotation budget | >60 active labels clears the entire active set | Partition by potential movement and leader envelopes before solving |
| Density | `apply_annotation_layout` skips density for multiple placed plots | Reuse source density with per-panel inverse transforms |
| Complex structures | legend rows have flat geometry rules; matrix/trees lack semantic mapping | Explicit remaining work, not automatically relabeled supported |
| Relaxation | width expansion and retained layout report `PASS_WITH_WARNINGS` | Export and layout results separated; width expansion off by default in new Composer calls |
| State consistency | theoretical and final PDF collision reports can differ | Export uses remeasured glyph bounds; partial remains partial |
| Repeated resizing | `scale_formatted_panel` scales finished fonts and strokes | V2 measures typography at current requested width |

## Source study

Source snapshots and SHA-256 hashes are retained locally under `.figureclean-work/layout-v2/research/`. GitHub clone access failed via the proxy and the API was rate-limited; raw source downloads succeeded. Do not invent commit hashes for branch-addressed downloads. Existing pinned Scientific Inkscape source was read locally.

- [Mystique](https://mystique-vis.github.io/): rectangle-based SVG decomposition and user-corrected semantics. Its published accuracy is not evidence for arbitrary scientific PDF recognition. No parser copied.
- [Adaptagrams VPSC](https://github.com/mjwybrow/adaptagrams/blob/master/cola/libvpsc/solve_VPSC.cpp): block merging/splitting and constrained displacement. LGPL-2.1-or-later per source header; native deployment cost argues against adding the entire stack before a measured benefit.
- [Matplotlib constrained layout](https://github.com/matplotlib/matplotlib/blob/main/lib/matplotlib/_constrained_layout.py): nested layout grids, renderer-measured margins, repeated layout passes, explicit colorbar handling. It consumes known axes/GridSpec semantics; it does not infer them from PDF. Reuse the measurement/solve/remeasure architecture, not its plotting objects.
- [gtable](https://github.com/r-lib/gtable/blob/main/R/gtable.R), [patchwork](https://github.com/thomasp85/patchwork/blob/main/R/plot_patchwork.R), [cowplot](https://github.com/wilkelab/cowplot/blob/master/R/align_plots.R): component margins, spans and explicit guide/axis collection. gtable/patchwork MIT; cowplot GPL-2 per DESCRIPTION. Their correspondence metadata must be recovered first.
- [ComplexHeatmap](https://github.com/jokergoo/ComplexHeatmap/blob/master/R/Heatmap-layout.R): component viewports and matched slice/dendrogram positions. MIT per DESCRIPTION. Geometry alone does not recover matrix ordering.
- [OSQP](https://github.com/osqp/osqp/blob/master/src/osqp_api.c) and [CP-SAT](https://github.com/google/or-tools/blob/stable/ortools/sat/cp_model_solver.cc): reviewed continuous QP and discrete presolve/search paths (Apache-2.0). No new runtime dependency selected yet; no claimed solver benchmark advantage.
- [adjustText](https://github.com/Phlya/adjustText/blob/master/adjustText/__init__.py): overlap-driven shifts, original-anchor pull and bounded movement. MIT. Added deterministic separation candidates; did not apply Matplotlib artist mutation to PDF.
- [ggrepel](https://github.com/slowkow/ggrepel/blob/master/src/repel_boxes.cpp): repulsion and spring forces, iteration/time budgets. GPL-3 per DESCRIPTION; randomized jitter and excessive-overlap label dropping are not suitable unchanged.
- Scientific Inkscape `scale_plots.py`: separate geometric bounds, scale-free text and attachments. GPL-2.0-or-later. Existing dependency remains; no new source copy.

# 基线审查与算法复用

基线 `7c64cb4` 完整保存此前本地修改，原始科研 PDF 未改动。确认的根因包括：矩形／网格识别依赖、位置阈值归属、全局共享缩放、单对象失败引起整图回退、理论约束与实际渲染脱节、标注预算全局放弃、多图密度缺失、复杂结构表达不足，以及二次缩放破坏字体限制。

V2 已将部分问题拆为逐对象识别、独立语义数据、局部事务、实际边界复测、分量标注求解及独立导出状态。图表语义恢复和复杂科学对象对应关系仍是未完成的核心工作，不能用警告或状态改名代替修复。

上表／列表引用已阅读的源码。源码快照和 SHA-256 本地保存；代理阻止 clone、GitHub API 限流，因此部分下载无法取得 commit，明确记录缺口。未复制这些项目的完整算法实现，也未声称完成 OSQP／CP-SAT 性能消融。复用方向是：VPSC 的最小位移思想、Matplotlib 的测量后求解再复测、gtable／patchwork 的层级空间表达、ComplexHeatmap 的对应关系，以及 adjustText／ggrepel 的局部候选生成。它们大多依赖已知图表语义，不能直接替代 PDF 语义恢复。
