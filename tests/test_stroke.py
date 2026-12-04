import pikepdf

from figureclean import FigureCleaner


def test_transparent_stroke(make_pdf):
    resources = pikepdf.Dictionary(ExtGState=pikepdf.Dictionary(A=pikepdf.Dictionary(CA=0, ca=1)))
    data = make_pdf("/A gs 1 0 0 rg 10 10 20 20 re B", resources=resources)
    result = FigureCleaner.from_bytes(data).clean()
    assert any(c["rule"] == "stroke" and c["status"] == "accepted" for c in result.changes)


def test_hairline_not_removed(make_pdf):
    result = FigureCleaner.from_bytes(make_pdf("0 w 20 20 m 100 100 l S")).clean()
    assert result.cleaned_stats["path_objects"] == 1


def test_translucent_duplicates_retained(make_pdf):
    resources = pikepdf.Dictionary(ExtGState=pikepdf.Dictionary(A=pikepdf.Dictionary(ca=0.5)))
    data = make_pdf("/A gs 1 0 0 rg 10 10 20 20 re f 10 10 20 20 re f", resources=resources)
    assert FigureCleaner.from_bytes(data).clean().cleaned_stats["path_objects"] == 2


def test_opaque_duplicates_removed(make_pdf):
    data = make_pdf("1 0 0 rg -10 -10 300 300 re f -10 -10 300 300 re f")
    assert FigureCleaner.from_bytes(data).clean().cleaned_stats["path_objects"] == 1


def test_antialiased_duplicates_roll_back(make_pdf):
    data = make_pdf("1 0 0 rg 10 10 20 20 re f 10 10 20 20 re f")
    result = FigureCleaner.from_bytes(data).clean()
    assert result.cleaned_stats["path_objects"] == 2
    assert any(c["rule"] == "duplicate" and c["status"] == "rolled_back" for c in result.changes)
