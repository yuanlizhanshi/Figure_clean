"""Reproducible vector/raster/curve/unbound annotation ground truth."""

import io
import json
from pathlib import Path
import random
import pymupdf
from PIL import Image, ImageDraw
from figureclean.backends.proof_runtime import NativeRuntime
from figureclean.backends.proof_geometry import FontCatalog
from figureclean.scaling import normalize_scene, ScaleConfig, TypographyConfig, StrokeConfig, validate_export
from figureclean.annotation_adapter import apply_annotation_layout
from figureclean.annotations import AnnotationConfig
from figureclean.backends.proof_export import native_check

base = Path(".figureclean-work/annotation-synthetic")
base.mkdir(exist_ok=True)
rows = []
for kind in ("vector", "raster", "curved", "polyline", "arrows", "text_arrows", "unbound", "crossed"):
    folder = base / kind
    folder.mkdir(exist_ok=True)
    rng = random.Random(8471)
    points = [(rng.uniform(35, 185), rng.uniform(35, 160)) for _ in range(120)]
    labels = [
        dict(text=f"Gene{i}", origin=[50 + i * 25, 75 + i % 2 * 3], target=[60 + i * 25, 100 + i % 2 * 3])
        for i in range(5)
    ]
    doc = pymupdf.open()
    page = doc.new_page(width=220, height=200)
    page.draw_rect((25, 25, 200, 175), color=(0.2, 0.2, 0.2), width=0.5)
    if kind == "raster":
        image = Image.new("RGBA", (880, 800), (255, 255, 255, 0))
        draw = ImageDraw.Draw(image)
        for x, y in points:
            draw.ellipse((x * 4 - 3, y * 4 - 3, x * 4 + 3, y * 4 + 3), fill=(100, 150, 170, 100))
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        page.insert_image(page.rect, stream=buf.getvalue())
    else:
        for x, y in points:
            page.draw_circle((x, y), 0.75, color=None, fill=(0.5, 0.7, 0.8), fill_opacity=0.4)
    for i, label in enumerate(labels):
        x, y = label["origin"]
        target = label["target"]
        text_end = [x + 8, y + 2]
        if kind == "crossed" and i in (0, 1):
            target = labels[1 - i]["target"]
        label["data_endpoint"] = target
        label["leader"] = kind != "unbound"
        page.draw_circle(target, 2, color=(0.8, 0.2, 0.1), fill=(0.8, 0.2, 0.1))
        if kind == "curved":
            shape = page.new_shape()
            shape.draw_bezier(text_end, [x - 5, y + 8], [target[0] + 5, target[1] - 8], target)
            shape.finish(color=(0.5, 0.5, 0.5), width=0.4, closePath=False)
            shape.commit()
        elif kind == "polyline":
            shape = page.new_shape()
            shape.draw_polyline([text_end, [x + 15, y + 10], target])
            shape.finish(color=(0.5, 0.5, 0.5), width=0.4, closePath=False)
            shape.commit()
        elif kind != "unbound":
            page.draw_line(text_end, target, color=(0.5, 0.5, 0.5), width=0.4)
        if kind in ("arrows", "text_arrows"):
            tip = target if kind == "arrows" else text_end
            direction = -1 if kind == "arrows" else 1
            shape = page.new_shape()
            shape.draw_polyline(
                [tip, [tip[0] - 2, tip[1] + direction * 3], [tip[0] + 2, tip[1] + direction * 3]]
            )
            shape.finish(color=(0.5, 0.5, 0.5), fill=(0.5, 0.5, 0.5), width=0.2, closePath=True)
            shape.commit()
        page.insert_font(fontname="Arial", fontfile="/mnt/c/Windows/Fonts/arial.ttf")
        page.insert_text((x, y), label["text"], fontname="Arial", fontsize=5)
    doc.save(folder / "original.pdf")
    doc.close()
    (folder / "ground-truth.json").write_text(
        json.dumps(
            dict(seed=8471, generator="PyMuPDF", size_pt=[220, 200], points=points, labels=labels), indent=2
        )
    )
    runtime = NativeRuntime()
    svg, scene = runtime.prepare(
        (folder / "original.pdf").read_bytes(),
        folder,
        dict(remove_backgrounds=True, remove_duplicates=True, release_text_clipping=True),
    )
    catalog = FontCatalog(runtime.fonts)
    reference = normalize_scene(
        svg, scene, folder / "reference.svg", ScaleConfig(), TypographyConfig(), StrokeConfig(), catalog
    )
    result = normalize_scene(
        svg,
        scene,
        folder / "smart.svg",
        ScaleConfig(target_width_mm=50),
        TypographyConfig(min_font_size_pt=8),
        StrokeConfig(),
        catalog,
    )
    report = apply_annotation_layout(
        folder / "smart.svg",
        scene,
        reference,
        result,
        (folder / "original.pdf").read_bytes(),
        AnnotationConfig(panels=[[25, 25, 200, 175]]),
    )
    associations = []
    truth = {label["text"]: label for label in labels}
    for r in report["graph"]:
        expected = truth.get(r["text"])
        if not expected:
            continue
        recovered = (
            [(r["target"][i] - r["data_offset"][i]) / r["data_scale"] for i in (0, 1)]
            if r["target"]
            else None
        )
        error = max(abs(a - b) for a, b in zip(recovered, expected["data_endpoint"])) if recovered else None
        associations.append(
            dict(
                text=r["text"],
                expected_bound=expected["leader"],
                observed_bound=recovered is not None,
                endpoint_error_source_pt=error,
            )
        )
    runtime.write(folder / "smart.svg", folder / "smart.ai")
    result["native"] = native_check(folder / "smart.ai", len(scene["texts"]))
    with pymupdf.open(folder / "smart.ai") as doc:
        validate_export(doc[0], result, catalog)
        doc[0].get_pixmap(dpi=300).save(folder / "smart.png")
    result["ground_truth_associations"] = associations
    (folder / "smart.report.json").write_text(json.dumps(result, indent=2))
    rows.append(
        dict(
            kind=kind,
            associations=associations,
            before=report["before_excess_area_pt2"],
            after=report["after_excess_area_pt2"],
            remaining=report["remaining_new_or_worsened"],
            glyph_validation=result["glyph_validation"],
        )
    )
    (base / "report.json").write_text(json.dumps(rows, indent=2))
    print(rows[-1], flush=True)
