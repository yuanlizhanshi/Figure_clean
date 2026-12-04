# Native AI backend setup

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
