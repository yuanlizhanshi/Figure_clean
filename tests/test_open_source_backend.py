"""Failure isolation and no-Adobe contract for the optional open-source adapter."""

import io
import os
import subprocess

import pikepdf
import pymupdf
import pytest

from figureclean import CleanConfig, FigureCleaner
from figureclean.backends.scientific import assess, dependencies


def make_pdf(text="Hello", size=10):
    d = pymupdf.open()
    p = d.new_page(width=200, height=100)
    p.insert_text((20, 40), text, fontsize=size)
    return d.tobytes()


def test_style_or_text_loss_is_rejected():
    config = CleanConfig(validation_dpis=(72,))
    original = make_pdf()
    assert assess(original, original, config)[0]
    assert not assess(original, make_pdf(size=8), config)[0]
    assert not assess(original, make_pdf("Helo"), config)[0]


def test_missing_optional_dependency_is_explicit(monkeypatch):
    monkeypatch.setenv("FIGURECLEAN_INKSCAPE", "/does/not/exist")
    with pytest.raises(ValueError, match="FIGURECLEAN_INKSCAPE"):
        dependencies()


def test_native_backend_does_not_invoke_external_app(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("external application called")

    monkeypatch.setattr(subprocess, "run", forbidden)
    FigureCleaner.from_bytes(make_pdf()).clean(CleanConfig(merge_text=False))


@pytest.mark.skipif(not os.environ.get("FIGURECLEAN_SI_PATH"), reason="optional upstream install required")
@pytest.mark.parametrize("validate", [True, False])
def test_real_scientific_backend_preserves_unselected_page_and_avoids_adobe(monkeypatch, validate):
    run = subprocess.run
    calls = []

    def checked(args, *a, **kw):
        assert not any(
            name in str(args).lower() for name in ("powershell", "illustrator", "cscript", "wscript")
        )
        calls.append(args)
        return run(args, *a, **kw)

    monkeypatch.setattr(subprocess, "run", checked)
    with pikepdf.open(io.BytesIO(make_pdf())) as pdf:
        with pikepdf.open(io.BytesIO(make_pdf("Untouched"))) as other:
            pdf.pages.append(other.pages[0])
        buf = io.BytesIO()
        pdf.save(buf)
    data = buf.getvalue()
    result = FigureCleaner.from_bytes(data).clean(
        CleanConfig(backend="scientific_inkscape", pages=[0], validation_dpis=(72,), validation=validate)
    )
    assert calls
    assert len(result.report["backend"]["pages"]) == 1
    assert result.report["backend"]["pages"][0]["logical_text_objects"]
    with pymupdf.open(stream=result.data, filetype="pdf") as output:
        assert len(output) == 2
        assert output[1].get_text().strip() == "Untouched"
    assert result.report["backend"]["adobe_invoked"] is False
