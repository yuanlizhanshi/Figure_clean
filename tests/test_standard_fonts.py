import io

import pikepdf
import pytest

from figureclean.text.font_metrics import unicode_map, width_table
from figureclean.text.glyph_parser import parse_glyphs
from figureclean.text.standard_fonts import CORE_FILE, core_font, unicode_for_names, winansi_names


def base14_pdf(basefont, content, encoding="/WinAnsiEncoding", differences=None, subtype="/Type1", **extra):
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(200, 200))
    font = pikepdf.Dictionary(
        Type=pikepdf.Name.Font, Subtype=pikepdf.Name(subtype), BaseFont=pikepdf.Name(basefont)
    )
    if differences:
        font.Encoding = pikepdf.Dictionary(
            Type=pikepdf.Name.Encoding,
            BaseEncoding=pikepdf.Name(encoding) if encoding else None,
            Differences=pikepdf.Array(differences),
        )
    elif encoding:
        font.Encoding = pikepdf.Name(encoding)
    font.update(extra)
    page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=pdf.make_indirect(font)))
    page.Contents = pdf.make_stream(content.encode("latin1") if isinstance(content, str) else content)
    buffer = io.BytesIO()
    pdf.save(buffer)
    return buffer.getvalue()


def test_all_core_afms_parse():
    assert len(CORE_FILE) == 14
    for name in CORE_FILE:
        assert core_font(name) is not None


def test_helvetica_metrics_match_adobe_afm():
    helvetica = core_font("Helvetica")
    assert helvetica.widths_by_code[ord("A")] == 667
    assert helvetica.widths_by_code[ord("d")] == 556
    assert helvetica.widths_by_name["space"] == 278


def test_symbol_metrics_and_unicode():
    symbol = core_font("Symbol")
    assert symbol.widths_by_code[108] == 549
    pdf = base14_pdf("/Symbol", "BT /F1 12 Tf 10 100 Td (l) Tj ET", encoding=None)
    with pikepdf.open(io.BytesIO(pdf)) as document:
        font = document.pages[0].Resources.Font.F1
        assert width_table(font)[0][108] == 549
        assert unicode_map(font)[108] == "λ"


def test_standard_encoding_maps_differences():
    names = winansi_names()
    assert names[0x2D] == "hyphen"
    assert unicode_for_names({0x2D: "hyphen"})[0x2D] == "-"
    pdf = base14_pdf(
        "/Helvetica",
        "BT /F1 12 Tf 10 100 Td (B) Tj ET",
        differences=[66, pikepdf.Name("/minus")],
    )
    with pikepdf.open(io.BytesIO(pdf)) as document:
        font = document.pages[0].Resources.Font.F1
        assert unicode_map(font)[66] == "−"
        assert width_table(font)[0][66] == 584


def test_base14_without_widths_recovers_source_provenance():
    pdf = base14_pdf("/Helvetica", "BT /F1 12 Tf 10 100 Td (Hello) Tj ET")
    glyphs = parse_glyphs(pdf)
    assert [g.unicode_text for g in glyphs] == list("Hello")
    assert all(g.provenance_confidence == 1.0 for g in glyphs)
    assert glyphs[1].advance_width == pytest.approx(0.556 * 12)
    assert glyphs[3].source_operator_id is not None


def test_symbol_without_tounicode_is_mapped():
    pdf = base14_pdf("/Symbol", "BT /F1 12 Tf 10 100 Td (l) Tj ET", encoding=None)
    glyphs = parse_glyphs(pdf)
    assert [g.unicode_text for g in glyphs] == ["λ"]
    assert glyphs[0].provenance_confidence == 1.0


def test_unmapped_simple_font_falls_back_to_position():
    pdf = base14_pdf(
        "/Helvetica",
        "BT /F1 12 Tf 10 100 Td (B) Tj ET",
        differences=[66, pikepdf.Name("/customglyphname")],
    )
    glyphs = parse_glyphs(pdf)
    assert len(glyphs) == 1
    assert glyphs[0].provenance_confidence == 0.5
    assert glyphs[0].unicode_source == "trace"


def test_type0_without_descendant_fonts_returns_none():
    pdf = base14_pdf(
        "/Custom", "", encoding="/Identity-H", subtype="/Type0"
    )
    with pikepdf.open(io.BytesIO(pdf)) as document:
        font = document.pages[0].Resources.Font.F1
        assert width_table(font) is None


def test_type0_non_identity_encoding_returns_none():
    pdf = base14_pdf(
        "/Custom", "", encoding="/Identity-V", subtype="/Type0"
    )
    with pikepdf.open(io.BytesIO(pdf)) as document:
        font = document.pages[0].Resources.Font.F1
        assert width_table(font) is None
