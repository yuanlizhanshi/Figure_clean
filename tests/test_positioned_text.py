import pikepdf

from figureclean import FigureCleaner


def test_positioned_characters(make_pdf):
    font = pikepdf.Dictionary(
        Type=pikepdf.Name.Font,
        Subtype=pikepdf.Name.Type1,
        BaseFont=pikepdf.Name.Courier,
        FirstChar=32,
        LastChar=126,
        Widths=pikepdf.Array([600] * 95),
    )
    data = make_pdf(
        "BT /F1 10 Tf 20 50 Td (A) Tj 6 0 Td (B) Tj 6 0 Td (C) Tj ET",
        resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
    )
    result = FigureCleaner.from_bytes(data).clean()
    accepted = [c for c in result.changes if c["rule"] == "text" and c["status"] == "accepted"]
    assert len(accepted) == 5
    assert result.validation[0]["structural"]["text_preserved"]


def test_positioned_separate_labels(make_pdf):
    font = pikepdf.Dictionary(
        Type=pikepdf.Name.Font,
        Subtype=pikepdf.Name.Type1,
        BaseFont=pikepdf.Name.Courier,
        FirstChar=32,
        LastChar=126,
        Widths=pikepdf.Array([600] * 95),
    )
    data = make_pdf(
        "BT /F1 10 Tf 20 50 Td (A) Tj 36 0 Td (B) Tj ET",
        resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
    )
    assert not FigureCleaner.from_bytes(data).clean().changes
