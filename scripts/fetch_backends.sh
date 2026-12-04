#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
mkdir -p "$root/third_party"
fetch() {
    local name="$1" url="$2" revision="$3"
    if [[ -e "$root/third_party/$name" ]]; then
        echo "Keeping existing $name; verify revision manually: $revision"
        return
    fi
    git clone --filter=blob:none "$url" "$root/third_party/$name"
    git -C "$root/third_party/$name" checkout --detach "$revision"
}
fetch Scientific-Inkscape https://github.com/burghoff/Scientific-Inkscape.git 9abe53733c4de94bbabaea96b7fc1366ed147c8a
fetch PROOF https://github.com/vurglepuddle/PROOF.git d822dc5dea265675a0fd5dec550e3e0dcd5988f0
