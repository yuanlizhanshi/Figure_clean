# Local text reflow and warning policy

X, Y and right-Y tick labels prioritize readability without overlap over their requested size. The solver tries normal spacing, then reduces fonts on a constraining axis, testing 5 pt before going below it. Reductions preserve tick positions and rich-text proportions. Actual sizes appear in the report; reductions below 5 pt display a warning.

All other text prioritizes font size. Axis titles, legends, scientific annotations and panel labels are never reduced by the tick rule. Long titles can wrap at original whitespace in one logical text object. Ordered legend rows gain spacing; a right-side legend can move below the plot when the horizontal budget cannot accommodate it. Unassociated annotations retain their data-relative anchors, but their legal boundary is the panel rather than the data rectangle.

Remaining text/annotation overlaps produce `PASS_WITH_WARNINGS` and do not block preview or AI download. They remain listed in diagnostics. Content loss, invalid native records, unexpected font changes, glyph-position errors and page overflow are not downgraded to warnings. Illustrator reopen remains a separate development check.

The default best-effort policy first attempts the requested width and increases height where allowed. If linear constraints still fail, `allow_size_expansion=True` permits a final width expansion in `fixed_width`/`flexible_height` mode, with old/new dimensions explicitly reported. Set `allow_size_expansion=False` for a hard width requirement. `strict_size`, explicit maximum dimensions and font requirements are never overridden by this fallback. `allow_overlap_warnings=False` restores strict overlap rejection. This policy reflects the user's authorization to adjust size and retain overlaps with warnings.

A unified source-continuity pass repairs fragmented logical text using source adjacency, actual advances, body baselines, script transitions, font transitions, explicit spaces and punctuation. It has no formula-name whitelist and preserves original glyphs. It does not replace Scientific Inkscape clustering. Newly added helper modules participate in cache invalidation. Preview dimension reconciliation does not apply automatic size expansion a second time.

Regression coverage includes rich-title character preservation, legend-symbol association, statistical fragment rejection, X/Y-only reduction, below-5 pt warnings, annotation overlap retention, size-expansion opt-out, immutable failure results and repeated preview size reconciliation.

Single-axis bar charts can be detected from a frame, a tick sequence and at least three non-overlapping bars aligned to the baseline. Missing ticks are not invented; unrelated legend boxes do not establish a data region. The GO selected-terms regression checks this case.

# 局部文字重排与 warning 策略

X、Y 和右侧 Y 轴刻度以不重叠为优先，字号次之。先尝试正常间距，再缩小造成约束冲突的轴刻度，低于 5 pt 前先尝试 5 pt。刻度位置、上下标及富文本比例保持不变。报告记录实际字号，低于 5 pt 时显示 warning。

其他文字以字号为优先。轴标题、图例、科研标注及 panel label 不套用刻度缩小规则。长标题可在原有空白处换行，仍为一个逻辑文字对象；图例增加行距，右侧空间不足时可移到图下方。没有可靠数据关联的标注保留相对数据区域的锚点，但允许使用整个子图范围，不再强制文字全部塞进数据框。

剩余文字或标注重叠标为 `PASS_WITH_WARNINGS`，不阻止预览和 AI 下载，诊断报告继续列出具体冲突。内容丢失、原生记录无效、意外字体变化、字形位置错误及页面越界不会降级为 warning。Illustrator 重新打开是独立的开发验证环节。

默认尽力排版策略先保持指定宽度，在允许时增高。线性约束仍不满足时，`allow_size_expansion=True` 允许 `fixed_width` / `flexible_height` 模式最终扩宽，并明确报告原尺寸和新尺寸。必须严格保持宽度时设为 `allow_size_expansion=False`。`strict_size`、显式最大尺寸及字号要求不会被此回退覆盖。`allow_overlap_warnings=False` 可恢复重叠报错策略。此行为依据用户本轮“允许调整大小、重叠用 warning 继续”的授权。

统一文字连续性阶段依据源字符相邻关系、实际字距、正文基线、上下标、字体切换、显式空格及标点修复逻辑文字，不再依赖固定公式名称。保留原始字形，不替代 Scientific Inkscape 聚类。新增辅助模块参与缓存失效。预览尺寸确认后不会重复放大已经自动扩宽的结果。

回归覆盖富文本标题字符保留、图例符号关联、拒绝错误统计片段合并、仅 X/Y 刻度缩小、低于 5 pt 提示、重叠标注保留、关闭扩宽选项、失败时原结果不变，以及预览尺寸重复确认。

单轴条形图通过坐标框、刻度序列及至少三条与基线对齐且互不重叠的柱形识别。不伪造缺失的刻度，也不把无关图例色块当作绘图区证据。GO selected-terms 实例已用于回归验证。
