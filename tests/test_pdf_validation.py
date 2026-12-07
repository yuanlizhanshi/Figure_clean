"""Resource scopes must not borrow unrelated fonts from another PDF object."""

import io

import pikepdf
import pytest

from figureclean.pdf_validation import InvalidPDF, validate_pdf_resources


def fixture(missing=False, nested=False):
    pdf = pikepdf.Pdf.new()
    page = pdf.add_blank_page()
    font = pikepdf.Dictionary(
        Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica
    )
    resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
    content = b"BT /F1 12 Tf (Hello) Tj ET"
    if nested:
        form = pdf.make_stream(content)
        form.Type = pikepdf.Name.XObject
        form.Subtype = pikepdf.Name.Form
        form.BBox = [0, 0, 100, 100]
        form.Resources = pikepdf.Dictionary() if missing else resources
        page.Resources = pikepdf.Dictionary(Font=resources.Font, XObject=pikepdf.Dictionary(Form1=form))
        page.Contents = pdf.make_stream(b"/Form1 Do")
    else:
        page.Resources = pikepdf.Dictionary() if missing else resources
        page.Contents = pdf.make_stream(content)
    output = io.BytesIO()
    pdf.save(output)
    return output.getvalue()


@pytest.mark.parametrize("nested", [False, True])
def test_correct_resources_pass(nested):
    validate_pdf_resources(fixture(nested=nested))


@pytest.mark.parametrize("nested", [False, True])
def test_missing_font_reports_exact_scope(nested):
    with pytest.raises(InvalidPDF) as error:
        validate_pdf_resources(fixture(missing=True, nested=nested))
    assert error.value.quality_status == "INVALID_INPUT"
    assert error.value.issues == [
        dict(page=1, scope="page/Form1" if nested else "page", operator=1, category="/Font", name="/F1")
    ]
