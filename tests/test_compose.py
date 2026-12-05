"""Composition geometry, resource isolation and transactional failure coverage."""

import importlib

from lxml import etree
import pymupdf
import pytest

c = importlib.import_module("figureclean.compose")


def make_pdf(path, sizes=((100, 80),)):
    with pymupdf.open() as doc:
        for width, height in sizes:
            page = doc.new_page(width=width, height=height)
            page.draw_rect(pymupdf.Rect(20, 20, 50, 40), fill=(0, 0, 0), color=None)
        doc.save(path)
    return path


def test_grid_preserves_physical_sizes():
    panels = [dict(bounds=[0, 0, w, h]) for w, h in [(100, 80), (60, 110), (140, 70)]]
    plan = c.layout(panels, c.ComposeConfig(labels=False, gap_x_mm=0, gap_y_mm=0, margin_mm=0))
    assert (plan["width"], plan["height"]) == (200, 180)
    assert [(p["x"], p["y"]) for p in plan["panels"]] == [(0, 0), (140, 0), (0, 110)]
    assert [p["bounds"] for p in plan["panels"]] == [p["bounds"] for p in panels]
    plan = c.layout(panels[::-1], c.ComposeConfig(columns=1, labels=False))
    assert plan["height"] == pytest.approx(260 + 20 * c.MM)


def test_labels_and_actual_bounds():
    assert [c.panel_label(n) for n in (0, 25, 26, 27, 51, 52)] == ["a", "z", "aa", "ab", "az", "ba"]
    assert c.panel_label(26, True) == "AA"
    p = c.layout([dict(bounds=[0, 0, 10, 20])], c.ComposeConfig(margin_mm=0), [[-1, -2, 12, 5]])
    assert p["width"] == 13
    assert p["height"] == pytest.approx(27 + 2 * c.MM)


@pytest.mark.parametrize(
    "config",
    [
        {"columns": 0},
        {"gap_x_mm": -1},
        {"label_size": 0},
        {"trim": "yes"},
        {"cleanup": {"min_font_size": 10, "max_font_size": 6}},
    ],
)
def test_invalid_options(config):
    with pytest.raises(ValueError):
        c.ComposeConfig(**config)


def test_all_pages_order_and_remove(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", [(100, 80), (120, 90)])
    b = make_pdf(tmp_path / "b.pdf")
    _, pages = c.inputs_info([a, b], c.ComposeConfig())
    assert [(p["source"], p["page"]) for p in pages] == [(0, 1), (0, 2), (1, 1)]
    _, pages = c.inputs_info(
        [a, b], c.ComposeConfig(panels=[{"source": 1, "page": 1}, {"source": 0, "page": 2}])
    )
    assert [p["name"] for p in pages] == ["b.pdf", "a.pdf"]
    with pytest.raises(ValueError, match="Unknown panel"):
        c.inputs_info([a], c.ComposeConfig(panels=[{"source": 0, "page": 0}]))


def test_trim_blank_and_typography_protection(tmp_path):
    pdf = make_pdf(tmp_path / "ink.pdf")
    plan = c.plan_composition([pdf], {"labels": False, "trim": True})
    assert plan["panels"][0]["bounds"] == pytest.approx([20 - c.MM, 20 - c.MM, 50 + c.MM, 40 + c.MM])
    changed = c.plan_composition([pdf], {"labels": False, "trim": True, "cleanup": {"min_font_size": 6}})
    assert changed["panels"][0]["bounds"] == [0, 0, 100, 80]
    assert changed["panels"][0]["warnings"]
    with pymupdf.open() as doc:
        page = doc.new_page(width=100, height=80)
        bounds, warnings = c.trim_bounds(page, True)
        assert bounds == [0, 0, 100, 80] and warnings


def test_resource_namespace_and_translation(tmp_path):
    source = tmp_path / "source.svg"
    source.write_text(
        """<svg xmlns="http://www.w3.org/2000/svg" width="100pt" height="80pt" viewBox="0 0 133.333333333 106.666666667"><defs><linearGradient id="paint"/><clipPath id="clip"><path id="shape" d="M0 0 L10 10"/></clipPath><mask id="mask"><use href="#shape"/></mask></defs><style>.ink {fill:url(#paint)} #shape {stroke:red}</style><path id="drawing" class="ink" fill="url(#paint)" clip-path="url(#clip)" mask="url(#mask)"/></svg>"""
    )
    plan = c.layout([dict(bounds=[0, 0, 100, 80], name="x", page=1)] * 2, c.ComposeConfig(labels=False))
    out = tmp_path / "merged.svg"
    c.merge_scenes([source, source], plan, c.ComposeConfig(labels=False), out)
    root = etree.parse(str(out))
    ids = root.xpath("//@id")
    assert len(ids) == len(set(ids))
    for n in (1, 2):
        p = root.xpath(f'//*[@id="panel{n}_source_drawing"]')[0]
        assert p.get("fill") == f"url(#panel{n}_source_paint)"
        assert p.get("mask") == f"url(#panel{n}_source_mask)"
        assert root.xpath(f'//*[@id="panel{n}_source_mask"]/*')[0].get("href") == f"#panel{n}_source_shape"
    assert not any("scale" in t for t in root.xpath("//@transform"))
    assert "#panel1_scope .ink" in out.read_text()
    assert source.read_text().count("panel1") == 0


def test_missing_label_font_explicit():
    with pytest.raises(ValueError, match="Missing exact label font"):
        c.label_face(c.ComposeConfig(label_font="FigureClean-Nonexistent-Font-123"))


def test_failed_panel_cache_retry_and_atomic_output(tmp_path, monkeypatch):
    source = make_pdf(tmp_path / "source.pdf", [(100, 80), (100, 80)])
    original = source.read_bytes()
    output = tmp_path / "figure.ai"
    output.write_bytes(b"previous verified file")
    calls = []

    class Runtime:
        def __init__(self, *args):
            self.work = self.root = tmp_path
            self.proof = True

        def fingerprint(self):
            return "test-version"

        def prepare(self, data, folder, options):
            calls.append(folder)
            if len(calls) == 2:
                raise ValueError("unsupported object")
            geometry = folder / "geometry.svg"
            geometry.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
            return geometry, {"texts": []}

        def write(self, geometry, path):
            raise RuntimeError("writer deliberately stopped")

    monkeypatch.setattr(c, "NativeRuntime", Runtime)
    with pytest.raises(RuntimeError, match=r"source.pdf, page 2, stage prepare"):
        c.compose_ai([source], output, {"labels": False}, cache_dir=tmp_path / "cache")
    assert output.read_bytes() == b"previous verified file"
    assert source.read_bytes() == original
    with pytest.raises(RuntimeError, match="writer deliberately stopped"):
        c.compose_ai([source], output, {"labels": False, "columns": 1}, cache_dir=tmp_path / "cache")
    assert len(calls) == 3
    assert output.read_bytes() == b"previous verified file"


def test_preview_does_not_invoke_backend(tmp_path, monkeypatch):
    pdf = make_pdf(tmp_path / "source.pdf")
    monkeypatch.setattr(c, "NativeRuntime", lambda *args: pytest.fail("Preview invoked native backend"))
    image, plan = c.preview_composition([pdf], {"labels": False})
    assert image.startswith(b"\x89PNG") and len(plan["panels"]) == 1


def test_rich_runs_are_unchanged_and_labels_independent(tmp_path):
    source = tmp_path / "rich.svg"
    source.write_text(
        """<svg xmlns="http://www.w3.org/2000/svg" id="scope"><text id="label" transform="rotate(30)"><tspan style="font-family:Arial;font-size:12px;font-style:italic">R</tspan><tspan style="font-size:8.4px;baseline-shift:4px">2</tspan></text></svg>"""
    )
    config = c.ComposeConfig(cleanup={"min_font_size": 20})
    plan = c.layout([dict(bounds=[0, 0, 100, 80], name="rich", page=1)], config, [[0, 0, 4, 6]])
    target = tmp_path / "combined.svg"
    c.merge_scenes([source], plan, config, target)
    doc = etree.parse(str(target))
    text = doc.xpath('//*[@id="panel1_source_label"]')[0]
    assert text.get("transform") == "rotate(30)"
    assert text[1].get("style") == "font-size:8.4px;baseline-shift:4px"
    label = doc.xpath('//*[@id="panel1_label"]')[0]
    assert "font-size:10.6666666667px" in label.get("style")
    ids = doc.xpath("//@id")
    assert len(ids) == len(set(ids))


def test_unresolved_resource_is_not_silently_shared():
    root = etree.fromstring(b'<svg xmlns="http://www.w3.org/2000/svg"><path fill="url(#absent)"/></svg>')
    with pytest.raises(ValueError, match="Unresolved SVG resource"):
        c.namespace_svg(root, "panel1_")


def test_rotation_is_normalized_only_in_copy(tmp_path, monkeypatch):
    source = make_pdf(tmp_path / "rotated.pdf")
    with pymupdf.open(source) as doc:
        doc[0].set_rotation(90)
        data = doc.tobytes()
    source.write_bytes(data)

    class Runtime:
        def __init__(self, *args):
            self.work = self.root = tmp_path
            self.proof = True

        def fingerprint(self):
            return "rotation-test"

        def prepare(self, copied, folder, options):
            with pymupdf.open(stream=copied, filetype="pdf") as doc:
                assert doc[0].rotation == 0
                assert list(doc[0].rect) == [0, 0, 80, 100]
            raise RuntimeError("checked normalized copy")

    monkeypatch.setattr(c, "NativeRuntime", Runtime)
    with pytest.raises(RuntimeError, match="checked normalized copy"):
        c.compose_ai([source], tmp_path / "output.ai", {"labels": False})
    assert source.read_bytes() == data
