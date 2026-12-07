# NB4 corpus reliability and performance / NB4 语料可靠性与性能验收

## 结论摘要 / Summary

- 语料：用户目录 `NB4_final_version` 下 **128 个 PDF**（输入只读复制，源文件哈希前后一致）。
- 结果：修复前 **25/128** 成功；修复后 **128/128** 成功，0 个未分类失败。
- 质量：128 页全部通过 `native_check` 文本帧校验；SSIM（源渲染 vs 导出 `.ai`）中位 **0.99728**、均值 **0.99227**、最低 **0.94827**。海报因 150 DPI 超出渲染像素上限，自动改用 100/72 DPI 评估。
- 速度：全语料导出总耗时 **1645.5s → 1119.6s（−32.0%）**；含 SSIM 校验的总墙钟时间 **1659s → 1244s（−25.0%）**。单文件中位 5.88s → 5.03s（−14.4%），重文件提升 17–61%；典型文件受外部 Inkscape/PROOF 固定成本限制，详见下文。
- 回归：`pytest -q` **288 passed, 2 skipped**；`ruff check`（改动文件）通过；`python -m build` 通过，wheel 内含 14 个 Core AFM。

## 修复前失败分类 / Baseline failures

| 分类 | 数量 | 根因 |
|---|---:|---|
| `FONT_UNRESOLVED` | 90 | 默认只加载 Arial；Helvetica/Nimbus/DejaVu/Liberation/Symbol 等未发现 |
| `SI_MEMBERSHIP` | 11 | Base-14 字体缺 `/Widths`，`source_glyphs` 产出 0 个来源字形 |
| `INVALID_INPUT` | 1 | 内容流引用未定义的 `/helv` |
| `ANIM_OUTPUT`（当时被误归为 ENV） | 1 | PROOF 拒绝 opacity mask 与拉伸描边 |

基线结果与逐文件数据见 `.figureclean-work/corpus-baseline/`（本地生成，不入库）。

## 已修复的真实问题 / Fixed root causes

1. **Base-14 无 `/Widths`**：内置 Adobe Core-14 AFM（`src/figureclean/text/afm/`），按 Standard/WinAnsi/MacRoman/Differences/Symbol 编码解析码位与 Unicode，恢复来源字形位置与 provenance。
2. **字体未发现**：`text/font_index.py` 通过 fontconfig/系统目录自动发现 PostScript face；支持 Helvetica/Nimbus/DejaVu/Liberation/Symbol/KozGo 等别名与逐字符覆盖检查。全语料记录 **25,229 次有审计的字体替换**。
3. **无 ToUnicode 的 CID 字形**：保留未映射 source，按同字体、<0.03 pt 位置回退匹配（`provenance_confidence=0.5`, `unicode_source="trace"`），修复海报中的 `KozGoPr6N`。
4. **损坏资源 `/helv`**：仅对固定 Base-14 短名表注入标准字体资源，记录 `resource_repairs`；`--repair-resources off` 恢复严格拒绝。
5. **PROOF 拒绝拉伸描边**：对累计变换非均匀/斜切的描边，按 ID 用 Inkscape `object-stroke-to-path` 精确展开为填充路径（文本保持不变）。本次命中 1 个文件、12 个对象，最终 SVG 与无回退路径逐字节一致。
6. **opacity-masked raster**：把对齐灰度 mask 精确乘入现有 PNG alpha；全语料折叠 **413 个** 图像 mask，并允许无害的 `image-rendering` 属性。
7. **纯轮廓 PDF**：3 个 Equation PDF 以 `text_policy="vector_outline"` 成功导出（0 文本帧），默认不做 OCR。

## 性能剖析与优化 / Performance work

优化均以“输出不变”为前提验证：

- **一次性 cleanup**（默认开启）：`prepare` 完成清理与文本透明度提升，`write` 直接复用，避免第二次 Inkscape `--query-all`。在 5 类样本上最终 SVG、SSIM、native 计数与双重 cleanup **逐字节一致**。`--no-single-cleanup` 可恢复旧路径。
- **空间索引**：几何适配的 path↔PDF drawing 匹配由 `O(paths × drawings)` 改为 128pt 粗网格；海报 B 的 `adapt` 从 **39.2s → 2.07s**，`pdf_source` 分配与旧实现逐项一致（41/41，0 差异）。
- **clipPath 引用清理**：由 `O(clipPaths × nodes × attributes)` 改为一次扫描；海报 B 的该阶段从 **16.7s → 0.09s**。
- **组裁剪冗余判断**：自底向上汇总叶子外接矩形，每组一次包含判断（保守；不改变可见输出）。
- **PNG alpha 合成**：mask 折叠使用无损 `compress_level=1`；像素不变，仅编码更快。
- **惰性包导出**：`figureclean/__init__.py` 改为 `__getattr__`，`export_ai` 启动不再导入 Composer/compose/scaling/pipeline；`proof_export` 导入 **709ms → 167ms**。
- **字号/预检/索引缓存**：字体发现索引缓存到 `$XDG_CACHE_HOME/figureclean/font-index-v1.json`；preflight 每进程一次。

重文件导出耗时（`export_seconds`）：

| 文件 | 优化前 | 优化后 | 降幅 |
|---|---:|---:|---:|
| `NB4_poster_3_versions`（3 页 ZIP） | 300.1s | 134.3s | 55.2% |
| `NB4_poster_C_figure_atlas` | 181.7s | 70.6s | 61.1% |
| `NB4_poster_A_research_story` | 105.6s | 46.0s | 56.4% |
| `Figure6/c Relative_feature_x_day_plot_final_v2` | 105.3s | 75.7s | 28.1% |
| `NB4_poster_B_core_discovery` | 36.6s | 21.4s | 41.4% |
| `Old_version/20261023_Figure6_v2` | 72.3s | 59.7s | 17.3% |

**为什么单文件中位只有 −14%**：典型小图的固定外部成本约为 Inkscape 导入 1.5s + PROOF 写出 2.4s，已接近原中位 5.88s 的 70%；30% 目标对应中位 4.11s，低于外部成本下限。因此收益主要出现在几何/图像/裁剪密集的重文件。全语料导出总耗时仍下降 **32.0%**。

## 质量门禁 / Quality gates

- 128/128 通过 `native_check`（native AI 文本记录数 == report `logical_texts`），含 3 页海报 **630/630**。
- 每页 AI 页面尺寸与源页一致（误差 <0.05 pt）。
- SSIM（150 DPI；大页面自动降 DPI）：median 0.99728，mean 0.99227；最低为海报/小字号文本图，视觉对比确认差异集中在文字抗锯齿边缘。
- 单次 cleanup 与双重 cleanup 在 5 类样本上最终 SVG 字节相同；`pdf_source` 匹配逐项相同。
- 源目录 128 个 PDF 的 sha256/大小/mtime 前后完全一致（`source_unchanged: true`）。
- 严格模式验证：
  - Helvetica 文件 + `--font-discovery off --fallback-font none --repair-resources off` → `FONT_UNRESOLVED`（与修复前一致）。
  - Arial 文件 + 同样 strict 参数 → 成功。
  - 损坏 `/helv` 文件 + `--repair-resources off` → `INVALID_INPUT`。

## 新增开关 / New options

| 选项 | 默认 | 作用 |
|---|---|---|
| `--font-discovery auto\|off` | `auto` | 自动发现系统 face；`off` 仅使用 `--font-file`/默认字体 |
| `--fallback-font FAMILY` / `none` | 自动（Arial 优先，别名/覆盖补齐） | 缺失原始字体的替代族；`none` 恢复严格原始字体 |
| `--repair-resources auto\|off` | `auto` | 修复已知 Base-14 短名（`/helv` 等） |
| `--single-cleanup / --no-single-cleanup` | `single` | 复用 prepare 的清理结果；`--no-` 恢复双重清理 |
| `--keep-stages` | off | 保留 `import.svg/flat.svg/geometry.svg/stage-audit.json` 等中间产物 |
| `FIGURECLEAN_CMD_TIMEOUT` | 600s | 外部命令超时 |
| `FIGURECLEAN_QUERY_TIMEOUT` | 180s | Inkscape `--query-all` / stroke-to-path 超时 |

所有替换、资源修复、描边展开、mask 折叠与 graphics-only 决策均写入 `report.json` / `stage-audit.json`。

## 已知限制 / Known limitations

- 3 个纯轮廓 Equation PDF 以矢量图形导出，不产生可编辑文本；需要可编辑公式时应另开 OCR 阶段。
- 真正 CJK 正文需要相应 CJK 字体；本次仅覆盖海报中的 `/ : 空格` 等 ASCII 字形。
- 单文件速度受外部 Inkscape/PROOF 限制；需要进一步降低中位耗时时，应优先考虑缓存 prepare 结果或切换更快的 writer。
- 海报 SSIM 在 100/72 DPI 下评估，不能与 150/300 DPI 的小图直接比较。

## 复现 / Reproduce

```bash
PY=~/miniconda3/envs/figureclean/bin/python

$PY scripts/benchmarks/corpus_export.py \
  --source "/mnt/c/Users/armstrong/Desktop/NB4_final_version" \
  --output .figureclean-work/corpus-final --workers 4 --ssim 150 --timeout 900

$PY scripts/benchmarks/corpus_export.py --rerun-failures .figureclean-work/corpus-final
$PY -m pytest -q
$PY -m ruff check src tests scripts
$PY -m build --no-isolation
```

逐文件结果：`.figureclean-work/corpus-final/results.csv`；汇总：`summary.json`；人工复核用中间产物：`--keep-stages` 输出目录下的 `*.stages/`。
