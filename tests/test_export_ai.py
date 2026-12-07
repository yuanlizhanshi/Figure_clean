"""Native CLI contract and source-file protection."""

import subprocess
import sys
import pytest
from figureclean.backends.proof_export import export_ai, native_check


def test_refuses_source_overwrite(tmp_path):
    source = tmp_path / "original.pdf"
    source.write_bytes(b"original")
    with pytest.raises(ValueError, match="different files"):
        export_ai(source, source)
    with pytest.raises(ValueError, match="different files"):
        export_ai(source, tmp_path / "out.ai", report=source)
    assert source.read_bytes() == b"original"


def test_module_cli_available():
    result = subprocess.run(
        [sys.executable, "-m", "figureclean.cli", "export-ai", "--help"], capture_output=True, text=True
    )
    assert result.returncode == 0
    assert "one-based" in result.stdout


def test_invalid_export_options_are_rejected(tmp_path):
    source = tmp_path / "original.pdf"
    source.write_bytes(b"original")
    with pytest.raises(ValueError, match="font_discovery"):
        export_ai(source, tmp_path / "out.ai", font_discovery="maybe")
    with pytest.raises(ValueError, match="repair_resources"):
        export_ai(source, tmp_path / "out.ai", repair_resources="maybe")


def test_ordinary_pdf_is_not_native_ai(tmp_path):
    import pymupdf

    path = tmp_path / "renamed.ai"
    with pymupdf.open() as doc:
        doc.new_page().insert_text((20, 30), "Hello world")
        doc.save(path)
    with pytest.raises((AttributeError, ValueError)):
        native_check(path, 1)
