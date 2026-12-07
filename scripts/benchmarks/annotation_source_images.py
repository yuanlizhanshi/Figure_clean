"""Audit source raster samples/alpha and expected placement in a native output."""

import hashlib
import json
from pathlib import Path
import pymupdf


def records(doc):
    result = []
    for info in doc[0].get_image_info(xrefs=True):
        pix = pymupdf.Pixmap(doc, info["xref"])
        digest = hashlib.sha256()
        digest.update(pix.samples_mv)
        kind, value = doc.xref_get_key(info["xref"], "SMask")
        if kind == "xref":
            mask = pymupdf.Pixmap(doc, int(value.split()[0]))
            digest.update(mask.samples_mv)
        result.append(
            dict(
                width=info["width"],
                height=info["height"],
                digest=digest.hexdigest(),
                transform=list(info["transform"]),
            )
        )
    return result


source = Path(".figureclean-work/annotation-silac/original.pdf")
output = Path(".figureclean-work/annotation-composer/50mm-8pt-smart.ai")
r = json.loads(output.with_suffix(".report.json").read_text())["panels"][0]["result"]
p = r["optimization"]["panels"][0]
scale = p["data_scale"]
offset = [p["data_bounds"][i] - p["original_data_bounds"][i] * scale for i in (0, 1)]
with pymupdf.open(source) as doc:
    a = records(doc)
with pymupdf.open(output) as doc:
    b = records(doc)
assert len(a) == len(b)
rows = []
for original, final in zip(a, b):
    expected = [v * scale for v in original["transform"]]
    expected[4] += offset[0]
    expected[5] += offset[1]
    rows.append(
        dict(
            pixels_and_alpha_equal=original["digest"] == final["digest"],
            dimensions_equal=(original["width"], original["height"]) == (final["width"], final["height"]),
            placement_error_pt=max(abs(x - y) for x, y in zip(expected, final["transform"])),
        )
    )
report = dict(
    source=str(source),
    output=str(output),
    images=rows,
    source_image_count=len(a),
    output_image_count=len(b),
    scope="Decoded image samples, alpha and expected uniform data-region affine; no inference of point coordinates",
)
Path(".figureclean-work/annotation-composer/source-image-audit.json").write_text(json.dumps(report, indent=2))
print(report)
