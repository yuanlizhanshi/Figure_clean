# Flat native AI export

Final production AI exports flatten structural groups and resolve clipping into visible vector geometry. Composer keeps its internal panel structure for editing. Rich text stays in a single editable TextFrame; flattening does not separate superscripts or subscripts.

Skia PathOps (`skia-pathops`, BSD-3-Clause) intersects fills and expanded strokes with the original clip, including dashed strokes. Unaffected strokes remain strokes. A clipped stroke can become an editable filled path; its original stroke-width property is no longer available. Circular stroke joins use quadratic approximation (local tolerance 0.001 SVG units), so boundary antialiasing can differ. This is not pixel-identical rendering and does not rasterize vectors. Rectangular crops of existing bitmap images are baked into their alpha channels. Original source files remain untouched.

The exporter validates the generated Illustrator private records for group, clipping-mask and opacity-mask operators. Outputs containing any of these are rejected before publication. This static check is separate from Illustrator runtime verification. A necessary clip cutting through editable text, unsupported masks, or group compositing that cannot be flattened faithfully produces an explicit error; these effects are never silently removed. General overlapping group opacity, arbitrary knockout groups and arbitrary bitmap clipping are not yet supported by this flattening stage.

Validation includes nested transforms, inherited styles, rich text, clipped Bézier paths, unsafe opacity and partial-text clipping, and an actual PROOF native-output regression. Local six-panel verification and pixel comparisons are stored under `.figureclean-work/live-layout-repro/`; scientific input files are not distributed with the package.

# 扁平原生 AI 导出

最终生产 AI 会展开结构编组，将裁剪落实到实际可见的矢量几何中。Composer 内部仍保留子图结构供编辑。富文本保持为一个可编辑 TextFrame；不会因展开编组拆散上下标。

使用 Skia PathOps（`skia-pathops`，BSD-3-Clause）计算填充、描边轮廓与原裁剪区域的交集，包括虚线。未受影响的描边保留描边属性；实际被裁剪的描边可能转为可编辑的填充路径，此时不能再直接修改原描边宽度。圆形连接采用二次曲线近似（局部容差 0.001 SVG 单位），边缘抗锯齿可能存在差异，不宣称像素完全一致，也不栅格化矢量。已有位图的矩形裁剪写入其 alpha 通道。原始文件不修改。

导出后检查 Illustrator 私有原生记录中的编组、裁剪蒙版和透明蒙版操作符；任何一项非零都不能作为成功结果发布。静态检查与 Illustrator 实际打开验收分开报告。若必要裁剪切过可编辑文字、蒙版尚不支持，或编组合成效果无法保真展开，会明确报错，不静默删除效果。任意重叠编组透明度、任意 knockout 编组及任意形状位图裁剪仍是此阶段的限制。

验证覆盖嵌套变换、继承样式、富文本、贝塞尔曲线裁剪、不安全透明度、部分文字裁剪，以及真实 PROOF 原生输出回归。本地六图实测与像素比较存于 `.figureclean-work/live-layout-repro/`，科研输入文件不随包发布。

Atomic PDF marker fill/stroke knockout pairs can be resolved into disjoint vector paints; see [corpus fixes](nb4-project-fixes.md).

原子 PDF 散点填充／描边 knockout 对可以展开为不重叠的矢量区域，参见[语料修复说明](nb4-project-fixes.md)。
