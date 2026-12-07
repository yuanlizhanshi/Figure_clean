import json
import sys
import time
import traceback
from pathlib import Path
from figureclean import FigureComposer

row = json.loads(Path(sys.argv[1]).read_text())
case = Path(sys.argv[1]).parent
start = time.monotonic()
out = dict(row)
stage = "prepare"
for key in ("error", "exception", "validation", "status", "stage", "collisions", "layout", "seconds"):
    out.pop(key, None)
try:
    fig = FigureComposer(workspace=case / "work")
    width = row.get("test_width_mm", 50 if row["panels"] == 1 else 183)
    p = fig.add_pdf(row["source"], page=row["page"], x_mm=0, y_mm=0, width_mm=width)
    p.update(
        mode="scientific",
        formatting_width_pt=p["width_pt"],
        typography_config={"mode": "proportional", "min_font_size_pt": 5, "max_font_size_pt": 8},
        layout_config={"mode": "flexible_height", "preserve_data_aspect_ratio": "always"},
    )
    out["target_width_mm"] = width
    _, r = fig.prepare_panel(p)
    p["width_pt"], p["height_pt"] = r["final_size_pt"]
    fig.project["artboard"].update(width_pt=p["width_pt"], height_pt=p["height_pt"], margin_pt=0)
    out.update(layout="pass", collisions=r["optimization"]["remaining_collisions"])
    (case / "layout.json").write_text(json.dumps(r))
    stage = "native_export"
    fig.export_ai(case / "result.ai")
    report = json.loads((case / "result.report.json").read_text())
    out.update(status="pass", validation=report["glyph_validation"])
except Exception as e:
    out.update(
        status="failed",
        stage=stage,
        error=str(e),
        exception=type(e).__name__,
        quality_status=getattr(e, "quality_status", "FAILED"),
        issues=getattr(e, "issues", []),
    )
    (case / "traceback.txt").write_text(traceback.format_exc())
out["seconds"] = time.monotonic() - start
(case / "result.json").write_text(json.dumps(out, indent=2))
print(out["status"], out.get("error", ""), flush=True)
