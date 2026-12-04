"""Encoding regressions use synthetic fonts, with no Adobe/system-font dependency."""

import io

import pikepdf
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

from figureclean.text.font_resources import canonicalize_text_stream, unify_subsets
from figureclean.text.glyph_parser import parse_glyphs
from figureclean.text.validation import match_glyphs


def fixture_pdf():
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(200, 100))
    fonts = pikepdf.Dictionary()
    for key, char, glyphname in [("F1", "H", "H"), ("F2", "2", "two")]:
        builder = FontBuilder(1000, isTTF=True)
        order = [".notdef", glyphname]
        builder.setupGlyphOrder(order)
        builder.setupCharacterMap({ord(char): glyphname})
        glyphs = {}
        for name in order:
            pen = TTGlyphPen(None)
            if name != ".notdef":
                pen.moveTo((0, 0))
                pen.lineTo((500, 0))
                pen.lineTo((500, 700))
                pen.lineTo((0, 700))
                pen.closePath()
            glyphs[name] = pen.glyph()
        builder.setupGlyf(glyphs)
        builder.setupHorizontalMetrics({name: (600, 0) for name in order})
        builder.setupHorizontalHeader(ascent=800, descent=-200)
        builder.setupNameTable(
            dict(
                familyName="EncodingTest", styleName="Regular", fullName="EncodingTest", psName="EncodingTest"
            )
        )
        builder.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
        builder.setupPost()
        builder.setupMaxp()
        buf = io.BytesIO()
        builder.save(buf)
        desc = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.FontDescriptor,
                FontName=pikepdf.Name("/AAAAAA+EncodingTest"),
                Flags=32,
                FontBBox=pikepdf.Array([0, 0, 500, 700]),
                ItalicAngle=0,
                Ascent=800,
                Descent=-200,
                CapHeight=700,
                StemV=80,
                FontFile2=pdf.make_stream(buf.getvalue()),
            )
        )
        cmap = f"1 begincodespacerange <00> <FF> endcodespacerange 1 beginbfchar <{ord(char):02x}> <{ord(char):04x}> endbfchar"
        fonts["/" + key] = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Font,
                Subtype=pikepdf.Name.TrueType,
                BaseFont=pikepdf.Name("/AAAAAA+EncodingTest"),
                FirstChar=ord(char),
                LastChar=ord(char),
                Widths=pikepdf.Array([600]),
                FontDescriptor=desc,
                Encoding=pikepdf.Name.WinAnsiEncoding,
                ToUnicode=pdf.make_stream(cmap.encode()),
            )
        )
    page.Resources = pikepdf.Dictionary(Font=fonts)
    page.Contents = pdf.make_stream(b"BT /F1 12 Tf 20 50 Td (H) Tj q /F2 12 Tf (2) Tj Q /F1 12 Tf (H) Tj ET")
    return pdf


def save_bytes(pdf):
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def test_merge_preserves_unicode_geometry_and_graphics_state_without_system_fonts(monkeypatch):
    import subprocess

    monkeypatch.setattr(
        subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("No Adobe/subprocess"))
    )
    pdf = fixture_pdf()
    before = save_bytes(pdf)
    report = unify_subsets(pdf, pdf.pages[0])
    assert report["modified"] == 1
    assert report["groups"][0]["implementation"] == "fontTools.merge.Merger"
    stream, _ = canonicalize_text_stream(pdf.pages[0])
    pdf.pages[0].Contents = pdf.make_stream(stream)
    after = save_bytes(pdf)
    result = match_glyphs(parse_glyphs(before), parse_glyphs(after))
    assert result["complete"] and result["maximum"] == 0


def test_nonzero_word_spacing_does_not_mutate_source():
    pdf = fixture_pdf()
    page = pdf.pages[0]
    page.Contents = pdf.make_stream(b"BT /F1 12 Tf 2 Tw 20 50 Td (H) Tj ET")
    before = page.Contents.read_bytes()
    report = unify_subsets(pdf, page)
    assert report["modified"] == 0
    assert page.Contents.read_bytes() == before


def test_font_state_restored_across_q_Q():
    pdf = fixture_pdf()
    page = pdf.pages[0]
    page.Contents = pdf.make_stream(b"BT /F1 12 Tf (H) Tj q /F2 12 Tf (2) Tj Q /F2 12 Tf (2) Tj ET")
    stream, report = canonicalize_text_stream(page)
    # Final /F2 is required: Q restores /F1, so deleting it changes the glyph.
    assert stream.count(b"/F2 12 Tf") == 2
    assert report["redundant_font_selections"] == 0
