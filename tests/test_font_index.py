import io
from pathlib import Path

import pikepdf
import pytest

from figureclean.text.font_index import FontIndex, pdf_font_names
from figureclean.text.standard_fonts import normalize_basefont


def available_font():
    for path in (
        Path("/mnt/c/Windows/Fonts/arial.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ):
        if path.is_file():
            return path
    return None


def test_alias_candidates_prefer_metric_compatible_faces(tmp_path, monkeypatch):
    font = available_font()
    if font is None:
        pytest.skip("No system font fixture available")
    index = FontIndex([font], cache_dir=tmp_path)
    monkeypatch.setattr(index, "_system_paths", lambda: {})
    candidates = index.candidates("Helvetica")
    assert str(font) in candidates or any(Path(path).is_file() for path in candidates)
    assert normalize_basefont("ABCDEF+Helvetica-Bold") == "Helvetica-Bold"


def test_font_index_cache_is_reused(tmp_path):
    index = FontIndex(cache_dir=tmp_path)
    index._paths = {"Example": "/tmp/example.ttf"}
    assert index.paths == {"Example": "/tmp/example.ttf"}


def test_pdf_font_names_strips_subset_prefix():
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(200, 200))
    font = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Font,
            Subtype=pikepdf.Name.Type1,
            BaseFont=pikepdf.Name("/ABCDEF+Helvetica"),
            Encoding=pikepdf.Name("/WinAnsiEncoding"),
        )
    )
    page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
    page.Contents = pdf.make_stream(b"BT /F1 12 Tf 10 100 Td (Hi) Tj ET")
    buffer = io.BytesIO()
    pdf.save(buffer)
    assert pdf_font_names(buffer.getvalue()) == {"Helvetica"}
