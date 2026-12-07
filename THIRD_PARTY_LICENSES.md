# Third-party dependencies

English first · 简体中文见下方。

FigureClean is distributed under AGPL-3.0-or-later. Third-party packages retain their respective licenses; the installed distribution metadata and license files are authoritative.

| Package | Purpose | Upstream license family |
|---|---|---|
| PyMuPDF / MuPDF | PDF extraction, rendering, initial SVG | AGPL-3.0 / commercial dual licensing |
| pikepdf / qpdf | PDF content stream editing | MPL-2.0 / Apache-2.0 (qpdf) |
| fontTools | Embedded font inspection | MIT |
| lxml | Secure XML DOM | BSD-3-Clause (libxml2/libxslt retain separate licenses) |
| NumPy | Pixel arrays | BSD-3-Clause |
| Pillow | Raster previews | MIT-CMU / HPND family; see distribution |
| scikit-image | SSIM | BSD-3-Clause |
| Streamlit | Local UI | Apache-2.0 |
| pandas | Object tables | BSD-3-Clause |
| pytest | Tests | MIT |
| Matplotlib | Benchmark fixtures | Matplotlib / PSF-based license |
| Playwright | Local Chromium SVG validation | Apache-2.0 |
| Chromium | SVG rendering | BSD and bundled third-party licenses |
| Ruff | Development formatting/lint | MIT |

These summaries do not replace full license texts. Bundled wheels may include additional native libraries and notices. Chromium is installed separately. The project does not bundle fonts or Adobe software. See `docs/backends.md` for the tested external engine configuration.

## Native AI engines

| Project | Revision | License | Integration |
|---|---|---|---|
| Scientific Inkscape | 9abe53733c4de94bbabaea96b7fc1366ed147c8a | GPL-2.0-or-later | External Flattener/text parser API, source installed separately |
| PROOF | d822dc5dea265675a0fd5dec550e3e0dcd5988f0 | GPL-2.0-or-later | External native AI writer; GPL patches and COPYING in patches/proof |
| python-zstandard | Installed package version | BSD-3-Clause | Read generated native record compression for validation |

Fontconfig, Inkscape and PROOF system libraries retain their own notices. No
Microsoft/Adobe font or proprietary software is bundled. Historical environment
snapshots are local archive material and are not part of the public distribution.

---

## 中文：第三方依赖声明

FigureClean 按 AGPL-3.0-or-later 分发。第三方软件保留各自的许可证，以已安装分发包的元数据和许可证文件为准。

| 软件包 | 用途 | 上游许可证类别 |
|---|---|---|
| PyMuPDF / MuPDF | PDF 提取、渲染及初始 SVG | AGPL-3.0 / 商业双重许可 |
| pikepdf / qpdf | PDF 内容流编辑 | MPL-2.0 / Apache-2.0（qpdf） |
| fontTools | 嵌入字体检查 | MIT |
| lxml | 安全 XML DOM | BSD-3-Clause；libxml2/libxslt 保留各自许可证 |
| NumPy | 像素数组 | BSD-3-Clause |
| Pillow | 栅格预览 | MIT-CMU / HPND 类别，以分发包为准 |
| scikit-image | SSIM | BSD-3-Clause |
| Streamlit | 本地界面 | Apache-2.0 |
| pandas | 对象表格 | BSD-3-Clause |
| pytest | 测试 | MIT |
| Matplotlib | 基准测试素材 | Matplotlib / 基于 PSF 的许可证 |
| Playwright | 本地 Chromium SVG 验证 | Apache-2.0 |
| Chromium | SVG 渲染 | BSD 及所捆绑第三方许可证 |
| Ruff | 开发格式化与静态检查 | MIT |

上述摘要不替代完整许可证文本。依赖 wheel 可能包含其他原生库及声明。Chromium 需单独安装。项目不捆绑字体或 Adobe 软件；已测试的外部引擎配置见 `docs/backends.md`。

### 原生 AI 引擎

| 项目 | 版本 | 许可证 | 集成方式 |
|---|---|---|---|
| Scientific Inkscape | `9abe53733c4de94bbabaea96b7fc1366ed147c8a` | GPL-2.0-or-later | 外部 Flattener/文字解析 API，源码单独安装 |
| PROOF | `d822dc5dea265675a0fd5dec550e3e0dcd5988f0` | GPL-2.0-or-later | 外部原生 AI Writer；GPL 补丁及 COPYING 位于 patches/proof |
| python-zstandard | 已安装软件包版本 | BSD-3-Clause | 解压生成的原生记录以进行验证 |

Fontconfig、Inkscape 及 PROOF 的系统库保留其各自声明。项目不捆绑 Microsoft/Adobe 字体程序或专有软件；仅随包分发 Adobe Core-14 AFM 度量文件，许可见下。历史环境快照是本地归档材料，不属于公开分发内容。

### Adobe Core-14 AFM metrics

`src/figureclean/text/afm/*.afm` and `README.txt` are the font metrics for the
14 PostScript core fonts, downloaded from Adobe and redistributed under the
terms in `README.txt`: they may be used, copied and distributed for any purpose
without charge provided copyright notices and that readme are retained, and
modifications are noted. The files are unmodified. They are metrics only, not
font programs, and do not embed or redistribute any font software.

`src/figureclean/text/afm/*.afm` 为 Adobe Core-14 PostScript 字体度量文件，按
`README.txt` 中的许可随包分发：允许免费使用、复制与分发，但须保留版权声明与 readme，
并注明修改。本项目未修改这些文件；它们只是度量数据，不包含字体程序。

## Fabric.js — Composer browser canvas

Fabric.js **7.4.0**, MIT, upstream commit `ce64f450bad811750cb5a75aa749fc1502c644be`.
The unmodified npm browser bundle is distributed at
`src/figureclean/web/composer_static/vendor/fabric.min.js`, with its MIT license
in `vendor/FABRIC-LICENSE`. Used for panel selection, transforms, multiselection,
zoom and browser previews; never used to rasterize the native AI export.
Source: https://github.com/fabricjs/fabric.js

Fabric.js **7.4.0**，MIT 许可证，上游提交同上。发行包内包含未经修改的浏览器构建及 MIT 许可证。
用于 panel 选择、变换、多选、缩放和预览，不用于原生 AI 的栅格化导出。
