import io

import pikepdf
import pytest

from figureclean import CleanConfig, FigureCleaner
from figureclean.parsers.pdf_parser import analyze_stream
from figureclean.parsers.svg_parser import parse_svg


def test_transform_and_state(make_pdf):
    data = make_pdf("q 2 0 0 2 10 20 cm 1 0 0 rg 0 0 10 10 re f Q 0 0 5 5 re f")
    with pikepdf.open(io.BytesIO(data)) as pdf:
        analysis = analyze_stream(pdf.pages[0], {})
        assert analysis.records[0].bbox == (10, 20, 30, 40)
        assert analysis.records[1].state.fill == (0.0,)
    objects = FigureCleaner.from_bytes(data).get_objects()
    assert sum(o.object_type == "path" for o in objects) == 2
    group = next(o for o in objects if o.object_type == "group")
    child = next(o for o in objects if o.id in group.children)
    assert child.parent_id == group.id


def test_limits(make_pdf):
    data = make_pdf("0 0 1 1 re f")
    with pytest.raises(ValueError, match="operator limit"):
        FigureCleaner.from_bytes(data, config=CleanConfig(max_operators=1)).analyze()


def test_svg_external_entities():
    with pytest.raises(ValueError):
        parse_svg(
            '<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]><svg xmlns="http://www.w3.org/2000/svg">&x;</svg>'
        )
    with pytest.raises(ValueError):
        parse_svg('<svg xmlns="http://www.w3.org/2000/svg"><image href="https://example.com/a.png"/></svg>')


def test_shared_forms_preserved(make_pdf):
    with pikepdf.open(io.BytesIO(make_pdf("q /A Do Q q 1 0 0 1 60 0 cm /A Do Q"))) as pdf:
        form = pdf.make_stream(b"1 0 0 rg 0 0 20 20 re f")
        form.Type = pikepdf.Name.XObject
        form.Subtype = pikepdf.Name.Form
        form.BBox = [0, 0, 30, 30]
        form.Resources = pikepdf.Dictionary()
        pdf.pages[0].Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(A=form))
        b = io.BytesIO()
        pdf.save(b)
    cleaner = FigureCleaner.from_bytes(b.getvalue())
    paths = [o for o in cleaner.get_objects() if o.object_type == "path"]
    assert len(paths) == 2
    assert paths[0].transform != paths[1].transform
    result = cleaner.clean()
    with pikepdf.open(io.BytesIO(result.data)) as pdf:
        assert pdf.pages[0].Resources.XObject.A.read_bytes() == b"1 0 0 rg 0 0 20 20 re f"
