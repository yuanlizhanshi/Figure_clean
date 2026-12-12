"""Tick-only font reduction and mandatory-vs-best-effort compliance."""

import re

from lxml import etree

from figureclean.layout_v2.scene_graph import LayoutNode, SceneGraph
from figureclean.layout_v2.ticks import reduce_tick_fonts
from figureclean.composer import panel_compliance
from figureclean.backends.proof_geometry import PX

SVG = "http://www.w3.org/2000/svg"


def make_svg(anchors, labels=("00", "00")):
    texts = "".join(
        f'<text id="t{i}" transform="translate({x},0)"><tspan '
        f'style="font-size:6px;baseline-shift:0px;letter-spacing:0px">{label}</tspan></text>'
        for i, (x, label) in enumerate(zip(anchors, labels))
    )
    body = f'<g id="figureclean-uniform-scale">{texts}</g>'
    return f'<svg xmlns="{SVG}" width="100pt" height="50pt" viewBox="0 0 133 67">{body}</svg>'


def make_state(anchors, sizes=(6.0, 6.0)):
    result = dict(
        scale=PX,
        configs=dict(typography=dict(allow_tick_font_reduction=True, min_tick_font_size_pt=4.0)),
        texts=[
            dict(
                id=f"t{i}",
                text="00",
                role="tick_label",
                final_body_size_pt=size,
                sizes_pt=[size, size],
                bbox_pt=[x, 0, x + 2.4 * size, size],
                glyph_ink_offsets_pt=[[0, 0, size, 0]],
                ink_offsets_pt=[[0, 0, size, 0]],
                expected_origins_pt=[[x, 0]],
                intentional_change=False,
            )
            for i, (x, size) in enumerate(zip(anchors, sizes))
        ],
    )
    graph = SceneGraph()
    graph.add(LayoutNode("figure", "Figure"))
    graph.add(LayoutNode("region-1", "Plot", parent="figure"))
    for i in range(len(anchors)):
        graph.add(
            LayoutNode(
                f"t{i}",
                "XTickLabel",
                parent="region-1",
                metadata=dict(kind="text"),
            )
        )
    bounds = {
        f"t{i}": [x, 0, x + 2.4 * size, size] for i, (x, size) in enumerate(zip(anchors, sizes))
    }
    return result, graph, bounds


def measure(path, runtime=None):
    root = etree.parse(str(path)).getroot()
    bounds = {}
    for node in root.iter(f"{{{SVG}}}text"):
        tspan = node[0]
        size = float(re.search(r"font-size:([0-9.]+)px", tspan.get("style")).group(1))
        x = sum(float(value) for value in re.findall(r"translate\(([-0-9.]+)", node.get("transform")))
        bounds[node.get("id")] = [x, 0, x + 1.2 * size * len(tspan.text or ""), size]
    return dict(bounds=bounds, texts={}, graphics={})


def test_axis_ticks_shrink_uniformly_until_no_overlap(tmp_path):
    svg = tmp_path / "scene.svg"
    svg.write_text(make_svg((0, 10)))
    result, graph, bounds = make_state((0, 10))
    report = reduce_tick_fonts(svg, result, graph, measure, None, bounds)
    assert report["changed"]
    assert report["groups"][0]["status"] == "reduced"
    assert len({round(t["final_body_size_pt"], 2) for t in result["texts"]}) == 1
    assert min(t["final_body_size_pt"] for t in result["texts"]) >= 4.0 - 1e-6
    # Tick anchor transforms are unchanged.
    root = etree.parse(str(svg)).getroot()
    assert "translate(10,0)" in root.xpath('//*[@id="t1"]')[0].get("transform")


def test_minimum_is_kept_and_required_size_reported(tmp_path):
    svg = tmp_path / "scene.svg"
    svg.write_text(make_svg((0, 0.2)))
    result, graph, bounds = make_state((0, 0.2))
    report = reduce_tick_fonts(svg, result, graph, measure, None, bounds)
    assert report["changed"]
    assert report["groups"][0]["status"] == "reduced_with_residual"
    assert min(t["final_body_size_pt"] for t in result["texts"]) >= 4.0 - 1e-6
    assert any("configured minimum" in warning for warning in report["warnings"])
    assert report["groups"][0]["required_pt"] is not None


def test_reduction_requires_authorization(tmp_path):
    svg = tmp_path / "scene.svg"
    svg.write_text(make_svg((0, 10)))
    result, graph, bounds = make_state((0, 10))
    result["configs"]["typography"]["allow_tick_font_reduction"] = False
    report = reduce_tick_fonts(svg, result, graph, measure, None, bounds)
    assert not report["changed"]
    assert report["groups"][0]["status"] == "reduction_disabled"
    assert any("not authorized" in warning for warning in report["warnings"])
    assert all(t["final_body_size_pt"] == 6.0 for t in result["texts"])


def test_non_tick_text_is_never_reduced(tmp_path):
    svg = tmp_path / "scene.svg"
    svg.write_text(make_svg((0, 5)))
    result, graph, bounds = make_state((0, 5))
    result["texts"][0]["role"] = "Annotation"
    graph.nodes["t0"].role = "Annotation"
    report = reduce_tick_fonts(svg, result, graph, measure, None, bounds)
    # Only t1 is a tick, so there is no same-axis pair to solve.
    assert not report["changed"]
    assert result["texts"][0]["final_body_size_pt"] == 6.0


def test_compliance_separates_hard_requirements(tmp_path):
    panel = dict(
        width_pt=100,
        height_pt=50,
        layout_config=dict(mode="fixed_width"),
        typography_config=dict(mode="proportional", min_font_size_pt=6, min_tick_font_size_pt=5),
    )
    result = dict(
        final_size_pt=[100, 50],
        texts=[
            dict(id="a", role="axis_label", final_body_size_pt=6.0),
            dict(id="b", role="tick_label", final_body_size_pt=5.0),
        ],
        layout_v2=dict(
            validation=dict(character_inventory_passed=True, graphic_payloads_unchanged=True)
        ),
    )
    report = panel_compliance(result, panel, "v2")
    assert report["scaling_compliance"]["passed"]
    assert report["typography_compliance"]["passed"]
    assert report["scientific_integrity"]["passed"]

    result["texts"][0]["final_body_size_pt"] = 4.2
    report = panel_compliance(result, panel, "v2")
    assert not report["typography_compliance"]["passed"]
    assert any("below the requested minimum" in v for v in report["typography_compliance"]["violations"])


def test_target_mode_and_integrity_are_hard_checks():
    panel = dict(
        width_pt=100,
        height_pt=50,
        layout_config=dict(mode="fixed"),
        typography_config=dict(mode="target", target_font_size_pt=8, min_tick_font_size_pt=5),
    )
    result = dict(
        final_size_pt=[100, 50],
        texts=[
            dict(id="a", role="axis_label", final_body_size_pt=8.0),
            dict(id="b", role="tick_label", final_body_size_pt=8.0),
        ],
        layout_v2=dict(
            validation=dict(character_inventory_passed=False, graphic_payloads_unchanged=True)
        ),
    )
    report = panel_compliance(result, panel, "v2")
    assert report["typography_compliance"]["passed"]
    assert not report["scientific_integrity"]["passed"]
    result["texts"][1]["final_body_size_pt"] = 6.0
    report = panel_compliance(result, panel, "v2")
    assert not report["typography_compliance"]["passed"]


def test_annotation_leader_edits_are_the_only_allowed_payload_change():
    panel = dict(
        width_pt=100,
        height_pt=50,
        layout_config=dict(mode="fixed_width"),
        typography_config=dict(mode="proportional"),
    )
    base = dict(
        final_size_pt=[100, 50],
        texts=[dict(id="a", role="axis_label", final_body_size_pt=6.0)],
        layout_v2=dict(
            validation=dict(
                character_inventory_passed=True,
                graphic_payloads_unchanged=False,
                unexplained_graphic_changes=[],
            )
        ),
    )
    assert not panel_compliance(dict(base), panel, "v2")["scientific_integrity"]["passed"]
    base["annotation_layout"] = dict(moves={})
    assert panel_compliance(base, panel, "v2")["scientific_integrity"]["passed"]


def test_minimum_equal_to_preferred_names_the_configured_floor(tmp_path):
    svg = tmp_path / "scene.svg"
    svg.write_text(make_svg((0, 10)))
    result, graph, bounds = make_state((0, 10))
    result["configs"]["typography"]["min_tick_font_size_pt"] = 6.0
    report = reduce_tick_fonts(svg, result, graph, measure, None, bounds)
    assert report["groups"][0]["status"] == "at_minimum"
    warning = report["warnings"][0]
    assert "configured minimum is 6.00 pt" in warning
    assert "no lower bound" not in warning
