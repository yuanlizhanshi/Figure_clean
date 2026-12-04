from figureclean import FigureCleaner


def test_page_background_and_white_data(make_pdf):
    data = make_pdf("1 g 0 0 200 200 re f 0 g 20 20 100 100 re f 1 g 30 30 5 5 re f")
    result = FigureCleaner.from_bytes(data).clean()
    assert result.original_stats["path_objects"] == 3
    assert result.cleaned_stats["path_objects"] == 2
    assert any(c["rule"] == "background" and c["status"] == "accepted" for c in result.changes)
    assert result.render(background="transparent").getpixel((0, 0))[3] == 0


def test_occluding_background_retained(make_pdf):
    data = make_pdf("0 g 10 10 10 10 re f 1 g 0 0 200 200 re f")
    result = FigureCleaner.from_bytes(data).clean()
    assert result.cleaned_stats["path_objects"] == 2


def test_nested_panel_backgrounds(make_pdf):
    data = make_pdf("1 g 0 0 200 200 re f q 20 20 160 160 re W n 1 g 20 20 160 160 re f 0 g 40 40 5 5 re f Q")
    result = FigureCleaner.from_bytes(data).clean()
    assert sum(c["rule"] == "background" and c["status"] == "accepted" for c in result.changes) == 2
    assert result.render(background="transparent").getpixel((50, 50))[3] == 0


def test_panel_mask_over_data_retained(make_pdf):
    data = make_pdf("0 g 30 30 20 20 re f q 20 20 160 160 re W n 1 g 20 20 160 160 re f Q")
    result = FigureCleaner.from_bytes(data).clean()
    assert not any(c["rule"] == "background" for c in result.changes)


def test_panel_colored_border_preserved(make_pdf):
    data = make_pdf("q 20 20 160 160 re W n 1 g 0 G 20 20 160 160 re B Q")
    result = FigureCleaner.from_bytes(data).clean()
    assert any(c["rule"] == "background" and c["status"] == "accepted" for c in result.changes)
    assert result.cleaned_stats["path_objects"] == 1
