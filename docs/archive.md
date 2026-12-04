# Repository and local archive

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
