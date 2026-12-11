"""Evidence-based structure recovery without frames, grids or page positions."""

from figureclean.layout_v2.structure_detection import (
    Region,
    _assign_text,
    _cell_grid,
    _graphic_owner,
    _tick_owner,
    _tick_regions,
    _collect_ticks,
)


def text(ident, value, bbox, *, anchor=None, reference=None, sizes=(2.5,)):
    record = dict(
        id=ident,
        text=value,
        bbox_pt=list(bbox),
        reference_bbox_pt=list(bbox),
        anchor_pt=[(bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2],
        sizes_pt=list(sizes),
        anchor_kind=anchor or "left",
        tick_reference_bounds_pt=list(reference or []),
    )
    return record


def region(ident, bounds, role="Plot", core=None):
    return Region(
        id=ident,
        role=role,
        bounds=list(bounds),
        original_bounds=list(bounds),
        confidence=0.9,
        metadata={"kind": role, "core": list(core) if core else None},
    )


def test_tick_anchor_collection_uses_typography_evidence():
    records = [
        text("x1", "0", [10, 100, 13, 103], anchor="tick-x", reference=[10, 104, 13, 104]),
        text("y1", "5", [3, 40, 6, 43], anchor="tick-y", reference=[7, 41, 7, 42]),
        text("t", "Title", [20, 10, 40, 13], anchor="center-baseline"),
    ]
    xs, ys = _collect_ticks(records, 1.0, [0, 0])
    assert [t["id"] for t in xs] == ["x1"]
    assert [t["id"] for t in ys] == ["y1"]
    assert xs[0]["point"] == (11.5, 104)


def test_tick_owner_prefers_clear_gap_and_refuses_ties():
    label = text("t", "24", [69.7, 78.2, 77.0, 80.8], anchor="left")
    near = region("near", [78.7, 68.3, 134.5, 108.2])
    far_side = region("far", [10.9, 68.3, 66.7, 108.2])
    owner, decision = _tick_owner(
        text("t", "24", [69.7, 78.2, 77.0, 80.8], anchor="tick-y", reference=[78.7, 79.5, 78.7, 79.5]),
        [near, far_side],
    )
    # Explicit tick evidence resolves despite a narrow spatial gap.
    assert owner is near and decision

    # Identical categorical gaps must not be guessed.
    centered = text("c", "Label", [70.0, 75, 77.0, 78])
    left = region("l", [50.0, 60, 68.0, 90])
    right = region("r", [79.0, 60, 100, 90])
    role, parent, movement, confidence, evidence, axis, _ = _assign_text(
        centered, [left, right], [], "figure"
    )
    assert parent == "unknown"
    assert role == "UnknownText"


def test_categorical_labels_attach_to_the_measured_gap_not_the_center():
    label = text("rep", "Rep 1", [69.7, 96.3, 76.6, 98.9])
    left = region("left", [10.9, 68.3, 66.7, 108.2])
    right = region("right", [78.7, 68.3, 134.5, 108.2])
    role, parent, movement, confidence, evidence, axis, _ = _assign_text(
        label, [left, right], [], "figure"
    )
    assert parent == "right"
    assert role == "YTickLabel"
    assert movement != "none"


def test_numeric_edge_label_is_not_an_annotation():
    label = text("n", "30", [60.0, 104.0, 63.0, 107.0])
    plot = region("p", [10, 10, 130, 108], core=[10, 10, 130, 108])
    role, parent, movement, confidence, evidence, axis, _ = _assign_text(
        label, [plot], [], "figure"
    )
    assert parent == "p"
    assert role == "XTickLabel"


def test_frame_less_tick_pair_recovers_a_data_region():
    xs = [
        text("x1", "0", [20, 100, 23, 103], anchor="tick-x", reference=[21.5, 104, 21.5, 104]),
        text("x2", "1", [60, 100, 63, 103], anchor="tick-x", reference=[61.5, 104, 61.5, 104]),
    ]
    ys = [
        text("y1", "0", [8, 98, 11, 101], anchor="tick-y", reference=[14, 100, 14, 100]),
        text("y2", "10", [4, 20, 11, 23], anchor="tick-y", reference=[14, 21.5, 14, 21.5]),
    ]
    xs_collected, ys_collected = _collect_ticks(xs + ys, 1.0, [0, 0])
    regions = _tick_regions(xs_collected, ys_collected, [120, 120], [])
    assert len(regions) == 1
    bounds = regions[0]["bounds"]
    assert bounds[0] <= 20 and bounds[1] <= 21.5
    assert bounds[2] >= 63 and bounds[3] >= 104


def test_cell_grid_counts_aligned_cells():
    cells = [
        dict(bounds=[x, y, x + 5, y + 5], fill=(0.2, 0.4, 0.6)) for x in (10, 15, 20) for y in (10, 15)
    ]
    grid = _cell_grid(cells, [10, 10, 25, 20])
    assert grid == dict(cells=6, rows=2, columns=3, coverage=1.0)


def test_graphic_ownership_requires_clear_majority():
    plot = region("plot", [0, 0, 100, 100])
    inside = _graphic_owner([10, 10, 40, 40], [plot], [])
    assert inside[0] == "plot"
    split = _graphic_owner([60, 10, 120, 40], [plot], [])
    assert split[0] == "plot"  # 40/60 majority coverage
    outside = _graphic_owner([90, 10, 140, 40], [plot], [])
    assert outside[0] == "unknown"


def test_axis_title_inside_frame_margin_uses_core():
    label = text("title", "No. of genes", [5.8, 52.6, 8.3, 67.6])
    frame = region("frame", [2.9, 12.9, 165.5, 117.7], core=[22.4, 35.2, 154.2, 105.8])
    role, parent, movement, confidence, evidence, axis, _ = _assign_text(
        label, [frame], [], "figure"
    )
    assert parent == "frame"
    assert role in ("YAxisTitle", "YTickLabel")
