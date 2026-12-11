"""Final artwork retains editable text and visible clipped vector coverage."""

from types import SimpleNamespace

from lxml import etree
import pytest

from figureclean.backends import flat_artwork as flat
from figureclean.backends.proof_geometry import SVG, properties


def flatten(tmp_path, monkeypatch, content, bounds=""):
    source, target = tmp_path / "source.svg", tmp_path / "flat.svg"
    source.write_text(f'<svg xmlns="{SVG}" width="40" height="40">{content}</svg>')
    monkeypatch.setattr(flat.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=bounds))
    report = flat.flatten_artwork(source, target, "inkscape", {})
    return etree.parse(str(target)), report


def test_nested_transform_and_rich_text_are_kept(tmp_path, monkeypatch):
    tree, report = flatten(
        tmp_path,
        monkeypatch,
        '<g transform="translate(3 4)" fill="#123456"><g transform="scale(2)">'
        '<text id="t" x="1" y="2" font-size="8">log<tspan font-size="5.6" dy="2">2</tspan>FC</text>'
        "</g></g>",
    )
    text = tree.xpath('//*[local-name()="text"]')[0]
    assert flat.matrix(text.get("transform")) == (2, 0, 0, 2, 3, 4)
    assert properties(text)["fill"] == "#123456"
    assert "".join(text.itertext()) == "log2FC"
    assert text[0].get("font-size") == "5.6"
    assert "width" not in properties(text)
    assert not tree.xpath('//*[local-name()="g"]')
    assert report["flattened_groups"] == 2


def test_group_clip_is_resolved_without_exposing_curve(tmp_path, monkeypatch):
    tree, report = flatten(
        tmp_path,
        monkeypatch,
        '<defs><clipPath id="c"><rect width="10" height="10"/></clipPath></defs>'
        '<g clip-path="url(#c)" transform="translate(5 6)">'
        '<path id="p" d="M-10 5 C0 -5 10 15 20 5" fill="none" stroke="blue" stroke-width="1"/>'
        "</g>",
    )
    path = tree.xpath('//*[local-name()="path"]')[0]
    x0, y0, x1, y1 = flat.geometry(path).bounds
    assert x0 >= -1e-5 and y0 >= -1e-5 and x1 <= 10.00001 and y1 <= 10.00001
    assert properties(path)["fill"] == "blue"
    assert not tree.xpath('//*[@clip-path] | //*[local-name()="g"] | //*[local-name()="clipPath"]')
    assert report["vector_rasterized"] is False


def test_group_opacity_is_not_distributed_over_overlapping_objects(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="group compositing"):
        flatten(
            tmp_path,
            monkeypatch,
            '<g opacity="0.5"><rect width="10" height="10"/><rect width="10" height="10"/></g>',
        )
    assert not (tmp_path / "flat.svg").exists()


def test_partially_clipped_text_is_not_silently_released(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="Partially clipped editable text"):
        flatten(
            tmp_path,
            monkeypatch,
            '<defs><clipPath id="c"><rect width="10" height="10"/></clipPath></defs>'
            '<g clip-path="url(#c)"><text id="t">Hello</text></g>',
            "t,8,2,8,4",
        )


def test_native_output_contains_no_group_or_mask_records():
    import tempfile
    from pathlib import Path
    from figureclean.backends.proof_runtime import NativeRuntime
    from figureclean.backends.proof_export import native_check

    if not Path.home().joinpath(".local/opt/figureclean/proof-build/build/bin/inkscape").exists():
        pytest.skip("Pinned PROOF integration build is unavailable")
    runtime = NativeRuntime()
    with tempfile.TemporaryDirectory(dir=runtime.work, prefix="flat-native-") as directory:
        source, output = Path(directory) / "source.svg", Path(directory) / "out.ai"
        source.write_text(
            f'<svg xmlns="{SVG}" width="40pt" height="40pt" viewBox="0 0 40 40">'
            '<defs><clipPath id="c"><rect x="2" y="2" width="30" height="30"/></clipPath></defs>'
            '<g><path id="p" d="M0 0 L40 40" clip-path="url(#c)" fill="none" stroke="blue" stroke-width="1"/>'
            '<text id="t" x="5" y="15" font-family="Arial" font-size="8">Hello</text></g></svg>'
        )
        runtime.write(source, output)
        report = native_check(output, 1)
        assert report["native_structure"] == dict(group_count=0, clipping_mask_count=0, opacity_mask_count=0)
        assert report["cleanup"]["remaining_clip_count"] == 0


def test_atomic_knockout_becomes_disjoint_vector_paints(tmp_path, monkeypatch):
    tree, report = flatten(
        tmp_path,
        monkeypatch,
        '<g xmlns:proof="urn:x-proof:document:1" proof:knockout="on" id="p-paint">'
        '<path data-figureclean-pdf-knockout="true" id="p-fill" d="M0 0H10V10H0Z" '
        'fill="red" stroke="none" opacity=".6"/>'
        '<path data-figureclean-pdf-knockout="true" id="p-stroke" d="M0 0H10V10H0Z" '
        'fill="none" stroke="blue" stroke-width="2" opacity=".8"/></g>',
    )
    paths = tree.xpath('//*[local-name()="path"]')
    assert len(paths) == 2
    fill, stroke = [flat.geometry(p) for p in paths]
    assert abs(fill.area) == pytest.approx(64)
    assert abs(stroke.area) == pytest.approx(80)
    assert abs(flat.boolean(fill, stroke).area) < 1e-6
    assert [properties(p)["opacity"] for p in paths] == [".6", ".8"]
    assert not tree.xpath('//*[local-name()="g"]')
    assert any(c["kind"] == "atomic_knockout_disjoint_vector_paints" for c in report["changes"])


def test_arbitrary_knockout_is_not_silently_flattened(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="knockout"):
        flatten(
            tmp_path,
            monkeypatch,
            '<g xmlns:proof="urn:x-proof:document:1" proof:knockout="on">'
            '<rect width="10" height="10" fill="red"/></g>',
        )


def test_native_standalone_combining_accent_has_no_dotted_circle():
    import tempfile
    from pathlib import Path
    import pymupdf
    from figureclean.backends.proof_runtime import NativeRuntime
    from figureclean.backends.proof_export import native_check

    if not Path.home().joinpath(".local/opt/figureclean/proof-build/build/bin/inkscape").exists():
        pytest.skip("Pinned PROOF integration build is unavailable")
    runtime = NativeRuntime()
    with tempfile.TemporaryDirectory(dir=runtime.work, prefix="combining-native-") as folder:
        folder = Path(folder)
        source, output = folder / "source.svg", folder / "output.ai"
        source.write_text(
            f'<svg xmlns="{SVG}" width="100" height="100">'
            '<text x="30" y="40" font-family="DejaVu Sans" font-size="12">&#772;</text></svg>'
        )
        runtime.write(source, output)
        assert native_check(output, 1)["private_records_valid"]
        with pymupdf.open(output) as doc:
            assert doc[0].get_text().strip() == "\u0304"
            assert len(doc[0].get_texttrace()[0]["chars"]) == 1


def test_rectangular_containment_does_not_flatten_or_clip_enclosed_curves():
    from figureclean.backends.flat_artwork import geometry, rectangle_contains_path

    region = geometry(etree.fromstring('<rect x="0" y="0" width="100" height="100"/>'))
    curve = geometry(etree.fromstring('<path d="M10 10 C20 90 80 90 90 10 Z"/>'))
    assert rectangle_contains_path(region, curve)
    assert not rectangle_contains_path(curve, region)
    diagonal = geometry(etree.fromstring('<path d="M0 0 L100 100 L100 0 L0 100 Z"/>'))
    assert not rectangle_contains_path(diagonal, curve)
    outside = geometry(etree.fromstring('<path d="M90 90 H101 V99 Z"/>'))
    assert not rectangle_contains_path(region, outside)


def test_enclosed_path_preserves_original_geometry_when_boolean_engine_would_fail(tmp_path, monkeypatch):
    data = "M2 2 C8 38 32 38 38 2 Z"

    def forbidden(*args):
        raise AssertionError("Contained geometry must not enter Boolean clipping")

    monkeypatch.setattr(flat, "boolean", forbidden)
    tree, report = flatten(
        tmp_path,
        monkeypatch,
        '<defs><clipPath id="c"><rect width="40" height="40"/></clipPath></defs>'
        f'<g clip-path="url(#c)"><path id="curve" d="{data}" fill="red"/></g>',
    )
    node = tree.xpath('//*[@id="curve"]')[0]
    assert node.get("d") == data
    assert not node.get("clip-path")
    assert report["vector_rasterized"] is False


@pytest.mark.parametrize("clip_id,allowed", [("panel0_viewport", True), ("data_clip", False)])
def test_page_text_overflow_warning_keeps_text_but_not_arbitrary_clips(
    tmp_path, monkeypatch, clip_id, allowed
):
    source, target = tmp_path / "source.svg", tmp_path / "out.svg"
    source.write_text(
        f'<svg xmlns="{SVG}"><defs><clipPath id="{clip_id}"><rect width="10" height="10"/>'
        f'</clipPath></defs><g clip-path="url(#{clip_id})"><text id="t" font-size="8">'
        'log<tspan font-size="5.6">2</tspan>FC</text></g></svg>'
    )
    monkeypatch.setattr(flat.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout="t,8,2,8,4"))
    if not allowed:
        with pytest.raises(ValueError, match="Partially clipped"):
            flat.flatten_artwork(source, target, "inkscape", {}, warn_page_text_clip=True)
        return
    report = flat.flatten_artwork(source, target, "inkscape", {}, warn_page_text_clip=True)
    tree = etree.parse(str(target))
    texts = tree.xpath('//*[local-name()="text"]')
    assert len(texts) == 1
    assert "".join(texts[0].itertext()) == "log2FC"
    assert texts[0][0].get("font-size") == "5.6"
    assert not tree.xpath('//*[@clip-path] | //*[local-name()="g"]')
    assert any("outside the panel" in c.get("warning", "") for c in report["changes"])


def test_explicit_retain_all_text_clips_is_a_separate_policy(tmp_path, monkeypatch):
    source, target = tmp_path / "source.svg", tmp_path / "out.svg"
    source.write_text(
        f'<svg xmlns="{SVG}"><defs><clipPath id="data_clip"><rect width="10" height="10"/>'
        f'</clipPath></defs><g clip-path="url(#data_clip)"><text id="t" font-size="8">'
        'log<tspan font-size="5.6">2</tspan>FC</text></g></svg>'
    )
    monkeypatch.setattr(flat.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout="t,8,2,8,4"))
    report = flat.flatten_artwork(
        source, target, "inkscape", {}, warn_page_text_clip=False, retain_all_text_clips=True
    )
    tree = etree.parse(str(target))
    texts = tree.xpath('//*[local-name()="text"]')
    assert len(texts) == 1
    assert "".join(texts[0].itertext()) == "log2FC"
    assert texts[0][0].get("font-size") == "5.6"
    assert any("clip boundary" in c.get("warning", "") for c in report["changes"])
