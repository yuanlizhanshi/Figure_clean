import numpy as np
from PIL import Image

from figureclean import CleanConfig, FigureCleaner
from figureclean.pipeline import validate
from figureclean.validation.visual import compare_images


def test_single_point_difference_detected():
    a = np.zeros((100, 100, 3), dtype=np.uint8)
    b = a.copy()
    b[50, 50] = 255
    metrics = compare_images(Image.fromarray(a), Image.fromarray(b))
    assert metrics["max_pixel_difference"] == 255
    assert metrics["difference_bbox"] == [50, 50, 51, 51]


def test_missing_data_fails(make_pdf):
    before = make_pdf("0 g 10 10 2 2 re f")
    after = make_pdf("")
    assert not validate(before, after, CleanConfig(), [0])["passed"]


def test_rule_rollback(make_pdf, monkeypatch):
    from figureclean.cleaners import background

    monkeypatch.setattr(
        background, "propose", lambda a, b, c: {a.records[0].index: ("n", "deliberately bad test rule")}
    )
    result = FigureCleaner.from_bytes(make_pdf("0 g 10 10 20 20 re f")).clean()
    assert result.cleaned_stats["path_objects"] == 1
    assert result.changes[0]["status"] == "rolled_back"
