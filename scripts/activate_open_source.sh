# Local workstation configuration. Source this before starting Composer.
export FIGURECLEAN_INKSCAPE="${FIGURECLEAN_INKSCAPE:-$HOME/.local/opt/figureclean/squashfs-root/AppRun}"
export FIGURECLEAN_SI_PATH="${FIGURECLEAN_SI_PATH:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../third_party/Scientific-Inkscape" && pwd)}"
export FONTCONFIG_FILE="${FONTCONFIG_FILE:-$HOME/.local/opt/figureclean/fonts.conf}"
