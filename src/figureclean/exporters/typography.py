"""Rewrite editable PDF text using embedded/system fonts, entirely in process."""

import io
import re
from collections import Counter
from pathlib import Path

import pikepdf
import pymupdf
from fontTools.ttLib import TTFont

from .text_layout import (
    clamp_size,
    expected_sizes,
    inline_runs,
    scientific_runs,
    script_relations,
)


_FONT_CACHE = None


def local_fonts():
    global _FONT_CACHE
    if _FONT_CACHE is None:
        import os

        roots = [
            Path("/usr/share/fonts"),
            Path("/usr/local/share/fonts"),
            Path.home() / ".local/share/fonts",
            Path(os.environ.get("WINDIR", "/mnt/c/Windows")) / "Fonts",
        ]
        found = []
        for root in roots:
            if not root.exists():
                continue
            for path in root.rglob("*"):
                if path.suffix.lower() not in {".ttf", ".otf"}:
                    continue
                try:
                    with TTFont(path, lazy=True) as font:
                        names = font["name"]
                        family = names.getDebugName(16) or names.getDebugName(1) or ""
                        style = names.getDebugName(17) or names.getDebugName(2) or ""
                        ps = names.getDebugName(6) or ""
                    found.append((family, style, ps, path))
                except Exception:
                    continue
        _FONT_CACHE = found
    return _FONT_CACHE


def resolve_font(name, source, embedded):
    requested = name or source
    normalized = requested.lower().replace(" ", "").replace("-", "")
    fonts = local_fonts()
    italic = bool(re.search("italic|oblique", source, re.I))
    bold = "bold" in source.lower()
    # Family requests retain styles; PostScript names specify an exact face.
    family = [f for f in fonts if f[0].lower().replace(" ", "").replace("-", "") == normalized]
    matched = [
        f
        for f in family
        if bool(re.search("italic|oblique", f[1], re.I)) == italic and ("bold" in f[1].lower()) == bold
    ]
    exact = [f for f in fonts if f[2].lower().replace(" ", "").replace("-", "") == normalized]
    if matched or exact or family:
        path = (matched or exact or family)[0][3]
        return pymupdf.Font(fontfile=str(path))
    if not name and source in embedded:
        return pymupdf.Font(fontbuffer=embedded[source])
    builtin = {
        "Helvetica": "helv",
        "Helvetica-Oblique": "heit",
        "Helvetica-Bold": "hebo",
        "Times-Roman": "tiro",
        "Times-Italic": "tiit",
        "Courier": "cour",
        "Arial": "helv",
    }
    if requested in builtin and not name:
        return pymupdf.Font(builtin[requested])
    raise ValueError(
        f"Font {requested!r} is not available. Install its font file or choose an installed family."
    )


def _key(span, height):
    return (
        tuple([span["chars"][0][2][0], height - span["chars"][0][2][1]]),
        "".join(chr(c[0]) for c in span["chars"]),
    )


def layout_groups(data, config):
    """Return semantic groups in unrotated page coordinates, preserving glyph positions."""
    targets = scientific_runs(data)
    relations = script_relations(data, targets)
    lines = inline_runs(data, relations) if config.merge_text else []
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        page = doc[0]
        spans = page.get_texttrace()
        height = page.rect.height
        by_key = {_key(s, height): s for s in spans if s["chars"]}
        used, groups = set(), []

        def glyphs(span, anchor, base_size, scale=None):
            scale = (
                clamp_size(base_size, config.min_font_size, config.max_font_size) / base_size
                if scale is None
                else scale
            )
            x0, y0 = anchor
            return [
                dict(
                    text=chr(c[0]),
                    x=x0 + (c[2][0] - x0) * scale,
                    y=y0 + (c[2][1] - y0) * scale,
                    size=span["size"] * scale,
                    font=span["font"],
                    color=span["color"],
                    opacity=span["opacity"],
                    direction=span["dir"],
                )
                for c in span["chars"]
            ]

        if config.merge_text:
            for run in targets:
                key = (tuple(run["base"]), "10")
                base = by_key[key]
                anchor = base["chars"][0][2]
                chars = glyphs(base, anchor, run["size"])
                used.add(key)
                for part in run["parts"]:
                    key = (tuple(part["anchor"]), part["text"])
                    chars += glyphs(by_key[key], anchor, run["size"])
                    used.add(key)
                groups.append(dict(kind="scientific", chars=chars))
            for line in lines:
                x0, y0 = line["anchor"][0], height - line["anchor"][1]
                members = [
                    s
                    for k, s in by_key.items()
                    if k not in used
                    and abs(s["chars"][0][2][1] - y0) < 0.01
                    and x0 - 0.001 <= s["chars"][0][2][0] < line["end"] - 0.001
                ]
                members.sort(key=lambda s: s["chars"][0][2][0])
                if "".join(chr(c[0]) for s in members for c in s["chars"]) != line["text"]:
                    continue
                chars = [c for s in members for c in glyphs(s, (x0, y0), s["size"])]
                groups.append(dict(kind="continuous", chars=chars))
                used.update(_key(s, height) for s in members)
        rels = {(tuple(r["anchor"]), r["text"]): r for r in relations}
        for key, span in by_key.items():
            if key in used:
                continue
            if key in rels:
                rel = rels[key]
                chars = glyphs(span, (rel["base"][0], height - rel["base"][1]), rel["base_size"])
            else:
                chars = glyphs(span, span["chars"][0][2], span["size"])
            groups.append(dict(kind="text", chars=chars))
        return groups, relations


def _strip_text(doc, stream, resources, ancestry=()):
    """Clone Forms per page so shared resources on untouched pages are not modified."""
    ins = []
    for item in pikepdf.parse_content_stream(stream):
        op = str(item.operator) if hasattr(item, "operator") else ""
        if op in {"Tj", "TJ"}:
            continue
        if op == "'":
            ins.append(pikepdf.ContentStreamInstruction([], pikepdf.Operator("T*")))
        elif op == '"':
            for value, operator in [(item.operands[0], "Tw"), (item.operands[1], "Tc")]:
                ins.append(pikepdf.ContentStreamInstruction([value], pikepdf.Operator(operator)))
            ins.append(pikepdf.ContentStreamInstruction([], pikepdf.Operator("T*")))
        else:
            ins.append(item)
    copied = pikepdf.Dictionary({k: v for k, v in resources.items()})
    xobjects = pikepdf.Dictionary({k: v for k, v in resources.get("/XObject", {}).items()})
    for name, obj in list(xobjects.items()):
        if obj.get("/Subtype") != "/Form":
            continue
        if obj.objgen in ancestry:
            raise ValueError("Cyclic Form resources cannot be rewritten safely")
        new_stream, new_resources = _strip_text(
            doc, obj, obj.get("/Resources", resources), ancestry + (obj.objgen,)
        )
        clone = doc.make_stream(new_stream)
        for k, v in obj.items():
            if k not in {"/Length", "/Filter", "/DecodeParms", "/Resources"}:
                clone[k] = v
        clone.Resources = new_resources
        xobjects[name] = clone
    if xobjects:
        copied.XObject = xobjects
    return pikepdf.unparse_content_stream(ins), copied


def _text_runs(chars, fonts, names, x0, y0, dx, dy):
    """Emit one show operation per style run, not per glyph.

    Keep positioning corrections inside TJ arrays. Coalesce adjacent glyphs
    into strings so importers see complete words, including their spaces.
    """
    output, parts, encoded = [], [], []
    active = None
    cursor = 0

    def flush_string():
        if encoded:
            parts.append("<" + "".join(encoded) + ">")
            encoded.clear()

    def flush_run():
        flush_string()
        if parts:
            output.append("[" + " ".join(parts) + "] TJ")
            parts.clear()

    for char in chars:
        font = fonts[char["font"]]
        size = char["size"]
        along = (char["x"] - x0) * dx + (char["y"] - y0) * dy
        rise = (char["x"] - x0) * dy - (char["y"] - y0) * dx
        style = (names[char["font"]], round(size, 6), round(rise, 6))
        if style != active:
            flush_run()
            if active is None or style[:2] != active[:2]:
                output.append(f"/{style[0]} {size:.10g} Tf")
            if active is None or style[2] != active[2]:
                output.append(f"{rise:.10g} Ts")
            active = style
        adjustment = (cursor - along) * 1000 / size
        # Ignore only sub-pixel float noise; retain actual kerning/spacing.
        if abs(adjustment) > 0.01:
            flush_string()
            parts.append(f"{adjustment:.10g}")
            cursor = along
        encoded.append(f"{font.has_glyph(ord(char['text'])):04x}")
        cursor += font.glyph_advance(ord(char["text"])) * size
    flush_run()
    return output


def rewrite_text(data, config):
    report = dict(
        backend="in-process PDF",
        rewritten_pages=[],
        scientific_groups=0,
        continuous_groups=0,
        external_applications_invoked=False,
        script_size_ratios_preserved=True,
        pages=[],
    )
    requested = bool(
        config.global_font or config.min_font_size is not None or config.max_font_size is not None
    )
    with pikepdf.open(io.BytesIO(data)) as out, pymupdf.open(stream=data, filetype="pdf") as original:
        selected = config.pages if config.pages is not None else range(len(out.pages))
        for pi in selected:
            # Normalize only a temporary page used for analysis; preserve the real page geometry.
            single = pikepdf.new()
            single.pages.append(out.pages[pi])
            single.pages[0].Rotate = 0
            buffer = io.BytesIO()
            single.save(buffer)
            page_data = buffer.getvalue()
            groups, relations = layout_groups(page_data, config)
            if not groups:
                continue
            if not requested and not any(g["kind"] != "text" for g in groups):
                continue
            trace = original[pi].get_texttrace()
            if any(s["type"] != 0 or s["opacity"] != 1 for s in trace):
                if requested:
                    raise ValueError(
                        "Typography changes on stroked, invisible or transparent text are not supported"
                    )
                report.setdefault("warnings", []).append(f"Page {pi + 1}: special text rendering retained")
                continue
            embedded = {}
            for font in original[pi].get_fonts(full=True):
                name = font[3].split("+")[-1]
                try:
                    blob = original.extract_font(font[0])[3]
                    if blob:
                        embedded[name] = blob
                except Exception:
                    pass
            fonts = {}
            for group in groups:
                for char in group["chars"]:
                    if char["font"] not in fonts:
                        fonts[char["font"]] = resolve_font(config.global_font, char["font"], embedded)
                    if (
                        char["text"]
                        and not fonts[char["font"]].has_glyph(ord(char["text"]))
                        and not char["text"].isspace()
                    ):
                        raise ValueError(f"Missing glyph {char['text']!r} in {fonts[char['font']].name}")
            carrier = pymupdf.open()
            cp = carrier.new_page()
            names = {}
            used_names = set(out.pages[pi].get("/Resources", {}).get("/Font", {}).keys())
            for name in fonts:
                i = len(names)
                while "/FC" + str(i) in used_names:
                    i += 1
                names[name] = "FC" + str(i)
                used_names.add("/FC" + str(i))
            for name, font in fonts.items():
                cp.insert_font(fontname=names[name], fontbuffer=font.buffer)
            with pikepdf.open(io.BytesIO(carrier.tobytes())) as donor:
                page = out.pages[pi]
                content, resources = _strip_text(out, page, page.get("/Resources", {}))
                font_resources = pikepdf.Dictionary({k: v for k, v in resources.get("/Font", {}).items()})
                for name, resource in donor.pages[0].Resources.Font.items():
                    if name in font_resources:
                        raise ValueError("Reserved FC font resource already exists")
                    font_resources[name] = out.copy_foreign(resource)
                for source, font in fonts.items():
                    mapping = {}
                    for group in groups:
                        for char in group["chars"]:
                            if char["font"] != source:
                                continue
                            gid = font.has_glyph(ord(char["text"]))
                            if (
                                gid in mapping
                                and mapping[gid] != char["text"]
                                and not (mapping[gid].isspace() and char["text"].isspace())
                            ):
                                raise ValueError("Ambiguous font encoding for distinct Unicode characters")
                            mapping[gid] = char["text"]
                    cmap = [
                        "/CIDInit /ProcSet findresource begin",
                        "12 dict begin",
                        "begincmap",
                        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
                        "/CMapName /FigureCleanUnicode def",
                        "/CMapType 2 def",
                        "1 begincodespacerange",
                        "<0000> <FFFF>",
                        "endcodespacerange",
                    ]
                    entries = list(mapping.items())
                    for start in range(0, len(entries), 100):
                        block = entries[start : start + 100]
                        cmap.append(f"{len(block)} beginbfchar")
                        cmap.extend(
                            f"<{gid:04x}> <{value.encode('utf-16-be').hex()}>" for gid, value in block
                        )
                        cmap.append("endbfchar")
                    cmap.extend(["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"])
                    font_resources["/" + names[source]].ToUnicode = out.make_stream(
                        ("\n".join(cmap)).encode()
                    )
                resources.Font = font_resources
                crop = list(map(float, page.cropbox))
                unit = float(page.get("/UserUnit", 1))
                height = (crop[3] - crop[1]) * unit
                pieces = [f"q {1 / unit:.10g} 0 0 {1 / unit:.10g} {crop[0]:.10g} {crop[1]:.10g} cm"]
                for group in groups:
                    chars = group["chars"]
                    first = chars[0]
                    x0, y0 = first["x"], first["y"]
                    dx, dy = first["direction"]
                    color = first["color"]
                    color = (color,) if not isinstance(color, tuple) else color
                    pieces += [
                        " ".join(f"{v:.10g}" for v in color) + (" g" if len(color) == 1 else " rg"),
                        f"BT 0 Tc 0 Tw 100 Tz 0 Tr {dx:.10g} {-dy:.10g} {dy:.10g} {dx:.10g} {x0:.10g} {height - y0:.10g} Tm",
                    ]
                    pieces.extend(_text_runs(chars, fonts, names, x0, y0, dx, dy))
                    pieces.append("ET")
                pieces.append("Q")
                # Original operators remain at their original positions; rewritten text is an overlay.
                page.Contents = out.make_stream(b"q\n" + content + b"\nQ\n" + ("\n".join(pieces)).encode())
                page.Resources = resources
                # Remove stale private editor data: it must never override the rewritten PDF.
                for owner in (out.Root, page.obj):
                    if "/Illustrator" in owner.get("/PieceInfo", {}):
                        del owner.PieceInfo.Illustrator
            carrier.close()
            report["rewritten_pages"].append(pi)
            report["scientific_groups"] += sum(g["kind"] == "scientific" for g in groups)
            report["continuous_groups"] += sum(g["kind"] == "continuous" for g in groups)
            report["pages"].append(dict(page=pi, expected_sizes=expected_sizes(page_data, config, relations)))
        result = io.BytesIO()
        out.save(result)
        rewritten = result.getvalue()
    if not report["rewritten_pages"]:
        return data, report
    with pymupdf.open(stream=rewritten, filetype="pdf") as doc:
        for item in report["pages"]:
            actual = Counter(
                (chr(c[0]), round(s["size"], 2))
                for s in doc[item["page"]].get_texttrace()
                for c in s["chars"]
                if not chr(c[0]).isspace()
            )
            expected = item.pop("expected_sizes")
            if actual != expected:
                raise ValueError(
                    f"Text content / proportional font-size validation failed: extra={actual - expected}; missing={expected - actual}"
                )
            item["content_and_sizes_verified"] = True
    if report["rewritten_pages"] and not requested:
        from ..validation.rendering import render_pdf
        from ..validation.visual import compare_images

        report["visual"] = []
        for pi in report["rewritten_pages"]:
            for dpi in config.validation_dpis:
                metric = compare_images(
                    render_pdf(data, pi, dpi, "white"), render_pdf(rewritten, pi, dpi, "white")
                )
                report["visual"].append(dict(page=pi, dpi=dpi, **metric))
                if metric["ssim"] < config.min_ssim:
                    raise ValueError("Text reconstruction exceeded the visual tolerance")
    return rewritten, report
