"""Package local annotation comparisons and an evidence-backed bilingual report."""

import json
from pathlib import Path
import shutil
import hashlib

root = Path(".figureclean-work/annotation-silac")
combined = Path(".figureclean-work/annotation-composer")
out = Path("/mnt/c/Users/armstrong/Desktop/FigureClean_Annotation_Comparison_20261207")
out.mkdir(exist_ok=True)
(out / "matrix").mkdir(exist_ok=True)
(out / "combined-layout").mkdir(exist_ok=True)
(out / "reports").mkdir(exist_ok=True)
shutil.copy2(root / "original.pdf", out / "00_original_source.pdf")
for source, stem in [
    ("reference-50mm", "01_original_proportional_50mm"),
    ("w50.000-min5-fixed", "02_fixed_anchor_50mm_min5pt"),
    ("w50.000-min5-smart", "03_annotation_smart_50mm_min5pt"),
]:
    for suffix in (".ai", ".png", ".report.json"):
        shutil.copy2(root / (source + suffix), out / (stem + suffix))
rows = []
for path in sorted(root.glob("w*-smart.report.json")):
    r = json.loads(path.read_text())
    a = r["annotation_layout"]
    stem = path.name.removesuffix(".report.json")
    w = r["final_size_pt"][0] * 25.4 / 72
    minimum = int(stem.split("-min")[1].split("-")[0])
    rows.append(
        dict(
            width_mm=w,
            min_font_pt=minimum,
            text_objects=len(r["texts"]),
            bound_annotations=sum(x["target"] is not None for x in a["graph"]),
            moved_annotations=sum(any(abs(v) > 1e-9 for v in d) for d in a["moves"].values()),
            new_text_conflicts=a["remaining_new_or_worsened"],
            annotation_conflicts=sum(
                c["excess_area_pt2"] > 0.01 for c in a.get("annotation_conflicts_after", [])
            ),
            overlap_area_pt2=sum(c["area_pt2"] for c in a["after"]),
            max_shift_pt=a["max_displacement_pt"],
            mean_shift_pt=a["mean_displacement_pt"],
            new_leader_crossings=a.get("new_leader_crossings"),
            solver_seconds=a["seconds"],
            glyph_error_pt=r["glyph_validation"]["maximum_displacement_pt"],
            font_substitutions=r["glyph_validation"]["font_substitutions"],
        )
    )
for path in root.glob("w*"):
    if path.suffix in (".ai", ".png") or path.name.endswith(".report.json"):
        shutil.copy2(path, out / "matrix" / path.name)
combined_rows = []
for minimum in (5, 6, 8):
    stem = f"50mm-{minimum}pt-smart"
    r = json.loads((combined / (stem + ".report.json")).read_text())
    panel = r["panels"][0]["result"]
    a = panel["annotation_layout"]
    p = panel["optimization"]["panels"][0]
    combined_rows.append(
        dict(
            min_font_pt=minimum,
            new_text_conflicts=a["remaining_new_or_worsened"],
            max_shift_pt=a["max_displacement_pt"],
            moved_annotations=sum(any(abs(v) > 1e-9 for v in d) for d in a["moves"].values()),
            data_scale_relative_to_uniform=p["data_scale"] / panel["scale"],
            width_mm=r["artboard"]["width_pt"] * 25.4 / 72,
            height_mm=r["artboard"]["height_pt"] * 25.4 / 72,
            glyph_error_pt=r["glyph_validation"]["maximum_displacement_pt"],
        )
    )
    for suffix in (".ai", ".png", ".report.json"):
        shutil.copy2(combined / (stem + suffix), out / "combined-layout" / (stem + suffix))
for source, name in [
    (root / "output-audit.json", "native-output-audit.json"),
    (root / "baselines.json", "four-algorithm-comparison.json"),
    (combined / "source-image-audit.json", "source-raster-audit.json"),
    (Path(".figureclean-work/annotation-synthetic/report.json"), "synthetic.json"),
    (Path(".figureclean-work/annotation-synthetic/marker-audit.json"), "synthetic-marker-audit.json"),
    (Path(".figureclean-work/annotation-development/report.json"), "development.json"),
    (Path(".figureclean-work/annotation-scanpy/report.json"), "scanpy.json"),
    (Path(".figureclean-work/annotation-browser/report.json"), "browser.json"),
    (Path(".figureclean-work/annotation-references/provenance.json"), "upstream-provenance.json"),
]:
    shutil.copy2(source, out / "reports" / name)
summary = dict(
    strict_geometry_matrix=rows,
    combined_layout=combined_rows,
    illustrator_reopen="NOT_RUN: 4 user documents, 2 unsaved; no close/restart performed",
    production_adobe_dependency=False,
    source_pdf_unchanged=True,
    baseline_native_examples=["adjustText at 50 mm / 8 pt", "global candidates at 50 mm / 8 pt"],
)
(out / "reports/summary.json").write_text(json.dumps(summary, indent=2))
table = "| Width mm | Minimum pt | Moved / 9 | Annotation conflicts | All-text conflicts | Max move pt | Glyph error pt |\n|---:|---:|---:|---:|---:|---:|---:|\n"
for r in rows:
    table += f"| {r['width_mm']:.3f} | {r['min_font_pt']} | {r['moved_annotations']} | {r['annotation_conflicts']} | {r['new_text_conflicts']} | {r['max_shift_pt']:.4f} | {r['glyph_error_pt']:.6f} |\n"
combined_table = "| Minimum pt | New text conflicts | Max annotation move pt | Data scale / uniform scale |\n|---:|---:|---:|---:|\n"
for r in combined_rows:
    combined_table += f"| {r['min_font_pt']} | {r['new_text_conflicts']} | {r['max_shift_pt']:.4f} | {r['data_scale_relative_to_uniform']:.4f} |\n"
text = (
    """# Scientific annotation layout — measured delivery

## English

This delivery contains real native AI files, not PDFs renamed to AI. Production uses Scientific Inkscape and PROOF, without Adobe runtime. Source PDFs were copied and never edited. GitHub was not pushed.

### Start here

- `01_original_proportional_50mm.ai`: original geometry and proportional fonts at 50 mm.
- `02_fixed_anchor_50mm_min5pt.ai`: same geometry, minimum body font 5 pt, fixed annotations.
- `03_annotation_smart_50mm_min5pt.ai`: same geometry and typography, reference-aware annotation adjustment.
- `matrix/`: all nine size/font combinations; force and non-reference native baselines also included for 50 mm / 8 pt.
- `combined-layout/`: optional axis/title layout plus annotation adjustment at 5/6/8 pt. This changes the overall data-region transform; it is NOT a zero-data-displacement comparison against uniform scaling.

Open `comparison.html` for visual comparison. PDF preview graphics remain vector/raster as in the source; PNGs are preview-only.

### Strict-geometry results

The page is originally 119.944 mm wide. Each result retains 22 logical text objects / 164 editable preview characters, including 9 bound gene annotations. All labels are retained; no font substitution is reported. Original raster background coverage is allowed. Script font ratios remain proportional to their parent body text.

"""
    + table
    + """
Annotation conflicts count newly introduced/worsened text intersections involving bound annotations. Remaining all-text conflicts in the 50 mm rows involve fixed axis/title/statistical context. They are deliberately reported, not treated as successful whole-page layouts. The internal module does not silently move unassociated statistical labels.

### Combined peripheral + annotation layout

"""
    + combined_table
    + """
The fixed-anchor peripheral solver cannot fit its current 8 pt constraints at 50 mm. Smart can move the bound annotations and produces a solution without reducing fonts. This is evidence about that layout model, not mathematical impossibility of every fixed-anchor continuous layout. See the optional outputs and their exact target transforms before accepting the extra data-region adjustment.

### Object-level evidence

- All nine strict-geometry A/D pairs preserve decoded output image data and image transforms between the fixed and smart versions; path differences match the intentionally edited leaders. See `native-output-audit.json` for measured data-endpoint errors.
- Four original source images retain pixel samples, alpha and dimensions in the combined 8 pt AI. Maximum expected-transform error is about 0.000093 pt. This does not infer individual raster scatter coordinates.
- Native glyph checks measure output versus its intended scene; maximum errors remain below 0.05 pt. These are separate from source-to-adapter checks.
- Synthetic ground truth covers vector/raster background, straight/polyline/cubic leaders, both arrowhead sides, crossed leaders and unbound labels. Thirty-five bound labels recover their known targets; five unbound labels remain locked. Unbound overlaps remain explicitly unresolved. Vector marker centers/colors/alpha are independently measured; maximum marker position error is about 0.000482 pt.
- Newly introduced leader crossings, displacement, retained labels, background density and protected-ink evidence are recorded per case. Source-to-output scientific geometry is audited independently of counts.

### Four algorithm comparisons

`four-algorithm-comparison.json` contains 36 runs: fixed anchors; installed adjustText iteration with measured font bounds; target-centered global candidate MILP without the original-layout allowance; reference-aware local MILP. Force/global methods have additional real native AI examples at 50 mm / 8 pt. All retain labels. Baseline timings distinguish small solver calls from the full local adapter, which also builds the pixel occupancy map; they are not interchangeable end-to-end performance measurements.

Reference-aware placement keeps already valid original annotations stationary when no new text/marker/leader conflict requires action. The global baseline may move them substantially. No-conversion baseline metrics must not be interpreted as Illustrator validation.

### UI, API and tests

Composer exposes Preserve / Smart / Full modes, per-label locks, explicit source-coordinate targets and draggable annotation bounds. A real browser run passed upload, mode selection, Apply, nine handles, locking/unlocking and drag/rebuild without JavaScript errors. The single-page Python API was also actually exported and its clipped graphic bounds validated (maximum error about 0.000126 pt). Source, regression tests and bilingual API documentation are in the local repository.

### Unverified and remaining boundaries

**Illustrator reopen was not run in this session:** Illustrator 30.0.0 had four user documents, two unsaved. No document was closed and Illustrator was not restarted. Native record/glyph checks do not replace this pending verification.

Development scatter/PCA/volcano and synthetic Scanpy examples were exported without guessed associations. PCA, historical volcano and Scanpy source-to-adapted-text position checks still show differences above 0.05 pt, although this annotation stage moved none of their labels. Those cases are UNVERIFIED for source fidelity; they are not counted as complete passes. Exact upstream attribution remains separate work.

Sparse alpha-layer protection is a visual heuristic, not proof of raster marker identity. Arbitrary compound arrowheads and complex masked leaders are not comprehensively validated. Multi-panel raster density mapping remains deferred rather than replaced with image rectangles. Very dense discrete candidate sets may exhaust their budget; no continuous-space infeasibility claim is made. No independent external-generalization proof is claimed.

## 中文

本目录交付真正的原生 AI 文件，不是将 PDF 改名。生产过程仍使用 Scientific Inkscape 与 PROOF，不依赖 Adobe；原始 PDF 未修改，没有推送 GitHub。

### 先看这三个文件

1. `01_original_proportional_50mm.ai`：原图等比例缩到 50 mm，字号同步缩放。
2. `02_fixed_anchor_50mm_min5pt.ai`：同样的数据几何，正文字号最小 5 pt，标注位置固定。
3. `03_annotation_smart_50mm_min5pt.ai`：同样的数据几何与字号，自动调整有新增问题的内部标注。

`matrix` 保存原始尺寸／183 mm／50 mm 与最小 5／6／8 pt 的全部组合；另外包含 50 mm、8 pt 的排斥力和非参考候选优化原生 AI。打开 `comparison.html` 可直接比较预览。

`combined-layout` 是另附的“外围排版＋标注优化”版本。它会整体调整数据区域的大小与位置，不能与严格等比例对照混为一谈，也不能将这部分位移报告成零。

### 严格数据几何对照

每份 SILAC 结果保留 22 个逻辑文字对象、164 个预览可编辑字符，以及 9 个有可靠引导线的基因标注；没有删除标签或报告字体替换，上下标保持原有比例。原本覆盖背景点不直接判失败。

上方表格依次列出宽度、最小字号、移动标注数、内部新增冲突、全部文字新增冲突、最大位移和字形误差。50 mm 下内部标注新增冲突已消除，剩余全部文字冲突属于固定的刻度、标题、统计文字上下文，未冒充整页全部通过。外围文字应由原有外围布局阶段处理。

外围联合版本的另一张表单独列出了数据区额外缩放比例。固定 anchor 的外围模型在 50 mm／8 pt 时不能满足其当前约束；允许移动可靠绑定的标注后可得到不降字号的方案。这不证明所有连续空间固定 anchor 排版都数学无解。

### 实测证据

- 九组固定与智能 AI 对照中，图像及其放置保持一致，路径差异对应有意修改的引导线；数据端点误差详见 JSON 审计。
- 原 PDF 的四层栅格图像在联合 8 pt 输出中像素、alpha 和尺寸一致，预期变换位置误差约 0.000093 pt；没有把像素推断成散点坐标或数量。
- 原生输出相对于目标场景的字形误差小于 0.05 pt；这与原图到适配阶段的保真检查分别报告。
- 八类合成样本含矢量／栅格背景、直线／折线／曲线、两侧箭头、交叉线和无引导线标注。35 个已知绑定标签恢复正确目标；5 个无关联标签保持锁定，其冲突明确保留。可验证矢量点的位置、颜色、透明度检查通过，最大中心位移约 0.000482 pt。
- 四算法比较共 36 次；不混淆纯求解器耗时和包含像素占用图构建的适配阶段耗时。
- 网页真实测试通过上传、模式选择、Apply、9 个标注拖动框、锁定／解锁和拖动重建，没有 JavaScript 错误。Python 单页 API 已实际导出并通过裁剪上下文校验，图形边界误差约 0.000126 pt。

### 尚未验证与边界

**本轮尚未完成 Illustrator 重新打开验收**：30.0.0 中有 4 个用户文档，2 个未保存；未关闭文档或重启软件。不能用静态原生记录检查代替这项待验证步骤。

扩展 scatter／PCA／volcano／Scanpy 已导出且没有猜测标注关联。但 PCA、历史 volcano 和 Scanpy 的原图到适配文字检查仍存在超过 0.05 pt 的差异，本标注阶段对它们未移动任何文字。这些文件的原图保真标为 UNVERIFIED，不计入完整通过，具体上游原因仍需单独追踪。

稀疏 alpha 图层保护是视觉启发式，不等于识别真实散点身份；任意复合箭头和复杂蒙版引导线尚未全面验证；多 Panel 栅格密度映射暂缓；密集候选可能达到预算。所有这些边界均保留在报告中，不宣称独立泛化或全部验收完成。
"""
)
(out / "REPORT.md").write_text(text)
# Lightweight local visual comparison; generated images are previews only.
page = """<!doctype html><meta charset="utf-8"><title>FigureClean annotation comparison</title><style>body{font:15px system-ui;margin:30px;color:#21342e;background:#f6f7f4}header,p{max-width:1100px}section{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}article{background:white;padding:14px;border:1px solid #d4ded8}img{width:100%}button{padding:9px 16px;margin:6px;border:1px solid #50786a;background:white;cursor:pointer}a{color:#006c55}small{display:block;color:#586961}h2{font-size:18px}</style><header><h1>Reference-aware annotations · 科研标注对照</h1><p>Strict uniform data geometry. Remaining axis/title conflicts are intentionally visible.<br>严格保持统一缩放后的数据几何；外围刻度／标题冲突不隐藏。</p><p><a href="REPORT.md">Full bilingual report / 完整双语报告</a></p></header><div>Minimum body font / 最小正文字号 <button onclick="setSize(5)">5 pt</button><button onclick="setSize(6)">6 pt</button><button onclick="setSize(8)">8 pt</button></div><section><article><h2>Original proportional / 原始同比缩放</h2><img src="01_original_proportional_50mm.png"><a href="01_original_proportional_50mm.ai">Native AI</a></article><article><h2>Fixed anchor / 固定标注</h2><img id="fixed"><a id="fixed-ai">Native AI</a></article><article><h2>Smart / 智能标注</h2><img id="smart"><a id="smart-ai">Native AI</a></article></section><h2>Optional combined layout / 另附外围联合排版</h2><p>This additionally changes the data-region transform. / 此版本额外调整数据区域的整体变换。</p><section>"""
for n in (5, 6, 8):
    page += f'<article><h2>{n} pt</h2><img src="combined-layout/50mm-{n}pt-smart.png"><a href="combined-layout/50mm-{n}pt-smart.ai">Native AI</a></article>'
page += """</section><script>function setSize(n){for(const mode of ['fixed','smart']){document.getElementById(mode).src=`matrix/w50.000-min${n}-${mode}.png`;document.getElementById(mode+'-ai').href=`matrix/w50.000-min${n}-${mode}.ai`;}}setSize(5);</script>"""
(out / "comparison.html").write_text(page)
files = {
    str(p.relative_to(out)): hashlib.sha256(p.read_bytes()).hexdigest()
    for p in out.rglob("*")
    if p.is_file() and p.name != "SHA256.json"
}
(out / "SHA256.json").write_text(json.dumps(files, indent=2))
print(out, flush=True)
