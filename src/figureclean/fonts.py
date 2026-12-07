"""Explicit font resolution policy; Arial is not assumed metric-compatible."""

from dataclasses import dataclass
import math
import subprocess
from fontTools.ttLib import TTFont


def audited_font_metadata(font, path, data, cache_root=None):
    """Cache parsed metadata by actual bytes and the fontTools version."""
    import hashlib
    import json
    import os
    from pathlib import Path
    from fontTools import version

    digest = hashlib.sha256(data).hexdigest()
    cached = None
    if cache_root is not None:
        from .cache import valid, seal
        from .compose import atomic_bytes

        key = hashlib.sha256(f"font-audit-v1:{version}:{digest}".encode()).hexdigest()
        folder = Path(cache_root) / key
        folder.mkdir(parents=True, exist_ok=True)
        os.utime(folder, None)
        cached = folder / "font-audit.json"
        manifest = folder / "manifest.json"
        if valid(manifest, [cached]):
            result = json.loads(cached.read_text())
            result["path"] = str(path)
            return result
    result = dict(
        postscript=font["name"].getDebugName(6),
        path=str(path),
        sha256=digest,
        version=font["name"].getDebugName(5),
        upem=font["head"].unitsPerEm,
        glyphs=font["maxp"].numGlyphs,
        coverage=sorted(font.getBestCmap() or {}),
        embedding_flags=font["OS/2"].fsType if "OS/2" in font else None,
        license=font["name"].getDebugName(13),
        license_url=font["name"].getDebugName(14),
    )
    if cached is not None:
        atomic_bytes(cached, json.dumps(result).encode())
        seal(manifest, [cached])
    return result


@dataclass(frozen=True)
class FontResolutionConfig:
    strategy: str = "character_level_fallback"
    family: str = "Arial"
    maximum_advance_difference_em: float = 0.001

    def __post_init__(self):
        if self.strategy not in {
            "strict_original",
            "metric_compatible_substitution",
            "user_selected_font",
            "character_level_fallback",
        }:
            raise ValueError("Unknown font resolution strategy")
        if self.strategy != "strict_original" and not self.family.strip():
            raise ValueError("Font substitution requires an explicit family")
        if not math.isfinite(self.maximum_advance_difference_em) or self.maximum_advance_difference_em < 0:
            raise ValueError("Font metric tolerance must be finite and nonnegative")


def installed_faces(postscript_names, env=None):
    """Query Fontconfig's index, opening only exact PostScript candidates."""
    needed = set(postscript_names)
    found = []
    if not needed:
        return found
    rows = subprocess.run(
        ["fc-list", "-f", "%{postscriptname}\t%{file}\n"],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=True,
    ).stdout.splitlines()
    for row in rows:
        names, separator, filename = row.partition("\t")
        if not separator or not needed.intersection(names.split(",")):
            continue
        if not filename.lower().endswith((".ttf", ".otf")):
            continue
        try:
            with TTFont(filename, lazy=True) as font:
                actual = font["name"].getDebugName(6)
        except (OSError, KeyError):
            continue
        if actual in needed:
            found.append(filename)
            needed.remove(actual)
        if not needed:
            break
    return found
