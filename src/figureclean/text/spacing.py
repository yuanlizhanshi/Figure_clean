"""Font-metric spacing for ordinary runs, preserving scientific boundaries."""

import io
import unicodedata
import uharfbuzz as hb


def normalize_spacing(node, faces, catalog):
    """Replace PDF positioning compensation with shaped font-pair spacing.

    Only one-character spans with matching styles are eligible. Formula
    operators, script transitions and unsupported shaping retain source gaps.
    """
    from ..backends.proof_geometry import PX, properties, set_properties

    def value(style, key, default=0):
        return float(str(style.get(key, default)).removesuffix("px"))

    def ordinary(span):
        text = span.text or ""
        return len(text) == 1 and (text == " " or unicodedata.category(text)[0] in "LN")

    spans = list(node)
    styles = [properties(s) for s in spans]

    def compatible(i, j):
        return (
            ordinary(spans[i])
            and ordinary(spans[j])
            and faces[i] == faces[j]
            and all(
                styles[i].get(k, "0" if k == "baseline-shift" else None)
                == styles[j].get(k, "0" if k == "baseline-shift" else None)
                for k in ("font-size", "baseline-shift", "fill", "opacity")
            )
        )

    cache = getattr(catalog, "_spacing_fonts", None)
    if cache is None:
        cache = {}
        catalog._spacing_fonts = cache
    changes = []
    skipped = []
    start = 0
    while start < len(spans):
        end = start + 1
        while end < len(spans) and compatible(end - 1, end):
            end += 1
        if end - start < 2:
            start = end
            continue
        face = faces[start]
        font = catalog.fonts[face]
        if face not in cache:
            stream = io.BytesIO()
            font.save(stream)
            shaped_font = hb.Font(hb.Face(stream.getvalue()))
            shaped_font.scale = (font["head"].unitsPerEm,) * 2
            cache[face] = shaped_font
        text = "".join(s.text for s in spans[start:end])
        buffer = hb.Buffer()
        buffer.add_codepoints([ord(c) for c in text])
        buffer.guess_segment_properties()
        hb.shape(cache[face], buffer, {"kern": True, "liga": False, "clig": False})
        cmap = font.getBestCmap()
        if not cmap or any(ord(c) not in cmap for c in text):
            skipped.append(dict(start=start, end=end, reason="font lacks required Unicode coverage"))
            start = end
            continue
        expected = [font.getGlyphID(cmap[ord(c)]) for c in text]
        infos, positions = buffer.glyph_infos, buffer.glyph_positions
        if (
            len(infos) != len(text)
            or [g.cluster for g in infos] != list(range(len(text)))
            or [g.codepoint for g in infos] != expected
            or any(p.x_offset or p.y_offset or p.y_advance for p in positions)
        ):
            skipped.append(dict(start=start, end=end, reason="contextual shaping requires source geometry"))
            start = end
            continue
        size = value(styles[start], "font-size") / PX
        upem = font["head"].unitsPerEm
        for local in range(len(text) - 1):
            index = start + local
            advance = font["hmtx"][cmap[ord(text[local])]][0]
            tracking = round((positions[local].x_advance - advance) / upem * 1000)
            spacing = tracking / 1000 * size * PX
            previous = value(styles[index], "letter-spacing")
            if abs(previous - spacing) > 1e-8:
                set_properties(spans[index], letter_spacing=f"{spacing:.14g}px")
                changes.append(
                    dict(
                        index=index,
                        pair=text[local : local + 2],
                        old_tracking=previous / (size * PX) * 1000,
                        new_tracking=tracking,
                    )
                )
        start = end
    return dict(
        mode="natural", engine="HarfBuzz", engine_version=hb.__version__, changes=changes, skipped=skipped
    )
