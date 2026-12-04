# Release validation — 0.2.0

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
