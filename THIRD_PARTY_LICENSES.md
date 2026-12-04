# Third-party dependencies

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
