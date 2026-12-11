"""Independent semantic, local-transaction and association invariants."""

import copy
import pytest
from figureclean.layout_v2.scene_graph import SceneGraph, LayoutNode
from figureclean.layout_v2.collision_graph import components, excess
from figureclean.layout_v2.solvers.separation import solve
from figureclean.layout_v2.validator import check
from figureclean.annotations import AnnotationConfig, optimize_annotations


def test_semantic_cycle_rejected():
    graph = SceneGraph()
    graph.add(LayoutNode("a", "Plot", parent="b"))
    graph.add(LayoutNode("b", "InsetPlot", parent="a"))
    with pytest.raises(ValueError, match="parent chain"):
        graph.validate()


def test_spatial_components_respect_dependencies():
    assert components({"a": [0, 0, 1, 1], "b": [20, 20, 21, 21], "c": [30, 30, 31, 31]}, [("a", "b")]) == [
        ["a", "b"],
        ["c"],
    ]


def test_reference_overlap_not_new_conflict():
    a = {"a": [0, 0, 5, 5], "b": [4, 0, 9, 5]}
    assert not excess(a, a)
    b = {**a, "a": [0, 0, 6, 5]}
    assert excess(a, b)[0]["excess_area"] == 5


def test_local_solver_preserves_axis_anchor_and_font_box():
    nodes = {
        "a": LayoutNode("a", "XAxisTitle", bounds=[10, 20, 30, 30], movement="y", locked=False),
        "b": LayoutNode("b", "XTickLabel", bounds=[10, 15, 30, 23], movement="y", locked=True),
    }
    ref = {"a": [10, 24, 30, 30], "b": [10, 15, 30, 20]}
    shifts = solve(nodes, ref, [100, 100], max_shift=10)
    assert shifts["a"][0] == 0
    assert shifts["a"][1] == pytest.approx(3.1)
    assert shifts["b"] == [0, 0]


def test_strict_page_constraint_never_expands():
    node = LayoutNode("a", "XAxisTitle", bounds=[0, 0, 110, 10], movement="xy", locked=False)
    assert solve({"a": node}, {"a": node.bounds}, [100, 100], max_shift=10) is None


def test_validator_detects_mutated_geometry_and_text():
    before = dict(texts={"a": "ABC"}, graphics={"p": "digest"}, bounds={"a": [1, 1, 5, 5]})
    after = copy.deepcopy(before)
    after["texts"]["a"] = "AB"
    after["graphics"]["p"] = "changed"
    report = check(before["bounds"], before, after, [100, 100], [100, 100], "fixed_width")
    assert not report["passed"]
    assert not report["graphic_payloads_unchanged"]
    assert not report["character_inventory_passed"]


def pair(index):
    x = index * 200
    return [
        dict(
            id=f"{index}-{i}",
            reference_bbox=[x + offset, 10, x + offset + 10, 15],
            bbox=[x + offset, 10, x + offset + 15, 18],
            target=[x + offset, 25],
            locked=False,
            panel_bounds=[x, 0, x + 100, 100],
            parent_panel=str(index),
        )
        for i, offset in enumerate((10, 24))
    ]


def test_more_than_sixty_annotations_solve_independent_components():
    records = [r for i in range(32) for r in pair(i)]
    original = copy.deepcopy(records)
    result = optimize_annotations(records, config=AnnotationConfig(componentwise=True, time_limit=1))
    assert result["label_count"] == result["labels_retained"] == 64
    assert len(result["components"]) == 32
    assert result["remaining_new_or_worsened"] == 0
    assert result["max_displacement_pt"] > 0
    assert records == original


def test_unresolved_component_does_not_undo_another():
    records = pair(0) + pair(1)
    records[0]["locked"] = records[1]["locked"] = True
    result = optimize_annotations(records, config=AnnotationConfig(componentwise=True, time_limit=1))
    assert result["moves"]["0-0"] == [0, 0]
    assert any(result["moves"][f"1-{i}"] != [0, 0] for i in (0, 1))
    assert result["remaining_new_or_worsened"] == 1


def test_multiple_panel_density_maps_use_source_coordinates():
    import numpy as np
    from figureclean.annotations import DensityMap
    from figureclean.layout_v2.geometry import TransformedDensity

    pixels = np.zeros((100, 200))
    pixels[:, :100] = 1
    source = DensityMap(pixels, [0, 0, 200, 100])
    first = TransformedDensity(source, 0.5, [10, 20], [0, 0, 100, 100])
    second = TransformedDensity(source, 0.8, [-70, 20], [100, 0, 200, 100])
    assert first.cost([20, 30, 30, 40]) == pytest.approx(1)
    assert second.cost([30, 30, 40, 40]) == pytest.approx(0)


def test_hierarchy_uses_independent_scales_and_hard_width():
    from figureclean.layout_v2.solvers.hierarchy import allocate

    plots = {
        "a": {"bounds": [5, 5, 95, 95], "margins": [5, 5, 5, 5]},
        "b": {"bounds": [105, 5, 195, 95], "margins": [30, 5, 30, 5]},
    }
    result = allocate(plots, [220, 100], grow_height=True, max_height=200)
    assert result is not None
    for ident, p in result["plots"].items():
        assert p["origin"][0] + 90 * p["scale"] + plots[ident]["margins"][2] <= 220.0001
    assert result["plots"]["a"]["scale"] != pytest.approx(result["plots"]["b"]["scale"])
    coupled = allocate(plots, [220, 100], grow_height=True, max_height=200, same_scale=[("a", "b")])
    assert coupled["plots"]["a"]["scale"] == pytest.approx(coupled["plots"]["b"]["scale"])
