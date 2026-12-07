"""Final paint cleanup preserves semantics while resolving supported clips."""

import base64
import io
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
from lxml import etree
import numpy as np
from PIL import Image
import pytest
from shapely.geometry import box

from figureclean.backends import native_cleanup as cleanup
from figureclean.backends.proof_geometry import SVG, XLINK, properties


def clean(tmp_path, monkeypatch, content, bounds="", remove=True, rewrite=False):
    source = tmp_path / "source.svg"
    target = tmp_path / "out.svg"
    source.write_text(f'<svg xmlns="{SVG}">{content}</svg>')
    monkeypatch.setattr(cleanup.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=bounds))
    report = cleanup.clean_svg(
        source, target, "inkscape", {}, remove_backgrounds=remove, allow_stroke_to_fill=rewrite
    )
    return etree.parse(str(target)), report


def test_clipped_rectangle_stroke_becomes_exact_vector_ring(tmp_path, monkeypatch):
    root, report = clean(
        tmp_path,
        monkeypatch,
        '<defs><clipPath id="c"><rect width="10" height="10"/></clipPath></defs>'
        '<path id="frame" d="M0,0 H10 V10 H0 Z" style="fill:none;stroke:#333333;stroke-width:2" clip-path="url(#c)"/>',
        "frame,0,0,10,10",
        rewrite=True,
    )
    n = root.xpath('//*[@id="frame"]')[0]
    assert n.get("clip-path") is None
    assert properties(n)["stroke"] == "none"
    rings = cleanup.lines(n)
    areas = [abs(cleanup.Polygon(points).area) for points, _ in rings]
    assert sorted(areas) == [64, 100]
    assert report["remaining_clip_count"] == 0
    assert not root.xpath('//*[local-name()="clipPath"]')


def test_default_preserves_clipped_stroke_paint_semantics(tmp_path, monkeypatch):
    root, report = clean(
        tmp_path,
        monkeypatch,
        '<defs><clipPath id="c"><rect width="10" height="10"/></clipPath></defs>'
        '<path id="frame" d="M0,0 H10 V10 H0 Z" style="fill:none;stroke:#333333;stroke-width:2" clip-path="url(#c)"/>',
        "frame,0,0,10,10",
    )
    node = root.xpath('//*[@id="frame"]')[0]
    assert node.get("clip-path") == "url(#c)"
    assert properties(node)["stroke-width"] == "2"
    assert properties(node)["fill"] == "none"
    assert report["remaining_clip_count"] == 1
    assert not report["changes"]


def test_thin_clipped_frame_render_is_preserved(tmp_path):
    """A geometry-equivalent filled ring is not an acceptable paint substitute."""
    import pymupdf

    binary = Path(
        os.environ.get(
            "FIGURECLEAN_INKSCAPE", str(Path.home() / ".local/opt/figureclean/squashfs-root/AppRun")
        )
    )
    if not binary.is_file():
        pytest.skip("Inkscape integration fixture is unavailable")
    source, target = tmp_path / "before.svg", tmp_path / "after.svg"
    source.write_text(
        f'<svg xmlns="{SVG}" width="30pt" height="30pt" viewBox="0 0 40 40">'
        '<defs><clipPath id="c"><rect x="3.123" y="4.321" width="30" height="30"/></clipPath></defs>'
        '<path id="frame" d="M3.123,4.321 h30 v30 h-30 Z" fill="none" stroke="#333333" '
        'stroke-width="0.31" clip-path="url(#c)"/></svg>'
    )
    cleanup.clean_svg(source, target, str(binary), os.environ.copy())
    renders = []
    for svg in (source, target):
        pdf = svg.with_suffix(".pdf")
        subprocess.run(
            [str(binary), str(svg), "--export-type=pdf", f"--export-filename={pdf}"],
            check=True,
            capture_output=True,
            timeout=60,
        )
        with pymupdf.open(pdf) as doc:
            renders.append(doc[0].get_pixmap(dpi=300).samples)
    assert renders[0] == renders[1]


def test_white_rectangle_covering_ink_is_retained(tmp_path, monkeypatch):
    content = '<rect id="ink" width="5" height="5" fill="#000000"/><rect id="white" width="10" height="10" fill="#ffffff"/>'
    root, report = clean(tmp_path, monkeypatch, content, "ink,0,0,5,5\nwhite,0,0,10,10")
    assert len(root.xpath('//*[@id="white"]')) == 1
    assert not report["changes"]


@pytest.mark.parametrize("enabled", [True, False])
def test_empty_white_background_respects_option(tmp_path, monkeypatch, enabled):
    root, _ = clean(
        tmp_path,
        monkeypatch,
        '<rect id="white" width="10" height="10" fill="#ffffff"/>',
        "white,0,0,10,10",
        remove=enabled,
    )
    assert bool(root.xpath('//*[@id="white"]')) is not enabled


def test_existing_bitmap_clip_changes_only_boundary_alpha():
    pixels = np.zeros((1, 4, 4), dtype=np.uint8)
    pixels[:, :, :3] = [20, 70, 90]
    pixels[:, :, 3] = 255
    payload = io.BytesIO()
    Image.fromarray(pixels).save(payload, format="PNG")
    n = etree.Element(f"{{{SVG}}}image", id="img", width="4", height="1", preserveAspectRatio="none")
    n.set(f"{{{XLINK}}}href", "data:image/png;base64," + base64.b64encode(payload.getvalue()).decode())
    n.set("clip-path", "url(#c)")
    change = cleanup.alpha_clip(n, box(1.5, 0, 3.5, 1))
    after = np.array(Image.open(io.BytesIO(base64.b64decode(n.get(f"{{{XLINK}}}href").split(",")[1]))))
    assert np.array_equal(after[:, :, :3], pixels[:, :, :3])
    assert after[0, :, 3].tolist() == [0, 128, 255, 128]
    assert change["modified_alpha_pixels"] == 3
    assert n.get("clip-path") is None


def test_unsupported_curve_keeps_necessary_clip(tmp_path, monkeypatch):
    root, report = clean(
        tmp_path,
        monkeypatch,
        '<defs><clipPath id="c"><rect width="10" height="10"/></clipPath></defs>'
        '<path id="curve" d="M0,0 C20,0 20,20 0,20" style="fill:none;stroke:#000000" clip-path="url(#c)"/>',
        "curve,0,0,20,20",
    )
    assert report["remaining_clip_count"] == 1
    assert root.xpath('//*[@id="curve"]')[0].get("clip-path") == "url(#c)"


@pytest.mark.parametrize("x,remaining", [(1, 0), (9, 1)])
def test_group_viewport_retained_for_overflowing_text(tmp_path, monkeypatch, x, remaining):
    _, report = clean(
        tmp_path,
        monkeypatch,
        '<defs><clipPath id="c"><rect width="10" height="10"/></clipPath></defs>'
        '<g id="group" clip-path="url(#c)"><text id="label">Hi</text></g>',
        f"label,{x},1,2,2",
    )
    assert report["remaining_clip_count"] == remaining


@pytest.mark.parametrize("overlap,expected", [(False, True), (True, False)])
def test_uniform_text_opacity_requires_disjoint_final_ink(tmp_path, monkeypatch, overlap, expected):
    root, report = clean(
        tmp_path,
        monkeypatch,
        '<text id="label"><tspan id="a" opacity="0.6">A</tspan><tspan id="b" opacity="0.6">B</tspan></text>',
        "a,0,0,5,10\nb," + ("4" if overlap else "6") + ",0,5,10",
    )
    changed = any(c["kind"] == "uniform_disjoint_text_opacity_promoted" for c in report["changes"])
    assert changed is expected
    label = root.xpath('//*[@id="label"]')[0]
    if expected:
        assert float(properties(label)["opacity"]) == pytest.approx(0.6)
        assert all(float(properties(span)["opacity"]) == 1 for span in label)
    else:
        assert all(float(properties(span)["opacity"]) == pytest.approx(0.6) for span in label)


def test_mixed_text_opacity_is_not_silently_flattened(tmp_path, monkeypatch):
    _, report = clean(
        tmp_path,
        monkeypatch,
        '<text id="label"><tspan id="a" opacity="0.6">A</tspan><tspan id="b" opacity="0.8">B</tspan></text>',
        "a,0,0,5,10\nb,6,0,5,10",
    )
    assert not report["changes"]
