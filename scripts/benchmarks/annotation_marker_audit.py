"""Verify synthetic scientific markers against independently generated truth."""

import json
from pathlib import Path
import pymupdf
from figureclean.fidelity import verify_marker_centers, verify_marker_paints

base = Path(".figureclean-work/annotation-synthetic")
rows = []
for folder in sorted(base.iterdir()):
    if not (folder / "ground-truth.json").exists():
        continue
    truth = json.loads((folder / "ground-truth.json").read_text())
    r = json.loads((folder / "smart.report.json").read_text())
    points = truth["points"] if folder.name != "raster" else []
    colors = [[0.5, 0.7, 0.8, 0.4]] * len(points)
    points = points + [x["data_endpoint"] for x in truth["labels"]]
    colors += [[0.8, 0.2, 0.1, 1.0]] * len(truth["labels"])
    centers = [[p[i] * r["scale"] + r["offset_pt"][i] for i in (0, 1)] for p in points]
    with pymupdf.open(folder / "smart.ai") as doc:
        rows.append(
            dict(
                kind=folder.name,
                centers=verify_marker_centers(doc[0], centers),
                paint=verify_marker_paints(doc[0], centers, colors),
            )
        )
(base / "marker-audit.json").write_text(json.dumps(rows, indent=2))
for row in rows:
    print(row["kind"], row["centers"], row["paint"])
