# FigureClean Composer

## English

Composer is a local FastAPI and Fabric.js editor for arranging PDF panels on a physical artboard. The existing Streamlit Cleaner remains available. Install the package with Composer dependencies and launch from the configured FigureClean directory:

```bash
pip install -e '.[composer]'
figureclean composer --port 8765
# Equivalent: python -m figureclean.web.composer_server --port 8765
```

Open **http://127.0.0.1:8765**. Import PDFs into the resource library, then click or drag the desired pages onto the artboard. Clicking an already placed resource selects its latest visible instance; use **+ Insert** or drag again to create another independent copy. New instances start offset to reduce accidental stacking. Insertion and layer/resource selection return to the arrow tool. The active tool is highlighted; press **V** to leave Pan mode. Use **Alt-drag** to move a selected panel beneath overlapping panels. Drag, corner/edge resize, rotation and numeric millimeter fields change the canonical project. Resizing preserves aspect ratio; zoom only changes the display. Shift-click or marquee-select panels for alignment and batch formatting.

Select one or more visible, unlocked panels and click **Trim** to detect white margins on the current full previews. Review each proposal with ‹ / ›. Padding defaults to 1 mm. Check faint strokes, isolated labels and legends before applying. **Crop** lets you drag edges, move a window, Shift-drag a new rectangle, or enter margins in millimeters. Apply commits all drafts in one undo step. **Reset crop** restores the full scene at its current scale. Dimensions in the inspector describe the visible area. Rotation and scaling preserve the window. Recheck it after scientific reflow. Replacing a source clears its crop.

The original PDF stays in the project. Native AI export uses a clipping mask per cropped panel and retains hidden artwork. Never use this for redaction. The full text inventory is validated, so diagnostics may include masked text.

The right inspector provides typography, minimum font size, stroke width, per-panel **Cleanup / 路径清理** switches (remove duplicate paths, remove safe white backgrounds, release text clipping masks; all on by default) and optional scientific layout with flexible height. Cleanup changes apply with **Apply selected** / **Apply all** and retain data strokes and necessary clipping; no curve simplification is performed. Apply formatting to the selection or all panels. A layout failure is reported explicitly. Resizing updates the canonical geometry only; clicking **Apply selected** / **Apply all** regenerates the panel preview and applies typography/layout. Preview requests are asynchronous; a stale response cannot overwrite a newer size/configuration. Scientific layout can change panel height, which is reflected on the canvas. Data-region alignment requires reliable detected regions; it never substitutes the PDF page box.

Add bound A/B/C labels with **A₁**. The right-side **TEXT / LABEL** controls set case (`ABC` / `abc` / as typed), font size, family and whole-label style (Regular / Bold / Italic / Bold Italic). Changes apply to the selected label immediately; **Apply style to all labels** updates every label at once, and new labels inherit the current controls. Physical label size stays fixed while a panel moves or resizes. Select characters in the text field and use B/I/superscript/subscript controls for per-character rich text. Lines, arrows, rectangles, ellipses and brackets export as native vectors.

**Save project** downloads a `.figureclean` ZIP containing the canonical JSON and copied original PDFs. **Open** restores it without external asset paths. The server also autosaves under `.figureclean-work/composer-web/`; the browser remembers the last local project ID. Back up project downloads: browser storage is not a portable backup. Undo/redo records transactions, not individual mouse moves. This local workspace persists until removed by its owner; it is not cloud storage.

**Export AI** prepares each visible panel, namespaces SVG resource references, creates named panel layers, and calls the existing PROOF writer once. The result is a native AI with editable text and vectors. No canvas screenshot, Adobe runtime, fixed Adobe template or renamed PDF is used. A failed panel prevents download of a new export. Diagnostics accompany the successful AI. Original PDFs are never modified.

### Python API

```python
from figureclean import FigureComposer

fig = FigureComposer(width_mm=183, height_mm=250)
panel = fig.add_pdf('correlation.pdf', name='Panel A',
                    x_mm=5, y_mm=12, width_mm=96)
fig.add_pdf('pca.pdf', name='Panel B', x_mm=107, y_mm=12, width_mm=71)
fig.save_project('Figure1.figureclean')
fig.export_ai('Figure1.ai')
```

Coordinates in `fig.project` are points (72/25.4 points/mm). Source page indices are one-based. For scientific reflow:

```python
fig.set_typography(font_family='Arial', min_font_size_pt=5)
fig.optimize_panel_layouts()
for panel in fig.project['panels']:
    _, report = fig.prepare_panel(panel)
    panel['width_pt'], panel['height_pt'] = report['final_size_pt']
fig.export_ai('Figure1.ai')
```

Reconcile the reported height before export; the exporter rejects a mismatch rather than silently changing the requested layout. `FigureComposer.open_project(path)` restores saved projects. `PanelInstance` is the shared panel schema. Font discovery accepts exact PostScript names only; missing fonts or unsupported writer objects fail explicitly.

### Current boundaries

- This is a panel editor, not a Bézier-node editor. Corner and edge resizing preserve aspect ratio; unrestricted anisotropic stretching is not implemented.
- Alignment supports page bounds and detected data left/X-axis alignment. Equal data-region width/height and automatic role reassignment are not yet exposed.
- Pan scrolls the workspace. A horizontal physical ruler, grid, manual guides and edge/center snapping are available; Illustrator-style editable guide objects and a full dual ruler are not implemented.
- Auxiliary rich text supports same-family regular/bold/italic and scripts; a full rich-text word processor is outside this version.
- Preview resolution is cached per panel, not yet dynamically tiled by zoom. Final preview is 300 DPI. Original raster images remain raster; original vectors remain vectors.
- Cleanup retains necessary or unsupported clipping. Some clipped strokes become equivalent vector fills, losing live stroke-width editing. It does not promise zero masks for arbitrary inputs.
- Scientific layout retains the existing conservative detection limits. Unsupported layouts must be adjusted or left proportional, not silently simplified.
- Development acceptance, measured errors and known differences are recorded in `composer-validation.md`.

## 中文

Composer 是基于 FastAPI 和 Fabric.js 的本地科研拼图编辑器，保留原来的 Streamlit Cleaner。安装并启动：

```bash
pip install -e '.[composer]'
figureclean composer --port 8765
```

打开 **http://127.0.0.1:8765**。导入 PDF 后，点击或拖动资源库中的页面到画板。重复点击已放置的资源只选择已有实例；点 **+ Insert** 或再次拖入才新增副本，新副本默认错开放置。插入图形、选择资源或图层时自动切回箭头选择工具；工具有高亮，可按 **V** 退出手形平移模式。重叠图形可先在图层中选中，再按住 **Alt** 拖动。支持拖动、角点/边缘等比例缩放、旋转、精确毫米输入、Shift 多选、框选、对齐和批量设置。缩放显示比例不改变输出尺寸。

选中一个或多个可见、未锁定的面板，点击 **去白边 · Trim**，用 ‹ / › 检查每个面板的建议范围。默认留白 1 mm，自动检测采用完整预览中的近白像素，请检查浅色细线、坐标轴和图例。**裁切 · Crop** 支持拖动边框、框内平移、Shift 拖动重新框选，或按毫米输入四边裁掉的距离。批量应用可一次撤销。**恢复完整面板** 按当前比例还原整页。右侧宽高表示可见范围，旋转和缩放保留裁切；科学排版改变布局后请重新检查，替换源文件会重置裁切。

项目保留原始 PDF。导出的 AI 为每个裁切面板保留一个剪切蒙版，框外内容仍在文件内，不能用于敏感信息脱敏。字形验证覆盖完整文本，因此诊断可能包含被遮挡文字。

右侧可设置字体、最小字号、描边、每个子图独立的**路径清理**开关（清理重复路径、清理白色背景、释放文字裁剪蒙版，默认全部开启）以及允许增高的科研布局优化。路径清理修改随 **Apply selected** / **Apply all** 生效；保留数据路径和必要裁剪，不简化科研曲线。布局不可行会明确报错。后台始终从原始场景重新计算，过期请求不会覆盖新的参数；返回的新高度会同步到画布。数据区域对齐依赖可靠识别，不把 PDF 页面边框当作坐标轴。

点击 **A₁** 添加绑定的 A/B/C 标签，标签字号不随 panel 缩放。右侧 **TEXT / LABEL** 可设置大小写（`ABC` / `abc` / 按输入）、字号、字体和整体样式（Regular / Bold / Italic / Bold Italic）；修改立即作用于所选标签，**Apply style to all labels** 一次更新全部标签，新增标签继承当前控件设置。也可以独立拖动、解除绑定；在文字输入框选择字符后，可设置粗体、斜体、上下标等逐字符样式。线段、箭头、矩形、椭圆和括号输出为原生矢量。

**Save project** 下载包含项目 JSON 和原始 PDF 副本的 `.figureclean` 文件；**Open** 可重新打开。后台在 `.figureclean-work/composer-web/` 自动保存，浏览器记住最近项目；请另外下载项目文件作为备份。本地工作目录由用户管理，不上传云端。撤销重做以操作为单位，一次拖动只有一条记录。

**Export AI** 合并各 panel 的场景、重映射资源 ID、建立命名图层，再调用现有 PROOF 一次生成原生 AI。生产流程不调用 Adobe，不使用画布截图或固定 Adobe 模板。任一 panel 失败即停止本次导出。原始 PDF 不修改。

Python API 与网页共享 pt 坐标模型，72/25.4 pt = 1 mm，页码从 1 开始。上方英文示例可直接使用。科研布局后必须采用 `prepare_panel` 返回的实际高度再导出，避免画布与输出不一致；缺少精确字体时明确报错。

当前限制：不支持任意非等比例拉伸、贝塞尔节点编辑、数据区等宽等高、完整双标尺或按缩放等级分块预览；辅助富文本不是完整文字处理器。预览使用缓存，最终预览 300 DPI。保留原有栅格图像和必要/暂不支持的蒙版；部分裁剪描边会转换成可编辑矢量填充，不能再直接调整其描边宽度。复杂科研布局沿用现有保守检测边界。实际验收见 `composer-validation.md`。


### Resizing and panel typography / 缩放与图内字体

Drag a corner handle or enter W/H to resize the selected panel proportionally. Text, superscripts, subscripts and strokes scale together, including typography already applied. Resizing only updates the canonical geometry and marks the panel as pending; it does not start backend processing. Click **Panel Typography → Apply selected** to regenerate the preview and apply font family, size, minimum/maximum size, weight and color at the current width. Apply all affects every panel. Existing italic styles and script ratios remain preserved by the typography adapter.

拖动角点或输入 W/H 可等比例改变所选子图尺寸。文字、上下标、线宽及已应用的字体设置一起缩放。缩放只更新版面几何并把子图标记为待应用，不会立即启动后端处理。随后点击 **Panel Typography → Apply selected** 才会重建预览，并在当前宽度下应用字体、字号、最小/最大字号、字重和颜色；Apply all 应用于全部子图。字体适配器继续保留原有斜体及上下标比例。


### Visible selection lock / 选中框锁定状态

The selected object's frame has a clickable 🔓 Unlocked / 🔒 Locked button. Locking prevents movement, resizing and rotation; unlocking restores transform controls. Delete and Backspace explicitly remove selected objects, including locked objects. Ctrl+Z restores deleted objects. Keyboard shortcuts do not delete objects while editing input fields.

选中对象的边框上显示可点击的 🔓 Unlocked / 🔒 Locked 按钮。锁定后不能移动、缩放或旋转，解锁后恢复变换控制点。Delete 和 Backspace 明确删除所选对象，包括锁定对象；Ctrl+Z 可撤销。编辑输入框时不会触发对象删除。

### Processing feedback / 处理状态

Apply, AI export, PDF import, project opening/saving, preview generation and canvas redraw show a centered spinner with the current stage and elapsed time. Editing is blocked until outstanding work completes; errors restore controls and remain visible in the status bar. Layout optimization with a taller panel is enabled by default for new panels. Previously saved scientific panels retain an explicitly disabled layout setting.

应用参数、AI 导出、PDF 导入、项目打开/保存、预览生成和画布重绘均显示居中转圈提示、当前步骤和等待时间。未完成的操作结束后才能继续编辑；失败后恢复控件，错误保留在状态栏。新子图默认开启允许增高的布局优化；已有科学格式子图保留之前明确关闭的布局设置。
