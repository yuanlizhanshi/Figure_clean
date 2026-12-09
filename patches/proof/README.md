# PROOF patches

English first · 简体中文见下方。

Upstream: https://github.com/vurglepuddle/PROOF
Revision: `d822dc5dea265675a0fd5dec550e3e0dcd5988f0`
License: GPL-2.0-or-later; see COPYING.

- `native-text-glyph-cache.patch`: required dynamic shaped glyph cache for native
  text compatibility. Modifies `ai-native-writer-text.cpp`; refuses unsupported
  clusters rather than fabricating glyph IDs. Developed against Illustrator
  30.0.0 using synthetic text controls, without production Adobe calls.
- `poppler26-build.patch`: separate compile compatibility changes for the tested
  Poppler 26 build. Apply only in the matching build environment.
- `pdf-knockout-groups.patch`: preserves the existing `proof:knockout` native
  group attribute in the CapyPDF preview. Prevents transparent fill/stroke pairs
  from acquiring a darker overlap solely in the PDF representation. Synthetic
  tests inspect group properties and compare interior fill/stroke pixels.

- `standalone-combining-mark.patch`: shapes a standalone nonspacing/enclosing
  mark without a synthetic dotted circle, using HarfBuzz and the actual font.
  Applies to `Layout-TNG-Compute.cpp`; complex clusters retain the existing guards.

These are modifications to PROOF, not an independently invented AI writer. The
Python wheel contains neither PROOF binaries nor donor/template editing objects.

---

## 中文：PROOF 补丁

上游：https://github.com/vurglepuddle/PROOF

版本：`d822dc5dea265675a0fd5dec550e3e0dcd5988f0`

许可证：GPL-2.0-or-later，参见 COPYING。

- `native-text-glyph-cache.patch`：原生文字兼容性所需的动态 shaping 字形缓存补丁。修改 `ai-native-writer-text.cpp`，遇到不支持的字符簇时拒绝处理，不编造字形 ID。使用合成文字对照在 Illustrator 30.0.0 上开发验证，生产流程不调用 Adobe。
- `poppler26-build.patch`：为已测试的 Poppler 26 构建提供独立编译兼容修复，仅在匹配的构建环境应用。
- `pdf-knockout-groups.patch`：让 CapyPDF 预览保留已有的 `proof:knockout` 原生分组属性，避免透明填充与描边仅在 PDF 表示中产生额外的深色重叠。合成回归测试检查分组属性，并比较填充与描边内部像素。

- `standalone-combining-mark.patch`：使用实际字体及 HarfBuzz 对独立组合重音进行 shaping，
  不附加虚线圆圈。修改 `Layout-TNG-Compute.cpp`，复杂字符簇仍保留原有检查。

这些是对 PROOF 的修改，不是独立发明的 AI Writer。Python wheel 不包含 PROOF 二进制或来自参考文件、模板的编辑对象。补丁上下文和上游注释保持原文，避免破坏补丁应用；本说明提供中文解释。
