"""Score V2 structure recovery against known synthetic figure geometry."""

import argparse
import json
import shutil
from pathlib import Path


def area(b):
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def iou(a, b):
    inter = max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0.0, min(a[3], b[3]) - max(a[1], b[1])
    )
    union = area(a) + area(b) - inter
    return inter / union if union else 0.0


ROLE_ALIASES = {
    "ColorbarTitle": {
        "ColorbarLabel",
        "LegendText",
        "RightYAxisTitle",
        "YAxisTitle",
        "RightYTickLabel",
    },
    "LegendTitle": {"LegendText"},
    "Legend": {"LegendText"},
    "XTickLabel": {"XTickLabel", "Annotation"},
    "YTickLabel": {"YTickLabel", "RightYTickLabel", "Annotation"},
}


def role_matches(expected, actual):
    return actual == expected or actual in ROLE_ALIASES.get(expected, set())


def evaluate_case(pdf, truth, workspace, width_mm=80):
    from figureclean.composer import FigureComposer

    if workspace.exists():
        shutil.rmtree(workspace)
    workspace.mkdir(parents=True)
    composer = FigureComposer(workspace=workspace)
    panel = composer.add_pdf(pdf, width_mm=width_mm)
    panel["mode"] = "scientific"
    panel["layout_config"] = {
        "mode": "fixed_width",
        "allow_size_expansion": False,
        "engine": "v2",
        "v2": {"optimize_annotations": True},
    }
    composer.validate()
    export = None
    error = None
    try:
        # Match the Composer contract: preview reconciles a layout-grown height
        # before the artboard snapshot is exported.
        _, preview = composer.preview_panel(panel)
        panel["height_pt"] = preview["final_size_pt"][1]
        export = composer.export_ai(workspace / "figure.ai")
    except Exception as exc:  # recorded, never treated as a pass
        error = f"{type(exc).__name__}: {exc}"
    reports = sorted(workspace.glob("cache/*/*/layout-v2-report.json"))
    report = json.loads(reports[-1].read_text()) if reports else {}
    nodes = (report.get("semantic_graph") or {}).get("nodes", {})
    plots = [
        node
        for node in nodes.values()
        if node["role"] in ("Plot", "Heatmap", "RasterPlot", "CategoricalPlot", "InsetPlot")
    ]
    matches = []
    for expected in truth["axes"]:
        scored = sorted(
            [(iou(expected["bbox_pt"], node.get("original_bounds") or []), node) for node in plots],
            key=lambda item: -item[0],
        )
        best = scored[0] if scored else (0.0, None)
        matches.append(
            dict(
                gt=expected["id"],
                role=expected["role"],
                matched=best[1]["id"] if best[1] else None,
                matched_role=best[1]["role"] if best[1] else None,
                iou=best[0],
            )
        )
    matched_ids = {item["matched"] for item in matches if item["iou"] >= 0.5}
    precision = (
        sum(1 for node in plots if node["id"] in matched_ids) / len(plots) if plots and matches else None
    )
    recall = (
        sum(1 for item in matches if item["iou"] >= 0.5) / len(matches) if matches else None
    )
    def normalize(value):
        return (
            (value or "")
            .replace("−", "-")
            .replace("–", "-")
            .replace("—", "-")
            .strip()
        )

    text_nodes = [n for n in nodes.values() if n.get("metadata", {}).get("kind") == "text"]
    by_text = {}
    for node in text_nodes:
        by_text.setdefault(normalize(node["metadata"].get("text", "")), []).append(node["role"])
    role_results = []
    for expected in truth.get("texts", []):
        values = by_text.get(normalize(expected["text"]))
        if not values:
            role_results.append(dict(text=expected["text"], expected=expected["role"], actual=None, ok=False))
            continue
        ok = any(role_matches(expected["role"], actual) for actual in values)
        role_results.append(
            dict(text=expected["text"], expected=expected["role"], actual=values, ok=ok)
        )
    role_accuracy = sum(item["ok"] for item in role_results) / max(1, len(role_results))
    return dict(
        pdf=str(pdf),
        export_status=(export or {}).get("export_status", "EXPORT_FAILED"),
        layout_status=(export or {}).get("layout_status"),
        error=error,
        semantic=report.get("semantic_completeness", {}).get("status"),
        classified=report.get("semantic_completeness", {}).get("classified_texts"),
        total=report.get("semantic_completeness", {}).get("total_texts"),
        regions=len(plots),
        structure_recall=recall,
        structure_precision=precision,
        text_role_accuracy=role_accuracy,
        axes=matches,
        roles=role_results,
        report_path=str(reports[-1]) if reports else None,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--ground-truth",
        type=Path,
        default=Path(".figureclean-work/layout-v2/synthetic/ground_truth.json"),
    )
    parser.add_argument(
        "--output", type=Path, default=Path(".figureclean-work/layout-v2/synthetic/results.json")
    )
    parser.add_argument("--width-mm", type=float, default=80)
    args = parser.parse_args()
    truths = json.loads(args.ground_truth.read_text())
    root = args.output.parent / "workspaces"
    results = []
    for truth in truths:
        result = evaluate_case(Path(truth["pdf"]), truth, root / Path(truth["pdf"]).stem, args.width_mm)
        results.append(result)
        recall = "n/a" if result["structure_recall"] is None else f"{result['structure_recall']:.2f}"
        precision = (
            "n/a" if result["structure_precision"] is None else f"{result['structure_precision']:.2f}"
        )
        print(
            f"{Path(truth['pdf']).stem:<24} export={result['export_status']:<13} "
            f"layout={str(result['layout_status']):<16} semantic={str(result['semantic']):<15} "
            f"recall={recall} precision={precision} roles={result['text_role_accuracy']:.2f}"
        )
        if result["error"]:
            print("  error:", result["error"][:300])
        for item in result["roles"]:
            if not item["ok"]:
                print(f"  role miss: {item['text']!r} expected={item['expected']} actual={item['actual']}")
        for item in result["axes"]:
            if item["iou"] < 0.5:
                print(f"  axes miss: {item['gt']} iou={item['iou']:.2f} matched={item['matched']}")
    args.output.write_text(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
