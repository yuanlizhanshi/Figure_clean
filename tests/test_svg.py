import pikepdf
from figureclean import CleanConfig, FigureCleaner
from figureclean.exporters.svg_exporter import _simplify_groups, _prune_defs
from figureclean.parsers.svg_parser import parse_svg


def test_dom_group_and_defs_cleanup():
    root = parse_svg(
        '<svg xmlns="http://www.w3.org/2000/svg"><defs><path id="unused" d="M0 0L1 1"/><path id="used" d="M0 0L2 2"/></defs><g><g transform="translate(2)"><use href="#used"/></g></g></svg>'
    )
    assert _simplify_groups(root) == 1
    assert _prune_defs(root) == 1
    assert root.find(".//{*}g").get("transform") == "translate(2)"
    assert root.find(".//{*}path").get("id") == "used"


def test_explicit_font_mapping(make_pdf):
    font = pikepdf.Dictionary(
        Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica
    )
    data = make_pdf(
        "BT /F1 12 Tf 20 50 Td (Hello) Tj ET", resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
    )
    result = FigureCleaner.from_bytes(data).clean(CleanConfig(font_mapping={"Helvetica": "DejaVu Sans"}))
    svg = result.export_svg()
    assert b'font-family="DejaVu Sans"' in svg
    assert result.report["svg"]["0"]["intentional_changes"][0]["intentional"]
    assert result.data == data
