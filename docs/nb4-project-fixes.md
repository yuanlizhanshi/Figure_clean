# Corpus reliability fixes (December 2026)

The NB4 development findings prompted the following local fixes. These are
regressions on development samples, not independent held-out evidence.

- **Text membership:** SI-normalized script positions allow a bounded one-em
  distance (2 pt floor), retaining the ambiguity and one-owner checks. When SI
  separates scripts and reflows a body, an exact complete source character
  sequence on one baseline can recover membership. Output geometry always comes
  from the original PDF. Unattached source whitespace omitted by SI is recorded
  in `scene.omitted_source_whitespace`; visible unmatched characters still fail.
- **Fonts:** shared runtime defaults discover installed faces and use the
  authorized Arial fallback, checking character coverage. Explicit font policies
  override these defaults. Discovered files also reach downstream typography and
  validation; the source-scene cache records them. Substitutions remain audited.
- **Fallback geometry:** automatic font fallback no longer requests whole-run
  reflow. Noncontiguous source glyph runs retain spacing reserved for separately
  recovered components; natural word spacing does not move their base characters
  away from independent subscripts. The local Matplotlib DejaVu/STIX/Computer
  Modern fonts were registered in both Fontconfig and the PROOF container, with
  the accompanying Matplotlib font license. No font binaries are added to the repo.
- **Atomic marker knockout:** the adapter's verified fill/stroke pair becomes
  two disjoint vector paints, subtracting the stroke shape from the fill. Stroke
  width, caps, joins, dash and paint alpha are retained. Skia conic conversion uses
  the existing 0.001 SVG-unit tolerance. Arbitrary knockout and overlapping group
  compositing remain unsupported; the implementation does not simply drop them.
- **Standalone combining accent:** a narrowly scoped PROOF patch shapes an
  isolated combining mark without Pango's synthetic dotted-circle helper. It
  preserves Unicode and obtains the real GID from HarfBuzz. Both preview and native
  cache use that shaping. Apply `standalone-combining-mark.patch` when rebuilding.
- **Matching cost:** a four-coordinate path-bounds index retains the original
  0.002 pt match tolerance and ambiguity semantics. Text/graphic overlap checks
  no longer calculate and discard all graphic/graphic intersections.
- **Diagnostics:** empty PDFs produce `INVALID_INPUT: PDF has no pages`;
  benchmark classification recognizes general `ANIM_OUTPUT`; PyMuPDF's modern
  import is used; browser diagnostic scripts are formatted for Ruff.

The local reproduction files and reports are in
`.figureclean-work/nb4-project-test/`. User source files are read-only. Following
scope clarification, `temp/` and un-rasterized oversized vector examples are not
required acceptance cases. Exclusions must not be counted as successful exports.
Static native-record validation and compatible PDF preview checks do not imply
that Illustrator reopening has been verified.

# 语料可靠性修复（2026 年 12 月）

本轮根据 NB4 开发测试报告修复问题。这些属于开发样本回归，不是独立泛化证据。

- **文字归属**：SI 归一化上下标位置后，允许有限的一倍字号距离（下限 2 pt），仍检查
  歧义及字符唯一归属。主体和上下标分离导致累计重排时，使用同一原始基线上的完整
  字符串匹配。实际输出使用原 PDF 字形位置。SI 遗漏且无法归属的空白单独记录于
  `scene.omitted_source_whitespace`，可见字符不完整仍会报错。
- **字体**：共享运行时默认发现已安装字体，按授权使用 Arial 补缺并检查字符覆盖。
  用户显式字体策略优先；发现的字体也用于后续排版和校验，并记录到场景缓存。
  字体替换始终留有审计记录。
- **补缺字体几何**：自动字体补缺不再触发整段重排；来源字形不连续的文字组保留
  为独立下标等成分预留的间距。自然字距不再把主体移离独立下标。本机 Matplotlib
  携带的 DejaVu／STIX／Computer Modern 字体已注册到 Fontconfig 和 PROOF 容器，
  同时保留其字体许可证。仓库不新增字体二进制。
- **散点 knockout**：只对适配器已确认的原子填充／描边对，计算“填充减去描边”
  与描边两个不重叠的矢量区域。保留宽度、端点、连接、虚线及透明度。沿用 0.001 SVG
  单位的圆锥曲线转换容差。任意 knockout 和重叠组透明度仍有适用边界，不静默删除。
- **独立组合重音**：新增小型 PROOF 补丁，阻止 Pango 为独立重音附加虚线圆圈。
  保留 Unicode，由 HarfBuzz 获取真实 GID，预览和原生缓存共用该结果。重新构建时
  应用 `standalone-combining-mark.patch`。
- **匹配耗时**：四坐标边界索引保持原有 0.002 pt 容差及歧义判断；文字／图形碰撞
  检查不再先计算所有图形之间的碰撞再丢弃。
- **诊断**：零页 PDF 明确返回 `INVALID_INPUT: PDF has no pages`；语料工具识别
  通用 `ANIM_OUTPUT`；更新 PyMuPDF 导入方式，浏览器诊断脚本通过 Ruff 检查。

本地复现及结果位于 `.figureclean-work/nb4-project-test/`，用户原始文件只读。
按后续范围调整，`temp/` 和未栅格化的超大矢量图不作为本轮必须通过项，排除项不能
计作通过。原生记录静态校验和兼容 PDF 预览检查不等于 Illustrator 重开验收。

## Reflowed SI spans and false script membership

When SI combines nearby labels and normalizes one span as a script, its reflowed
character positions can make repeated letters ambiguous. The fallback now matches
complete, exact source runs within a bounded geometric neighborhood, requiring a
unique match and exclusive glyph ownership. It retains the original PDF glyphs,
fonts, colors and positions. Comparable-size runs with a large baseline separation
and different colors (or nearly equal sizes) are recovered as separate objects;
ordinary reduced-size scripts remain together. Split provenance is recorded as
`source_verified_si_span_split`. This is conservative recovery, not a general
claim that all mixed-style text should be separated.

## SI 重排片段与错误上下标关联

SI 可能把相邻标注合并，并将其中一段归一化为上下标；重排后的字符位置会使
重复字母匹配出现歧义。新增回退逻辑在有限空间范围内匹配完整、精确的原始
文字片段，要求唯一匹配且不重复占用字符，保留 PDF 原始字形、字体、颜色和位置。
字号相近、基线差距较大且颜色不同（或字号几乎相同）的片段恢复为独立对象；
正常缩小的上下标仍保持整体。拆分记录为 `source_verified_si_span_split`。
这是一种保守恢复规则，并不意味着所有混合样式文字都应该拆分。

## Close legends and detached axis ticks

The inferred right-hand legend padding is now confined to the gap between the
rightmost data frame and the legend symbols. Previously, subtracting a fixed
8 pt from the legend's left edge could place the boundary inside the data frame.
The rightmost X-axis tick then followed the legend transform instead of the data
transform when resizing. Regression tests cover narrow and wide legend gaps and
verify that the tick remains attached to the data frame's lower-right corner.

## 紧邻图例与脱离坐标轴的刻度线

推断右侧图例边界时，预留空间现在限制在数据区右缘与图例符号之间。
此前直接从图例左缘减去 8 pt，可能使边界侵入数据区，导致最右侧 X 轴
刻度线在调整尺寸时跟随图例移动，而不再跟随数据区。回归测试覆盖不同图例
间距，并验证刻度线始终连接数据区右下角。该问题涉及刻度线的归属，而非将
刻度文字转换成轮廓。
