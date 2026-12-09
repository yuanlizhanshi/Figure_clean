# Native text spacing

Ordinary text now defaults to `natural` spacing in Composer, `export_ai`, and
`compose_ai`. HarfBuzz shapes contiguous characters with the same font, size,
baseline and paint. Its font-pair advances replace PDF positioning compensation
inside eligible runs. Scientific operator, script and font boundaries retain their
source spacing. Contextual shaping that cannot be represented safely is skipped
and recorded. Missing character coverage is not silently substituted here.

Runs with noncontiguous source glyph membership retain source spacing, because
those gaps may reserve positions for separately recovered scripts or accents.
Automatic missing-font substitution also preserves these positions.

Spacing is calculated before layout, and text anchors are recomputed from the new
width. Changes are recorded in each text's typography audit. Glyph verification
uses the deliberately adjusted target scene, not an assertion that the original
character positions were retained. Production does not invoke Illustrator.

To retain source spacing, use `TypographyConfig(spacing_mode="preserve")`,
`ComposeConfig(spacing_mode="preserve")`, `export_ai(..., spacing_mode="preserve")`,
or `figureclean export-ai --spacing-mode preserve ...`.

Regression coverage includes ordinary text, script/operator boundaries, font
boundaries, missing coverage and idempotence. Native preview validation does not
replace Illustrator reopen testing. Existing AI files are not modified by this
export change; development repair scripts are separate and batch repair defaults
to the requested directory only (`--recursive` explicitly includes subdirectories).

# 原生文字字距

Composer、`export_ai` 和 `compose_ai` 默认使用 `natural` 字距。HarfBuzz 根据
实际字体计算同字体、字号、基线及颜色的连续字符，将普通文字内部的 PDF 定位补偿
替换为字体自身的字距。数学运算符、上下标和字体切换边界保留原间距。无法安全表达
的复杂 shaping 会跳过并记录；本模块不会静默替换缺失字符。

来源字形归属不连续的文字组保留原间距，以免挤占独立恢复的上下标或重音位置。
自动补缺字体也保留这些位置。

字距计算发生在布局之前，并按新宽度重新计算文字锚点。每个文字对象的 typography
审计记录具体变化。字形校验对照主动调整后的目标场景，不宣称字符仍处于原位置。
生产流程不调用 Illustrator。

如需保留来源字距，可使用上述 Python 参数或 CLI 的 `--spacing-mode preserve`。
回归测试覆盖普通文字、上下标及运算符边界、字体边界、缺失字符和重复执行一致性。
原生预览校验不替代 Illustrator 重开验证。本次导出修复不会修改已有 AI；开发修复
脚本独立运行，批处理默认只处理指定目录，只有显式 `--recursive` 才包含子目录。
