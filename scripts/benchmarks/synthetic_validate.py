"""Convert generated fixtures and check independently registered data centers."""

import argparse
import hashlib
import json
from pathlib import Path
import time
import traceback

import pymupdf
from figureclean import FigureComposer
from figureclean.fidelity import path_snapshot, compare_path_snapshots, verify_marker_centers
from figureclean.fidelity import verify_marker_paints


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    records = []
    for record in json.loads(args.manifest.read_text()):
        source = args.manifest.parent / record["path"]
        truth = json.loads((args.manifest.parent / record["ground_truth"]).read_text())
        case = args.output / source.stem
        case.mkdir(exist_ok=True)
        started = time.monotonic()
        report = dict(source=record, quality_status="UNVERIFIED")
        try:
            if hashlib.sha256(source.read_bytes()).hexdigest() != record["sha256"]:
                raise ValueError("Synthetic source differs from its registered hash")
            with pymupdf.open(source) as original:
                width, height = original[0].rect.width, original[0].rect.height
                original_paths = path_snapshot(original[0])
                report["source_marker_check"] = verify_marker_centers(original[0], truth["marker_centers_pt"])
                if "marker_fill_rgba" in truth:
                    report["source_paint_check"] = verify_marker_paints(
                        original[0], truth["marker_centers_pt"], truth["marker_fill_rgba"]
                    )
            fig = FigureComposer(workspace=case / "work")
            panel = fig.add_pdf(source, width_mm=width * 25.4 / 72, x_mm=0, y_mm=0)
            _, prepared = fig.prepare_panel(panel)
            panel["width_pt"], panel["height_pt"] = prepared["final_size_pt"]
            fig.project["artboard"].update(width_pt=width, height_pt=height, margin_pt=0)
            output = case / "result.ai"
            fig.export_ai(output)
            with pymupdf.open(output) as native:
                report["native_marker_check"] = verify_marker_centers(native[0], truth["marker_centers_pt"])
                if "marker_fill_rgba" in truth:
                    report["native_paint_check"] = verify_marker_paints(
                        native[0], truth["marker_centers_pt"], truth["marker_fill_rgba"]
                    )
                report["path_check"] = compare_path_snapshots(original_paths, path_snapshot(native[0]))
            report["conversion"] = "PASS"
            report["glyph_validation"] = json.loads(output.with_suffix(".report.json").read_text())[
                "glyph_validation"
            ]
            report["coverage_gaps"] = [
                "Illustrator reopen not run",
                "Complete per-object style and text provenance not yet validated",
            ]
        except Exception as error:
            report.update(conversion="FAILED", error=str(error), error_type=type(error).__name__)
            (case / "traceback.txt").write_text(traceback.format_exc())
        report["seconds"] = time.monotonic() - started
        (case / "report.json").write_text(json.dumps(report, indent=2))
        records.append(report)
        print(source.name, report["conversion"], report.get("error", ""), flush=True)
    (args.output / "report.json").write_text(json.dumps(records, indent=2))


if __name__ == "__main__":
    main()
