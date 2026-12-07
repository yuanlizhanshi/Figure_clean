"""Exercise peripheral layout followed by local annotation placement."""

import json
from pathlib import Path
from figureclean import FigureComposer

base = Path(".figureclean-work/annotation-composer")
base.mkdir(exist_ok=True)
rows = []
for minimum in (5, 6, 8):
    for mode in ("preserve", "smart"):
        f = FigureComposer(workspace=base / "work")
        panel = f.add_pdf(".figureclean-work/annotation-silac/original.pdf", width_mm=50, x_mm=0, y_mm=0)
        panel.update(
            mode="scientific",
            typography_config={"min_font_size_pt": minimum},
            layout_config={"mode": "fixed_width", "annotations": {"mode": mode}},
        )
        try:
            svg, r = f.prepare_panel(panel)
            panel["height_pt"] = r["final_size_pt"][1]
            f.project["artboard"].update(width_pt=panel["width_pt"], height_pt=panel["height_pt"])
            stem = f"50mm-{minimum}pt-{mode}"
            (base / (stem + ".layout.json")).write_text(json.dumps(r, indent=2))
            f.export_ai(base / (stem + ".ai"))
            ann = r["annotation_layout"]
            row = dict(
                minimum=minimum,
                mode=mode,
                status="EXPORTED",
                new_conflicts=ann["remaining_new_or_worsened"],
                displacement=ann["max_displacement_pt"],
                updated_leaders=len(ann["updated_leaders"]),
            )
        except Exception as e:
            import traceback

            traceback.print_exc()
            row = dict(
                minimum=minimum, mode=mode, status="FAILED", error=str(e), issues=getattr(e, "issues", [])
            )
        rows.append(row)
        print(row, flush=True)
        (base / "benchmark.json").write_text(json.dumps(rows, indent=2))
