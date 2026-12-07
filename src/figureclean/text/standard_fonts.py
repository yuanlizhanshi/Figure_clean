"""Adobe Core-14 AFM metrics and synthetic Unicode for fonts without /Widths.

PDFs may legally omit widths for the 14 standard fonts. Without those widths
the geometry adapter cannot recover source glyph positions, so this module
parses the bundled Adobe AFM files and exposes code/name metrics for the
encodings PDF producers actually use.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from fontTools import agl

AFM_DIR = Path(__file__).with_name("afm")

CORE_FILE = {
    "Courier": "Courier.afm",
    "Courier-Bold": "Courier-Bold.afm",
    "Courier-Oblique": "Courier-Oblique.afm",
    "Courier-BoldOblique": "Courier-BoldOblique.afm",
    "Helvetica": "Helvetica.afm",
    "Helvetica-Bold": "Helvetica-Bold.afm",
    "Helvetica-Oblique": "Helvetica-Oblique.afm",
    "Helvetica-BoldOblique": "Helvetica-BoldOblique.afm",
    "Times-Roman": "Times-Roman.afm",
    "Times-Bold": "Times-Bold.afm",
    "Times-Italic": "Times-Italic.afm",
    "Times-BoldItalic": "Times-BoldItalic.afm",
    "Symbol": "Symbol.afm",
    "ZapfDingbats": "ZapfDingbats.afm",
}

# Producer-specific PostScript names that are metric aliases of the core faces.
# They are only consulted when a PDF declares no usable /Widths.
ALIASES = {
    "Arial": "Helvetica",
    "ArialMT": "Helvetica",
    "Arial-Bold": "Helvetica-Bold",
    "Arial-BoldMT": "Helvetica-Bold",
    "Arial-Italic": "Helvetica-Oblique",
    "Arial-ItalicMT": "Helvetica-Oblique",
    "Arial-BoldItalic": "Helvetica-BoldOblique",
    "Arial-BoldItalicMT": "Helvetica-BoldOblique",
    "ArialUnicodeMS": "Helvetica",
    "HelveticaNeue": "Helvetica",
    "HelveticaNeue-Bold": "Helvetica-Bold",
    "LiberationSans": "Helvetica",
    "LiberationSans-Regular": "Helvetica",
    "LiberationSans-Bold": "Helvetica-Bold",
    "LiberationSans-Italic": "Helvetica-Oblique",
    "LiberationSans-BoldItalic": "Helvetica-BoldOblique",
    "NimbusSans-Regular": "Helvetica",
    "NimbusSans": "Helvetica",
    "NimbusSans-Bold": "Helvetica-Bold",
    "NimbusSans-Italic": "Helvetica-Oblique",
    "NimbusSans-BoldItalic": "Helvetica-BoldOblique",
    "TimesNewRoman": "Times-Roman",
    "TimesNewRomanPS": "Times-Roman",
    "TimesNewRomanPSMT": "Times-Roman",
    "TimesNewRomanPS-BoldMT": "Times-Bold",
    "TimesNewRoman-Italic": "Times-Italic",
    "TimesNewRomanPS-ItalicMT": "Times-Italic",
    "TimesNewRomanPS-BoldItalicMT": "Times-BoldItalic",
    "LiberationSerif": "Times-Roman",
    "LiberationSerif-Regular": "Times-Roman",
    "LiberationSerif-Bold": "Times-Bold",
    "LiberationSerif-Italic": "Times-Italic",
    "LiberationSerif-BoldItalic": "Times-BoldItalic",
    "NimbusRoman-Regular": "Times-Roman",
    "NimbusRoman-Bold": "Times-Bold",
    "NimbusRoman-Italic": "Times-Italic",
    "NimbusRoman-BoldItalic": "Times-BoldItalic",
    "CourierNew": "Courier",
    "CourierNewPSMT": "Courier",
    "CourierNewPS-BoldMT": "Courier-Bold",
    "CourierNewPS-ItalicMT": "Courier-Oblique",
    "CourierNewPS-BoldItalicMT": "Courier-BoldOblique",
    "LiberationMono": "Courier",
    "LiberationMono-Regular": "Courier",
    "LiberationMono-Bold": "Courier-Bold",
    "LiberationMono-Italic": "Courier-Oblique",
    "LiberationMono-BoldItalic": "Courier-BoldOblique",
    "NimbusMonoPS-Regular": "Courier",
    "NimbusMonoPS-Bold": "Courier-Bold",
    "NimbusMonoPS-Italic": "Courier-Oblique",
    "NimbusMonoPS-BoldItalic": "Courier-BoldOblique",
    "StandardSymbolsPS": "Symbol",
    "StandardSymbols": "Symbol",
}

ENTRY = re.compile(r"^C\s+(-?\d+)\s*;\s*WX\s+([0-9.]+)\s*;\s*N\s+(\S+)\s*;")


@dataclass(frozen=True)
class CoreFont:
    name: str
    widths_by_code: dict
    widths_by_name: dict
    name_by_code: dict
    default_width: float


def normalize_basefont(basefont):
    name = str(basefont or "").lstrip("/").split("+")[-1].strip()
    return ALIASES.get(name, name)


def core_font(basefont):
    """Return parsed metrics for a core face, or None for other fonts."""
    name = normalize_basefont(basefont)
    filename = CORE_FILE.get(name)
    if filename is None:
        return None
    return _load_core(name, str(AFM_DIR / filename))


@lru_cache(maxsize=32)
def _load_core(name, filename):
    widths_by_code, widths_by_name, name_by_code = {}, {}, {}
    with open(filename, encoding="latin-1") as stream:
        for line in stream:
            match = ENTRY.match(line)
            if not match:
                continue
            code, width, glyph = int(match.group(1)), float(match.group(2)), match.group(3)
            widths_by_name[glyph] = width
            if code >= 0:
                widths_by_code[code] = width
                name_by_code[code] = glyph
    default = widths_by_name.get(".notdef")
    if default is None:
        default = 500.0
    return CoreFont(
        name=name,
        widths_by_code=widths_by_code,
        widths_by_name=widths_by_name,
        name_by_code=name_by_code,
        default_width=default,
    )


@lru_cache(maxsize=4)
def winansi_names():
    return _unicode_names("cp1252")


@lru_cache(maxsize=4)
def macroman_names():
    return _unicode_names("mac_roman")


def _unicode_names(codec):
    names = {}
    for code in range(256):
        try:
            character = bytes([code]).decode(codec)
        except UnicodeDecodeError:
            continue
        name = agl.UV2AGL.get(ord(character))
        if name:
            names[code] = name
    return names


def unicode_for_names(names):
    result = {}
    for code, name in names.items():
        try:
            text = agl.toUnicode(name)
        except Exception:
            continue
        if text:
            result[code] = text
    return result
