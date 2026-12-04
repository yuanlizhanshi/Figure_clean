import io

import pikepdf
import pytest

from figureclean import CleanConfig, FigureCleaner
from figureclean.parsers.svg_parser import parse_svg


def test_roundtrip_and_exports(make_pdf, tmp_path):
    data = make_pdf("0 g 10 10 30 30 re f")
    source = tmp_path / "input.pdf"
    source.write_bytes(data)
    result = FigureCleaner(source).clean()
    assert result.data == data
    with pytest.raises(ValueError):
        result.export_pdf(source)
    assert parse_svg(result.export_svg()).get("width") == "200.0pt"
    assert b"original_stats" in result.export_report()


def test_page_selection(make_pdf):
    with pikepdf.open(io.BytesIO(make_pdf("1 g 0 0 200 200 re f"))) as pdf:
        pdf.pages.append(pdf.pages[0])
        out = io.BytesIO()
        pdf.save(out)
    result = FigureCleaner.from_bytes(out.getvalue()).clean(CleanConfig(pages=[1]))
    assert result.cleaned_stats["path_objects"] == 1
    with pikepdf.open(io.BytesIO(result.data)) as pdf:
        assert b"f" in pdf.pages[0].Contents.read_bytes()
        assert b"f" not in pdf.pages[1].Contents.read_bytes()
