# Source-aware text continuity

Scientific Inkscape remains the logical-text parser. Before typography and layout, `restore_text_continuity` repairs boundaries between its existing groups using original PDF glyphs. The production path calls this pass once; the former log/FC and R/p helpers are compatibility aliases, not separate expression rules.

The pass requires contiguous source membership, compatible direction, paint, clipping and resource scope, actual advance metrics, and compatible body/script baselines. It accepts supported boundaries at script transitions, font transitions, explicit source spaces, punctuation or a tightly adjacent shared source run. Font names, sizes, positions, script offsets and source IDs remain attached to their original characters. It does not insert spaces, change characters or infer data-point associations. Numeric labels on the same baseline remain independent. Intervening artwork, distant fragments and incompatible contexts prevent merging.

Each repair reports member IDs and per-boundary evidence, gaps and baseline differences in the geometry adapter's `logical_repairs`. Geometry cache fingerprints include this implementation, so old prepared scenes are invalidated. Searches stop at 32 fragments or 1,024 glyphs per repaired group. Missing metrics or insufficient evidence leave the original SI membership intact; this is not a claim that all fragmented PDFs are solved. Deliberate whitespace-free neighboring words can remain ambiguous in ordinary PDFs. No OCR, parser replacement, whole-page rasterization or Adobe runtime is added.

Regression tests cover arbitrary variable names, unit brackets, Greek characters, mixed fonts, chemical sub/superscripts, rotated text, explicit word spaces, idempotence, glyph conservation and false merges across tick labels, gaps, baselines, clipping, resource scopes, paint, missing metrics and intervening artwork. These are synthetic algorithm tests, not independent held-out validation.

Local real-file artifacts are in `.figureclean-work/go-layout-repro`: `continuity-audit.json`, `layout.json`, and `GO_selected_terms_clean.ai`. The audit also checks cached development scenes from the four- and five-panel projects. Repeated cached versions are not independent samples. The GO input changes from 27 SI groups to 23 output text objects: each of its two X titles changes from three fragments to one rich-text object. All 443 glyphs remain. Native-record and glyph-position checks are separate from an Illustrator reopen, which was not performed in this iteration.

Validation on 2026-12-08: 371 tests passed and 2 were skipped. The existing four-panel and five-panel development projects exported each panel and their combined AI successfully, preserving 1,104 and 1,548 characters respectively. Their combined maximum glyph-position errors against the target scenes were 0.000165 pt and 0.000207 pt. Existing layout warnings remain visible; this does not establish independent generalization or Illustrator reopen acceptance.

# 基于原始来源的文字连续性恢复

Scientific Inkscape 继续负责逻辑文字解析。在字体调整和布局之前，由 `restore_text_continuity` 使用原始 PDF 字形修复现有文字组之间的边界。生产流程只调用这一步；原来的 log/FC、R/p 函数仅保留兼容入口，不再执行独立的公式特例规则。

该阶段要求源字符连续、方向一致、绘制样式及裁剪和资源范围兼容，并检查实际字距与正文／上下标基线。合并证据包括上下标切换、字体切换、原始显式空格、标点，以及同一源绘制段内紧邻的文字。每个字符保留原始字体、字号、位置、上下标偏移和来源 ID。不添加空格、不改写字符、不猜测数据点关联。同基线的独立数字刻度保持分开；中间夹有图形、距离过远或上下文不兼容时不合并。

每次修复在 geometry adapter 的 `logical_repairs` 中记录成员 ID、逐边界证据、字距和基线差异。几何缓存指纹包含本实现，旧场景自动失效。每组搜索上限为 32 个片段或 1,024 个字形。缺少度量或证据不足时保留 SI 原分组，不能据此宣称所有 PDF 的碎片问题都已解决。普通 PDF 中刻意紧贴且无空格的独立文字仍可能有歧义。本改动不增加 OCR、不替换解析器、不整页栅格化，也不调用 Adobe 运行时。

回归覆盖任意变量名、单位括号、希腊字母、混合字体、化学上下标、旋转、显式空格、重复执行一致性、字符完整性，以及刻度、间距、基线、裁剪、资源范围、颜色、缺失度量和中间图形导致的误合并风险。这些是合成算法测试，不是独立 held-out 泛化证据。

本地真实文件结果位于 `.figureclean-work/go-layout-repro`：`continuity-audit.json`、`layout.json` 和 `GO_selected_terms_clean.ai`。审计还包含此前四图与五图项目的开发场景缓存，重复缓存版本不计为独立样本。GO 图从 27 个 SI 文字组变成 23 个输出文字对象，两个 X 轴标题分别从三个片段恢复为一个富文本对象，443 个字形全部保留。原生记录及字形位置校验不等同于 Illustrator 重新打开；本轮未执行后者。

2026-12-08 验证：371 项测试通过、2 项跳过。既有四图、五图开发项目逐图及整组 AI 均导出成功，分别保留 1,104 与 1,548 个字符；整组相对目标场景的最大字形位置误差为 0.000165 pt 和 0.000207 pt。已有布局 warning 继续保留。这些结果不代表独立泛化证明或 Illustrator 重开验收。
