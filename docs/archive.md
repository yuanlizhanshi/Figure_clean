# Repository and local archive

English first · 简体中文见下方。

Production code lives in `src/figureclean/`, including the Streamlit website.
Historical workflows, NB4 experiments, native writer investigations, legacy UI,
experimental browser automation, old builds and outputs were preserved locally
under `archive/2026-12-04/`. The archive is excluded from Git and distributions.

Scientific test documents, native Adobe references, screenshots and rendered
research plots are not public fixtures. Optional tests may use local observation
artifacts when available and otherwise skip. Routine tests generate synthetic PDFs.
Some Windows-locked empty experiment directories may remain in the original
location; these are also excluded. Runtime Scientific Inkscape source remains in
`third_party/Scientific-Inkscape`; all third-party checkouts are ignored.

`patches/proof/` contains only the redistributable fixes needed by the active
writer, with upstream attribution and license. Never publish raw research
archives or licensed fonts to reproduce a bug; use a synthetic minimal example.

---

## 中文：代码仓库与本地归档

正式代码位于 `src/figureclean/`，包括 Streamlit 网站。历史工作流、NB4 实验、原生 Writer 研究、旧界面、实验性浏览器自动化、旧构建和输出均保留在本地 `archive/2026-12-04/`。归档目录不进入 Git 或发布包。

科研测试文档、原生 Adobe 参考文件、截图和渲染后的科研图不作为公开测试素材。可选测试在本地观测材料存在时使用它们，否则跳过；常规测试使用合成 PDF。受 Windows 锁定的空实验目录可能仍留在原位置，它们也不提交。运行所需的 Scientific Inkscape 源码保留于 `third_party/Scientific-Inkscape`，所有第三方源码检出目录均被忽略。

`patches/proof/` 仅包含当前 Writer 所需且可再分发的修复，并保留上游署名和许可证。复现问题时请使用最小合成示例，不要公开原始科研归档或受许可约束的字体。
