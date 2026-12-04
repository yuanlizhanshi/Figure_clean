# FigureClean

本地科研图形整理工具：**普通 PDF → 可编辑的结构化 AI**。

Python 包、CLI 和 Streamlit 网站使用同一条转换路径：Scientific Inkscape 恢复逻辑文字，FigureClean 保留原始字符几何与样式，修复后的 PROOF 写入原生 Illustrator 编辑记录。产品运行时不启动、不依赖 Adobe。

## 安装

需要 Python 3.11+。建议独立环境：

```bash
conda create -n figureclean python=3.11
conda activate figureclean
pip install -e '.[web]'
```

原生 AI 导出还需要配置 **Inkscape、Scientific Inkscape、带本项目补丁的 PROOF，以及原始字体**。安装 Python 包本身不会安装这些外部程序，详见 [后端配置](docs/backends.md)。当前验证环境为 Linux/WSL；其他平台需自行配置对应可执行文件。

## 网站

```bash
figureclean web
# 指定端口
figureclean web --port 8501
# 源码目录兼容入口
streamlit run app/streamlit_app.py --server.address 127.0.0.1
```

打开 http://127.0.0.1:8501 ：

1. 上传 PDF，自动弹出参数窗口。
2. 选择页面、背景/重复路径/文字蒙版清理、字体字号及画板尺寸。
3. 点击确定，等待转换。
4. 查看预览，下载结构化 AI；多页输出每页一个 AI 的 ZIP。

主界面没有侧栏，不提供预览 PDF 下载。预览默认 300 DPI，超大页面受像素预算限制。失败时可查看及下载完整日志。

## CLI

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

## Python API

```python
from figureclean import export_ai, FigureCleaner, CleanConfig

export_ai('input.pdf', 'output.ai', min_font_size=6, max_font_size=12)
result = FigureCleaner('input.pdf').clean(CleanConfig())
result.export_pdf('cleaned.pdf')
```

## 支持范围

已验证连续文字、混合斜体、上下标、字号及旋转；保留矢量图形和原有栅格图像。已有实际科研样本验证不代表任意 PDF 都能成功。复杂文字 shaping、无法匹配的逻辑文字、缺失字体、特定图案或蒙版可能被拒绝。不会静默替换字体或以整页栅格化规避问题。

每次导出检查原生编辑记录。报告中的结构计数来自生成结果，并非每次都运行 Illustrator 验收。原生 AI 中包含 PDF 兼容预览，但不是普通 PDF 改名。

## 开发与目录

```bash
pip install -e '.[web,dev]'
pytest -q
python -m build
```

- `src/figureclean/`：Python API、CLI、后端、清理与验证。
- `src/figureclean/web/`：随 wheel 安装的完整网站。
- `app/streamlit_app.py`：源码兼容启动入口。
- `tests/`：主要使用合成 PDF 的回归测试。
- `scripts/`、`patches/proof/`：后端获取与构建支持、必要补丁。
- `docs/`：部署、限制及维护说明。
- 本地 `archive/`：历史实验及科研测试材料，**不提交、不打包**。

第三方源码、科研文件、字体、日志、生成结果、缓存均不进入 Git 或发布包。详见 [归档说明](docs/archive.md)。

## 许可证

FigureClean 使用 **AGPL-3.0-or-later**。Scientific Inkscape / PROOF 保留其 GPL-2.0-or-later 许可证，PROOF 修改补丁按上游许可证提供。Python 包不捆绑 Adobe、Microsoft 字体或第三方后端二进制。参见 [第三方声明](THIRD_PARTY_LICENSES.md)。
