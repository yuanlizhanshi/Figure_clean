"""Consolidate compatible embedded TrueType subsets using fontTools.merge.

Only original glyphs and declared PDF widths are used. No system font lookup,
font substitution, outline conversion, or logical-text inference occurs here.
"""

import io

import pikepdf
from fontTools.merge import Merger
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables._c_m_a_p import CmapSubtable

from .font_metrics import unicode_map, width_table


def _instruction(name, *operands):
    return pikepdf.ContentStreamInstruction(list(operands), pikepdf.Operator(name))


def _prepare(font, descriptor, family):
    """Adapt a stripped PDF font program to the upstream merger's input model."""
    tt = TTFont(io.BytesIO(descriptor.FontFile2.read_bytes()))
    if any(k not in tt for k in ("glyf", "hmtx", "head", "hhea", "maxp")):
        raise ValueError("Only embedded TrueType glyf fonts are supported")
    metrics = width_table(font)
    if metrics is None:
        raise ValueError("Unsupported encoding or widths")
    widths, default, step = metrics
    unicode = unicode_map(font)
    if not unicode or any(len(value) != 1 or "\ufffd" in value for value in unicode.values()):
        raise ValueError("Incomplete Unicode mapping")
    codes = {}
    for code, value in unicode.items():
        if step == 2:
            mapping = font.DescendantFonts[0].get("/CIDToGIDMap", pikepdf.Name.Identity)
            if isinstance(mapping, pikepdf.Stream):
                raw = mapping.read_bytes()
                if code * 2 + 2 > len(raw):
                    raise ValueError("CID outside explicit GID map")
                gid = int.from_bytes(raw[code * 2 : code * 2 + 2], "big")
            elif str(mapping) == "/Identity":
                gid = code
            else:
                raise ValueError("Unsupported CIDToGIDMap")
        else:
            name = (tt.getBestCmap() or {}).get(ord(value))
            if name is None:
                raise ValueError("Cannot associate simple-font code with original glyph")
            gid = tt.getGlyphID(name)
        width = widths.get(code, default)
        if gid >= len(tt.getGlyphOrder()) or width is None:
            raise ValueError("Missing glyph or declared advance width")
        codes[code] = (gid, value, width)
    # PDF programs can legally omit these tables; fontTools.merge requires them.
    # Populate only semantic metadata from the source PDF, never fabricate glyphs.
    if "name" not in tt:
        tt["name"] = newTable("name")
        tt["name"].names = []
        for name_id in (1, 4, 6):
            tt["name"].setName(family, name_id, 3, 1, 0x409)
    if "cmap" not in tt:
        tt["cmap"] = newTable("cmap")
        tt["cmap"].tableVersion = 0
        table = CmapSubtable.newSubtable(12)
        table.platformID, table.platEncID, table.language = 3, 10, 0
        table.cmap = {ord(value): tt.getGlyphName(gid) for gid, value, _ in codes.values()}
        tt["cmap"].tables = [table]
    return tt, codes, step


def _cmap(unicodes):
    lines = [
        "/CIDInit /ProcSet findresource begin",
        "12 dict begin",
        "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /FCUnicode def",
        "/CMapType 2 def",
        "1 begincodespacerange",
        "<0000> <FFFF>",
        "endcodespacerange",
    ]
    items = list(unicodes.items())
    for start in range(0, len(items), 100):
        block = items[start : start + 100]
        lines += [f"{len(block)} beginbfchar"]
        lines += [f"<{cid:04x}> <{value.encode('utf-16-be').hex()}>" for cid, value in block]
        lines += ["endbfchar"]
    lines += ["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"]
    return "\n".join(lines).encode()


def unify_subsets(pdf, page):
    fonts = page.get("/Resources", {}).get("/Font", {})
    groups, details, skipped = {}, [], []
    instructions = list(pikepdf.parse_content_stream(page))
    if any(
        str(o.operator) in {"Tw", '"'} and float(o.operands[0]) != 0
        for o in instructions
        if hasattr(o, "operator")
    ):
        return {"modified": 0, "reason": "nonzero word spacing cannot be recoded safely"}
    for key, font in fonts.items():
        family = str(font.get("/BaseFont", "")).lstrip("/").split("+")[-1]
        descendant = font.DescendantFonts[0] if font.get("/Subtype") == "/Type0" else font
        descriptor = descendant.get("/FontDescriptor", {})
        if "/FontFile2" in descriptor and width_table(font) is not None:
            groups.setdefault(family, []).append((key, font, descriptor))
    replacements, remap = {}, {}
    for family, members in groups.items():
        if len(members) < 2:
            continue
        try:
            prepared = [_prepare(font, desc, family) for _, font, desc in members]
            tables = [p[0] for p in prepared]
            first = tables[0]
            if any(t["head"].unitsPerEm != first["head"].unitsPerEm for t in tables):
                raise ValueError("Different font units")
            for tag in ("fpgm", "prep", "cvt "):
                values = [(t.getTableData(tag) if tag in t else b"") for t in tables]
                if any(value != values[0] for value in values):
                    raise ValueError("Incompatible TrueType hint programs")
            counts = [len(t.getGlyphOrder()) for t in tables]
            if sum(counts) > 65535:
                raise ValueError("CID capacity exceeded")
            merged = Merger().merge(tables)
            # fontTools concatenates and uniquely renames source glyph orders.
            if len(merged.getGlyphOrder()) != sum(counts):
                raise ValueError("Unexpected upstream glyph-order mapping")
            widths, unicodes, member_maps = {}, {}, {}
            offset = 0
            for (key, _, _), (_, codes, step), count in zip(members, prepared, counts):
                member_maps[key] = ({code: offset + gid for code, (gid, _, _) in codes.items()}, step)
                for gid, value, width in codes.values():
                    target = offset + gid
                    if target in unicodes and (unicodes[target] != value or widths[target] != width):
                        raise ValueError("Aliased source GID with conflicting Unicode or width")
                    unicodes[target], widths[target] = value, width
                offset += count
            buffer = io.BytesIO()
            merged.save(buffer)
            descriptor = pikepdf.Dictionary(dict(members[0][2].items()))
            base = pikepdf.Name("/FCUNIF+" + family)
            descriptor.FontName = base
            descriptor.FontFile2 = pdf.make_stream(buffer.getvalue())
            descriptor.FontFile2.Length1 = len(buffer.getvalue())
            descendant = pdf.make_indirect(
                pikepdf.Dictionary(
                    Type=pikepdf.Name.Font,
                    Subtype=pikepdf.Name.CIDFontType2,
                    BaseFont=base,
                    CIDSystemInfo=pikepdf.Dictionary(Registry="Adobe", Ordering="Identity", Supplement=0),
                    FontDescriptor=pdf.make_indirect(descriptor),
                    CIDToGIDMap=pikepdf.Name.Identity,
                    W=pikepdf.Array(
                        [v for gid, w in sorted(widths.items()) for v in (gid, pikepdf.Array([w]))]
                    ),
                )
            )
            name = "/FCUnified" + str(len(replacements))
            while name in fonts or name in replacements:
                name += "x"
            replacements[name] = pdf.make_indirect(
                pikepdf.Dictionary(
                    Type=pikepdf.Name.Font,
                    Subtype=pikepdf.Name.Type0,
                    BaseFont=base,
                    Encoding=pikepdf.Name("/Identity-H"),
                    DescendantFonts=pikepdf.Array([descendant]),
                    ToUnicode=pdf.make_stream(_cmap(unicodes)),
                )
            )
            for key, (mapping, step) in member_maps.items():
                remap[key] = (name, mapping, step)
            details.append(
                {
                    "family": family,
                    "source_resources": [str(m[0]) for m in members],
                    "target_resource": name,
                    "original_outlines_and_hinting": True,
                    "implementation": "fontTools.merge.Merger",
                }
            )
        except (ValueError, KeyError, AssertionError, NotImplementedError) as error:
            skipped.append({"family": family, "reason": str(error)})
    if not remap:
        return {"modified": 0, "groups": details, "skipped": skipped}
    active, stack, output = None, [], []

    def recode(value):
        if not isinstance(value, pikepdf.String):
            return value
        _, mapping, step = remap[active]
        raw = bytes(value)
        if len(raw) % step:
            raise ValueError("Incomplete encoded character")
        return pikepdf.String(
            b"".join(
                mapping[int.from_bytes(raw[i : i + step], "big")].to_bytes(2, "big")
                for i in range(0, len(raw), step)
            )
        )

    try:
        for op in instructions:
            if not hasattr(op, "operator"):
                output.append(op)
                continue
            name, args = str(op.operator), list(op.operands)
            if name == "q":
                stack.append(active)
            elif name == "Q":
                active = stack.pop() if stack else None
            elif name == "Tf":
                active = str(args[0])
                if active in remap:
                    args[0] = pikepdf.Name(remap[active][0])
            elif name in ("Tj", "'", '"') and active in remap:
                args[-1] = recode(args[-1])
            elif name == "TJ" and active in remap:
                args[0] = pikepdf.Array([recode(v) for v in args[0]])
            output.append(pikepdf.ContentStreamInstruction(args, op.operator))
    except (ValueError, KeyError) as error:
        return {"modified": 0, "reason": str(error)}
    resources = pikepdf.Dictionary(dict(page.Resources.items()))
    replacement = pikepdf.Dictionary(dict(fonts.items()))
    for name, font in replacements.items():
        replacement[name] = font
    resources.Font = replacement
    page.Resources = resources
    page.Contents = pdf.make_stream(pikepdf.unparse_content_stream(output))
    return {"modified": len(details), "groups": details, "skipped": skipped}


def canonicalize_text_stream(page):
    """Drop duplicate Tf and concatenate adjacent shows; preserve all positioning."""
    output, stack, active = [], [], None
    removed, combined = 0, 0
    for item in pikepdf.parse_content_stream(page):
        if not hasattr(item, "operator"):
            output.append(item)
            continue
        name = str(item.operator)
        if name == "q":
            stack.append(active)
        elif name == "Q":
            active = stack.pop() if stack else None
        elif name == "Tf":
            current = tuple(map(str, item.operands))
            if current == active:
                removed += 1
                continue
            active = current
        if (
            name in ("Tj", "TJ")
            and output
            and hasattr(output[-1], "operator")
            and str(output[-1].operator) in ("Tj", "TJ")
        ):
            prior = output.pop()
            values = list(prior.operands[0]) if str(prior.operator) == "TJ" else [prior.operands[0]]
            values += list(item.operands[0]) if name == "TJ" else [item.operands[0]]
            output.append(_instruction("TJ", pikepdf.Array(values)))
            combined += 1
        else:
            output.append(item)
    return pikepdf.unparse_content_stream(output), {
        "redundant_font_selections": removed,
        "adjacent_shows_joined": combined,
    }
