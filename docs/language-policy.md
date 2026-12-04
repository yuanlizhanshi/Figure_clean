# Documentation and comment language policy

English first · 简体中文见下方。

Project documentation is bilingual, with English presented first and Simplified
Chinese following it. README.md is the default English landing page and contains
a complete Chinese section. Each maintained Markdown guide includes both
languages; commands and paths are identical across translations.

Project-owned explanatory code comments and Python docstrings are English-only. Preserve machine directives such as shebangs, `noqa` and
`type: ignore` as executable/tooling syntax. Do not translate identifiers, API
names or literal data merely to satisfy this policy.

Legal license texts and upstream patches remain verbatim. Companion project
notices explain their purpose in both languages. Historical private archives
and externally installed third-party source trees are not maintained translation
targets. This documentation policy does not change website labels or runtime
error messages.

When changing behavior, update both language versions in the same commit. Verify
that documentation-only changes do not alter executable Python ASTs; run syntax,
formatting and documentation coverage checks as appropriate.

---

## 中文：文档与注释语言规范

项目文档采用中英双语，英文在前，简体中文在后。README.md 默认先展示英文，并包含完整中文章节。每份维护中的 Markdown 说明均包含两种语言，命令和路径在两种版本中保持一致。

项目自有的解释性代码注释和 Python docstring 仅使用英文。shebang、`noqa` 和 `type: ignore` 等机器指令属于执行或工具语法，保持原样；不为满足双语要求而翻译标识符、API 名称或字面数据。

法律许可证及上游补丁保持原文，项目随附说明以双语解释其用途。历史私有归档和外部安装的第三方源码不作为维护中的翻译对象。本规范不改变网站标签或运行时错误消息。

行为发生变化时，应在同一提交中更新两种语言。仅修改文档时应确认可执行 Python 语法树不变，并按需执行语法、格式和文档覆盖检查。
