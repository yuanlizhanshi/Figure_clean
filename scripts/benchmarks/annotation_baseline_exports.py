"""Serialize the force/global baselines as native AI for the dense 50 mm case."""

import json
from pathlib import Path
import pymupdf
from figureclean.scaling import normalize_scene, ScaleConfig, TypographyConfig, StrokeConfig, validate_export
from figureclean.backends.proof_geometry import FontCatalog
from figureclean.backends.proof_runtime import NativeRuntime
from figureclean.backends.proof_export import native_check
from figureclean.annotation_adapter import apply_annotation_layout
from figureclean.annotations import AnnotationConfig

p = Path(".figureclean-work/annotation-silac")
rows = json.loads((p / "baselines.json").read_text())["results"]
scene = json.loads((p / "scene.json").read_text())
ref = json.loads((p / "reference.json").read_text())
fonts = json.loads((p / "fonts.json").read_text())
catalog = FontCatalog(fonts)
runtime = NativeRuntime(fonts)
for method in ("adjustText", "global_candidates"):
    row = next(r for r in rows if r["width_mm"] == 50 and r["min_font_pt"] == 8 and r["method"] == method)
    svg = p / ("w50.000-min8-" + method + ".svg")
    result = normalize_scene(
        p / "geometry.svg",
        scene,
        svg,
        ScaleConfig(target_width_mm=50),
        TypographyConfig(min_font_size_pt=8),
        StrokeConfig(),
        catalog,
    )
    texts = {t["id"]: t for t in result["texts"]}
    positions = {}
    for ident, delta in row["moves"].items():
        if not any(abs(x) > 1e-9 for x in delta):
            continue
        origin = texts[ident]["expected_origins_pt"][0]
        positions[ident] = [(origin[i] + delta[i] - result["offset_pt"][i]) / result["scale"] for i in (0, 1)]
    apply_annotation_layout(
        svg,
        scene,
        ref,
        result,
        (p / "original.pdf").read_bytes(),
        AnnotationConfig(mode="preserve", positions=positions),
    )
    runtime.write(svg, svg.with_suffix(".ai"))
    result["native"] = native_check(svg.with_suffix(".ai"), len(scene["texts"]))
    with pymupdf.open(svg.with_suffix(".ai")) as doc:
        validate_export(doc[0], result, catalog)
        doc[0].get_pixmap(dpi=300).save(svg.with_suffix(".png"))
    result["baseline"] = row
    svg.with_suffix(".report.json").write_text(json.dumps(result, indent=2))
    print(method, "EXPORTED", result["glyph_validation"], flush=True)
