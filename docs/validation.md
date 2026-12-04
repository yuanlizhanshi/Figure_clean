# Release validation — 0.2.0

English first · 简体中文见下方。

Validated during repository preparation on Linux/WSL:

- Full local suite: 80 passed, 2 skipped (optional environment requirements).
- Ruff: source, website, tests and examples passed.
- Built wheel and source distribution with `python -m build --no-isolation`.
- Inspected wheel: packaged web entry point, UI and launcher present; no PDF/AI,
  licensed fonts or research images.
- Inspected source distribution: required PROOF patch present; no local archive
  or third-party source checkouts.
- Installed wheel into a separate location and launched `figureclean web` from
  outside the repository, using explicitly configured existing external engines.
- Browser smoke used an independently generated one-line PDF: automatic options
  dialog, conversion through the installed CLI, AI download and one native text
  record verified. No preview-PDF download or DPI selector remained.

This release check did not invoke Illustrator. Native record validation is not a
substitute for actual Illustrator interoperability tests; prior research evidence
remains in the private local archive. CI uses synthetic fixtures and skips tests
whose optional local artifacts/fonts are unavailable.

---

## 中文：0.2.0 发布验证

整理代码仓库期间，在 Linux/WSL 上完成以下验证：

- 完整本地测试：80 项通过，2 项因可选环境要求而跳过。
- Ruff：源码、网站、测试与示例检查通过。
- 使用 `python -m build --no-isolation` 构建 wheel 和源码分发包。
- 检查 wheel：包含网站入口、界面和启动器，不含 PDF/AI、受许可字体或科研图像。
- 检查源码包：包含必需的 PROOF 补丁，不含本地归档或第三方源码检出目录。
- 将 wheel 安装到独立位置，在仓库外启动 `figureclean web`，明确配置现有外部引擎。
- 浏览器冒烟测试使用独立生成的单行文字 PDF：验证自动参数弹窗、调用已安装 CLI、AI 下载及一个原生文字记录；界面已无预览 PDF 下载或 DPI 选择器。

本次发布检查没有调用 Illustrator。原生记录验证不能代替实际 Illustrator 互操作测试；此前研究证据保留在私有本地归档中。CI 使用合成测试素材，并跳过依赖不可用本地材料或字体的测试。
