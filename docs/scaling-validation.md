# Scaling validation — 2026-12-05

A private, five-panel scientific PDF was processed through the package CLI. Input width was approximately 499.886 mm. Inputs were copied for testing and their original hash remained unchanged. Research PDFs and AI files are excluded from Git.

| Output | Actual width × height (mm) | Native frames / editable characters | New text overlaps |
| --- | --- | --- | --- |
| 180 mm proportional | 179.999995 × 40.268174 | 75 / 564 | 0 |
| 183 mm proportional | 183.000006 × 40.939308 | 75 / 564 | 0 |
| 183 mm original font sizes | 183.000006 × 40.939308 | 75 / 564 | 30 |
| 183 mm Arial 8 pt | 183.000006 × 40.939308 | 75 / 564 | 48 |
| 183 mm role preset | 183.000006 × 40.939308 | 75 / 564 | 40 |

The preset demonstration explicitly assigned the annotation role to the text objects; it is not evidence of automatic semantic role classification. Overlap counts are positive-area glyph-outline bounding-box intersections and should be reviewed visually. They are reported, not automatically corrected.

All five files were independently opened and closed in Illustrator **30.0.0** through the existing development observer, after confirming all user documents were saved. The final 180 mm file was opened again after the final export. Each contained one artboard, 75 TextFrames, 564 editable characters, 10 italic characters and 110 characters with nonzero baseline shift. Both expected Arial faces were retained. Each had 680 native paths and five raster images; the source already contained those five images. No user document was closed or modified.

For the 180 mm output:

- Width error: approximately 0.0000051 mm.
- Maximum glyph displacement against the adapted scene: 0.0000661 pt.
- Maximum unchanged-glyph displacement against the original PDF after scaling: 0.0010531 pt.
- Font substitutions: zero; maximum compatible-preview size error: 0.000000277 pt.
- Same-pixel visual comparison at 2400 × 537: SSIM 0.9998565; mean absolute RGB error 0.04634/255. This is supplementary evidence, not a substitute for native-object checks.
- Default proportional typography becomes small: a 5 pt source body becomes approximately 1.8 pt. The independent font modes intentionally change this, but can create overlap.

Automated coverage includes physical-size transformations 400→183, 400→89, 183→400 and 100→100 mm; target height/margin arithmetic; independent font modes; 70% scripts and baseline shifts; mixed italic; six anchors under rotation; source immutability; stroke/dash compensation; missing font/glyph errors; overlap indexing; and preset/log collision protection. Browser acceptance uses a synthetic rich-text PDF and checks upload, dialog, CLI completion, AI/report download and preview overlays. Production exports do not import or call Illustrator automation.

Local evidence is stored in `benchmarks/figure_scaling/`, with browser artifacts under `tests/artifacts/`. These directories are ignored by Git.

---

# 缩放验证 — 2026-12-05

使用同一份私有五 panel 科研 PDF，通过包内 CLI 实测。原图宽约 499.886 mm；测试使用副本，原文件哈希保持不变。科研 PDF 和 AI 不进入 Git。

上表列出了实际画板尺寸、Illustrator 读取的原生文字/字符数及新增文字重叠。角色预设演示是显式将文字标为 annotation，不代表已实现自动语义分类。重叠数量来自实际字形轮廓边界的正面积相交，需要结合预览判断；程序只报告，没有自动挪动文字。

五份文件均在确认用户文档已保存后，由开发观察器在 Illustrator **30.0.0** 中独立打开、读取和关闭。最终 180 mm 文件在最后导出后再次打开验证。每份均为单画板、75 个 TextFrame、564 个可编辑字符，包含 10 个斜体字符及 110 个非零基线偏移字符；两个预期 Arial 字体均保留。每份含 680 个原生路径和 5 张图像，原 PDF 已有这 5 张图像，没有新增整图栅格化。未关闭或修改用户文档。

180 mm 结果宽度误差约 0.0000051 mm；相对适配场景的最大字形误差约 0.0000661 pt，相对原 PDF 缩放后原位置的最大误差约 0.0010531 pt；字体替换为零。将原图和结果渲染到相同的 2400 × 537 像素后，SSIM 为 0.9998565，平均 RGB 绝对误差为 0.04634/255。视觉指标只是补充证据，不能替代原生对象检查。

等比例模式下原来的 5 pt 文字变为约 1.8 pt，因此会显得很小。保留原字号、指定 8 pt 等独立模式可改变这一点，但本样本会出现上表所示重叠，不能声称这些布局全部通过。

自动化覆盖尺寸换算、不同字号模式、70% 上下标和基线偏移、斜体、旋转情况下的六种锚点、原场景不变、描边及虚线补偿、字体/字符缺失、空间索引和日志覆盖保护。浏览器测试使用独立合成富文本 PDF，验证上传、弹窗、CLI、AI/报告下载和叠加预览。生产转换不调用 Illustrator 自动化。

本地证据保存在 `benchmarks/figure_scaling/`，浏览器证据位于 `tests/artifacts/`，均不进入 Git。

## Combined minimum-size and cleanup check

The original PDF was exported again with final body size ≥5 pt and cleanup enabled. At 180 mm, Illustrator 30.0.0 confirmed 75 frames / 564 editable characters, minimum nonscript size exactly 5 pt, scripts approximately 3.5 pt, no font substitution and five original raster images. However, 30 new text-bound intersections and six artboard overflows make this a **layout failure**, not a fully accepted output. Keeping the original page size produced the same native structure with zero new text intersections or overflows; existing 6 pt and 7 pt body text remained unchanged.

Cleanup-switch controls isolated three removed white background paths. Disabling duplicate removal did not change path counts for this fixture; no additional duplicate-path reduction is claimed. Geometry adaptation separates fill/stroke paints where required, so raw native path counts cannot be compared directly to source PDF drawing counts. Inputs remained unchanged. Regression: 128 passed, two skipped.

## 最小字号与清理联合测试

从原 PDF 重新导出，最终主字号下限设为 5 pt，并启用清理。Illustrator 30.0.0 确认 75 个文字对象、564 个可编辑字符，非上下标最小字号精确为 5 pt，上下标约为 3.5 pt，无字体替换，保留原有五张图像。但 180 mm 版本出现 30 处新增文字边界相交、六处画板溢出，属于**布局未通过**，不能当成完整成功。保持原页面尺寸的对照保留同样的原生结构，没有新增文字相交或溢出，原有 6 pt、7 pt 主字号未改变。

逐个开关对照确认移除了三个白色背景路径；关闭重复路径清理并未改变本样本路径数量，不宣称额外删除了重复路径。适配器在必要时分离填充和描边，因此原生路径数不能直接与原 PDF drawing 数量比较。输入文件未改动。回归测试：128 通过，两个跳过。
