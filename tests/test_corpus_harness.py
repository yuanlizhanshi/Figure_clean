import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("corpus_export", ROOT / "scripts/benchmarks/corpus_export.py")
corpus = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(corpus)


def test_failure_classification_prefers_specific_causes():
    assert corpus.classify("Incomplete SI membership: {...}") == "SI_MEMBERSHIP"
    assert corpus.classify("Missing exact original font: Helvetica") == "FONT_UNRESOLVED"
    assert corpus.classify("PROOF can't write these into an Illustrator file yet") == "ANIM_OUTPUT"
    assert corpus.classify("Invalid PDF resources: undefined /Font /helv") == "INVALID_INPUT"
    assert corpus.classify("executable not found: docker") == "ENV_MISSING"
    assert corpus.classify("something unexpected") == "UNKNOWN"


def test_safe_name_is_stable_and_path_free():
    name = corpus.safe_name("Figure 1/α scan.pdf")
    assert "/" not in name and ".." not in name
    assert name == corpus.safe_name("Figure 1/α scan.pdf")
    assert name != corpus.safe_name("Figure 2/α scan.pdf")


def test_collect_pdfs_filters_by_glob(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "one.pdf").write_bytes(b"")
    (tmp_path / "two.PDF").write_bytes(b"")
    (tmp_path / "note.txt").write_text("x")
    assert [p.name for p in corpus.collect_pdfs(tmp_path)] == ["one.pdf", "two.PDF"]
    assert [p.name for p in corpus.collect_pdfs(tmp_path, "a/*.pdf")] == ["one.pdf"]


def test_output_inside_source_is_refused(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "input.pdf").write_bytes(b"")
    with pytest.raises(SystemExit):
        corpus.main(
            [
                "--source",
                str(source),
                "--output",
                str(source / "results"),
                "--workers",
                "1",
            ]
        )


def test_summary_counts_and_stage_medians(tmp_path):
    rows = [
        {
            "relative_path": "a.pdf",
            "status": "pass",
            "failure_class": "",
            "wall_seconds": "2.0",
            "stage_seconds": '{"writer": 1.0}',
        },
        {
            "relative_path": "b.pdf",
            "status": "fail",
            "failure_class": "FONT_UNRESOLVED",
            "wall_seconds": "3.0",
            "stage_seconds": "",
        },
    ]
    summary = corpus.summary_for(rows, tmp_path, tmp_path, {}, True, 5)
    assert summary["passed"] == 1
    assert summary["failure_classes"] == {"FONT_UNRESOLVED": 1}
    assert summary["wall_seconds"]["median"] == 2.0
    assert summary["stage_median_seconds"] == {"writer": 1.0}
