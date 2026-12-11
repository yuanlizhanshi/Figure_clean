# Composer reliability fixes

## Behavior

- Coupled layout constraints use SciPy HiGHS batch linear programming. Kiwi remains an expression/value adapter; the coupled model no longer enters the incremental tableau that aborted on two pairwise plots.
- Header allocation includes the union of text and attached legend-marker ink, preserving their relative baseline positions.
- Redundant rectangular clipping is removed using exact containment before invoking path Boolean operations. This preserves enclosed paths without approximation.
- Invalid PDFs, empty PDFs, malformed projects and unknown panels return actionable input errors.
- Export publishes the project only after successful completion and revision validation. Failure, cancellation and stale workers do not replace the saved project.
- Apply respects explicit proportional mode, retains annotation settings, skips locked panels, and numeric resizing preserves the panel center.

## Conservative layout preservation

`LayoutConfig.unrecognized_layout` accepts `error` (standalone default) or `preserve` (Composer default). When ownership cannot be established reliably, `preserve` retains the already configured typography and source geometry, without regrouping or reducing fonts. Reports expose `optimization.status=retained_source_layout`, `optimization_applied=false`, the recognition failure and `PASS_WITH_WARNINGS`.

This is a usable fallback, **not a successful automatic layout**. Overlaps may remain and require review. After bounded layout attempts, reported layout constraint or boundary failures also retain the complete pre-layout scene when overlap warnings are enabled. Unexpected program errors and invalid output still fail validation. Existing size-expansion settings remain effective; consult the actual output dimensions and warnings.

## Verification (2026-12-10)

The existing curated development corpus excludes `temp/` and oversized unrasterized inputs. Of 100 preparation cases, 70 were optimized and 30 retained source layout; none crashed or failed preparation. Eight representative cases exported native AI with existing non-Adobe validation. This run did not reopen the outputs in Illustrator and does not establish independent generalization or full visual equivalence.

Automated checks: 414 tests passed, 2 skipped; 51 API observations passed; four browser regressions passed (proportional mode, annotation retention, locked panels and resize center). Local detailed evidence is in `.figureclean-work/composer-fixes/`.

# Composer 可靠性修复

## 行为

- 联立布局约束改用 SciPy HiGHS 批量线性规划，Kiwi 仅用于表达式和结果赋值，避免两个 pairwise 图触发的底层进程崩溃。
- 顶部区域按文字与关联图例标记的实际联合边界预留空间，保留相对基线。
- 对完全包含路径的矩形裁剪，先用严格包含检查移除冗余裁剪，避免不必要的路径布尔运算，不近似原路径。
- 无效或空 PDF、损坏项目、未知 Panel 返回明确输入错误。
- 导出成功且项目版本匹配后才发布项目；失败、取消和过期任务不会覆盖已保存项目。
- Apply 尊重显式等比模式，保留标注配置，跳过锁定 Panel；数值调整尺寸保持中心不动。

## 保留原布局的限制

`LayoutConfig.unrecognized_layout` 支持 `error`（独立接口默认）和 `preserve`（Composer 默认）。无法可靠识别对象归属时，后者保留已设置的字体及原始几何，不强行分组或缩小字体。报告明确记录 `retained_source_layout`、`optimization_applied=false`、识别失败原因和 `PASS_WITH_WARNINGS`。

这是可继续导出的保守处理，**不是自动布局成功**；重叠可能仍需人工处理。有限布局尝试后仍存在的约束或边界冲突，在允许重叠警告时也恢复完整的布局前场景并警告。意外程序错误和无效输出仍需明确失败，不能伪装成成功。原有允许尺寸扩展的设置仍有效，请查看实际输出尺寸及警告。

## 验证（2026-12-10）

沿用排除 `temp/` 和未栅格化超大文件的开发集。100 个准备任务中，70 个完成优化，30 个保留原布局，无准备失败或崩溃。8 个代表样本生成原生 AI，并执行现有非 Adobe 校验。本轮未在 Illustrator 中重新打开这些输出，不据此宣称独立泛化或完全视觉等价。

自动检查：414 项通过、2 项跳过；51 项 API 检查通过；4 项浏览器回归通过（等比模式、标注配置保留、锁定 Panel、调整尺寸的中心保持）。详细证据位于本地 `.figureclean-work/composer-fixes/`。

## Warning-first Composer export

Composer now restores the complete pre-layout scene after an unresolved `LayoutInfeasible`, provided preservation and overlap warnings are enabled. It reports the unresolved issues rather than publishing a partially modified scene. Independent strict callers retain their error policy; unrelated program errors are not disguised as layout warnings.

For Composer-generated panel viewport clips only, an overflowing editable text object can be retained intact with a warning that previously hidden text may become visible outside the panel. This is an explicit visual compromise, not lossless clipping removal. Arbitrary content clipping remains protected. Graphics, text contents, font sizes and glyph positions are not changed by this fallback. Native output validation still runs before publication.

## 优先警告的 Composer 导出

允许保留原布局及重叠警告时，Composer 对布局尝试后仍未解决的 `LayoutInfeasible` 恢复完整的布局前场景，报告具体问题，不发布修改到一半的结果。独立接口仍保留严格错误策略；其他程序故障不会冒充布局警告。

仅针对 Composer 自动建立的 Panel 页面裁剪，越界的可编辑文字可以完整保留，并明确提示之前被隐藏的部分可能显示到 Panel 外。这是明确披露的视觉妥协，不是无损裁剪转换。其他内容裁剪仍受到保护。此降级不改变图形、文字内容、字号或字形位置；最终仍执行原生输出校验。
