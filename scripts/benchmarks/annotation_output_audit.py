"""Compare native AI PDF views at primitive level and inspect leader endpoints."""

from collections import Counter
import hashlib
import json
from pathlib import Path
import math
import pymupdf


def primitive_signature(drawing):
    def normalize(value):
        if isinstance(value, (pymupdf.Point, pymupdf.Rect, pymupdf.Quad)):
            return [normalize(x) for x in value]
        if isinstance(value, float):
            return round(value, 4)
        if isinstance(value, (list, tuple)):
            return [normalize(x) for x in value]
        return value

    keys = (
        "items",
        "type",
        "fill",
        "color",
        "width",
        "fill_opacity",
        "stroke_opacity",
        "dashes",
        "lineCap",
        "lineJoin",
        "closePath",
        "even_odd",
    )
    return json.dumps({k: normalize(drawing.get(k)) for k in keys}, sort_keys=True)


def images(doc):
    out = []
    for info in doc[0].get_image_info(xrefs=True):
        raw = doc.extract_image(info["xref"])
        mask = doc.extract_image(raw["smask"])["image"] if raw.get("smask") else b""
        out.append(
            (
                info["width"],
                info["height"],
                tuple(round(x, 5) for x in info["transform"]),
                hashlib.sha256(raw["image"] + mask).hexdigest(),
            )
        )
    return Counter(out)


def compare(fixed, smart):
    r = json.loads(smart.with_suffix(".report.json").read_text())
    annotation = r["annotation_layout"]
    with pymupdf.open(fixed) as a, pymupdf.open(smart) as b:
        old = Counter(primitive_signature(d) for d in a[0].get_drawings())
        new = Counter(primitive_signature(d) for d in b[0].get_drawings())
        removed = list((old - new).elements())
        added = list((new - old).elements())
        changed = []
        for drawing in b[0].get_drawings():
            if primitive_signature(drawing) in added:
                changed.append(drawing)
        endpoint_errors = {}
        for ident, leader in annotation["updated_leaders"].items():
            target = leader["data_endpoint"]
            candidates = []
            for drawing in changed:
                if drawing["items"] and all(item[0] in ("l", "c") for item in drawing["items"]):
                    candidates.extend([list(drawing["items"][0][1]), list(drawing["items"][-1][-1])])
            endpoint_errors[ident] = min((math.dist(target, p) for p in candidates), default=None)
        return dict(
            fixed=str(fixed),
            smart=str(smart),
            image_pixels_alpha_and_transforms_equal=images(a) == images(b),
            unchanged_path_paints=sum((old & new).values()),
            removed_path_paints=len(removed),
            added_path_paints=len(added),
            expected_updated_leaders=len(annotation["updated_leaders"]),
            changed_paint_count_matches=len(removed) == len(added) == len(annotation["updated_leaders"]),
            measured_data_endpoint_errors_pt=endpoint_errors,
            max_data_endpoint_error_pt=max([e for e in endpoint_errors.values() if e is not None] + [0]),
            native_glyph_validation=r["glyph_validation"],
            limitations=[
                "Endpoint matching is geometric, not native Illustrator object-identity proof.",
                "This compares AI PDF views; Illustrator reopen is a separate check.",
            ],
        )


base = Path(".figureclean-work/annotation-silac")
rows = []
for smart in sorted(base.glob("w*-smart.ai")):
    fixed = smart.with_name(smart.name.replace("-smart", "-fixed"))
    rows.append(compare(fixed, smart))
(base / "output-audit.json").write_text(json.dumps(rows, indent=2))
for r in rows:
    print(
        Path(r["smart"]).name,
        r["image_pixels_alpha_and_transforms_equal"],
        r["changed_paint_count_matches"],
        r["max_data_endpoint_error_pt"],
    )
