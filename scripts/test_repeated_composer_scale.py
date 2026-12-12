"""Check repeated Composer width changes preserve width and font constraints."""

import argparse
import json
import shutil
from pathlib import Path

MM = 72 / 25.4


def min_fonts(panel_result):
    """Body size, not superscript/subscript script spans."""
    tick, other = [], []
    for text in panel_result.get("texts", []):
        size = text.get("final_body_size_pt")
        if not size:
            continue
        (tick if text.get("role") == "tick_label" else other).append(size)
    return dict(min_tick_pt=min(tick) if tick else None, min_other_pt=min(other) if other else None)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--minimum-font", type=float, default=6)
    parser.add_argument("--samples", type=int, default=2)
    args = parser.parse_args()
    from figureclean.composer import FigureComposer

    paths = json.loads(args.manifest.read_text())[: args.samples]
    results = []
    for index, path in enumerate(paths):
        workspace = args.output / f"repeat-{index}"
        if workspace.exists():
            shutil.rmtree(workspace)
        workspace.mkdir(parents=True)
        composer = FigureComposer(workspace=workspace)
        panel = composer.add_pdf(path, width_mm=183)
        panel["mode"] = "scientific"
        panel["typography_config"] = {
            "mode": "proportional",
            "min_font_size_pt": args.minimum_font,
            "preferred_tick_font_size_pt": args.minimum_font,
            "min_tick_font_size_pt": 5.0,
            "allow_tick_font_reduction": True,
        }
        panel["layout_config"] = {
            "mode": "fixed_width",
            "allow_size_expansion": False,
            "engine": "v2",
        }
        record = dict(input=path, steps=[])
        for width_mm in (183, 89, 183, 89):
            panel["width_pt"] = width_mm * MM
            panel["formatting_width_pt"] = width_mm * MM
            composer.validate()
            _, preview = composer.preview_panel(panel)
            panel["height_pt"] = preview["final_size_pt"][1]
            report = composer.export_ai(workspace / f"width-{width_mm}-{len(record['steps'])}.ai")
            panel_result = report["panels"][0]["result"]
            actual_mm = panel_result["final_size_pt"][0] / MM
            fonts = min_fonts(panel_result)
            step = dict(
                requested_mm=width_mm,
                final_width_mm=actual_mm,
                width_error_mm=abs(actual_mm - width_mm),
                layout_status=report["layout_status"],
                warnings=report["warnings"],
                **fonts,
            )
            record["steps"].append(step)
            print(
                f"{Path(path).name[:40]:<40} {width_mm:>5.1f}mm → {actual_mm:8.4f}mm "
                f"layout={report['layout_status']} other={fonts.get('min_other_pt')} "
                f"tick={fonts.get('min_tick_pt')}"
            )
        results.append(record)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "results.json").write_text(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
