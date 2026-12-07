# FigureClean

[English](#english) · [简体中文](#简体中文)

## English

A local tool for scientific figures: **ordinary PDF → editable, structured AI**.

The Python API, CLI and interactive Composer website share one conversion pipeline. Scientific Inkscape restores logical text groups, FigureClean preserves source glyph geometry and styles, and patched PROOF writes native Illustrator editing records. Production conversion neither launches nor requires Adobe software.

### Installation

Requires Python 3.11+. A separate environment is recommended:

```bash
conda create -n figureclean python=3.11
conda activate figureclean
pip install -e '.[web,native]'
```

Native AI export also requires **Inkscape, Scientific Inkscape, PROOF with this project's patch, and the original fonts**. Installing the Python package does not install those external programs. See [Backend setup / 后端配置](docs/backends.md). The verified environment is Linux/WSL; other platforms require suitable executable configuration.

### Interactive Composer (default)

```bash
figureclean
# Equivalent explicit entry points
figureclean web
figureclean composer --port 8765
# Source checkout
python app/composer.py
```

Open http://127.0.0.1:8765. Upload PDFs onto the interactive canvas, select a panel to edit its typography and cleanup settings, drag or resize unlocked panels, then export structured AI. Project saving and reopening remain available.

Composer replaces the old Streamlit website. Do not use `streamlit run` to start FigureClean. The `web` installation extra now installs Composer dependencies.

The batch composition API and CLI remain available: `compose_ai(inputs, output, config)` and `figureclean compose-ai`. See [composition API, CLI and limits](docs/composition.md).

### CLI

```bash
figureclean export-ai input.pdf --output output.ai --report report.json
figureclean export-ai input.pdf --pages 1,2 --output output.zip
figureclean export-ai input.pdf --output output.ai \
  --font Arial --min-font-size 6 --max-font-size 12 --log logs/job.log
figureclean export-ai input.pdf --output output.ai \
  --no-remove-backgrounds --no-remove-duplicates --no-release-text-clipping
```

`export-ai --pages` is **one-based**. Use `.ai` for one page and `.zip` for multiple pages. Font-family changes preserve bold/italic styles; missing actual fonts cause a failure. Repeat `--font-file /path/to/font.ttf` to supply exact font files.

Body text inside the size range remains unchanged; sizes outside it are clamped. Superscripts and subscripts scale proportionally with their associated body text. For example, a 70% superscript becomes approximately 4.2 pt when its body is 6 pt. Font or size changes reflow that text object while retaining its anchor and rotation; original per-glyph positions are no longer guaranteed.

`--canvas-width` and `--canvas-height` are measured in points and only expand the canvas, without stretching or cropping content. CLI logs default to `logs/export-ai-<ID>.log`; web logs use `logs/web-<ID>.log`. Set `FIGURECLEAN_LOG_DIR` to change the web log directory.

The existing PDF/SVG API and CLI remain available:

```bash
figureclean analyze input.pdf
figureclean clean input.pdf --output cleaned.pdf
figureclean clean input.pdf --output cleaned.svg --format svg
```

The older `clean --pages` uses **zero-based** indices, unlike `export-ai`.

### Python API

```python
from figureclean import export_ai, FigureCleaner, CleanConfig

export_ai('input.pdf', 'output.ai', min_font_size=6, max_font_size=12)
result = FigureCleaner('input.pdf').clean(CleanConfig())
result.export_pdf('cleaned.pdf')
```

### Supported scope

Continuous text, mixed italics, superscripts/subscripts, sizes and rotation have been validated, alongside retention of vector graphics and existing raster images. Validation on real scientific samples does not guarantee success on every PDF. Complex shaping, unmatched logical text, missing fonts, certain patterns or masks may be rejected. Missing original fonts are resolved automatically from installed faces or metric-compatible aliases and every substitution is recorded in the report; pass `--fallback-font none --font-discovery off` to restore strict original-font matching. The exporter never rasterizes vector pages to work around unsupported content; aligned image masks may be folded into existing alpha, and non-uniformly stretched strokes may be expanded to vector paths, both recorded. See [corpus reliability and performance](docs/corpus-reliability.md).

Each export checks native editing records. Reported structure counts come from the generated result; Illustrator acceptance is not rerun for every conversion. Native AI includes a PDF-compatible preview, but is not an ordinary PDF renamed to AI.

### Development and layout

```bash
pip install -e '.[web,dev,native]'
pytest -q
python -m build
```

| Path | Purpose |
|---|---|
| `src/figureclean/` | Python API, CLI, backends, cleanup and validation |
| `src/figureclean/web/` | Complete website installed with the wheel |
| `app/composer.py` | Compatibility launcher in a source checkout |
| `tests/` | Regression tests, primarily using synthetic PDFs |
| `scripts/`, `patches/proof/` | Backend retrieval/build support and required patches |
| `docs/` | Deployment, limitations and maintenance documentation |
| `docs/corpus-reliability.md` | 128-file real-corpus reliability and performance acceptance |
| Local `archive/` | Historical experiments and scientific test material; **never committed or packaged** |

Third-party checkouts, scientific files, fonts, logs, generated results and caches are excluded from Git and distributions. See [Archive policy / 归档说明](docs/archive.md).

Documentation is bilingual, with English first and Chinese second. Code comments and docstrings are English-only. Legal license texts and upstream patch contents remain verbatim. See [Language policy / 语言规范](docs/language-policy.md).

### License

FigureClean uses **AGPL-3.0-or-later**. Scientific Inkscape and PROOF retain GPL-2.0-or-later; modifications to PROOF are supplied under its upstream license. The Python package does not bundle Adobe software, Microsoft fonts or third-party backend binaries. See [Third-party notices / 第三方声明](THIRD_PARTY_LICENSES.md).

---

## 简体中文

本地科研图形整理工具：**普通 PDF → 可编辑的结构化 AI**。

Python 包、CLI 和 交互式 Composer 网站使用同一条转换路径：Scientific Inkscape 恢复逻辑文字，FigureClean 保留原始字符几何与样式，修复后的 PROOF 写入原生 Illustrator 编辑记录。产品运行时不启动、不依赖 Adobe。

### 安装

需要 Python 3.11+。建议独立环境：

```bash
conda create -n figureclean python=3.11
conda activate figureclean
pip install -e '.[web,native]'
```

原生 AI 导出还需要配置 **Inkscape、Scientific Inkscape、带本项目补丁的 PROOF，以及原始字体**。安装 Python 包本身不会安装这些外部程序，详见 [后端配置](docs/backends.md)。当前验证环境为 Linux/WSL；其他平台需自行配置对应可执行文件。

### 交互式 Composer（默认入口）

```bash
figureclean
# Equivalent explicit entry points
figureclean web
figureclean composer --port 8765
# Source checkout
python app/composer.py
```

打开 http://127.0.0.1:8765。上传 PDF 到交互式画布，选中子图调整字体和清理参数，拖动或等比例缩放未锁定的子图，最后导出结构化 AI。支持保存及重新打开项目。

Composer 已替代旧 Streamlit 网页，不再使用 `streamlit run` 启动 FigureClean。`web` 安装选项现在安装 Composer 依赖。

批量拼图 API 和 CLI 保留：`compose_ai(inputs, output, config)` 和 `figureclean compose-ai`。详见[拼图 API、CLI 与限制](docs/composition.md)。

### CLI

```bash
figureclean export-ai input.pdf --output output.ai --report report.json
figureclean export-ai input.pdf --pages 1,2 --output output.zip
figureclean export-ai input.pdf --output output.ai \
  --font Arial --min-font-size 6 --max-font-size 12 --log logs/job.log
figureclean export-ai input.pdf --output output.ai \
  --no-remove-backgrounds --no-remove-duplicates --no-release-text-clipping
```

`export-ai --pages` 从 **1** 开始。单页用 `.ai`，多页用 `.zip`。字体族保持粗体/斜体，缺少实际字体时拒绝转换；可重复传 `--font-file /path/to/font.ttf`。

正文在字号范围内不变，范围外限幅，上下标随关联正文等比例缩放。例如正文 6 pt，上标原比例 70% 时约 4.2 pt。改变字体/字号会重新排版该文字对象，保留锚点和旋转，不再保证原始逐字位置。

`--canvas-width`、`--canvas-height` 单位为 pt，只扩展画板，不拉伸或裁切内容。CLI 默认日志位于 `logs/export-ai-<ID>.log`；网页日志位于 `logs/web-<ID>.log`，可以设置 `FIGURECLEAN_LOG_DIR` 修改网页日志目录。

保留原有 PDF/SVG API 和 CLI：

```bash
figureclean analyze input.pdf
figureclean clean input.pdf --output cleaned.pdf
figureclean clean input.pdf --output cleaned.svg --format svg
```

旧 `clean --pages` 使用从 **0** 开始的索引，与 `export-ai` 不同。

### Python API

```python
from figureclean import export_ai, FigureCleaner, CleanConfig

export_ai('input.pdf', 'output.ai', min_font_size=6, max_font_size=12)
result = FigureCleaner('input.pdf').clean(CleanConfig())
result.export_pdf('cleaned.pdf')
```

### 支持范围

已验证连续文字、混合斜体、上下标、字号及旋转；保留矢量图形和原有栅格图像。已有实际科研样本验证不代表任意 PDF 都能成功。复杂文字 shaping、无法匹配的逻辑文字、缺失字体、特定图案或蒙版可能被拒绝。缺失原始字体会自动从系统已安装 face 或度量兼容别名中解析，所有替换均写入报告；使用 `--fallback-font none --font-discovery off` 可恢复严格原始字体匹配。不会以整页栅格化规避问题；对齐的图像 mask 可合入现有 alpha，非均匀拉伸的描边可展开为矢量路径，均会留痕。详见[语料可靠性与性能验收](docs/corpus-reliability.md)。

每次导出检查原生编辑记录。报告中的结构计数来自生成结果，并非每次都运行 Illustrator 验收。原生 AI 中包含 PDF 兼容预览，但不是普通 PDF 改名。

### 开发与目录

```bash
pip install -e '.[web,dev,native]'
pytest -q
python -m build
```

- `src/figureclean/`：Python API、CLI、后端、清理与验证。
- `src/figureclean/web/`：随 wheel 安装的完整网站。
- `app/composer.py`：源码兼容启动入口。
- `tests/`：主要使用合成 PDF 的回归测试。
- `scripts/`、`patches/proof/`：后端获取与构建支持、必要补丁。
- `docs/`：部署、限制及维护说明。
- 本地 `archive/`：历史实验及科研测试材料，**不提交、不打包**。

第三方源码、科研文件、字体、日志、生成结果、缓存均不进入 Git 或发布包。详见 [归档说明](docs/archive.md)。

项目文档采用英文在前、中文在后的双语格式，代码注释与 docstring 仅使用英文。法律许可证及上游补丁内容保持原文，详见 [语言规范](docs/language-policy.md)。

### 许可证

FigureClean 使用 **AGPL-3.0-or-later**。Scientific Inkscape / PROOF 保留其 GPL-2.0-or-later 许可证，PROOF 修改补丁按上游许可证提供。Python 包不捆绑 Adobe、Microsoft 字体或第三方后端二进制。参见 [第三方声明](THIRD_PARTY_LICENSES.md)。

## Figure scaling / 图形缩放

Use `figureclean scale-ai figure.pdf --width-mm 180 --output figure_180mm.ai` or the **尺寸与字体** website entry. Uniform geometry scaling, independent typography, preserved rich-text ratios, stroke control and layout diagnostics are available. See [API, CLI and limitations](docs/scaling.md).

使用上述 CLI 或网页的 **尺寸与字体** 入口，可等比例缩放图形、独立设置字体字号、保留富文本比例并控制描边；布局诊断会报告新增重叠。详见[API、CLI 与限制说明](docs/scaling.md)。

### Constraint-based scientific layout / 科研图约束布局

After setting size and typography, optionally enable automatic layout in the scaling dialog,
or supply a `layout` section to `figureclean scale-ai --config preset.json`.
The optimizer measures actual font outlines and uses Kiwi to allocate axis margins and
uniformly transform each data region. Native rich text remains editable.
See [layout API, validation and limits](docs/layout.md).

设置尺寸和字体后，可在缩放参数弹窗中启用自动布局，或为 CLI 参数文件添加 `layout`。
布局器使用真实字形范围和 Kiwi 分配坐标轴边距，统一变换数据区，保留可编辑原生富文本。
详见[布局接口、实测及限制](docs/layout.md)。

## Interactive Composer / 交互式拼图

A separate local FastAPI + Fabric.js editor supports freeform PDF panel arrangement,
physical millimeter inputs, scientific formatting, native labels, project save/open,
and native AI export. Composer is the default website.

```bash
pip install -e '.[composer]'
figureclean composer --port 8765
```

Open http://127.0.0.1:8765. See [Composer guide](docs/composer.md) and
[measured validation and limits](docs/composer-validation.md).

新增独立的 FastAPI + Fabric.js 本地编辑器，支持自由摆放 PDF panel、毫米输入、科研字体设置、
原生标签、项目保存重开及原生 AI 导出。Composer 是默认网页。启动命令同上，
访问 http://127.0.0.1:8765；详细操作和已知限制见上述中英双语文档。

### Reference-aware annotation layout / 参考原图的科研标注排版

Composer now offers Preserve, Smart and Full annotation modes. Smart adjusts only
local conflicts introduced or worsened by typography, preserves data-side leader
endpoints, and leaves unassociated labels locked. See [configuration, evidence and
limits](docs/annotation-layout.md). Native-AI validation and Illustrator reopen are
reported separately; unresolved or unverified cases are not advertised as passes.

Composer 新增保留、智能和完整标注调整模式。智能模式处理字号变化引入或加重的局部
冲突，固定引导线数据端点，无法可靠关联的标注保持锁定。配置、实测与限制见上述双语
文档；原生文件检查和 Illustrator 重新打开分别报告，不将未解决或未验证项宣称通过。
