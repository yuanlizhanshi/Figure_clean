import io
import subprocess

import pikepdf
import pymupdf
import pytest

from figureclean import CleanConfig, FigureCleaner
from figureclean.exporters.text_layout import scientific_runs


def scientific_pdf(make_pdf):
    fonts = pikepdf.Dictionary(
        Font=pikepdf.Dictionary(
            F1=pikepdf.Dictionary(
                Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica
            )
        )
    )
    return make_pdf(
        "q 0 g 5 5 10 10 re f Q BT /F1 10 Tf 1 0 0 1 20 100 Tm (10) Tj /F1 7 Tf 1 0 0 1 31 107 Tm (-3) Tj ET",
        resources=fonts,
    )


def test_font_settings_never_start_external_applications(make_pdf, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Text cleanup must not launch any subprocess")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    result = FigureCleaner.from_bytes(scientific_pdf(make_pdf)).clean(
        CleanConfig(global_font="Arial", min_font_size=12, max_font_size=12)
    )
    runs = scientific_runs(result.data)
    assert len(runs) == 1
    assert runs[0]["size"] == pytest.approx(12)
    assert runs[0]["parts"][0]["size"] == pytest.approx(8.4, abs=0.001)
    assert result.report["typography"]["external_applications_invoked"] is False
    with pymupdf.open(stream=result.data, filetype="pdf") as doc:
        assert len(doc[0].get_drawings()) == 1
        assert "-3" in "".join(chr(c[0]) for s in doc[0].get_texttrace() for c in s["chars"])


def test_font_edits_preserve_unselected_page(make_pdf):
    original = scientific_pdf(make_pdf)
    with pikepdf.open(io.BytesIO(original)) as pdf:
        pdf.pages.append(pdf.pages[0])
        buf = io.BytesIO()
        pdf.save(buf)
    result = FigureCleaner.from_bytes(buf.getvalue()).clean(
        CleanConfig(pages=[1], global_font="Arial", min_font_size=12, max_font_size=12)
    )
    with pymupdf.open(stream=result.data, filetype="pdf") as doc:
        assert {round(s["size"], 1) for s in doc[0].get_texttrace()} == {10, 7}
        assert {round(s["size"], 1) for s in doc[1].get_texttrace()} == {12, 8.4}


def test_output_can_be_cleaned_again(make_pdf):
    config = CleanConfig(global_font="Arial", min_font_size=12, max_font_size=12)
    first = FigureCleaner.from_bytes(scientific_pdf(make_pdf)).clean(config)
    second = FigureCleaner.from_bytes(first.data).clean(config)
    with pymupdf.open(stream=second.data, filetype="pdf") as doc:
        assert {round(s["size"], 1) for s in doc[0].get_texttrace()} == {12, 8.4}


def text_show_runs(data):
    with pikepdf.open(io.BytesIO(data)) as pdf:
        return [
            item for item in pikepdf.parse_content_stream(pdf.pages[0])
            if str(item.operator) in {"TJ", "Tj"}
        ]


def test_words_and_spaces_export_as_one_text_show(make_pdf):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((20, 50), "RNA versus Protein expression", fontsize=10)
    result = FigureCleaner.from_bytes(doc.tobytes()).clean(CleanConfig(global_font="Arial"))
    runs = text_show_runs(result.data)
    assert len(runs) == 1
    # The full sentence is one show operation even when font substitution
    # needs kerning corrections. Whitespace is encoded, not a new object.
    with pymupdf.open(stream=result.data, filetype="pdf") as out:
        assert out[0].get_text().strip() == "RNA versus Protein expression"


def test_superscript_exports_two_style_runs_not_four_glyph_runs(make_pdf):
    result = FigureCleaner.from_bytes(scientific_pdf(make_pdf)).clean(
        CleanConfig(global_font="Arial", min_font_size=12, max_font_size=12)
    )
    assert len(text_show_runs(result.data)) == 2
    with pikepdf.open(io.BytesIO(result.data)) as pdf:
        instructions = list(pikepdf.parse_content_stream(pdf.pages[0]))
        # Stripped source state is retained; inspect only the actual overlay.
        last_bt = max(i for i, item in enumerate(instructions) if str(item.operator) == "BT")
        overlay = instructions[last_bt:]
        assert sum(str(item.operator) == "Tf" for item in overlay) == 2
        assert sum(str(item.operator) == "Ts" for item in overlay) == 2
