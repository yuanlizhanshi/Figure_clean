import io

import pikepdf

from figureclean import FigureCleaner


def test_merge_preserves_encoded_bytes(make_pdf):
    font = pikepdf.Dictionary(
        Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica
    )
    data = make_pdf(
        "BT /F1 12 Tf 20 50 Td (Hello ) Tj (world) Tj ET",
        resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
    )
    result = FigureCleaner.from_bytes(data).clean()
    assert any(c["rule"] == "text" and c["status"] == "accepted" for c in result.changes)
    with pikepdf.open(io.BytesIO(result.data)) as pdf:
        stream = pdf.pages[0].Contents.read_bytes()
        assert b"Hello world" in stream
    assert result.validation[-1]["structural"]["text_preserved"]


def test_ticks_not_merged(make_pdf):
    font = pikepdf.Dictionary(
        Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica
    )
    data = make_pdf(
        "BT /F1 12 Tf 20 50 Td (10) Tj 40 0 Td (20) Tj ET",
        resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
    )
    assert not any(c["rule"] == "text" for c in FigureCleaner.from_bytes(data).clean().changes)
