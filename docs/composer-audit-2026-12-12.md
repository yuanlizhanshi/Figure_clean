# FigureClean Composer 本地审查 · 2026-12-12

## 修复后复测

三项已知缺陷已修复。导出前串行等待自动保存，输入文字后改字号时一并提交文字，混合导入保留成功页并报告失败文件。新建或打开项目期间的导入会等待项目就绪，返回结果也检查项目归属。

|同一真实 PDF，75 mm|修改前中位数|修改后中位数|耗时减少|
|---|---:|---:|---:|
|冷预览，3 个独立工作区|6.641 s|6.174 s|7%|
|热预览，每工作区 2 次|0.627 s|0.478 s|24%|

前后 18 次 PNG 的 SHA-256 相同。复用单次准备中的字体目录，减少重复文件查询、PDF 读取和缓存目录遍历，保留内容哈希。批处理只复用本批已成功的同配置结果，实测同源 180、180、90 pt 面板仅发出两次预览请求。此处计时为 preview_panel 后端调用，未测得 AI 导出加速比例。

完整 Python 测试 451 通过，2 条弃用警告。原有 10 个浏览器脚本分别通过，新增 5 项检查覆盖三项缺陷、切换项目和预览去重。测试中曾出现拖动脚本在新建项目完成前上传导致超时，增加就绪等待后通过，并另用延迟响应验证应用的切换保护。原生 AI 已下载，未在 Illustrator 重开。

以下保留修改前的复现步骤、测量和建议。复测命令仍适用。

## 修复前可复现缺陷

|优先级|操作与现象|原因与建议验收条件|
|---|---|---|
|P1 文字草稿丢失|插入 Text，输入 R = 10−4，字号改成 10，再点 Update text。项目文本变回 Text，后续选取上标失败。|字号 change 调用 applyLabelControls，使用旧模型并触发 commit，updateProperties 回填旧文字。按对象保留草稿，提交字号时一并提交文本。验证大小写、空格、富文本选区与撤销。临时可先点 Update text 再改字号。|
|P1 导出误判项目变化|改文字后立刻点 Export AI，报 Project changed during export。原样重试成功。四面板项目撤销后立即导出也出现过。|前端延迟 500 ms 的 PUT 晚于导出 POST，服务端按提交时旧项目摘要检查发布。导出前串行完成待保存和在途请求，再提交同一快照。保留对其他窗口真实修改的拒绝。临时等自动保存完成再导出。|
|P2 导入部分成功但不可见|一次选择正常两页 PDF 和损坏 PDF，按此顺序。错误弹窗出现时 sources 有 2 页，资源库有 0 项，刷新后恢复。|importFiles 仅在全部成功后刷新。逐文件收集失败，统一提交成功项并刷新，报告文件名与页数，清空输入允许重试。验证重复选择和撤销。|

未发现可确认的 P0。快速新建后用自动化直接给隐藏文件框赋值时，还能让上传与预览使用不同项目 ID，出现 404 和 422。等待 main 解除 inert 后消失。此路径绕过忙碌遮罩，真实用户可达性未证实。建议上传前捕获 pid，返回后检查归属。

### 复测

从仓库根目录在本机 figureclean 环境运行，使用空闲端口。原生导出依赖本机 PROOF Docker 环境。

```bash
source scripts/activate_open_source.sh
export PYTHONPATH="$PWD/src" FIGURECLEAN_ROOT="$PWD"
python -m pytest -q tests/test_composer*.py
python -m figureclean.web.composer_server --port 18969
# 另一个终端，同一 Python 环境
COMPOSER_TEST_URL=http://127.0.0.1:18969 python tests/browser_composer_audit.py -v
```

- Python 24 通过，1.77 秒，1 条 Starlette 测试客户端弃用警告。包含队列取消、失败恢复、资源隔离和项目往返。新增独立浏览器检查在修复前为 3 失败，分别对应上表，未加入默认 pytest 收集。
- Chromium 原有 10 个脚本中，基础操作、拖动、删除、重绘、忙碌状态、状态保持 6 个通过。服务地址和输入输出位置均指向隔离目录。忙碌测试包含模拟失败，取消仅在 Python 层验证。
- 另 4 个脚本初跑失败。临时副本等待新建与保存，先提交文字再改字号，缩放后检查几何而不等待旧版 Panel ready 文案，直接关闭结果对话框。调整后富文本、旋转、字号缩放、四面板原生导出和科学预览通过。未验证原 Close 点击路径。建议正式脚本等待请求完成及几何变化，限定活动弹窗选择器。
- 已下载 AI，未在 Illustrator 中重开，未全面验证遮罩和逐对象视觉一致性。未对多浏览器、真实多窗口编辑或长时运行下结论。

## 修复前性能与优化

WSL，仓库位于 /mnt/g，Scientific Inkscape 和本地 Docker PROOF。浏览器与导出测试有并行负载，数值用于判断量级。

|面板数|独立 AI 导出三次，秒|中位数，秒|浏览器热重绘中位数，毫秒|
|---:|---|---:|---:|
|1|5.814 / 5.762 / 5.495|5.762|5.00|
|5|5.706 / 5.862 / 4.985|5.706|6.75|
|10|7.302 / 5.808 / 5.659|5.808|4.45|
|20|7.490 / 6.457 / 5.738|6.457|6.10|
|50|8.776 / 7.307 / 6.265|7.307|9.15|

- 导出采用 scripts/benchmarks/composer_stress.py 临时副本，扩展 count，每轮独立工作区，重复同一合成矢量 PDF，宽 30 mm。画板高度用 4 + ceil(count/10) × 28 mm，排除初版向下取整导致的 1 和 5 面板越界样本。有效 15/15 EXPORT_PASS，文字越界为零，最大字形位移 0.0000513 pt。计时从 run_operation 开始，不含导入。不可外推到 50 个不同复杂 PDF。
- 浏览器使用同一个真实 Day0 Protein vs TE PDF，多次插入同一位置，预热后计时 await composer.render() 加 canvas.renderAll()，每组 4 次。未包含屏幕合成及完整拖动延迟。
- 真实 PDF 宽 75 mm，3 个新工作区各调用 preview_panel 三次。冷预览 6.50、6.48、6.34 秒，后续 6 次中位数 0.61 秒。整段 /usr/bin/time -v 显示 CPU 77%，最大 RSS 575348 KiB，约 562 MiB，不含 Docker 总内存。
- 独立 cProfile 三次热预览共 2.216 秒，其中 NativeRuntime.fingerprint 累计 0.829 秒，字体目录构造累计 0.526 秒。累计时间可能嵌套，不能相加当作可节省时间。

### 实施顺序

1. **优先复用后端指纹与字体元数据。** 在同一批次复用，按后端文件、字体文件与配置变化失效，保留内容校验。用相同样本验证热预览中位数目标低于 0.45 秒，并验证替换同名字体和后端后重新计算。
2. **合并相同预览请求。** 项目打开和 Apply all 逐项等待，服务端默认一个 worker，还有阶段锁。先对同源、页码、宽度和配置相同的任务去重，按各自 revision 回填。随后对不同文件比较 1 与 2 个 worker 的耗时、内存和取消响应。没有实测并发收益前维持默认值。
3. **降低重绘优先级。** 当前样本 50 面板热重绘约 9 ms。先用不同热图和大位图测拖动帧间隔，再决定是否增量更新 Fabric 对象。保留旧帧直到新图完整可用。

## 功能路线

|顺序与成本|建议|验收要点与参考|
|---|---|---|
|1 中|增强已有 Replace selected|当前已能替换所选实例、保留宽度和位置并调整高度。建议增加按中心定位的选项。比例改变时预览新高度与溢出，允许撤销，重新检查原图标注。参考 [Penpot 组件替换与覆盖](https://help.penpot.app/user-guide/design-systems/components/)。|
|2 低至中|导出前检查并定位|复用现有重叠、越界和失败面板信息，点击问题选中对象。区分有意重叠与错误，导出后再补充实际字形校验。|
|3 中|期刊模板与标签重排|保存画板、边距、栏宽和字体配置，按所选顺序重排绑定标签，保留手写标签。已有 Snap、Guide、Grid、等宽高、分布和绑定标签，无需重复实现。|
|4 高|非破坏性裁切和关联放大框|保存源坐标矩形，不改源文件。先做矩形裁切，验证旋转、标签、原生文本和剪切路径，再增加关联局部放大。参考 [Inkscape](https://inkscape-manuals.readthedocs.io/en/latest/clipping-and-masking.html) 与 [OMERO.figure](https://www.openmicroscopy.org/omero/figure/)。|
|5 高|图片混排及 SVG 文字编辑|先验证 PNG/TIFF 的物理尺寸、有效 DPI 和 AI 嵌图，单独评估 SVG 字体替换及矢量往返。[ScieFig 1.2.7](https://github.com/pamelah-233/ScieFig-Community) 展示图片拖入、裁切与 SVG 文字工作流。本地已支持 PDF 拖入。暂缓引入完整 [SVG-Edit](https://github.com/SVG-Edit/svgedit) 编辑器，以免维护第二套选择和撤销状态。|

许可证初筛按仓库标注。FigureClean、[ScieFig](https://github.com/pamelah-233/ScieFig-Community) 和 [OMERO.figure](https://github.com/ome/omero-figure) 为 AGPL-3.0，[Penpot](https://github.com/penpot/penpot) 为 MPL-2.0，SVG-Edit 为 MIT。本轮仅借鉴交互，未引入代码、二进制或依赖。若复用实现，需逐文件核对许可和第三方资源。
