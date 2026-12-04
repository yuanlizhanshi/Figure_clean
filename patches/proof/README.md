# PROOF patches

Upstream: https://github.com/vurglepuddle/PROOF
Revision: `d822dc5dea265675a0fd5dec550e3e0dcd5988f0`
License: GPL-2.0-or-later; see COPYING.

- `native-text-glyph-cache.patch`: required dynamic shaped glyph cache for native
  text compatibility. Modifies `ai-native-writer-text.cpp`; refuses unsupported
  clusters rather than fabricating glyph IDs. Developed against Illustrator
  30.0.0 using synthetic text controls, without production Adobe calls.
- `poppler26-build.patch`: separate compile compatibility changes for the tested
  Poppler 26 build. Apply only in the matching build environment.

These are modifications to PROOF, not an independently invented AI writer. The
Python wheel contains neither PROOF binaries nor donor/template editing objects.
