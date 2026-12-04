"""Read declared PDF widths and decode only explicit, supported encodings."""

import re
import pikepdf
from fontTools.agl import toUnicode


def width_table(font):
    if str(font.get("/Subtype")) == "/Type0":
        if str(font.get("/Encoding")) != "/Identity-H":
            return None
        descendant = font.DescendantFonts[0]
        table = {}
        values = list(descendant.get("/W", []))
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
        return table, float(descendant.get("/DW", 1000)), 2
    widths = font.get("/Widths")
    if widths is not None:
        first = int(font.get("/FirstChar", 0))
        return {first + i: float(v) for i, v in enumerate(widths)}, None, 1
    return None


def unicode_map(font):
    result = {}
    if "/ToUnicode" in font:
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
            if isinstance(value, int):
                index = value
            else:
                result[index] = toUnicode(str(value).lstrip("/"))
                index += 1
    return result
