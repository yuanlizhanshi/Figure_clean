"""Downloads must match the current project and the verified output bytes."""

import json

import pytest

from figureclean.artifacts import register_export, validate_download


def export_files(workspace):
    (workspace / "sample.ai").write_bytes(b"synthetic writer output")
    (workspace / "sample.png").write_bytes(b"preview")
    (workspace / "sample.report.json").write_text(json.dumps({"glyph_validation": {"passed": True}}))


def test_revision_and_bytes_are_required(tmp_path):
    export_files(tmp_path)
    project = {"revision": 1}
    register_export(tmp_path, "sample", project)
    validate_download(tmp_path, "sample.ai", project)
    with pytest.raises(ValueError, match="Project changed"):
        validate_download(tmp_path, "sample.ai", {"revision": 2})
    (tmp_path / "sample.ai").write_bytes(b"changed")
    with pytest.raises(ValueError, match="integrity"):
        validate_download(tmp_path, "sample.ai", project)


def test_unverified_output_cannot_publish(tmp_path):
    export_files(tmp_path)
    (tmp_path / "sample.report.json").write_text("{}")
    with pytest.raises(ValueError, match="validation"):
        register_export(tmp_path, "sample", {})
    with pytest.raises(ValueError, match="manifest"):
        validate_download(tmp_path, "sample.ai", {})
