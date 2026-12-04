import io
import subprocess
from dataclasses import replace

import pikepdf
import pytest

from figureclean import CleanConfig, FigureCleaner
from figureclean.text.glyph_parser import parse_glyphs
from figureclean.text.layout_optimizer import fit_tracking
from figureclean.text.rich_text import reconstruct
from figureclean.text.pdf_rewriter import optimize_stream
from figureclean.text.validation import match_glyphs


def resources():
    return pikepdf.Dictionary(
        Font=pikepdf.Dictionary(
            F1=pikepdf.Dictionary(
                Type=pikepdf.Name.Font,
                Subtype=pikepdf.Name.Type1,
                BaseFont=pikepdf.Name.Helvetica,
                Encoding=pikepdf.Name.WinAnsiEncoding,
                FirstChar=32,
                LastChar=90,
                Widths=pikepdf.Array([722 if i == 72 else 556 for i in range(32, 91)]),
            )
        )
    )


def test_tracking_rewrite_preserves_positions_order_and_runs_without_adobe(make_pdf, monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("No Adobe or subprocess in product")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    data = make_pdf(
        "BT /F1 10 Tf 1 0 0 1 20 100 Tm [(H) -20 (H) -20 (H)] TJ ET 0 g 20 95 5 10 re f",
        resources=resources(),
    )
    result = FigureCleaner.from_bytes(data).clean(CleanConfig(merge_text=False, optimize_text_encoding=True))
    report = result.report["text_encoding"]
    assert report["pages"][0]["status"] in {"accepted", "rolled_back"}
    if report["pages"][0]["status"] == "rolled_back":
        assert report["pages"][0]["minimum_local_ssim"] < 0.98
    # Inspect the candidate separately: a rendering rejection must retain input.
    with pikepdf.open(io.BytesIO(data)) as candidate:
        stream, decisions = optimize_stream(candidate.pages[0], 0.05)
        assert decisions[0]["strategy"] == "tracking_based"
        candidate.pages[0].Contents = candidate.make_stream(stream)
        buf = io.BytesIO()
        candidate.save(buf)
        candidate_data = buf.getvalue()
    assert report["pages"][0]["correspondence"]["maximum"] < 0.001
    with pikepdf.open(io.BytesIO(candidate_data)) as pdf:
        ops = list(pikepdf.parse_content_stream(pdf.pages[0]))
        show = next(i for i, o in enumerate(ops) if str(o.operator) == "Tj")
        paint = next(i for i, o in enumerate(ops) if str(o.operator) == "f")
        assert show < paint
        assert any(str(o.operator) == "Tc" and float(o.operands[0]) == pytest.approx(0.2) for o in ops)


def test_glyph_provenance_and_script_group_do_not_merge_distant_labels(make_pdf):
    data = make_pdf(
        "BT /F1 10 Tf 1 0 0 1 20 100 Tm (H) Tj /F1 7 Tf 4 Ts (2) Tj 0 Ts /F1 10 Tf 1 0 0 1 100 100 Tm (H) Tj ET",
        resources=resources(),
    )
    glyphs = parse_glyphs(data)
    assert all(g.source_operator_id is not None and g.encoded_hex for g in glyphs)
    groups = reconstruct(glyphs)
    assert sorted(g.text for g in groups) == ["H", "H2"]
    script = next(g for g in groups if g.text == "H2")
    assert script.runs[1].baseline_shift == pytest.approx(4)
    assert script.runs[1].font_size == pytest.approx(7)


def test_correspondence_handles_reordered_repeated_glyphs_and_ambiguity(make_pdf):
    data = make_pdf("BT /F1 10 Tf 20 100 Td (HHH) Tj ET", resources=resources())
    a = parse_glyphs(data)
    b = list(reversed(a))
    result = match_glyphs(a, b)
    assert result["complete"] and result["maximum"] == 0
    duplicates = [a[0], replace(a[0], id=99)]
    ambiguous = match_glyphs(duplicates, duplicates)
    assert not ambiguous["complete"] and len(ambiguous["ambiguous"]) == 2


def test_tracking_budget_and_config_validation():
    fit = fit_tracking([0, 10.2, 20.4], [0, 10, 20], 0.005)
    assert fit["accepted"] and fit["tracking"] == pytest.approx(0.2)
    assert not fit_tracking([0, 10, 22], [0, 10, 20], 0.05)["accepted"]
    with pytest.raises(ValueError):
        CleanConfig(max_glyph_displacement_pt=-1)
