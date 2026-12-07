"""Discover installed font faces so original PDF fonts can be preserved.

The adapter never invents a Unicode mapping. Discovery only locates faces that
cover the characters already present in the PDF; every substitution remains
visible in the scene audit.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from fontTools import version as fonttools_version
from fontTools.ttLib import TTFont

from .standard_fonts import normalize_basefont

# Candidate PostScript names tried in order for common PDF names. Exact matches
# are always attempted first; coverage is checked per character by the catalog.
ALIAS_CANDIDATES = {
    "Helvetica": ["ArialMT", "NimbusSans-Regular", "LiberationSans"],
    "Helvetica-Bold": ["Arial-BoldMT", "NimbusSans-Bold", "LiberationSans-Bold"],
    "Helvetica-Oblique": ["Arial-ItalicMT", "NimbusSans-Italic", "LiberationSans-Italic"],
    "Helvetica-Italic": ["Arial-ItalicMT", "NimbusSans-Italic", "LiberationSans-Italic"],
    "Helvetica-BoldOblique": ["Arial-BoldItalicMT", "NimbusSans-BoldItalic"],
    "Helvetica-BoldItalic": ["Arial-BoldItalicMT", "NimbusSans-BoldItalic"],
    "Arial": ["ArialMT", "NimbusSans-Regular"],
    "Arial-Bold": ["Arial-BoldMT", "NimbusSans-Bold"],
    "Arial-Italic": ["Arial-ItalicMT", "NimbusSans-Italic"],
    "Arial-BoldItalic": ["Arial-BoldItalicMT", "NimbusSans-BoldItalic"],
    "LiberationSans": ["ArialMT", "NimbusSans-Regular"],
    "LiberationSans-Regular": ["ArialMT", "NimbusSans-Regular"],
    "LiberationSans-Bold": ["Arial-BoldMT", "NimbusSans-Bold"],
    "LiberationSans-Italic": ["Arial-ItalicMT", "NimbusSans-Italic"],
    "LiberationSans-BoldItalic": ["Arial-BoldItalicMT", "NimbusSans-BoldItalic"],
    "NimbusSans": ["NimbusSans-Regular"],
    "NimbusSans-Regular": ["NimbusSans-Regular", "ArialMT"],
    "NimbusSans-Bold": ["NimbusSans-Bold", "Arial-BoldMT"],
    "NimbusSans-Italic": ["NimbusSans-Italic", "Arial-ItalicMT"],
    "NimbusSans-BoldItalic": ["NimbusSans-BoldItalic", "Arial-BoldItalicMT"],
    "Times-Roman": ["TimesNewRomanPSMT", "NimbusRoman-Regular", "LiberationSerif"],
    "Times-Bold": ["TimesNewRomanPS-BoldMT", "NimbusRoman-Bold"],
    "Times-Italic": ["TimesNewRomanPS-ItalicMT", "NimbusRoman-Italic"],
    "Times-BoldItalic": ["TimesNewRomanPS-BoldItalicMT", "NimbusRoman-BoldItalic"],
    "TimesNewRoman": ["TimesNewRomanPSMT", "NimbusRoman-Regular"],
    "TimesNewRomanPSMT": ["TimesNewRomanPSMT", "NimbusRoman-Regular"],
    "Courier": ["CourierNewPSMT", "NimbusMonoPS-Regular"],
    "Courier-Bold": ["CourierNewPS-BoldMT", "NimbusMonoPS-Bold"],
    "Courier-Oblique": ["CourierNewPS-ItalicMT", "NimbusMonoPS-Italic"],
    "Courier-BoldOblique": ["CourierNewPS-BoldItalicMT", "NimbusMonoPS-BoldItalic"],
    "CourierNew": ["CourierNewPSMT", "NimbusMonoPS-Regular"],
    "Symbol": ["SymbolMT", "StandardSymbolsPS", "DejaVuSans"],
    "StandardSymbolsPS": ["StandardSymbolsPS", "SymbolMT", "DejaVuSans"],
    "ZapfDingbats": ["D050000L", "DejaVuSans"],
    "DejaVuSans": ["DejaVuSans"],
    "DejaVuSans-Bold": ["DejaVuSans-Bold"],
    "DejaVuSans-Oblique": ["DejaVuSans-Oblique"],
    "DejaVuSans-BoldOblique": ["DejaVuSans-BoldOblique"],
    "KozGoPr6N-Regular": ["DejaVuSans", "ArialMT", "NimbusSans-Regular"],
}
GENERIC_FALLBACKS = ("DejaVuSans", "ArialMT", "NimbusSans-Regular")

SYSTEM_DIRS = (
    Path.home() / ".fonts",
    Path.home() / ".local/share/fonts",
    Path("/usr/share/fonts"),
    Path("/usr/local/share/fonts"),
    Path("/mnt/c/Windows/Fonts"),
)


def pdf_font_names(data):
    """PostScript names referenced by a single-page PDF, without parsing glyphs."""
    import pymupdf

    names = set()
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            for page in doc:
                for font in page.get_fonts(full=True):
                    base = str(font[3] or "").lstrip("/").split("+")[-1].strip()
                    if base:
                        names.add(base)
    except Exception:
        return names
    return names


def _font_postscript(path):
    try:
        with TTFont(str(path), lazy=True) as font:
            return font["name"].getDebugName(6)
    except Exception:
        return None


class FontIndex:
    """PostScript name -> installed file, cached by fontTools version."""

    CACHE_VERSION = 1

    def __init__(self, explicit=(), env=None, cache_dir=None):
        self.env = dict(env or os.environ)
        self.explicit = [Path(path) for path in explicit if Path(path).is_file()]
        self._paths = None
        root = Path(
            cache_dir
            or Path(self.env.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "figureclean"
        )
        self.cache = root / "font-index-v1.json"

    def _explicit_paths(self):
        result = {}
        for path in self.explicit:
            name = _font_postscript(path)
            if name:
                result.setdefault(name, str(path))
        return result

    def _system_paths(self):
        if self.cache.exists():
            try:
                cached = json.loads(self.cache.read_text())
                if (
                    cached.get("version") == self.CACHE_VERSION
                    and cached.get("fonttools") == fonttools_version
                    and time.time() - float(cached.get("built_at", 0)) < 24 * 3600
                ):
                    return cached.get("paths") or {}
            except (OSError, ValueError, TypeError):
                pass
        paths = self._fc_list() or self._scan()
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": self.CACHE_VERSION,
            "fonttools": fonttools_version,
            "built_at": time.time(),
            "paths": paths,
        }
        descriptor, temporary = tempfile.mkstemp(prefix="font-index-", dir=self.cache.parent)
        try:
            with os.fdopen(descriptor, "w") as stream:
                json.dump(payload, stream)
            os.replace(temporary, self.cache)
        except OSError:
            Path(temporary).unlink(missing_ok=True)
        return paths

    def _fc_list(self):
        executable = shutil.which("fc-list", path=self.env.get("PATH"))
        if not executable:
            return {}
        try:
            result = subprocess.run(
                [executable, "-f", "%{postscriptname}\t%{file}\n"],
                capture_output=True,
                text=True,
                env=self.env,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            return {}
        if result.returncode:
            return {}
        paths = {}
        for row in result.stdout.splitlines():
            name, separator, filename = row.partition("\t")
            if not separator or not name:
                continue
            if not filename.lower().endswith((".ttf", ".otf")):
                continue
            if not Path(filename).is_file():
                continue
            paths.setdefault(name.split(",")[0], filename)
        return paths

    def _scan(self):
        paths = {}
        for directory in SYSTEM_DIRS:
            if not directory.is_dir():
                continue
            for path in sorted(directory.rglob("*")):
                if path.suffix.lower() not in {".ttf", ".otf"}:
                    continue
                name = _font_postscript(path)
                if name:
                    paths.setdefault(name, str(path))
        return paths

    @property
    def paths(self):
        if self._paths is None:
            paths = self._system_paths()
            paths.update(self._explicit_paths())
            self._paths = paths
        return self._paths

    def candidates(self, name):
        normalized = normalize_basefont(name)
        keys = [normalized]
        keys.extend(ALIAS_CANDIDATES.get(normalized, ()))
        keys.extend(ALIAS_CANDIDATES.get(name, ()))
        keys.extend(GENERIC_FALLBACKS)
        result = []
        for key in keys:
            path = self.paths.get(key)
            if path and path not in result:
                result.append(path)
        if not result:
            executable = shutil.which("fc-match", path=self.env.get("PATH"))
            if executable:
                try:
                    matched = subprocess.run(
                        [executable, "-f", "%{file}", normalized],
                        capture_output=True,
                        text=True,
                        env=self.env,
                        timeout=15,
                    )
                except (OSError, subprocess.SubprocessError):
                    matched = None
                if matched is not None and matched.returncode == 0:
                    path = matched.stdout.strip()
                    if Path(path).is_file():
                        result.append(path)
        return result

    def paths_for(self, names):
        result = []
        for name in names:
            for path in self.candidates(name):
                if path not in result:
                    result.append(path)
        return result
