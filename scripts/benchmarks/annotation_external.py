"""Development-only scatter/PCA/volcano annotation regressions."""

import json
from pathlib import Path
from figureclean.backends.proof_runtime import NativeRuntime
from figureclean.backends.proof_geometry import FontCatalog
from figureclean.scaling import normalize_scene, ScaleConfig, TypographyConfig, StrokeConfig, validate_export
from figureclean.annotation_adapter import apply_annotation_layout
from figureclean.annotations import AnnotationConfig
from figureclean.backends.proof_export import native_check
import pymupdf

inventory = json.load(open("benchmarks/nb4_layout_audit/inventory.json"))
selected = [
    next(r for r in inventory if r["file"] == name)
    for name in [
        "Figure2/Day0_RNA_vs_Protein_highlight.pdf",
        "Figure3/b PCA_mRNA_Protein_Ribo_D0_D5_arrows.pdf",
    ]
]
selected.append(
    dict(file="synthetic historical volcano", source="archive/2026-12-04/benchmarks/inputs/volcano.pdf")
)
base = Path(".figureclean-work/annotation-development")
base.mkdir(exist_ok=True)
results = []
for i, row in enumerate(selected):
    folder = base / str(i)
    folder.mkdir(exist_ok=True)
    try:
        data = Path(row["source"]).read_bytes()
        (folder / "original.pdf").write_bytes(data)
        runtime = NativeRuntime(fallback_font="Arial", repair_resources="safe")
        svg, scene = runtime.prepare(
            data,
            folder,
            dict(
                remove_backgrounds=True,
                remove_duplicates=True,
                release_text_clipping=True,
                fallback_font_family="Arial",
            ),
        )
        catalog = FontCatalog(runtime.fonts)
        reference = normalize_scene(
            svg, scene, folder / "reference.svg", ScaleConfig(), TypographyConfig(), StrokeConfig(), catalog
        )
        result = normalize_scene(
            svg,
            scene,
            folder / "smart.svg",
            ScaleConfig(),
            TypographyConfig(min_font_size_pt=5),
            StrokeConfig(),
            catalog,
        )
        report = apply_annotation_layout(
            folder / "smart.svg", scene, reference, result, data, AnnotationConfig()
        )
        runtime.write(folder / "smart.svg", folder / "smart.ai")
        result["native"] = native_check(folder / "smart.ai", len(scene["texts"]))
        with pymupdf.open(folder / "smart.ai") as doc:
            validate_export(doc[0], result, catalog)
        (folder / "smart.report.json").write_text(json.dumps(result, indent=2))
        result = dict(
            file=row["file"],
            status="EXPORTED",
            bound=sum(r["target"] is not None for r in report["graph"]),
            moved=len(report["updated_leaders"]),
            remaining=report["remaining_new_or_worsened"],
            glyph_validation=result["glyph_validation"],
        )
    except Exception as e:
        import traceback

        traceback.print_exc()
        result = dict(file=row["file"], status="FAILED", error=str(e))
    results.append(result)
    print(result, flush=True)
    (base / "report.json").write_text(json.dumps(results, indent=2))
