import io

from fontTools.ttLib import TTFont


def inspect_fonts(doc):
    fonts = {}
    for page in doc:
        for font in page.get_fonts(full=True):
            xref, ext, kind, name, resource, encoding, *_ = font
            if xref in fonts:
                continue
            item = dict(
                xref=xref,
                name=name,
                type=kind,
                encoding=encoding,
                resource=resource,
                embedded=False,
                glyph_count=None,
            )
            try:
                _, _, _, data = doc.extract_font(xref)
                item["embedded"] = bool(data)
                if data and ext in {"ttf", "otf"}:
                    with TTFont(io.BytesIO(data)) as tt:
                        item["glyph_count"] = len(tt.getGlyphOrder())
            except Exception as exc:
                item["warning"] = str(exc)
            item["type3"] = kind == "Type3"
            item["has_to_unicode"] = doc.xref_get_key(xref, "ToUnicode")[0] != "null" if xref else False
            fonts[xref] = item
    return list(fonts.values())


def available_font_families():
    """Use local fontconfig without a shell; unavailable systems return no verified fonts."""
    import shutil
    import subprocess

    if not shutil.which("fc-list"):
        return set()
    output = subprocess.run(
        ["fc-list", ":", "family"], check=True, capture_output=True, text=True, timeout=10
    )
    return {family.strip().casefold() for line in output.stdout.splitlines() for family in line.split(",")}
