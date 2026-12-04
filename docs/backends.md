# Native AI backend setup

English first · 简体中文见下方。

The Python wheel includes the website, CLI and adapters, but external engines and
licensed fonts must be installed separately. `figureclean export-ai` never calls
Illustrator, COM or JSX.

## Pinned engines

| Engine | Source | Tested revision |
|---|---|---|
| Scientific Inkscape | https://github.com/burghoff/Scientific-Inkscape | `9abe53733c4de94bbabaea96b7fc1366ed147c8a` |
| PROOF | https://github.com/vurglepuddle/PROOF | `d822dc5dea265675a0fd5dec550e3e0dcd5988f0` |
| Inkscape importer | https://inkscape.org/ | 1.4.2, internal PDF importer, `--pdf-font-strategy=keep` |

Run `bash scripts/fetch_backends.sh` to obtain the pinned sources. Existing source
folders are never overwritten. For PROOF, apply the included native-text cache
patch before building. The patch generates the G/21 glyph cache from actual
shaping, not a saved Adobe template. `patches/proof/COPYING` retains the upstream
license. The Poppler compatibility patch is specifically for the tested Poppler
26 environment, and is separate from the required native-text fix.

## Configure

```bash
export FIGURECLEAN_INKSCAPE=/absolute/path/to/inkscape
export FIGURECLEAN_SI_PATH=/absolute/path/to/Scientific-Inkscape
export FIGURECLEAN_PROOF=/absolute/path/to/patched-proof-wrapper
export FIGURECLEAN_FONT_FILES=/fonts/regular.ttf:/fonts/italic.ttf
# Optional writable paths:
export FIGURECLEAN_ROOT=/path/to/workspace
export FIGURECLEAN_WORKDIR=/path/to/workspace/.figureclean-work
export FIGURECLEAN_LOG_DIR=/path/to/logs
figureclean web
```

`FIGURECLEAN_PROOF` is one executable (or wrapper script), not a shell command
string. It receives Inkscape-compatible CLI arguments, including
`--export-extension=org.inkscape.output.ai.native`. It must return a nonzero status
on failure and write the requested output file. The source and output are in a
unique temporary directory per page, deleted after processing.

The importer, adapter and writer must see the same installed font versions.
`FIGURECLEAN_FONT_FILES` uses the OS path separator (`:` on Linux). Fontconfig is
used to locate requested replacement families; an unrelated fallback is rejected.
No font files are distributed. Scientific Inkscape uses its vendored inkex and
requires Python dependencies such as lxml, NumPy, Pillow, cssselect and tinycss2.

## PROOF build

Use PROOF's own build prerequisites for the pinned revision. The qualified local
build used Ubuntu 26.04, CMake/Ninja, HarfBuzz 13.0.0 and PROOF's bundled CapyPDF
backend. `scripts/build_proof.sh SOURCE BUILD` applies the required patch and
configures the native backend. HarfBuzz >=13 and the upstream C++ dependencies
must already be available; this script is not an OS package installer.

On the existing development workstation, the default remains the isolated
`figureclean-proof-build` Docker container. It mounts the workspace at `/project`,
the build at `/work` and licensed Windows fonts at `/windows-fonts`. Its executable
is `/work/build/bin/inkscape`. In this mode `FIGURECLEAN_ROOT` must match the host
workspace mount and temporary files must remain under that root. On another
machine configure `FIGURECLEAN_PROOF` explicitly instead of relying on that local
container name. `scripts/activate_open_source.sh` preserves the original local
workstation configuration.

The backend intentionally fails for unsupported objects and incomplete text
matching; do not remove unsupported SVG attributes simply to force export.

---

## 中文：原生 AI 后端配置

Python wheel 包含网站、CLI 和适配器；外部引擎与合法字体需另行安装。`figureclean export-ai` 不会调用 Illustrator、COM 或 JSX。

### 固定版本

| 引擎 | 源码 | 已测试版本 |
|---|---|---|
| Scientific Inkscape | https://github.com/burghoff/Scientific-Inkscape | `9abe53733c4de94bbabaea96b7fc1366ed147c8a` |
| PROOF | https://github.com/vurglepuddle/PROOF | `d822dc5dea265675a0fd5dec550e3e0dcd5988f0` |
| Inkscape 导入器 | https://inkscape.org/ | 1.4.2；使用 internal PDF importer 和 `--pdf-font-strategy=keep` |

运行 `bash scripts/fetch_backends.sh` 获取固定版本源码。脚本不覆盖已有源码目录。构建 PROOF 前必须应用随项目提供的原生文字缓存补丁。补丁从实际 shaping 结果动态生成 G/21 字形缓存，不使用保存的 Adobe 模板。上游许可证保存在 `patches/proof/COPYING`。Poppler 兼容补丁仅适用于已测试的 Poppler 26 环境，与必需的原生文字修复补丁分开提供。

### 配置环境

```bash
export FIGURECLEAN_INKSCAPE=/absolute/path/to/inkscape
export FIGURECLEAN_SI_PATH=/absolute/path/to/Scientific-Inkscape
export FIGURECLEAN_PROOF=/absolute/path/to/patched-proof-wrapper
export FIGURECLEAN_FONT_FILES=/fonts/regular.ttf:/fonts/italic.ttf
# Optional writable paths
export FIGURECLEAN_ROOT=/path/to/workspace
export FIGURECLEAN_WORKDIR=/path/to/workspace/.figureclean-work
export FIGURECLEAN_LOG_DIR=/path/to/logs
figureclean web
```

`FIGURECLEAN_PROOF` 必须指向单个可执行文件或包装脚本，不是 shell 命令字符串。它接收兼容 Inkscape 的 CLI 参数，包括 `--export-extension=org.inkscape.output.ai.native`；失败时必须返回非零状态，成功时写入指定输出文件。每页使用独立临时目录，处理完成后删除。

导入器、适配器与 Writer 必须能访问相同版本的已安装字体。`FIGURECLEAN_FONT_FILES` 使用系统路径分隔符，Linux 为 `:`。Fontconfig 用于查找请求的替换字体族；不相关的回退字体会被拒绝。项目不分发字体。Scientific Inkscape 使用自带的 inkex，并依赖 lxml、NumPy、Pillow、cssselect 和 tinycss2 等 Python 包。

### 构建 PROOF

使用固定版本 PROOF 自身要求的构建依赖。已验证的本地构建环境包括 Ubuntu 26.04、CMake/Ninja、HarfBuzz 13.0.0 和 PROOF 自带的 CapyPDF 后端。`scripts/build_proof.sh SOURCE BUILD` 会应用必需补丁并配置原生后端。系统需预先安装 HarfBuzz >=13 和上游要求的 C++ 依赖；该脚本不负责安装操作系统软件包。

现有开发工作站默认使用隔离的 `figureclean-proof-build` Docker 容器，将工作区挂载到 `/project`，构建目录挂载到 `/work`，合法 Windows 字体挂载到 `/windows-fonts`。可执行文件为 `/work/build/bin/inkscape`。此模式下，`FIGURECLEAN_ROOT` 必须与宿主机工作区挂载匹配，临时文件必须位于该根目录内。在其他机器上应明确设置 `FIGURECLEAN_PROOF`，不要依赖此本机容器名称。`scripts/activate_open_source.sh` 保留原开发工作站的配置。

遇到不支持的对象或不完整的文字匹配时，后端会有意报错；不得通过删除不受支持的 SVG 属性来强行导出。
