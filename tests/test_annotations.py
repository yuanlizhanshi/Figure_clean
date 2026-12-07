"""Reference-aware placement invariants, independent of NB4 input data."""

import copy
import numpy as np
import pytest
from shapely.geometry import box
from figureclean.annotations import AnnotationConfig, DensityMap, overlap_report, optimize_annotations


def label(ident, reference, current, target=None, locked=False):
    return dict(
        id=ident,
        reference_bbox=reference,
        bbox=current,
        target=target,
        locked=locked,
        panel_bounds=[0, 0, 100, 100],
    )


def test_original_overlap_does_not_trigger_relayout():
    records = [
        label("a", [10, 10, 20, 15], [10, 10, 20, 15], [12, 20]),
        label("b", [18, 10, 28, 15], [18, 10, 28, 15], [25, 20]),
    ]
    out = optimize_annotations(records)
    assert out["moves"] == {"a": [0, 0], "b": [0, 0]}
    assert out["remaining_new_or_worsened"] == 0


def test_growing_text_overlap_is_resolved_without_changing_targets():
    records = [
        label("a", [10, 10, 20, 15], [10, 10, 25, 18], [12, 25]),
        label("b", [24, 10, 34, 15], [24, 10, 39, 18], [34, 25]),
        label("c", [70, 70, 80, 75], [70, 70, 80, 75], [70, 85]),
    ]
    original = copy.deepcopy(records)
    out = optimize_annotations(records)
    assert out["before_excess_area_pt2"] > 0
    assert out["remaining_new_or_worsened"] == 0
    assert out["labels_retained"] == 3
    assert out["moves"]["c"] == [0, 0]
    assert records == original


def test_unassociated_labels_are_not_guessed_or_deleted():
    records = [label("a", [10, 10, 20, 15], [10, 10, 25, 18]), label("b", [24, 10, 34, 15], [24, 10, 39, 18])]
    out = optimize_annotations(records)
    assert out["remaining_new_or_worsened"] == 1
    assert out["moves"] == {"a": [0, 0], "b": [0, 0]}
    assert not out["continuous_infeasibility_proven"]


def test_locked_annotation_stays_put():
    records = [
        label("a", [10, 10, 20, 15], [10, 10, 25, 18], [12, 25], True),
        label("b", [24, 10, 34, 15], [24, 10, 39, 18], [34, 25]),
    ]
    out = optimize_annotations(records)
    assert out["moves"]["a"] == [0, 0]
    assert out["remaining_new_or_worsened"] == 0


def test_worsening_existing_overlap_is_not_blanket_exempted():
    a = {"a": box(0, 0, 10, 10), "b": box(9, 0, 19, 10)}
    b = {"a": box(0, 0, 15, 10), "b": box(9, 0, 19, 10)}
    row = overlap_report(a, b)[0]
    assert row["classification"] == "worsened_text_overlap"
    assert row["excess_area_pt2"] == 50


def test_background_density_is_soft_and_not_a_rectangular_obstacle():
    density = DensityMap(np.ones((100, 100)), [0, 0, 100, 100])
    records = [label("a", [10, 10, 20, 15], [10, 10, 20, 15], [12, 25])]
    out = optimize_annotations(records, density=density)
    assert out["moves"]["a"] == [0, 0]
    assert density.cost([0, 0, 10, 10]) == pytest.approx(1)


def test_preserve_mode_does_not_move_conflicting_text():
    records = [
        label("a", [10, 10, 20, 15], [10, 10, 25, 18], [12, 25]),
        label("b", [24, 10, 34, 15], [24, 10, 39, 18], [34, 25]),
    ]
    out = optimize_annotations(records, config=AnnotationConfig(mode="preserve"))
    assert out["max_displacement_pt"] == 0
    assert out["remaining_new_or_worsened"] == 1


def test_enlarged_annotation_must_not_keep_an_outside_zero_candidate():
    records = [label("a", [85, 10, 95, 15], [85, 10, 105, 18], [90, 30])]
    out = optimize_annotations(records)
    assert not out["overflow"]
    assert out["moves"]["a"][0] < 0


def test_exhausted_discrete_candidates_preserve_without_infeasibility_claim():
    records = [label("a", [1, 1, 5, 5], [0, 0, 150, 150], [50, 50])]
    out = optimize_annotations(records)
    assert out["finite_candidates_exhausted"] == "a"
    assert out["labels_retained"] == 1
    assert not out["continuous_infeasibility_proven"]


def test_curve_provenance_uses_control_points_not_bbox():
    import pymupdf
    from figureclean.annotation_adapter import _match_path_geometry

    doc = pymupdf.open()
    page = doc.new_page(width=100, height=100)
    shape = page.new_shape()
    shape.draw_bezier((20, 20), (10, 30), (40, 40), (30, 50))
    shape.finish(color=(0, 0, 0), closePath=False)
    shape.commit()
    graphic = {
        "type": "path",
        "attributes": {"d": "M 20,20 C 10,30 40,40 30,50", "transform": "scale(1.3333333333333333)"},
    }
    assert _match_path_geometry(graphic, page.get_drawings()) == 0
    graphic["attributes"]["d"] = "M 20,20 C 11,30 40,40 30,50"
    assert _match_path_geometry(graphic, page.get_drawings()) is None


def test_pdf_visible_bounds_respect_clipping_without_dropping_thin_lines():
    import pymupdf
    from figureclean.fidelity import visible_path_bounds

    doc = pymupdf.open()
    page = doc.new_page(width=100, height=100)
    stream = doc.get_new_xref()
    doc.update_object(stream, "<<>>")
    doc.update_stream(stream, b"q 10 10 20 20 re W n 0 20 m 100 20 l S Q")
    page.set_contents(stream)
    assert visible_path_bounds(page) == [[10, 80, 30, 80]]


def test_sparse_alpha_ink_does_not_protect_an_entire_image_rectangle():
    import io
    import pymupdf
    from PIL import Image, ImageDraw
    from figureclean.annotation_adapter import raster_density

    image = Image.new("RGBA", (200, 200), (255, 255, 255, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((80, 80, 86, 86), fill=(200, 0, 0, 255))
    data = io.BytesIO()
    image.save(data, format="PNG")
    doc = pymupdf.open()
    page = doc.new_page(width=100, height=100)
    page.insert_image(page.rect, stream=data.getvalue())
    density, warnings = raster_density(doc.tobytes(), (100, 100), 1, (0, 0))
    assert len(density.protected_ink) == 1
    shape = density.protected_ink[0][0]
    assert 1 < shape.area < 30
    assert not shape.intersects(box(0, 0, 20, 20))
    assert density.cost([0, 0, 20, 20]) == 0


def test_public_annotation_config_rejects_invalid_budgets_and_regions():
    from figureclean import AnnotationConfig as PublicConfig

    with pytest.raises(ValueError, match="integers"):
        PublicConfig(max_candidates=2.5)
    with pytest.raises(ValueError, match="rectangles"):
        PublicConfig(protected_markers=[[1, 2, 0, 3]])


def test_font_growth_covering_another_leader_activates_its_owner():
    a = label("a", [10, 10, 20, 15], [10, 10, 20, 15], [15, 30])
    a["leader_points"] = [[15, 16], [15, 30]]
    b = label("b", [22, 20, 25, 25], [14, 20, 25, 25])
    out = optimize_annotations([a, b])
    assert out["before"] == []
    assert "a" in out["active_ids"]
    assert out["moves"]["a"] != [0, 0]
    assert out["moves"]["b"] == [0, 0]


def test_annotation_provenance_uses_extended_painted_records(monkeypatch):
    import figureclean.annotation_adapter as adapter
    import pymupdf

    calls = []
    drawing = dict(
        type="s", seqno=7, closePath=False, items=[("l", pymupdf.Point(10, 10), pymupdf.Point(20, 20))]
    )

    class Page:
        def get_drawings(self, extended=False):
            calls.append(extended)
            return [dict(type="clip"), drawing, drawing, drawing] if extended else [drawing]

    class Document:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def __getitem__(self, index):
            return Page()

    monkeypatch.setattr(adapter.pymupdf, "open", lambda **kw: Document())
    monkeypatch.setattr(adapter, "detect_panels", lambda *args: [])
    scene = dict(
        page_size=[100, 100], texts=[], graphics=[dict(id="line", pdf_source=dict(drawing=2, seqno=7))]
    )
    result = adapter.build_annotation_graph(
        scene, {"texts": []}, dict(texts=[], scale=1, offset_pt=[0, 0], final_size_pt=[100, 100]), b"fixture"
    )
    assert result == []
    assert calls == [True]


def test_unbound_title_uses_expanded_final_page_not_original_height(monkeypatch):
    import figureclean.annotation_adapter as adapter
    import pymupdf

    with pymupdf.open() as doc:
        doc.new_page(width=100, height=100)
        data = doc.tobytes()
    monkeypatch.setattr(
        adapter, "detect_panels", lambda *args: [dict(id="panel-1", original_data_bounds=[10, 10, 90, 90])]
    )
    scene = dict(page_size=[100, 100], texts=[dict(id="title", logical=dict(rotation=0))], graphics=[])
    reference = dict(texts=[dict(id="title", bbox_pt=[20, 92, 40, 98], anchor_pt=[20, 98])])
    final = dict(
        texts=[dict(id="title", text="Axis title", bbox_pt=[20, 110, 50, 119])],
        scale=1,
        offset_pt=[0, 0],
        final_size_pt=[100, 125],
    )
    records = adapter.build_annotation_graph(scene, reference, final, data)
    assert records[0]["panel_bounds"] == [0, 0, 100, 125]
    result = optimize_annotations(records)
    assert result["overflow"] == []
    assert result["moves"]["title"] == [0, 0]
