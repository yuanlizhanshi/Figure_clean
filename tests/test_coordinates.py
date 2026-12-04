import io

import pikepdf

from figureclean import CleanConfig, FigureCleaner
from figureclean.pipeline import validate


def test_crop_rotate_userunit(make_pdf):
    with pikepdf.open(io.BytesIO(make_pdf("1 g 0 0 200 200 re f 0 g 40 50 30 40 re f"))) as pdf:
        page = pdf.pages[0]
        page.CropBox = [20, 30, 180, 170]
        page.Rotate = 90
        page.UserUnit = 2
        out = io.BytesIO()
        pdf.save(out)
    data = out.getvalue()
    cleaner = FigureCleaner.from_bytes(data)
    result = cleaner.clean()
    assert result.cleaned_stats["path_objects"] == 1
    assert validate(data, result.data, CleanConfig(), [0], True)["passed"]
    assert cleaner.document.pages[0].width == 280
    assert cleaner.document.pages[0].height == 320
    path = [o for o in cleaner.get_objects() if o.object_type == "path"][-1]
    assert path.bbox == (40.0, 40.0, 120.0, 100.0)


def test_complex_state_retained(make_pdf):
    resources = pikepdf.Dictionary(
        ExtGState=pikepdf.Dictionary(A=pikepdf.Dictionary(BM=pikepdf.Name.Multiply))
    )
    result = FigureCleaner.from_bytes(make_pdf("/A gs 1 g 0 0 200 200 re f", resources=resources)).clean()
    assert result.cleaned_stats["path_objects"] == 1
    assert any("ExtGState" in w for w in result.warnings)
