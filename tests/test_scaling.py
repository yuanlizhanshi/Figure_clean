"""Independent scaling, script, anchor, stroke and validation contracts."""

from dataclasses import asdict
from pathlib import Path
import copy

from lxml import etree
import pytest

from figureclean.scaling import (
    ScaleConfig,
    TypographyConfig,
    StrokeConfig,
    normalize_scene,
    overlap_pairs,
    PT_PER_MM,
    scale_ai,
)
from figureclean.backends.proof_geometry import SVG, PX, FontCatalog, properties, text_node
from test_proof_geometry import logical


@pytest.fixture
def prepared(tmp_path):
    fonts = list(Path("/mnt/c/Windows/Fonts").glob("arial*.ttf"))
    if not fonts:
        pytest.skip("Arial fixture unavailable")
    catalog = FontCatalog(fonts)
    obj = logical()
    obj.glyphs[0].font_name = obj.runs[0].font_name = "Arial-ItalicMT"
    node, audit = text_node(obj, catalog)
    root = etree.Element(f"{{{SVG}}}svg", width="400pt", height="200pt", viewBox=f"0 0 {400 * PX} {200 * PX}")
    root.append(node)
    etree.SubElement(
        root,
        f"{{{SVG}}}path",
        id="axis",
        d="M 10,60 H 200",
        transform=f"scale({PX})",
        style="fill:none;stroke:#000000;stroke-width:1;stroke-dasharray:3 2;stroke-dashoffset:1",
    )
    source = tmp_path / "source.svg"
    etree.ElementTree(root).write(str(source))
    scene = dict(
        page_size=[400, 200],
        texts=[
            dict(
                id=obj.id,
                logical=asdict(obj),
                geometry=audit,
                original_svg_attributes={"style": "text-anchor:middle"},
            )
        ],
        graphics=[dict(id="axis", pdf_source=dict(width=1))],
    )
    return source, scene, catalog


@pytest.mark.parametrize("original,target", [(400, 183), (400, 89), (183, 400), (100, 100)])
def test_physical_dimensions(original, target):
    factor, offset, size = ScaleConfig(target_width_mm=target).geometry(
        (0, 0, original * PT_PER_MM, 100 * PT_PER_MM)
    )
    assert factor == pytest.approx(target / original)
    assert size[0] / PT_PER_MM == pytest.approx(target)
    assert size[1] / size[0] == pytest.approx(100 / original)
    assert offset == (0, 0)


def test_margin_included_and_crop_origin():
    factor, offset, size = ScaleConfig(target_width_mm=180, margin_mm=5).geometry((10, 20, 210, 120))
    assert size[0] / PT_PER_MM == pytest.approx(180)
    assert offset[0] + 10 * factor == pytest.approx(5 * PT_PER_MM)
    with pytest.raises(ValueError):
        ScaleConfig(target_width_mm=10, margin_mm=5).geometry((0, 0, 10, 10))


@pytest.mark.parametrize(
    "mode,extra,expected",
    [
        ("proportional", {}, 5),
        ("preserve", {}, 10),
        ("target", {"target_font_size_pt": 8}, 8),
        ("relative", {"font_scale": 0.6}, 6),
        ("mapping", {"font_size_mapping": {10: 6, 7: 99}}, 6),
        ("preset", {"roles": {"label": "axis_label"}}, 8),
    ],
)
def test_scripts_mixed_italic_spacing_and_anchors(prepared, tmp_path, mode, extra, expected):
    source, scene, catalog = prepared
    original = source.read_bytes()
    backup = copy.deepcopy(scene)
    out = tmp_path / "result.svg"
    r = normalize_scene(
        source,
        scene,
        out,
        ScaleConfig(percentage=50),
        TypographyConfig(mode=mode, **extra),
        StrokeConfig(),
        catalog,
    )
    t = r["texts"][0]
    assert t["sizes_pt"] == pytest.approx([expected, expected, expected * 0.7, expected * 0.7])
    root = etree.parse(str(out))
    spans = root.xpath('//*[local-name()="tspan"]')
    assert properties(spans[0])["font-style"] == "italic"
    assert float(properties(spans[2])["baseline-shift"][:-2]) / PX * 0.5 == pytest.approx(4 * expected / 10)
    assert len(root.xpath('//*[local-name()="text"]')) == 1
    assert t["anchor_kind"] == "center-baseline"
    proportional = normalize_scene(
        source,
        scene,
        tmp_path / "proportional.svg",
        ScaleConfig(percentage=50),
        TypographyConfig(),
        StrokeConfig(),
        catalog,
    )
    assert t["anchor_pt"] == pytest.approx(proportional["texts"][0]["anchor_pt"])
    assert source.read_bytes() == original
    assert scene == backup


@pytest.mark.parametrize("mode,target", [("preserve", 1), ("target", 0.3), ("mapping", 0.2)])
def test_stroke_dash_compensation(prepared, tmp_path, mode, target):
    source, scene, catalog = prepared
    out = tmp_path / "result.svg"
    normalize_scene(
        source,
        scene,
        out,
        ScaleConfig(percentage=50),
        TypographyConfig(),
        StrokeConfig(mode=mode, target_width_pt=0.3, width_mapping={1: 0.2}),
        catalog,
    )
    p = properties(etree.parse(str(out)).xpath('//*[@id="axis"]')[0])
    assert float(p["stroke-width"]) * 0.5 == pytest.approx(target)
    assert [float(v) * 0.5 for v in p["stroke-dasharray"].split()] == pytest.approx([3 * target, 2 * target])
    assert float(p["stroke-dashoffset"]) * 0.5 == pytest.approx(target)


def test_unknown_anchor_preserves_origin_and_reports_confidence(prepared, tmp_path):
    source, scene, catalog = prepared
    scene["texts"][0]["original_svg_attributes"] = {}
    r = normalize_scene(
        source,
        scene,
        tmp_path / "r.svg",
        ScaleConfig(percentage=50),
        TypographyConfig(mode="target"),
        StrokeConfig(),
        catalog,
    )
    assert r["texts"][0]["anchor_kind"] == "left"
    assert r["texts"][0]["anchor_confidence"] < 0.5
    assert r["texts"][0]["anchor_pt"] == [10, 20]


def test_exact_font_failure(prepared, tmp_path):
    source, scene, catalog = prepared
    with pytest.raises(ValueError, match="Missing exact font"):
        normalize_scene(
            source,
            scene,
            tmp_path / "r.svg",
            ScaleConfig(),
            TypographyConfig(font_family="MissingFace"),
            StrokeConfig(),
            catalog,
        )


def test_spatial_overlap_index_and_touching_edges():
    assert overlap_pairs([[0, 0, 10, 10], [9, 9, 20, 20], [20, 20, 30, 30], [100, 100, 120, 120]]) == {(0, 1)}


def test_invalid_and_source_protection(tmp_path):
    for kwargs in (
        {"percentage": float("nan")},
        {"target_width_mm": 0},
        {"target_width_mm": 10, "target_height_mm": 20},
        {"lock_aspect_ratio": False},
    ):
        with pytest.raises(ValueError):
            ScaleConfig(**kwargs)
    source = tmp_path / "input.pdf"
    source.write_bytes(b"original")
    with pytest.raises(ValueError):
        scale_ai(source, source)
    with pytest.raises(ValueError):
        scale_ai(source, tmp_path / "result.ai", report=source)
    assert source.read_bytes() == b"original"


def test_axis_inference_and_ambiguous_fallback():
    from figureclean.scaling import infer_axis_anchor

    record = {
        "logical": {"text": "10", "glyphs": [{"origin": [50, 50], "direction": [1, 0], "font_size": 8}]}
    }
    scene = {"graphics": [{"pdf_source": {"bounds": [10, 40, 100, 40], "stroke": [0, 0, 0]}}]}
    assert infer_axis_anchor(record, scene, [0, -5, 10, 0], 10) == ("center-baseline", 0.75, "tick_label")
    record["logical"]["text"] = "Unclassified"
    assert infer_axis_anchor(record, {"graphics": []}, [0, -5, 10, 0], 10) == ("left", 0.25, "unknown")


@pytest.mark.parametrize("kind", ["left", "center-baseline", "right", "center", "top", "bottom"])
def test_rotated_anchor_is_fixed_in_serialized_transform(prepared, tmp_path, kind):
    import math
    import re
    from figureclean.scaling import anchor_local, local_layout, transform_point

    source, scene, catalog = prepared
    # A 90-degree text frame with a rotated baseline.
    record = scene["texts"][0]
    record["logical"]["rotation"] = 90
    for g in record["logical"]["glyphs"]:
        g["direction"] = [0, -1]
    original = etree.parse(str(source)).xpath('//*[local-name()="text"]')[0]
    faces = [g["font"] for g in record["geometry"]]
    box, width, _ = local_layout(original, faces, catalog)
    expected = transform_point(
        anchor_local(kind, box, width), record["logical"]["glyphs"][0]["origin"], (0, -1)
    )
    output = tmp_path / "rotated.svg"
    normalize_scene(
        source,
        scene,
        output,
        ScaleConfig(percentage=50),
        TypographyConfig(mode="target", target_font_size_pt=8, anchors={"label": kind}),
        StrokeConfig(),
        catalog,
    )
    node = etree.parse(str(output)).xpath('//*[local-name()="text"]')[0]
    box, width, _ = local_layout(node, faces, catalog)
    tx, ty, degrees = map(float, re.findall(r"-?\d+(?:\.\d+)?", node.get("transform")))
    theta = math.radians(degrees)
    actual = transform_point(
        anchor_local(kind, box, width), (tx / PX, ty / PX), (math.cos(theta), math.sin(theta))
    )
    assert actual == pytest.approx(expected, abs=1e-9)


def test_color_filter_matches_svg_percentages(prepared, tmp_path):
    source, scene, catalog = prepared
    r = normalize_scene(
        source,
        scene,
        tmp_path / "color.svg",
        ScaleConfig(percentage=50),
        TypographyConfig(mode="target", target_font_size_pt=8, filters={"color": "#000000"}),
        StrokeConfig(),
        catalog,
    )
    assert r["texts"][0]["final_body_size_pt"] == 8


def test_uncovered_character_fails_before_writer(prepared, tmp_path):
    source, scene, catalog = prepared
    tree = etree.parse(str(source))
    tree.xpath('//*[local-name()="tspan"]')[0].text = chr(0x10FFFF)
    tree.write(str(source))
    with pytest.raises(ValueError, match="Missing Unicode"):
        normalize_scene(
            source, scene, tmp_path / "bad.svg", ScaleConfig(), TypographyConfig(), StrokeConfig(), catalog
        )


def test_cli_log_cannot_overwrite_preset(tmp_path):
    import subprocess
    import sys

    preset = tmp_path / "config.json"
    preset.write_text("{}")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "figureclean.cli",
            "scale-ai",
            str(tmp_path / "input.pdf"),
            "--output",
            str(tmp_path / "result.ai"),
            "--config",
            str(preset),
            "--log",
            str(preset),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert preset.read_text() == "{}"


@pytest.mark.parametrize(
    "percentage,minimum,maximum,expected", [(20, 5, None, 5), (70, 5, None, 7), (100, 5, 8, 8)]
)
def test_final_size_limits_preserve_scripts_and_in_range_text(
    prepared, tmp_path, percentage, minimum, maximum, expected
):
    source, scene, catalog = prepared
    result = normalize_scene(
        source,
        scene,
        tmp_path / "limits.svg",
        ScaleConfig(percentage=percentage),
        TypographyConfig(min_font_size_pt=minimum, max_font_size_pt=maximum),
        StrokeConfig(),
        catalog,
    )
    assert result["texts"][0]["sizes_pt"] == pytest.approx(
        [expected, expected, expected * 0.7, expected * 0.7]
    )
    assert result["texts"][0]["final_body_size_pt"] == pytest.approx(expected)
    spans = etree.parse(str(tmp_path / "limits.svg")).xpath('//*[local-name()="tspan"]')
    assert float(properties(spans[2])["baseline-shift"][:-2]) / PX * percentage / 100 == pytest.approx(
        expected * 0.4
    )


def test_invalid_final_limits():
    for kwargs in (
        {"min_font_size_pt": 0},
        {"max_font_size_pt": float("nan")},
        {"min_font_size_pt": 8, "max_font_size_pt": 5},
    ):
        with pytest.raises(ValueError):
            TypographyConfig(**kwargs)


def test_flattener_center_alignment_is_not_original_design_intent(prepared, tmp_path):
    source, scene, catalog = prepared
    scene["texts"][0]["source_text_anchor"] = None
    result = normalize_scene(
        source,
        scene,
        tmp_path / "anchor.svg",
        ScaleConfig(percentage=50),
        TypographyConfig(mode="target", target_font_size_pt=8),
        StrokeConfig(),
        catalog,
    )
    assert result["texts"][0]["anchor_kind"] != "center"
    assert result["texts"][0]["anchor_confidence"] < 0.9


@pytest.mark.parametrize("axis", ["x", "y"])
def test_numeric_ticks_without_matched_frame(axis):
    from figureclean.scaling import infer_tick_anchor

    bounds = ([20, 40, 20, 42], [50, 40, 50, 42]) if axis == "x" else ([40, 20, 42, 20], [40, 50, 42, 50])
    scene = {"graphics": [{"pdf_source": {"bounds": b, "stroke": [0, 0, 0], "fill": None}} for b in bounds]}
    record = {
        "logical": {
            "text": "10−1.5",
            "glyphs": [
                {"origin": [15, 49] if axis == "x" else [28, 22], "direction": [1, 0], "font_size": 4}
            ],
        }
    }
    box = [0, -6, 10, 0]
    match = infer_tick_anchor(record, scene, box, 10)
    assert match == (axis, list(bounds[0]))
    # An isolated leader-like line is insufficient evidence for a tick series.
    assert infer_tick_anchor(record, {"graphics": scene["graphics"][:1]}, box, 10) is None
    record["logical"]["text"] = "GENE1"
    assert infer_tick_anchor(record, scene, box, 10) is None


@pytest.mark.parametrize("axis", ["x", "y"])
def test_rich_tick_alignment_when_font_grows(prepared, axis):
    from figureclean.scaling import local_layout, tick_anchor

    _, _, catalog = prepared
    root = etree.Element(f"{{{SVG}}}text")
    etree.SubElement(root, f"{{{SVG}}}tspan", style=f"font-size:{4 * PX}px").text = "10"
    etree.SubElement(
        root, f"{{{SVG}}}tspan", style=f"font-size:{2.8 * PX}px;baseline-shift:{2 * PX}px"
    ).text = "−1.5"
    faces = ["ArialMT", "ArialMT"]
    b, w, _ = local_layout(root, faces, catalog)
    before = tick_anchor(axis, root, faces, catalog, b, w)
    grown = copy.deepcopy(root)
    grown[0].set("style", f"font-size:{8 * PX}px")
    grown[1].set("style", f"font-size:{5.6 * PX}px;baseline-shift:{4 * PX}px")
    b2, w2, _ = local_layout(grown, faces, catalog)
    after = tick_anchor(axis, grown, faces, catalog, b2, w2)
    offset = [a - b for a, b in zip(before, after)]
    if axis == "x":
        assert w2 / 2 + offset[0] == pytest.approx(w / 2)
        assert b2[1] + offset[1] == pytest.approx(b[1])
    else:
        assert w2 + offset[0] == pytest.approx(w)
        # Body center, rather than the superscript-inflated rich-text box, stays fixed.
        assert after[1] + offset[1] == pytest.approx(before[1])
        assert after[1] != pytest.approx((b2[1] + b2[3]) / 2)


@pytest.mark.parametrize("axis", ["x", "y"])
def test_normalization_preserves_numeric_tick_attachment(prepared, tmp_path, axis):
    from figureclean.scaling import local_layout

    source, scene, catalog = prepared
    record = scene["texts"][0]
    record["logical"]["text"] = "10−1"
    record["source_text_anchor"] = None
    node = etree.parse(str(source)).getroot()[0]
    b, w, _ = local_layout(node, [g["font"] for g in record["geometry"]], catalog)
    ox, oy = record["logical"]["glyphs"][0]["origin"]
    if axis == "x":
        bx, by = ox + w / 2, oy + b[1] - 3
        ticks = [[bx, by, bx, by + 1], [bx + 40, by, bx + 40, by + 1]]
    else:
        bx, by = ox + b[2] + 2, oy - 2
        ticks = [[bx, by, bx + 1, by], [bx, by + 40, bx + 1, by + 40]]
    scene["graphics"] = [
        {"id": "axis", "pdf_source": {"bounds": t, "stroke": [0, 0, 0], "fill": None}} for t in ticks
    ]
    reference = normalize_scene(
        source, scene, tmp_path / "ref.svg", ScaleConfig(), TypographyConfig(), StrokeConfig(), catalog
    )
    result = normalize_scene(
        source,
        scene,
        tmp_path / "large.svg",
        ScaleConfig(),
        TypographyConfig(min_font_size_pt=20),
        StrokeConfig(),
        catalog,
    )
    before, after = reference["texts"][0], result["texts"][0]
    assert after["anchor_kind"] == "tick-" + axis
    assert after["anchor_pt"] == pytest.approx(before["anchor_pt"])
    assert after["tick_reference_bounds_pt"] == before["tick_reference_bounds_pt"]
    assert after["final_body_size_pt"] == 20


def test_repaired_log_base_scales_as_script_not_independent_minimum(prepared, tmp_path):
    from dataclasses import replace
    from figureclean.backends.native_ai import restore_log_fc_tokens
    from test_proof_geometry import logical

    _, _, catalog = prepared
    original = logical("log2FC", [10, 10, 10, 7, 10, 10], [0, 0, 0, -2, 0, 0])
    for glyph in original.glyphs:
        glyph.advance_width = 6.013
    parts = [
        replace(
            original,
            id=name,
            text="".join(g.unicode_text for g in original.glyphs[a:b]),
            glyphs=original.glyphs[a:b],
        )
        for name, a, b in [("head", 0, 3), ("base", 3, 4), ("tail", 4, 6)]
    ]
    objects, _ = restore_log_fc_tokens(parts, original.glyphs)
    node, audit = text_node(objects[0], catalog)
    root = etree.Element(f"{{{SVG}}}svg", width="100pt", height="100pt", viewBox=f"0 0 {100 * PX} {100 * PX}")
    root.append(node)
    source = tmp_path / "log.svg"
    etree.ElementTree(root).write(str(source))
    scene = dict(
        page_size=[100, 100],
        graphics=[],
        texts=[dict(id="head", logical=asdict(objects[0]), geometry=audit, original_svg_attributes={})],
    )
    result = normalize_scene(
        source,
        scene,
        tmp_path / "normalized.svg",
        ScaleConfig(),
        TypographyConfig(min_font_size_pt=20),
        StrokeConfig(),
        catalog,
    )
    assert len(result["texts"]) == 1
    assert result["texts"][0]["text"] == "log2FC"
    assert result["texts"][0]["sizes_pt"] == pytest.approx([20, 20, 20, 14, 20, 20])
    out = etree.parse(str(tmp_path / "normalized.svg"))
    spans = out.xpath('//*[local-name()="tspan"]')
    assert float(properties(spans[3])["baseline-shift"].removesuffix("px")) / PX == pytest.approx(-4)


def test_graphic_overlap_cross_pairs_equal_exhaustive_reference():
    from figureclean.scaling import graphic_overlap_warnings
    import numpy as np

    rng = np.random.default_rng(42)
    positions = rng.uniform(0, 20, (100, 2))
    boxes = np.column_stack((positions, positions + rng.uniform(0.5, 5, (100, 2)))).tolist()
    old = [[0, 0, 2, 2], [8, 8, 12, 12]]
    new = [[0, 0, 6, 6], [11, 11, 15, 15]]
    scene = dict(
        texts=[{"id": str(i)} for i in range(2)],
        graphics=[
            {"id": str(i), "pdf_source": {"bounds": b, "stroke": [0, 0, 0], "width": 0}}
            for i, b in enumerate(boxes)
        ],
    )
    before = {(i, j - 2) for i, j in overlap_pairs(old + boxes) if i < 2 <= j}
    after = {(i, j - 2) for i, j in overlap_pairs(new + boxes) if i < 2 <= j}
    result = graphic_overlap_warnings(scene, old, new, 1, (0, 0))
    assert {(int(r["text"]), int(r["graphic"])) for r in result} == after - before


def test_natural_spacing_preserves_gaps_reserved_for_separate_components(prepared, tmp_path):
    source, scene, catalog = prepared
    scene["texts"][0]["logical"]["glyphs"][-1]["id"] += 10
    result = normalize_scene(
        source, scene, tmp_path / "out.svg", ScaleConfig(), TypographyConfig(), StrokeConfig(), catalog
    )
    audit = result["texts"][0]["spacing"]
    assert not audit["changes"]
    assert audit["skipped"]
