# Reference-aware scientific annotations

## English

FigureClean's annotation stage is separate from peripheral axis/title layout.
Use `LayoutConfig(mode="fixed_width", annotations={"mode": "smart"})`, or choose
**Smart annotation adjustment** in Composer. The existing single-page CLI accepts
the same `annotations` object inside its `layout` configuration. Production does
not call Adobe; the existing Scientific Inkscape parser and PROOF writer remain
responsible for logical text and native serialization.

### Reference and scope

A is the original shaped text after the expected geometric transform with
proportional fonts. B uses the requested final typography before annotation
movement. Overlap is compared in the same physical point coordinates, by pair
and intersection area. Existing background coverage is not a failure. Enlarging
an existing text intersection is counted even when the pair already overlapped.
Peripheral text is retained as locked context; this module never deletes labels
or moves data points. A plot without reliable panel/leader evidence remains
locked; explicit panel bounds and target coordinates can supply missing evidence.

`preserve` keeps annotation positions; `smart` activates newly conflicting local
neighborhoods; `full` permits all confidently bound annotations to compete over
the finite candidate set. None permits arbitrary guessing of point identity.
Existing projects retain their saved settings; newly configured Composer tasks
select Smart. The UI provides per-label locks, explicit source-PDF target
coordinates and draggable bounds. Dragging previews the leader; releasing updates
text and its leader transactionally. A failed change retains the previous view.

### Implementation and reuse

- Existing Scientific Inkscape logical RichText and full-font outline measurements
  are reused. Font size, scripts, rotation, colors and original font runs remain
  in scene/report provenance.
- Open PDF paths are associated by unique text-side endpoint evidence, not by
  nearest data point. Ambiguous associations stay locked. Full control-point
  matching via fontTools recovers missing curve provenance without relying on
  bounding-box proximity. A leader cannot belong to multiple labels.
- SciPy `optimize.milp` / HiGHS selects exactly one candidate for every label.
  Candidates are the original position and eight directions at 0.5, 1 and 2 text
  heights. A bounded 4-height expansion is attempted for unresolved movable
  conflicts. Success is checked again; candidate-set exhaustion is not a proof
  of continuous mathematical infeasibility.
- Lexicographic objectives minimize excess text intersection, marker/leader
  interference, displacement, then background density. Candidate scope and
  solve time are bounded. Text boundary checks reject outside zero-move options
  when a bound annotation can move.
- Background occupancy uses actual raster RGB and alpha with image transforms,
  Gaussian smoothing and summed-area integration. It does not estimate scatter
  coordinates or point counts. Separate text, leader, panel-boundary and protected
  vector-marker layers are retained. Larger round vector marks, explicitly supplied regions and actual sparse alpha-layer
  ink are protected; raster marker identities remain
  unverified rather than being guessed.
- Straight, connected polyline and cubic leaders preserve their data endpoints;
  native cubic controls remain curves. Collision evaluation flattens cubics at
  0.01 pt. Uniquely attached triangular arrowheads follow their endpoint/tangent;
  ambiguous arrowhead ownership locks the annotation. Arbitrary compound arrow
  designs are not claimed supported.

### Public configuration

```python
from figureclean.layout import LayoutConfig
from figureclean.scaling import scale_ai

scale_ai(
    "input.pdf", "output.ai",
    scale={"target_width_mm": 50},
    typography={"min_font_size_pt": 5},
    layout=LayoutConfig(
        mode="fixed_width",
        annotations={"mode": "smart", "time_limit": 5.0},
    ),
    report="report.json",
)
```

Optional annotation fields: `locked` (logical text IDs), `targets` (ID → original
PDF point coordinate), `positions` (ID → original PDF baseline origin), `panels`
(explicit original PDF rectangles), `protected_markers` (original PDF rectangles),
`max_labels`, `max_candidates` and `distance_multipliers`. A manual target for an
unbound label creates a new vector leader; it is explicit user intent, not an
inferred association. `positions` requires a reliable or explicitly supplied target.
Annotations use original PDF coordinates so later uniform panel scaling remains
consistent. Font changes still use the existing shaping pipeline.

### Validation and limitations

Scripts under `scripts/benchmarks/annotation*.py` produce local artifacts, actual
native-AI PDF-view checks, A/B/C/D comparisons and synthetic ground truth. The
force baseline directly calls installed adjustText; it is a development-only
comparison, not a production dependency. The non-reference MILP baseline starts candidates around fixed leader targets
rather than source label positions and has no original-overlap allowance. Unbound
labels intentionally retain unresolved conflicts until a user supplies evidence.

Primitive comparison checks raster pixels/alpha/transforms and unchanged path
geometry/style, plus changed leader endpoints and exported glyph positions.
These are not a substitute for actual Illustrator reopen. The current session's
Illustrator checks are blocked while user documents are unsaved. Source-to-adapter
PCA/volcano glyph differences are separately reported; native writer fidelity to
an adapted scene does not establish fidelity to the original PDF.

Known limits: raster protected-marker semantics are unverified; multi-panel raster
background-density mapping is deferred (never replaced by rectangle obstacles);
arbitrary compound arrowheads need explicit handling; rotated annotation labels
remain locked unless explicitly bound; very dense candidate graphs can exhaust
budgets. Legacy provenance repair and font substitution are separate stages.
No overall independent-generalization claim is made from NB4 or these fixtures.

### Sources and licensing

Reviewed actual source: [ggrepel repel_boxes.cpp](https://github.com/slowkow/ggrepel/blob/4a3100bf3970b0aadb549326bb1925c90d9d8dac/src/repel_boxes.cpp)
(GPL-3), [adjustText](https://github.com/Phlya/adjustText/blob/92b0397b5de118151b788d5fb35aa7272f32c0ce/adjustText/__init__.py)
(MIT), and [Vega LabelLayout](https://github.com/vega/vega/blob/b9ccad2597147b41da4111d74cc37453bb9c8cc7/packages/vega-label/src/LabelLayout.js)
(BSD-3-Clause). Reviewed [occupancy bitmap labeling](https://idl.uw.edu/papers/fast-labels),
[point-feature label placement](https://www.eecs.harvard.edu/~shieber/Biblio/Papers/tog-final.pdf),
and [SciPy MILP](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.milp.html).
The old standalone vega-label repository is archived; the active Vega package was
also inspected. Those layout implementations were not copied into production;
FigureClean reuses SciPy/HiGHS and fontTools APIs and adapts candidate/occupancy
ideas to its existing scenes. Snapshot SHA-256 and installed versions are saved in
the local experiment provenance. Existing SI/PROOF license obligations continue.

## 中文

标注优化是独立阶段，不代替坐标轴、标题和图例的外围排版。Composer 中选择
**Smart annotation adjustment**，或在 `LayoutConfig` 中设置
`annotations={"mode": "smart"}`。生产流程不调用 Adobe，仍使用既有 Scientific
Inkscape 文字恢复和 PROOF 原生 AI Writer。

A 场景为原图经过预期几何变换、字号同比缩放的结果；B 场景应用最终字体设置，但尚未
移动标注。两者在同一物理坐标系比较。原有背景散点覆盖不判失败；已有文字重叠面积
增大仍计为加重冲突。轴刻度等外围文字作为锁定上下文，数据点和标签都不能被删除。

三种模式分别是保留位置、针对新增冲突的局部调整，以及允许全部可靠绑定标注参与候选
位置重排。网页支持文字锁定、手动输入原始 PDF 坐标指定目标和拖动标注边界。拖动时
显示引导线反馈，释放后事务性重建文字和引导线；失败保留此前预览。缺少关联证据的
标注锁定，不能用最近邻散点猜测目标。无引导线标签只有在用户显式指定目标后才新增
矢量引导线。

复用 SciPy MILP／HiGHS 选择候选位置，保留全部标签。候选为原位置和 8 个方向的
0.5／1／2 倍文字高度；必要时在预算内扩展至 4 倍。按新增文字冲突、重点标记／引导线
干扰、位移、背景密度的优先级求解。离散候选无解不等于连续空间数学无解。

独立稀疏 alpha 图层的实际可见像素也作为重点视觉占用保护，但不推断标记身份。
栅格背景使用实际像素、alpha、图像变换、平滑和积分图计算视觉密度，不把整张图像的
矩形当障碍，也不推断散点数量或真实坐标。支持直线、连续折线和三次曲线引导线；
曲线输出保留原生控制点，碰撞检查以 0.01 pt 误差细分。唯一匹配的三角形箭头随端点
和切线更新，歧义箭头关联保持锁定。文字及引导线的数据端点关系保持一致。

上面的 Python 示例可直接使用。`locked` 是文字 ID 列表；`targets` 和 `positions`
分别保存原始 PDF 中的目标与文字基线位置；`panels`、`protected_markers` 接受原始
PDF 矩形；其余字段控制候选数量、距离和时间预算。

本地 benchmark 保存原生 AI、三版本对照、四算法对照及合成 ground truth。原生 AI
的 PDF 视图检查包含图像像素／alpha／位置、未修改路径的几何与样式、引导线端点和
字形位置，但不能代替 Illustrator 重新打开验证。当前会话 Illustrator 有未保存
用户文档，真实重新打开验收因此暂缓。PCA／volcano 中已发现的原 PDF 到适配场景
字形差异单独列出，不能用 Writer 对适配场景的精度掩盖。

剩余限制：栅格重点标记的语义尚未验证；多 Panel 的栅格密度映射暂未实现；任意复合
箭头不保证支持；旋转标注在缺少显式关联时锁定；密集候选图可能达到预算。无法关联
的标签可以保留未解决冲突，需要人工指定目标。NB4 和本轮合成样本不作为独立泛化
证明。参考项目源码、固定版本链接及许可证见英文部分；未把其源码复制后冒充原创，
既有 SI／PROOF 的许可证义务保持不变。

### Tick attachment regression

Font normalization now recognizes numeric tick labels from repeated short PDF tick strokes even when the rectangular frame has no matched PDF provenance. X labels preserve their original advance-center and top-edge attachment; Y labels preserve their right advance edge and baseline-sized body center, excluding superscripts from that vertical alignment. Explicit user anchor overrides remain authoritative. Tick attachment is validated separately from annotation collision counts. Enlarged labels can still exceed the original page margins; peripheral layout must allocate sufficient space without silently reducing fonts.

### 刻度关联回归修复

即使矩形外框没有匹配到 PDF 来源，字号调整也会根据重复的短刻度线识别数字刻度。X 轴保留原始文字排版宽度的中心及顶部间距；Y 轴保留右侧间距，按底数字形的中心对齐，不让上标改变垂直对齐。用户显式设置的锚点仍优先。刻度关联独立于标注碰撞数量进行验证。放大的刻度仍可能超出原始页面留白，此时需要外围布局分配空间，不能静默降低字号。

### Composer boundary and provenance checks

Annotation paths use the same filtered extended PDF drawing stream as the geometry adapter; record indices and sequence numbers are checked together. Unbound text remains a fixed collision obstacle and uses the final page boundary, including height added by peripheral layout. Only reliably associated annotations use the data-region boundary. Partial white axis backgrounds must not override the inferred facet grid and exclude headers or marginal distributions.

### Composer 边界与来源检查

标注路径与几何适配器使用同一套过滤后的扩展 PDF 绘制记录，同时核对索引与绘制序号。没有可靠关联的文字保留为固定碰撞障碍，使用最终页面边界，包括外围排版增加的高度；只有可靠关联的标注才使用数据区边界。仅覆盖部分坐标轴区域的白底不能覆盖推断出的分面网格，排除标题或边缘分布图。

### Fragmented logarithmic axis titles

The geometry adapter repairs the narrow `log` + smaller lowered base + `FC` pattern before typography. It requires contiguous original glyph membership, matching direction/font/color/clip context, consistent body baselines and bounded source spacing. It reuses the existing rich-text node writer and preserves original glyph positions, font sizes and script shifts. This prevents a standalone base from being clamped to the minimum body size or classified as a numeric axis tick. Other SI groups remain unchanged.

### 被拆分的对数轴标题

几何适配器在字号处理前修复 `log` + 较小下标底数 + `FC` 这一有限模式：必须满足原始字形来源连续、方向／字体／颜色／裁剪一致、正文基线一致且原始间距合理。复用现有富文本生成器，保留原始字形位置、字号与上下标偏移。这样底数不会再被单独放大到最小正文字号，也不会被误判成数字刻度；其他 Scientific Inkscape 文字组保持不变。
