"""Audit tick attachments independently of annotation overlap metrics."""

import json
from pathlib import Path
import sys

folder = Path(sys.argv[1])
reference = json.loads((folder / "reference.report.json").read_text())
original = {t["id"]: t for t in reference["texts"] if t.get("tick_reference_bounds_pt")}
rows = []
for path in sorted(folder.glob("w*-smart.report.json")):
    report = json.loads(path.read_text())
    ratio = report["final_size_pt"][0] / reference["final_size_pt"][0]
    ticks = []
    for text in report["texts"]:
        if text["id"] not in original:
            continue
        before = original[text["id"]]
        drift = max(abs(a - b * ratio) for a, b in zip(text["anchor_pt"], before["anchor_pt"]))
        tick_drift = max(
            abs(a - b * ratio)
            for a, b in zip(text["tick_reference_bounds_pt"], before["tick_reference_bounds_pt"])
        )
        bounds = text["bbox_pt"]
        overflow = (
            bounds[0] < 0
            or bounds[1] < 0
            or bounds[2] > report["final_size_pt"][0]
            or bounds[3] > report["final_size_pt"][1]
        )
        ticks.append(
            dict(
                id=text["id"],
                text=text["text"],
                kind=text["anchor_kind"],
                attachment_drift_pt=drift,
                tick_geometry_drift_pt=tick_drift,
                outside_page=overflow,
            )
        )
    assert len(ticks) == len(original) == 8
    assert max(t["attachment_drift_pt"] for t in ticks) < 1e-8
    assert max(t["tick_geometry_drift_pt"] for t in ticks) < 1e-8
    assert report["glyph_validation"]["passed"]
    rows.append(dict(file=path.name, ticks=ticks, native_glyph_validation=report["glyph_validation"]))
(folder / "tick-audit.json").write_text(json.dumps(rows, indent=2))
print(f"{len(rows)} configurations; {sum(len(r['ticks']) for r in rows)} tick attachments verified")
