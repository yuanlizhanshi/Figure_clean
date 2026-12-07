"""Read declared PDF widths and decode only explicit, supported encodings."""

import re

import pikepdf
from fontTools.agl import toUnicode

from .standard_fonts import (
    core_font,
    macroman_names,
    unicode_for_names,
    winansi_names,
)


def _encoding(font, core):
    """Resolve code -> glyph name for a simple font, including /Differences."""
    encoding = font.get("/Encoding")
    base, differences = None, {}
    if isinstance(encoding, pikepdf.Dictionary):
        declared = encoding.get("/BaseEncoding")
        base = str(declared) if declared is not None else None
        index = 0
        for value in encoding.get("/Differences", []):
            if isinstance(value, pikepdf.Name):
                differences[index] = str(value).lstrip("/")
                index += 1
            else:
                try:
                    index = int(value)
                except (TypeError, ValueError):
                    continue
    elif encoding is not None:
        base = str(encoding)
    if base == "/WinAnsiEncoding":
        names = dict(winansi_names())
    elif base == "/MacRomanEncoding":
        names = dict(macroman_names())
    else:
        # The font's built-in encoding is the AFM code table for core faces.
        names = dict(core.name_by_code)
    names.update(differences)
    return names


def _standard_widths(font):
    core = core_font(font.get("/BaseFont"))
    if core is None:
        return None
    table = {}
    for code, glyph in _encoding(font, core).items():
        table[code] = core.widths_by_name.get(glyph, core.default_width)
    return table, core.default_width, 1


def _standard_unicode(font):
    core = core_font(font.get("/BaseFont"))
    if core is None:
        return {}
    return unicode_for_names(_encoding(font, core))


def width_table(font):
    subtype = str(font.get("/Subtype"))
    if subtype == "/Type0":
        if str(font.get("/Encoding")) != "/Identity-H":
            return None
        descendants = font.get("/DescendantFonts")
        if descendants is None or len(descendants) == 0:
            return None
        descendant = descendants[0]
        table = {}
        values = list(descendant.get("/W", []) or [])
        i = 0
        while i < len(values):
            first = int(values[i])
            value = values[i + 1]
            i += 2
            if isinstance(value, pikepdf.Array):
                table.update({first + j: float(w) for j, w in enumerate(value)})
            else:
                last = int(value)
                width = float(values[i])
                i += 1
                table.update({j: width for j in range(first, last + 1)})
        try:
            default = float(descendant.get("/DW", 1000))
        except (TypeError, ValueError):
            default = 1000.0
        return table, default, 2
    widths = font.get("/Widths")
    if widths is not None:
        try:
            first = int(font.get("/FirstChar", 0) or 0)
            return {first + i: float(v) for i, v in enumerate(widths)}, None, 1
        except (TypeError, ValueError):
            return None
    # Base-14 and metric aliases may omit /Widths entirely; use bundled AFMs.
    return _standard_widths(font)


def _parse_tounicode(font):
    result = {}
    if "/ToUnicode" not in font:
        return result
    source = font.ToUnicode.read_bytes().decode("latin1")
    for block in re.findall(r"beginbfchar(.*?)endbfchar", source, re.S):
        for a, b in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            result[int(a, 16)] = bytes.fromhex(b).decode("utf-16-be", errors="replace")
    for block in re.findall(r"beginbfrange(.*?)endbfrange", source, re.S):
        for a, b, target in re.findall(
            r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(\[[^]]*\]|<[0-9A-Fa-f]+>)", block, re.S
        ):
            first, last = int(a, 16), int(b, 16)
            if last - first > 65536:
                continue
            if target.startswith("["):
                codes = re.findall(r"<([0-9A-Fa-f]+)>", target)
            else:
                base = target[1:-1]
                codes = [f"{int(base, 16) + i:0{len(base)}x}" for i in range(last - first + 1)]
            for i, code in enumerate(codes):
                result[first + i] = bytes.fromhex(code).decode("utf-16-be", errors="replace")
    return result


def unicode_map(font):
    result = _parse_tounicode(font)
    if result:
        return result
    # Type0 codes are two-byte CIDs; a synthetic simple-font encoding would be
    # wrong there, so only fall back for simple fonts.
    if str(font.get("/Subtype")) != "/Type0":
        result = _standard_unicode(font)
        if result:
            return result
        encoding = font.get("/Encoding")
        if str(encoding) == "/WinAnsiEncoding":
            for i in range(256):
                try:
                    result[i] = bytes([i]).decode("cp1252")
                except UnicodeDecodeError:
                    pass
        elif isinstance(encoding, pikepdf.Dictionary):
            base = encoding.get("/BaseEncoding")
            if str(base) == "/WinAnsiEncoding":
                result = unicode_map(pikepdf.Dictionary(Encoding=base))
            index = 0
            for value in encoding.get("/Differences", []):
                if isinstance(value, pikepdf.Name):
                    result[index] = toUnicode(str(value).lstrip("/"))
                    index += 1
                else:
                    try:
                        index = int(value)
                    except (TypeError, ValueError):
                        continue
    return result
