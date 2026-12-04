import pikepdf
import pytest

from figureclean import CleanConfig
from figureclean.exporters.text_layout import clamp_size, scientific_runs


def test_clamp_preserves_inside_and_limits_only_outside():
    assert [clamp_size(n, 6, 10) for n in (4, 6, 8, 10, 12)] == [6, 6, 8, 10, 10]
    assert clamp_size(4, maximum=10) == 4
    assert clamp_size(12, minimum=6) == 12


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(min_font_size=0),
        dict(max_font_size=float("nan")),
        dict(min_font_size=12, max_font_size=6),
        dict(global_font=" "),
    ],
)
def test_invalid_typography(kwargs):
    with pytest.raises(ValueError):
        CleanConfig(**kwargs)


def test_only_raised_small_exponents_are_grouped(make_pdf):
    fonts = pikepdf.Dictionary(
        Font=pikepdf.Dictionary(
            F1=pikepdf.Dictionary(
                Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica
            )
        )
    )
    data = make_pdf(
        "BT /F1 10 Tf 1 0 0 1 20 100 Tm (10) Tj /F1 7 Tf 1 0 0 1 31 107 Tm (-3) Tj ET BT /F1 10 Tf 1 0 0 1 20 50 Tm (10) Tj 1 0 0 1 31 50 Tm (42) Tj ET",
        resources=fonts,
    )
    runs = scientific_runs(data)
    assert len(runs) == 1
    assert runs[0]["exponent"] == "-3"
    assert runs[0]["base"] == [20, 100]


@pytest.mark.parametrize(
    "minimum,maximum,base,script",
    [(6, 6, 6, 4.2), (3, 6, 4, 2.8), (None, 3, 3, 2.1), (6, None, 6, 4.2), (None, None, 4, 2.8)],
)
def test_script_scales_with_base_not_independent_limits(minimum, maximum, base, script):
    from figureclean.exporters.text_layout import script_size

    assert clamp_size(4, minimum, maximum) == base
    assert script_size(2.8, 4, minimum, maximum) == pytest.approx(script)


def test_expected_sizes_exempts_superscripts_from_minimum(make_pdf):
    from figureclean.exporters.text_layout import expected_sizes, script_relations

    fonts = pikepdf.Dictionary(
        Font=pikepdf.Dictionary(
            F1=pikepdf.Dictionary(
                Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica
            )
        )
    )
    data = make_pdf(
        "BT /F1 10 Tf 1 0 0 1 20 100 Tm (10) Tj /F1 7 Tf 1 0 0 1 31 107 Tm (-3) Tj ET", resources=fonts
    )
    relations = script_relations(data, scientific_runs(data))
    for merge in (True, False):
        sizes = expected_sizes(
            data, CleanConfig(min_font_size=12, max_font_size=12, merge_text=merge), relations
        )
        assert sizes[("1", 12)] == sizes[("0", 12)] == 1
        assert sizes[("-", 8.4)] == sizes[("3", 8.4)] == 1
        assert sizes[("3", 12)] == 0


def test_rotated_subscript_tracks_its_base(make_pdf):
    from figureclean.exporters.text_layout import script_relations, expected_sizes

    fonts = pikepdf.Dictionary(
        Font=pikepdf.Dictionary(
            F1=pikepdf.Dictionary(
                Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica
            )
        )
    )
    data = make_pdf(
        "BT /F1 10 Tf 0 1 -1 0 40 60 Tm (H) Tj /F1 7 Tf 0 1 -1 0 42 67 Tm (i) Tj ET", resources=fonts
    )
    relations = script_relations(data, [])
    assert len(relations) == 1
    assert relations[0]["text"] == "i"
    assert expected_sizes(data, CleanConfig(max_font_size=6), relations)[("i", 4.2)] == 1


def test_continuous_line_preserves_mixed_font_styles(make_pdf):
    from figureclean.exporters.text_layout import inline_runs

    fonts = pikepdf.Dictionary(
        Font=pikepdf.Dictionary(
            F1=pikepdf.Dictionary(
                Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica
            ),
            F2=pikepdf.Dictionary(
                Type=pikepdf.Name.Font,
                Subtype=pikepdf.Name.Type1,
                BaseFont=pikepdf.Name("/Helvetica-Oblique"),
            ),
        )
    )
    data = make_pdf(
        "BT /F2 10 Tf 1 0 0 1 20 100 Tm (R) Tj /F1 10 Tf 1 0 0 1 27.22 100 Tm ( = 1, ) Tj /F2 10 Tf 1 0 0 1 53.35 100 Tm (p) Tj /F1 10 Tf 1 0 0 1 58.91 100 Tm ( < 0.1) Tj ET",
        resources=fonts,
    )
    runs = inline_runs(data)
    assert len(runs) == 1
    assert runs[0]["text"] == "R = 1, p < 0.1"
    styles = runs[0]["styles"]
    assert styles[0]["font"] == styles[7]["font"] == "Helvetica-Oblique"
    assert styles[1]["font"] == "Helvetica"


def test_separate_columns_and_rows_are_not_joined(make_pdf):
    from figureclean.exporters.text_layout import inline_runs

    fonts = pikepdf.Dictionary(
        Font=pikepdf.Dictionary(
            F1=pikepdf.Dictionary(
                Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica
            )
        )
    )
    data = make_pdf(
        "BT /F1 10 Tf 1 0 0 1 20 100 Tm (ABC) Tj 1 0 0 1 100 100 Tm (XYZ) Tj 1 0 0 1 20 80 Tm (DEF) Tj ET",
        resources=fonts,
    )
    assert inline_runs(data) == []
