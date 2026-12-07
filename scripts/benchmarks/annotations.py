"""Generate native SILAC reference/fixed/smart comparisons without Adobe."""

import copy
import json
import hashlib
from pathlib import Path
import time

import pymupdf
from lxml import etree
from figureclean.scaling import normalize_scene, ScaleConfig, TypographyConfig, StrokeConfig, validate_export
from figureclean.backends.proof_geometry import FontCatalog
from figureclean.backends.proof_runtime import NativeRuntime
from figureclean.backends.proof_export import native_check
from figureclean.annotation_adapter import apply_annotation_layout
from figureclean.annotations import AnnotationConfig


def run(folder):
    folder = Path(folder).resolve()
    scene = json.loads((folder / "scene.json").read_text())
    fonts = json.loads((folder / "fonts.json").read_text())
    catalog = FontCatalog(fonts)
    runtime = NativeRuntime(fonts)
    source = folder / "geometry.svg"
    data = (folder / "original.pdf").read_bytes()
    reference = normalize_scene(
        source, scene, folder / "reference.svg", ScaleConfig(), TypographyConfig(), StrokeConfig(), catalog
    )
    summary = []

    def write(svg, result):
        ai = svg.with_suffix(".ai")
        start = time.monotonic()
        runtime.write(svg, ai)
        result["native"] = native_check(ai, len(scene["texts"]))
        with pymupdf.open(ai) as doc:
            validate_export(doc[0], result, catalog)
            doc[0].get_pixmap(dpi=300).save(svg.with_suffix(".png"))
            with pymupdf.open() as pdf:
                pdf.insert_pdf(doc)
                pdf.save(svg.with_suffix(".pdf"))
        result["write_seconds"] = time.monotonic() - start
        result["algorithm_fingerprint"] = {
            name: hashlib.sha256((Path("src/figureclean") / name).read_bytes()).hexdigest()
            for name in ("annotations.py", "annotation_adapter.py", "scaling.py", "layout.py")
        }
        svg.with_suffix(".report.json").write_text(json.dumps(result, indent=2))

    write(folder / "reference.svg", reference)
    for width in (scene["page_size"][0] * 25.4 / 72, 183, 50):
        for minimum in (5, 6, 8):
            stem = f"w{width:.3f}-min{minimum}"
            fixed = folder / (stem + "-fixed.svg")
            result = normalize_scene(
                source,
                scene,
                fixed,
                ScaleConfig(target_width_mm=width),
                TypographyConfig(min_font_size_pt=minimum),
                StrokeConfig(),
                catalog,
            )
            apply_annotation_layout(fixed, scene, reference, result, data, AnnotationConfig(mode="preserve"))
            write(fixed, result)
            smart = folder / (stem + "-smart.svg")
            smart.write_bytes(fixed.read_bytes())
            adjusted = copy.deepcopy(result)
            report = apply_annotation_layout(smart, scene, reference, adjusted, data, AnnotationConfig())
            # Only bound text and its matched leader may differ at the SVG stage.
            before = etree.parse(str(fixed))
            after = etree.parse(str(smart))
            allowed = set(report["updated_leaders"]) | {
                k for k, v in report["moves"].items() if any(abs(x) > 1e-9 for x in v)
            }
            preserved = []
            for graphic in scene["graphics"]:
                ident = graphic["id"]
                a = before.xpath("//*[@id=$i]", i=ident)
                b = after.xpath("//*[@id=$i]", i=ident)
                if ident not in allowed and a:
                    assert etree.tostring(a[0]) == etree.tostring(b[0]), ident
                    preserved.append(ident)
            report["unchanged_graphic_nodes"] = preserved
            write(smart, adjusted)
            row = dict(
                width_mm=width,
                min_font_pt=minimum,
                **{
                    k: report[k]
                    for k in (
                        "before_excess_area_pt2",
                        "after_excess_area_pt2",
                        "remaining_new_or_worsened",
                        "max_displacement_pt",
                        "mean_displacement_pt",
                        "labels_retained",
                        "seconds",
                    )
                },
                associated_labels=sum(r["target"] is not None for r in report["graph"]),
                updated_leaders=len(report["updated_leaders"]),
                glyph_validation=adjusted["glyph_validation"],
            )
            summary.append(row)
            (folder / "benchmark.json").write_text(json.dumps(summary, indent=2))
            print(row, flush=True)


if __name__ == "__main__":
    import sys

    run(sys.argv[1])
