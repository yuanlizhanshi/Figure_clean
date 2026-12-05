# Composition validation — local review

English first · 简体中文见下方。

## Verified locally

- Automated suite: **96 passed, 2 skipped** (optional local artifacts/fonts).
- Ruff passed for package, website, tests and compatibility entry point.
- Wheel/source distribution built; composition modules are included. User PDFs,
  AI files, fonts and local research directories are excluded.
- Browser integration passed on the main local server (port 8501): all pages from
  multiple files, reorder, removal, live dialog draft, CLI export, native AI
  download, changed-column cache reuse, stale-result removal, damaged-upload error,
  and page reload. The original single-file browser smoke also passed.
- Three-page synthetic montage: one artboard, six native text records including
  three labels, 42 source characters matched, zero font changes, maximum glyph
  displacement **0.005391 pt** versus original coordinates plus the specified
  translation.
- Mixed-style/rotated-text plus blank-page fixture: seven native text records,
  32 source characters matched, zero font changes, maximum displacement
  **0.004410 pt**. Trimming retained the blank page with a warning.
- Separate synthetic superscript fixture: one logical `R = 0.084` object with
  italic R, one `p < 10−4` object with italic p and raised smaller `−4`, and one
  rotated object; five native records including labels. The ordinary PDF
  compatibility preview and prepared scene were inspected; this is not yet an
  Illustrator character-attribute assertion.
- PDF page rotation 90°: preserved visual size, maximum transformed glyph
  displacement **0.005388 pt**. The source file was not modified. Copied pages
  use [PyMuPDF's appearance-preserving rotation removal](https://pymupdf.readthedocs.io/en/latest/page.html#Page.remove_rotation)
  before existing text/geometry adaptation.

Full-page RGB mean absolute errors (0–255 units), against a vector reference
assembled from the original PDFs at expected positions:

| Synthetic fixture | 150 DPI | 300 DPI | 600 DPI |
|---|---:|---:|---:|
| Three-page montage | 0.02321 | 0.02211 | 0.02196 |
| Mixed styles + blank page | 0.03932 | 0.03485 | 0.03266 |

These measurements concern the AI file's PDF-compatible rendering. Native-record
counts and PDF glyph geometry do not prove Illustrator's reopened group structure.
The 600 DPI values cover the whole page, including text; no separate minimum
per-character local-render score is claimed.

## Remaining acceptance gate

An actual Illustrator reopen was attempted through the existing development-only
observer. It stopped **before opening a test file** because an existing user
document was unsaved. No user documents were closed, modified or restarted.
Actual Illustrator group hierarchy and per-character attributes remain pending
until the user saves those documents. This is not recorded as a passed native
interoperability test.

Two synthetic inputs also exposed existing backend limits: one encoded a visible
hyphen as a soft hyphen (writer rejected its hidden glyph), and a ReportLab
subscript arrangement produced SI membership that could not be matched reliably.
Both failed explicitly; neither was silently simplified or exported with missing
panels. No parser or native writer was replaced to make these tests pass.

Reproduction commands:

```bash
python -m pytest -q
python -m ruff check src tests app
FIGURECLEAN_TEST_URL=http://127.0.0.1:8501 python tests/browser_compose_ai.py
FIGURECLEAN_TEST_URL=http://127.0.0.1:8501 python tests/browser_native_ai.py
python -m build --no-isolation
```

External native engines and a licensed Arial font are required for browser tests.
Synthetic benchmark artifacts remain local in `.figureclean-work/compose-*`;
`outputs/composition-demo.ai` is the local review sample. Nothing was pushed.

---

## 中文：本地拼图验证

- 自动化测试 **96 项通过、2 项跳过**（可选本地材料或字体）。
- 包、网站、测试和兼容入口均通过 Ruff。
- wheel 与源码包构建成功，包含拼图模块，不含用户 PDF/AI、字体或本地研究目录。
- 主服务器 8501 上的浏览器流程通过：多文件全部页面加入、排序、移除、参数草图、
  CLI 导出、AI 下载、修改列数后复用缓存、旧结果隐藏、损坏上传提示及刷新页面。
  原单文件浏览器回归也通过。
- 三页合成拼图：单画板、6 个原生文字记录（含3个编号），42个源字符匹配，
  字体替换为0，相对原始位置加预期平移的最大字形位移为 **0.005391 pt**。
- 混合样式/旋转文字与空白页样本：7个原生文字记录，32个源字符匹配，
  字体替换为0，最大位移 **0.004410 pt**；空白页保留并提示。
- 独立上标样本恢复了斜体 R 的 `R = 0.084`、斜体 p 与真实小字号上标的 `p < 10−4`，
  以及一个旋转对象，含编号共5个原生记录。已检查场景及 PDF 兼容预览，
  尚不能当作 Illustrator 重开后的字符属性验收。
- 页面本身旋转90°的 PDF 保持显示尺寸，最大转换后字形位移 **0.005388 pt**，
  原文件不变；只在副本中使用 PyMuPDF 的保真旋转转换后进入现有适配流程。

上表给出150、300、600 DPI全页RGB平均绝对误差，参考图由原始PDF按预期位置以矢量方式组成。
这些数据验证的是 AI 内的 PDF 兼容渲染，不能代替 Illustrator 原生分组验收。
600 DPI包含全页文字区域，但未单独报告逐字符局部渲染的最低分数。

### 尚待完成的验收

已尝试开发用 Illustrator 观察器，但检测到已有用户文档未保存，
因此**在打开测试文件之前停止**。没有关闭、修改或重启用户文档。
真实 Illustrator 分组层级和逐字符属性仍需用户保存文档后继续验证；本项未标为通过。

两份合成输入触发现有后端限制：一份将可见短横线编码为软连字符，导致 Writer 拒绝隐藏字形；
另一份 ReportLab 下标布局无法从 SI 结果可靠匹配到源字符。两者均明确失败，
没有静默简化或导出缺图拼图，也没有为通过测试重写 parser 或 AI Writer。

复现命令见上方。浏览器测试需要外部后端和合法 Arial 字体。
合成实验材料保留在本地 `.figureclean-work/compose-*`，
`outputs/composition-demo.ai` 可供本地查看。尚未推送 GitHub。
