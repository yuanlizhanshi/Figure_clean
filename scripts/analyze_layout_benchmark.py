"""Summarize a bounded layout benchmark, including real root-cause classes."""

import argparse
import collections
import json
from pathlib import Path


def load(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError):
        return None


def classify(row, export_report, v2_report):
    if row.get("export_status") != "EXPORT_PASS":
        return "export_failure"
    quality = (export_report or {}).get("quality_status") or row.get("quality_status")
    if quality == "FAILED":
        return "contract_failure"
    if (export_report or {}).get("layout_status") == "FALLBACK" or row.get("layout_status") == "FALLBACK":
        return "layout_fallback_still_exported"
    if quality == "PASS" or (not quality and not (export_report or {}).get("warnings")):
        return "pass_clean"
    return "pass_with_warnings"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    rows = [json.loads(line) for line in (args.output / "results.jsonl").read_text().splitlines()]
    summary = []
    for index, row in enumerate(rows):
        folder = args.output / f"sample-{index:03d}"
        export_report = load(next(iter(sorted(folder.glob("*.report.json"))), "/nonexistent"))
        v2_candidates = sorted(folder.glob("cache/*/*/layout-v2-report.json"))
        v2_report = load(v2_candidates[-1]) if v2_candidates else None
        semantic = (v2_report or {}).get("semantic_completeness", {})
        semantics = (v2_report or {}).get("semantics", {})
        validation = (v2_report or {}).get("validation", {})
        summary.append(
            dict(
                index=index,
                input=row["input"],
                export_status=row.get("export_status"),
                quality_status=(export_report or {}).get("quality_status") or row.get("quality_status"),
                layout_status=(export_report or {}).get("layout_status") or row.get("layout_status"),
                category=classify(row, export_report, v2_report),
                scaling_compliance=(export_report or {}).get("scaling_compliance") or row.get("scaling_compliance"),
                typography_compliance=(export_report or {}).get("typography_compliance")
                or row.get("typography_compliance"),
                scientific_integrity=(export_report or {}).get("scientific_integrity")
                or row.get("scientific_integrity"),
                layout_quality=(export_report or {}).get("layout_quality") or row.get("layout_quality"),
                tick_adjustment=(v2_report or {}).get("tick_adjustment"),
                error_type=row.get("error_type"),
                error=row.get("error"),
                seconds=row.get("seconds"),
                engine=(v2_report or {}).get("engine"),
                regions=semantic.get("regions"),
                classified_texts=semantic.get("classified_texts"),
                total_texts=semantic.get("total_texts"),
                semantic_status=semantic.get("status"),
                initial_conflicts=(v2_report or {}).get("layout_quality", {}).get("initial_conflicts"),
                initial_overflow=(v2_report or {}).get("layout_quality", {}).get("initial_overflow"),
                conflicts=len(validation.get("conflicts") or []),
                existing_overlaps=len(validation.get("existing_overlaps") or []),
                overflow=len(validation.get("overflow") or []),
                semantic_issues=semantics.get("issues") or [],
                semantic_passed=semantics.get("passed"),
                max_text_shift_pt=semantics.get("max_text_shift_pt"),
                annotation=(v2_report or {}).get("annotation"),
                transactions=[
                    t for t in (v2_report or {}).get("transactions", []) if t.get("status") != "not_applicable"
                ],
                warnings=(export_report or {}).get("warnings") or row.get("warnings") or [],
            )
        )
    counts = collections.Counter(item["category"] for item in summary)
    statuses = collections.Counter(
        (item["export_status"], item["quality_status"], item["layout_status"]) for item in summary
    )
    semantic = collections.Counter(item["semantic_status"] for item in summary)
    def residual_count(quality):
        if not quality:
            return 0
        return sum(
            (panel.get("residual_conflicts") or 0) + (panel.get("residual_overflow") or 0)
            for panel in (quality.get("panels") or [])
            if panel
        )

    def exported_glyph_count(quality):
        if not quality:
            return 0
        return (quality.get("residual_exported_glyph_conflicts") or 0) + (
            quality.get("residual_artboard_overflow") or 0
        )

    residual = sum(residual_count(item["layout_quality"]) for item in summary)
    exported_residual = sum(exported_glyph_count(item["layout_quality"]) for item in summary)
    tick_groups = [
        group
        for item in summary
        for group in ((item["tick_adjustment"] or {}).get("groups") or [])
        if group.get("status") != "unchanged"
    ]
    classified = sum(item["classified_texts"] or 0 for item in summary)
    total_texts = sum(item["total_texts"] or 0 for item in summary)
    regions = sorted(item["regions"] or 0 for item in summary)
    committed = sum(
        1
        for item in summary
        for transaction in item["transactions"]
        if transaction.get("status") == "committed"
    )
    annotation_moves = sum(
        (item["annotation"] or {}).get("moved") or 0 for item in summary
    )
    times = sorted(item["seconds"] or 0 for item in summary)
    print(f"samples: {len(summary)}")
    print(f"statuses: {dict(statuses)}")
    print(f"categories: {dict(counts)}")
    initial = sum(
        ((item.get("initial_conflicts") or 0) + (item.get("initial_overflow") or 0)) for item in summary
    )
    print(
        f"layout conflicts/overflow before→after: {initial}→{residual}; "
        f"exported-glyph residual pairs: {exported_residual}; "
        f"tick groups adjusted/limited: {len(tick_groups)}"
    )
    print(f"semantic: {dict(semantic)}; text classification {classified}/{total_texts} "
          f"({classified / max(1, total_texts):.3f})")
    print(
        f"regions median={regions[len(regions)//2] if regions else 0} max={regions[-1] if regions else 0}; "
        f"committed transactions={committed}; annotation labels moved={annotation_moves}"
    )
    if times:
        print(
            f"time P50={times[len(times)//2]:.1f}s P95={times[min(len(times)-1, int(len(times)*0.95))]:.1f}s "
            f"max={times[-1]:.1f}s"
        )
    for item in summary:
        if item["category"] != "pass":
            detail = item.get("error") or item.get("semantic_issues") or item.get("warnings")
            print(
                f"{item['index']:03d} {item['category']:<26} "
                f"{Path(item['input']).name[:52]:<52} {str(detail)[:140]}"
            )
    payload = dict(
        summary=summary,
        categories=dict(counts),
        statuses={str(k): v for k, v in statuses.items()},
        semantic=dict(semantic),
        text_classification=dict(classified=classified, total=total_texts),
        committed_transactions=committed,
        annotation_labels_moved=annotation_moves,
    )
    if args.json:
        args.json.write_text(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
