#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 2 ]]; then
    echo "Usage: bash scripts/build_proof.sh PROOF_SOURCE BUILD_DIRECTORY" >&2
    exit 2
fi
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
source_dir="$(realpath "$1")"
build_dir="$(realpath -m "$2")"
for fix in "$root/patches/proof/native-text-glyph-cache.patch" "$root/patches/proof/pdf-knockout-groups.patch" "$root/patches/proof/standalone-combining-mark.patch"; do
if git -C "$source_dir" apply --check "$fix"; then
    git -C "$source_dir" apply "$fix"
elif git -C "$source_dir" apply --reverse --check "$fix"; then
    echo "Native text patch already applied"
else
    echo "Source does not match the pinned PROOF patch" >&2
    exit 1
fi
done
cmake -S "$source_dir" -B "$build_dir" -G Ninja \
    -DCMAKE_BUILD_TYPE=Release -DWITH_INTERNAL_2GEOM=ON -DWITH_INTERNAL_CAPYPDF=ON \
    -DWITH_NLS=OFF -DWITH_IMAGE_MAGICK=OFF -DWITH_GRAPHICS_MAGICK=OFF \
    -DWITH_LIBCDR=OFF -DWITH_LIBVISIO=OFF -DWITH_LIBWPG=OFF \
    -DWITH_LIBSPELLING=OFF -DWITH_GSOURCEVIEW=OFF -DBUILD_TESTING=OFF
cmake --build "$build_dir" --parallel "${FIGURECLEAN_BUILD_JOBS:-4}"
