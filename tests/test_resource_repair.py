import io

import pikepdf
import pytest

from figureclean.pdf_validation import InvalidPDF, repair_undefined_fonts, validate_pdf_resources
from figureclean.text.glyph_parser import parse_glyphs


def damaged_pdf():
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(200, 200))
    font = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Font,
            Subtype=pikepdf.Name.Type1,
            BaseFont=pikepdf.Name("/Helvetica-Bold"),
            Encoding=pikepdf.Name("/WinAnsiEncoding"),
        )
    )
    page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(hebo=font))
    page.Contents = pdf.make_stream(b"BT /helv 12 Tf 10 100 Td (Hello) Tj ET")
    buffer = io.BytesIO()
    pdf.save(buffer)
    return buffer.getvalue()


def test_undefined_base14_alias_is_reported_without_repair():
    data = damaged_pdf()
    with pytest.raises(InvalidPDF):
        validate_pdf_resources(data)


def test_known_base14_alias_is_repaired_and_parseable():
    data = damaged_pdf()
    repaired, repairs = repair_undefined_fonts(data)
    assert repairs[0]["name"] == "/helv"
    assert repairs[0]["base_font"] == "Helvetica"
    validate_pdf_resources(repaired)
    with pikepdf.open(io.BytesIO(repaired)) as pdf:
        assert pdf.pages[0].Resources.Font.helv.BaseFont == "/Helvetica"
    glyphs = parse_glyphs(repaired)
    assert [g.unicode_text for g in glyphs] == list("Hello")
    assert all(g.provenance_confidence == 1.0 for g in glyphs)


def test_unknown_alias_is_not_invented():
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(200, 200))
    page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary())
    page.Contents = pdf.make_stream(b"BT /mystery 12 Tf 10 100 Td (Hi) Tj ET")
    buffer = io.BytesIO()
    pdf.save(buffer)
    data, repairs = repair_undefined_fonts(buffer.getvalue())
    assert repairs == []
    with pytest.raises(InvalidPDF):
        validate_pdf_resources(data)
