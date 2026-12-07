"""Completed subprocesses must not be confused with validated fidelity."""

import json
import pytest

from figureclean.audit import StageAudit


def test_execution_and_partial_checks_do_not_certify_pipeline(tmp_path):
    path = tmp_path / "audit.json"
    audit = StageAudit(path)
    assert audit.run("geometry_adapter", lambda: 42) == 42
    audit.check("geometry_adapter", "membership", "PASS", {"characters": 12})
    report = json.loads(path.read_text())
    assert report["quality_status"] == "UNVERIFIED"
    assert report["stages"]["illustrator_reopen"]["execution"] == "not_run"
    assert report["stages"]["geometry_adapter"]["execution"] == "completed"


def test_failure_is_durable_and_retains_original_exception(tmp_path):
    path = tmp_path / "audit.json"
    audit = StageAudit(path)
    with pytest.raises(ValueError, match="missing glyph"):
        with audit.stage("geometry_adapter"):
            raise ValueError("missing glyph")
    report = json.loads(path.read_text())
    assert report["first_failed_stage"] == "geometry_adapter"
    assert report["quality_status"] == "FAILED"
    assert report["stages"]["proof_native_writer"]["execution"] == "not_run"


def test_repeated_substages_accumulate_timing(tmp_path):
    audit = StageAudit(tmp_path / "audit.json")
    audit.run("scientific_inkscape_import", lambda: None)
    audit.run("scientific_inkscape_import", lambda: None)
    entry = audit.report["stages"]["scientific_inkscape_import"]
    assert len(entry["runs"]) == 2
    assert entry["seconds"] == sum(run["seconds"] for run in entry["runs"])


def test_successful_retry_preserves_attempt_history_without_false_failure(tmp_path):
    audit = StageAudit(tmp_path / "audit.json")
    with pytest.raises(ValueError):
        audit.run("geometry_adapter", lambda: (_ for _ in ()).throw(ValueError("retry")))
    audit.run("geometry_adapter", lambda: None)
    stage = audit.report["stages"]["geometry_adapter"]
    assert [run["execution"] for run in stage["runs"]] == ["failed", "completed"]
    assert stage["runs"][0]["error"] == "retry"
    assert stage["runs"][0]["error_type"] == "ValueError"
    assert audit.report["quality_status"] == "UNVERIFIED"
    assert "first_failed_stage" not in audit.report
