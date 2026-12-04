import pymupdf as fitz


def snapshot(data):
    with fitz.open(stream=data, filetype="pdf") as doc:
        pages = []
        for page in doc:
            chars = [
                (c[0], tuple(round(v, 4) for v in c[2]), s["font"], round(s["size"], 4))
                for s in page.get_texttrace()
                for c in s["chars"]
            ]
            images = [(tuple(i["bbox"]), i["digest"].hex()) for i in page.get_image_info(hashes=True)]
            pages.append(
                dict(
                    size=tuple(page.rect),
                    mediabox=tuple(page.mediabox),
                    cropbox=tuple(page.cropbox),
                    rotation=page.rotation,
                    characters=chars,
                    images=images,
                    fonts=sorted(f[3] for f in page.get_fonts()),
                )
            )
        return pages


def compare_structure(before, after):
    a, b = snapshot(before), snapshot(after)
    return dict(
        passed=a == b,
        text_preserved=[p["characters"] for p in a] == [p["characters"] for p in b],
        page_geometry_preserved=[(p["size"], p["mediabox"], p["cropbox"], p["rotation"]) for p in a]
        == [(p["size"], p["mediabox"], p["cropbox"], p["rotation"]) for p in b],
        images_preserved=[p["images"] for p in a] == [p["images"] for p in b],
        fonts_preserved=[p["fonts"] for p in a] == [p["fonts"] for p in b],
    )
