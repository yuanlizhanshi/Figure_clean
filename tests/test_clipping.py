from figureclean import FigureCleaner


def test_redundant_clip(make_pdf):
    data = make_pdf("q 0 0 200 200 re W n 1 0 0 rg 20 20 30 30 re f Q")
    result = FigureCleaner.from_bytes(data).clean()
    assert result.cleaned_stats["clipping_paths"] == 0


def test_effective_clip_retained(make_pdf):
    data = make_pdf("q 0 0 50 50 re W n 1 0 0 rg 20 20 70 70 re f Q")
    result = FigureCleaner.from_bytes(data).clean()
    assert result.cleaned_stats["clipping_paths"] == 1


def test_stroke_extents_and_hairline(make_pdf):
    data = make_pdf("q 0 0 50 50 re W n 10 w 45 10 m 45 40 l S Q")
    assert FigureCleaner.from_bytes(data).clean().cleaned_stats["clipping_paths"] == 1


def test_duplicate_nested_clip(make_pdf):
    data = make_pdf("q 0 0 50 50 re W n 0 0 50 50 re W n 1 0 0 rg 20 20 70 70 re f Q")
    result = FigureCleaner.from_bytes(data).clean()
    assert result.cleaned_stats["clipping_paths"] == 1


def text_resources():
    import pikepdf

    return pikepdf.Dictionary(
        Font=pikepdf.Dictionary(
            F1=pikepdf.Dictionary(
                Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica
            )
        )
    )


def test_text_only_mask_released_even_if_it_crops_letters(make_pdf):
    data = make_pdf(
        "q 20 90 5 8 re W n BT /F1 12 Tf 1 0 0 1 20 95 Tm (ABC) Tj ET Q", resources=text_resources()
    )
    result = FigureCleaner.from_bytes(data).clean()
    assert result.cleaned_stats["clipping_paths"] == 0
    assert any(c["rule"] == "text_clipping" and c["status"] == "accepted" for c in result.changes)
    assert next(v for v in result.validation if v["rule"] == "text_clipping")["structural"]["text_preserved"]


def test_text_release_preserves_shared_plot_mask(make_pdf):
    data = make_pdf(
        "q 20 90 5 8 re W n 0 g 10 80 30 30 re f BT /F1 12 Tf 1 0 0 1 20 95 Tm (ABC) Tj ET Q",
        resources=text_resources(),
    )
    result = FigureCleaner.from_bytes(data).clean()
    assert result.cleaned_stats["clipping_paths"] == 1
    assert not any(c["rule"] == "text_clipping" for c in result.changes)


def test_text_mask_can_be_retained_explicitly(make_pdf):
    from figureclean import CleanConfig

    data = make_pdf(
        "q 20 90 5 8 re W n BT /F1 12 Tf 1 0 0 1 20 95 Tm (ABC) Tj ET Q", resources=text_resources()
    )
    result = FigureCleaner.from_bytes(data).clean(CleanConfig(release_text_clipping=False))
    assert result.cleaned_stats["clipping_paths"] == 1
