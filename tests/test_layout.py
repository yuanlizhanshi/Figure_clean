"""Ground-truth grid constraints, tick associations and conservative failures."""

import copy
import json

from lxml import etree
import pymupdf
import pytest

from figureclean.layout import LayoutConfig, LayoutInfeasible, detect_panels, optimize_scene
from figureclean.backends.proof_geometry import PX, SVG


def fixture_scene(tmp_path, rows=1, cols=1, font_size=8, width=200):
    doc = pymupdf.open()
    page = doc.new_page(width=200 * cols, height=200 * rows)
    root = etree.Element(f"{{{SVG}}}svg", width=f"{width}pt", height=f"{width * rows / cols}pt")
    group = etree.SubElement(root, f"{{{SVG}}}g", id="figureclean-uniform-scale")
    scale = width / (200 * cols)
    group.set("transform", f"scale({scale})")
    scene = {"texts": []}
    result = dict(
        texts=[], scale=scale, offset_pt=[0, 0], final_size_pt=[width, width * rows / cols], layout={}
    )

    def text(ident, value, x, y):
        # Known test ink geometry, independent of a particular installed font.
        b = [x, y - font_size * 0.7, x + len(value) * font_size * 0.5, y]
        gs = [dict(bbox=b, origin=[x, y])]
        scene["texts"].append(dict(id=ident, logical=dict(glyphs=gs, rotation=0)))
        result["texts"].append(
            dict(
                id=ident,
                text=value,
                bbox_pt=[
                    x * scale,
                    y * scale - font_size * 0.7,
                    x * scale + len(value) * font_size * 0.5,
                    y * scale,
                ],
                expected_origins_pt=[[x * scale, y * scale]],
                anchor_pt=[x * scale, y * scale],
                sizes_pt=[font_size],
                anchor_kind="left",
                final_body_size_pt=font_size,
                original_body_size_pt=font_size,
            )
        )
        etree.SubElement(group, f"{{{SVG}}}text", id=ident, x=str(x * PX), y=str(y * PX)).text = value

    for row in range(rows):
        for col in range(cols):
            x, y = col * 200, row * 200
            page.draw_rect((x + 40, y + 30, x + 170, y + 160), color=(0, 0, 0))
            for delta in (30, 100):
                page.draw_line((x + 40 + delta, y + 160), (x + 40 + delta, y + 163))
                page.draw_line((x + 37, y + 30 + delta), (x + 40, y + 30 + delta))
                text(f"x-{row}-{col}-{delta}", str(delta), x + 40 + delta, y + 175)
                text(f"y-{row}-{col}-{delta}", str(delta), x + 22, y + 30 + delta)
            etree.SubElement(
                group,
                f"{{{SVG}}}path",
                id=f"data-{row}-{col}",
                d=f"M {x + 40},{y + 30} h130 v130 h-130 z",
                transform=f"scale({PX})",
                style="fill:none;stroke:#000000;stroke-width:1",
            )
    path = tmp_path / "scene.svg"
    etree.ElementTree(root).write(str(path))
    pdf = doc.tobytes()
    doc.close()
    return path, scene, result, pdf


@pytest.mark.parametrize("rows,cols", [(1, 1), (2, 2), (3, 3), (1, 5)])
def test_regular_grid_preserves_ticks_geometry_and_order(tmp_path, rows, cols):
    path, scene, result, pdf = fixture_scene(tmp_path, rows, cols, width=200 * cols)
    before = copy.deepcopy(scene)
    r = optimize_scene(path, scene, result, pdf, LayoutConfig())
    assert r["status"] == "feasible"
    assert r["remaining_collisions"] == 0
    assert len(r["panels"]) == rows * cols
    assert r["original_graphic_objects"] == r["final_graphic_objects"] == rows * cols
    assert scene == before
    for p in r["panels"]:
        old, new = p["original_data_bounds"], p["data_bounds"]
        assert (new[2] - new[0]) / (new[3] - new[1]) == pytest.approx(1)
        assert p["data_area_retention"] >= 0.35
        for g in r["graph"]:
            if g["panel"] != p["id"]:
                continue
            b = g["final_bbox"]
            tick = g["tick"]["position"]
            if g["role"] == "XTickLabel":
                assert (b[0] + b[2]) / 2 == pytest.approx(new[0] + (tick - old[0]) * p["data_scale"])
            else:
                assert g["final_origin"][1] == pytest.approx(new[1] + (tick - old[1]) * p["data_scale"])


def test_fixed_mode_does_not_require_adaptive_feasibility(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path, width=60, font_size=30)
    r = optimize_scene(path, scene, result, pdf, LayoutConfig(mode="fixed"))
    assert r["minimum_data_area_retention"] == 1
    assert r["status"] == "unresolved"
    assert result["final_size_pt"] == [60, 60]


def test_infeasible_does_not_modify_svg(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path, width=50, font_size=30)
    original = path.read_bytes()
    with pytest.raises(LayoutInfeasible, match="Current layout model"):
        optimize_scene(path, scene, result, pdf, LayoutConfig(allow_size_expansion=False))
    assert path.read_bytes() == original


def test_unknown_panel_requires_manual_geometry(tmp_path):
    d = pymupdf.open()
    d.new_page(width=200, height=200)
    with pytest.raises(LayoutInfeasible, match="No sufficiently"):
        detect_panels(d.tobytes(), LayoutConfig())
    assert len(detect_panels(d.tobytes(), LayoutConfig(panels=[[30, 30, 170, 170]]))) == 1
    d.close()


def test_reference_and_config_are_serializable(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path)
    optimize_scene(path, scene, result, pdf, LayoutConfig())
    json.dumps(result)
    with pytest.raises(ValueError, match="not implemented"):
        LayoutConfig(allow_font_reduction=True)
    with pytest.raises(ValueError):
        LayoutConfig(min_area_retention=0)


def test_flexible_height_relaxes_height_only(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path)
    result["final_size_pt"][1] = 50
    r = optimize_scene(path, scene, result, pdf, LayoutConfig(mode="flexible_height"))
    assert result["final_size_pt"][0] == 200
    assert result["final_size_pt"][1] > 50
    assert r["status"] == "feasible"


def test_cross_panel_graphic_is_not_deleted_or_reassigned(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path, cols=2, width=400)
    root = etree.parse(str(path))
    group = root.xpath('//*[@id="figureclean-uniform-scale"]')[0]
    etree.SubElement(
        group,
        f"{{{SVG}}}path",
        id="cross-panel",
        d="M 190,50 h30",
        transform=f"scale({PX})",
        style="stroke:#000000",
    )
    root.write(str(path))
    original = path.read_bytes()
    with pytest.raises(LayoutInfeasible, match="spans multiple panels"):
        optimize_scene(path, scene, result, pdf, LayoutConfig())
    assert path.read_bytes() == original


def test_regular_cells_with_outer_padding_and_asymmetric_data():
    doc = pymupdf.open()
    doc.new_page(width=410, height=200)
    panels = detect_panels(doc.tobytes(), LayoutConfig(panels=[[60, 30, 190, 160], [260, 30, 390, 160]]))
    assert panels[0]["original_panel_bounds"][2] == pytest.approx(205)
    assert panels[1]["original_panel_bounds"][0] == pytest.approx(205)
    doc.close()


def test_annotation_ink_is_inset_from_data_border(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path)
    source = copy.deepcopy(scene["texts"][0])
    source["id"] = "stat"
    source["logical"]["glyphs"] = [dict(origin=[45, 31], bbox=[45, 27, 65, 33])]
    scene["texts"].append(source)
    text = copy.deepcopy(result["texts"][0])
    text.update(
        id="stat", text="R=1", bbox_pt=[45, 24, 65, 32], expected_origins_pt=[[45, 31]], anchor_pt=[45, 31]
    )
    result["texts"].append(text)
    root = etree.parse(str(path))
    group = root.xpath('//*[@id="figureclean-uniform-scale"]')[0]
    etree.SubElement(group, f"{{{SVG}}}text", id="stat").text = "R=1"
    root.write(str(path))
    report = optimize_scene(path, scene, result, pdf, LayoutConfig(allow_overlap_warnings=False))
    entry = next(g for g in report["graph"] if g["id"] == "stat")
    assert entry["final_bbox"][1] >= report["panels"][0]["data_bounds"][1] + 1.5 - 1e-8
    assert 0 < entry["boundary_inset_pt"][1] <= 8


@pytest.mark.parametrize("right_original_size", [8, 6])
@pytest.mark.parametrize("line_offset", [0, 12])
def test_split_axis_title_keeps_vector_separator(tmp_path, right_original_size, line_offset):
    svg, scene, result, pdf = fixture_scene(tmp_path)
    root = etree.parse(str(svg)).getroot()
    group = root[0]
    for ident, x in [("title-left", 80), ("title-right", 110)]:
        y = 190 + (line_offset if ident == "title-right" else 0)
        box = [x, y - 6, x + 12, y]
        scene["texts"].append(
            dict(id=ident, logical=dict(glyphs=[dict(bbox=box, origin=[x, y])], rotation=0))
        )
        result["texts"].append(
            dict(
                id=ident,
                text="abc",
                bbox_pt=box[:],
                expected_origins_pt=[[x, y]],
                anchor_pt=[x, y],
                sizes_pt=[8],
                anchor_kind="left",
                final_body_size_pt=8,
                original_body_size_pt=right_original_size if ident == "title-right" else 8,
            )
        )
        etree.SubElement(group, f"{{{SVG}}}text", id=ident, x=str(x * PX), y=str(y * PX)).text = "abc"
    etree.SubElement(
        group,
        f"{{{SVG}}}path",
        id="separator",
        d="M 98,190 L 101,184",
        transform=f"scale({PX})",
        style="fill:none;stroke:#000000;stroke-width:1",
    )
    etree.ElementTree(root).write(str(svg))
    report = optimize_scene(
        svg, scene, result, pdf, LayoutConfig(mode="flexible_height", preserve_data_aspect_ratio="always")
    )
    assert report["remaining_collisions"] == 0
    left, right = [t for t in result["texts"] if t["id"].startswith("title-")]
    separator = next(g for g in report["graphics"] if g["id"] == "separator")
    assert (
        left["bbox_pt"][2] < separator["final_bounds"][0] < separator["final_bounds"][2] < right["bbox_pt"][0]
    )
    assert separator["affine"][0] == pytest.approx(8 / right_original_size)


def test_inferred_cell_boundary_cannot_slice_data_frame():
    with pymupdf.open() as doc:
        doc.new_page(width=595, height=155)
        bounds = [[27.855 + 114.88 * i, 26.793, 127.511 + 114.88 * i, 126.449] for i in range(5)]
        panels = detect_panels(doc.tobytes(), LayoutConfig(panels=bounds))
    for panel in panels:
        assert pymupdf.Rect(panel["original_panel_bounds"]).contains(
            pymupdf.Rect(panel["original_data_bounds"])
        )
    for left, right in zip(panels, panels[1:]):
        split = left["original_panel_bounds"][2]
        assert left["original_data_bounds"][2] <= split <= right["original_data_bounds"][0]
        assert split == right["original_panel_bounds"][0]


def test_secondary_y_ticks_preserve_side_and_data_coordinates(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path)
    root = etree.parse(str(path))
    group = root.getroot()[0]
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        for y in (60, 130):
            doc[0].draw_line((170, y), (173, y))
            ident = f"right-{y}"
            bbox = [177, y - 5.6, 185, y]
            scene["texts"].append(
                dict(id=ident, logical=dict(glyphs=[dict(bbox=bbox, origin=[177, y])], rotation=0))
            )
            result["texts"].append(
                dict(
                    id=ident,
                    text="10",
                    bbox_pt=bbox,
                    expected_origins_pt=[[177, y]],
                    anchor_pt=[177, y],
                    sizes_pt=[8],
                    anchor_kind="left",
                    final_body_size_pt=8,
                    original_body_size_pt=8,
                )
            )
            etree.SubElement(group, f"{{{SVG}}}text", id=ident).text = "10"
        pdf = doc.tobytes()
    root.write(str(path))
    report = optimize_scene(path, scene, result, pdf, LayoutConfig(mode="flexible_height"))
    assert report["remaining_collisions"] == 0
    panel = report["panels"][0]
    for entry in report["graph"]:
        if not entry["id"].startswith("right-"):
            continue
        assert entry["role"] == "RightYTickLabel"
        assert entry["final_bbox"][0] > panel["data_bounds"][2]
        expected_y = panel["data_bounds"][1] + (entry["tick"]["position"] - 30) * panel["data_scale"]
        assert entry["final_origin"][1] == pytest.approx(expected_y)


def test_clipped_long_line_uses_visible_bounds_without_removing_clip():
    from figureclean.layout import visible_svg_bounds

    root = etree.fromstring(
        b'<svg xmlns="http://www.w3.org/2000/svg"><defs><clipPath id="c"><path d="M 0,0 H 100 V 100 H 0 Z"/></clipPath></defs><path id="line" d="M -100,-100 L 200,200" clip-path="url(#c)" transform="scale(2)"/></svg>'
    )
    node = root[-1]
    ids = {n.get("id"): n for n in root.iter() if n.get("id")}
    assert visible_svg_bounds(node, ids) == pytest.approx([0, 0, 150, 150])
    assert node.get("clip-path") == "url(#c)"
    assert node.get("d") == "M -100,-100 L 200,200"


@pytest.mark.parametrize(
    "mode", ["strict_size", "fixed_width", "fixed_height", "flexible_size", "fit_content"]
)
def test_explicit_size_constraints(tmp_path, mode):
    path, scene, result, pdf = fixture_scene(tmp_path, width=200)
    bounds = dict(min_width_pt=180, max_width_pt=250, min_height_pt=180, max_height_pt=250)
    config = LayoutConfig(mode=mode, **(bounds if mode == "flexible_size" else {}))
    optimize_scene(path, scene, result, pdf, config)
    width, height = result["final_size_pt"]
    if mode in ("strict_size", "fixed_width"):
        assert width == pytest.approx(200)
    if mode in ("strict_size", "fixed_height"):
        assert height == pytest.approx(200)
    if mode == "flexible_size":
        assert 180 <= width <= 250 and 180 <= height <= 250
    assert float(etree.parse(str(path)).getroot().get("width").removesuffix("pt")) == pytest.approx(width)


def test_flexible_size_requires_authorized_bounds():
    with pytest.raises(ValueError, match="explicit bounds"):
        LayoutConfig(mode="flexible_size")
    with pytest.raises(ValueError, match="Minimum size"):
        LayoutConfig(mode="fixed_width", min_width_pt=200, max_width_pt=180)


def test_script_fragments_share_tick_attachment_without_zero_spacing_constraint():
    from figureclean.layout import tick_bundles

    entries = [
        dict(id="base", role="YTickLabel", original_origin=[10, 50], tick={"position": 48}),
        dict(id="exponent", role="YTickLabel", original_origin=[20, 46], tick={"position": 48}),
    ]
    texts = {
        "base": dict(
            expected_origins_pt=[[10, 50]],
            bbox_pt=[10, 42, 20, 50],
            final_body_size_pt=8,
            original_body_size_pt=8,
        ),
        "exponent": dict(
            expected_origins_pt=[[20, 46]],
            bbox_pt=[20, 40, 24, 46],
            final_body_size_pt=6,
            original_body_size_pt=6,
        ),
    }
    bundles = tick_bundles(entries, texts, "YTickLabel")
    assert len(bundles) == 1
    assert bundles[0]["bounds"] == [0, -10, 14, 0]
    assert entries[1]["tick_bundle_offset"] == [10, -4]
    assert entries[0]["id"] != entries[1]["id"]


def test_categorical_axis_labels_keep_original_attachment(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path)
    target = next(t for t in result["texts"] if t["id"].startswith("y"))
    target["text"] = "control"
    root = etree.parse(str(path))
    root.xpath(f'//*[@id="{target["id"]}"]')[0].text = "control"
    root.write(str(path))
    report = optimize_scene(path, scene, result, pdf, LayoutConfig())
    entry = next(g for g in report["graph"] if g["id"] == target["id"])
    assert entry["tick"]["evidence"] == "original_categorical_label_center"
    assert report["remaining_collisions"] == 0


@pytest.mark.parametrize("final_height", [3, 6, 10])
def test_legend_mark_moves_with_label_without_rasterization(tmp_path, final_height):
    svg, scene, result, pdf = fixture_scene(tmp_path)
    root = etree.parse(str(svg))
    group = root.getroot()[0]
    box = [80, 14, 104, 20]
    scene["texts"].append(
        dict(id="legend", logical=dict(glyphs=[dict(bbox=box, origin=[80, 20])], rotation=0))
    )
    result["texts"].append(
        dict(
            id="legend",
            text="Group A",
            bbox_pt=[80, 20 - final_height, 104, 20],
            expected_origins_pt=[[80, 20]],
            anchor_pt=[80, 20],
            sizes_pt=[8],
            anchor_kind="left",
            final_body_size_pt=8,
            original_body_size_pt=8,
        )
    )
    etree.SubElement(group, f"{{{SVG}}}text", id="legend").text = "Group A"
    etree.SubElement(
        group,
        f"{{{SVG}}}path",
        id="legend-mark",
        d="M68 14 H76 V18 H68 Z",
        transform=f"scale({PX})",
        style="fill:#0000ff;stroke:none",
    )
    root.write(str(svg))
    report = optimize_scene(svg, scene, result, pdf, LayoutConfig())
    mark = next(g for g in report["graphics"] if g["id"] == "legend-mark")
    label = next(t for t in result["texts"] if t["id"] == "legend")
    assert mark["attached_text"] == "legend"
    assert label["expected_origins_pt"][0][0] - mark["final_bounds"][2] == pytest.approx(4)
    assert label["expected_origins_pt"][0][1] - mark["final_bounds"][3] == pytest.approx(2)
    assert report["original_graphic_objects"] == report["final_graphic_objects"]


def test_sparse_grid_retains_vacant_cell_coordinates():
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=400)
    bounds = [[40, 30, 170, 160], [40, 230, 170, 360], [240, 230, 370, 360]]
    for box in bounds:
        page.draw_rect(box)
    panels = detect_panels(doc.tobytes(), LayoutConfig(panels=bounds))
    assert {(p["row"], p["column"]) for p in panels} == {(0, 0), (1, 0), (1, 1)}
    assert panels[0]["original_panel_bounds"] == [0, 0, 200, 200]


def test_panel_backdrops_protect_asymmetric_axis_ownership():
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=200)
    frames = [[70, 20, 190, 170], [270, 20, 390, 170], [470, 20, 590, 170]]
    for i, frame in enumerate(frames):
        page.draw_rect([i * 200, 0, (i + 1) * 200, 200], fill=(1, 1, 1))
        page.draw_rect(frame)
    panels = detect_panels(doc.tobytes(), LayoutConfig(panels=frames))
    assert [p["original_panel_bounds"] for p in panels] == [
        [0, 0, 200, 200],
        [200, 0, 400, 200],
        [400, 0, 600, 200],
    ]
    assert all("nonoverlapping_panel_backdrop" in p["evidence"] for p in panels)


def test_data_region_white_fill_does_not_define_decoration_cell():
    doc = pymupdf.open()
    page = doc.new_page(width=200, height=200)
    bounds = [40, 30, 170, 160]
    page.draw_rect(bounds, fill=(1, 1, 1))
    panels = detect_panels(doc.tobytes(), LayoutConfig(panels=[bounds]))
    assert panels[0]["original_panel_bounds"] == [0, 0, 200, 200]


def test_rotated_multiline_title_keeps_separate_baselines(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path)
    root = etree.parse(str(path))
    group = root.getroot()[0]
    for ident, box, origin in [
        ("title-a", [4, 60, 10, 110], [10, 110]),
        ("title-b", [14, 70, 20, 100], [20, 100]),
    ]:
        scene["texts"].append(
            dict(id=ident, logical=dict(glyphs=[dict(bbox=box, origin=origin)], rotation=90))
        )
        result["texts"].append(
            dict(
                id=ident,
                text=ident,
                bbox_pt=box[:],
                expected_origins_pt=[origin[:]],
                anchor_pt=origin[:],
                sizes_pt=[8],
                anchor_kind="left",
                final_body_size_pt=8,
                original_body_size_pt=8,
            )
        )
        etree.SubElement(group, f"{{{SVG}}}text", id=ident).text = ident
    root.write(str(path))
    report = optimize_scene(path, scene, result, pdf, LayoutConfig())
    titles = [g for g in report["graph"] if g["id"].startswith("title-")]
    assert len(titles) == 2
    assert titles[1]["final_origin"][0] - titles[0]["final_origin"][0] == pytest.approx(10)
    assert titles[1]["final_origin"][1] - titles[0]["final_origin"][1] == pytest.approx(-10)
    assert report["remaining_collisions"] == 0


@pytest.mark.parametrize("canvas_width", [260, 100])
def test_shared_right_legend_stays_at_parent_level(tmp_path, canvas_width):
    path, scene, result, pdf = fixture_scene(tmp_path)
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    doc[0].set_mediabox(pymupdf.Rect(0, 0, 260, 200))
    doc[0].draw_rect([0, 0, 200, 200], fill=(1, 1, 1), overlay=False)
    pdf = doc.tobytes()
    root = etree.parse(str(path))
    root.getroot().set("width", f"{canvas_width}pt")
    result["final_size_pt"][0] = canvas_width
    box, origin = [226, 74, 246, 80], [226, 80]
    scene["texts"].append(
        dict(id="shared-label", logical=dict(glyphs=[dict(bbox=box, origin=origin)], rotation=0))
    )
    result["texts"].append(
        dict(
            id="shared-label",
            text="Group",
            bbox_pt=box[:],
            expected_origins_pt=[origin[:]],
            anchor_pt=origin[:],
            sizes_pt=[8],
            anchor_kind="left",
            final_body_size_pt=8,
            original_body_size_pt=8,
        )
    )
    group = root.getroot()[0]
    etree.SubElement(group, f"{{{SVG}}}text", id="shared-label").text = "Group"
    etree.SubElement(
        group,
        f"{{{SVG}}}path",
        id="shared-mark",
        d="M212 74 H220 V78 H212 Z",
        transform=f"scale({PX})",
        style="fill:#ff0000;stroke:none",
    )
    root.write(str(path))
    report = optimize_scene(path, scene, result, pdf, LayoutConfig())
    label = next(g for g in report["graph"] if g["id"] == "shared-label")
    marker = next(g for g in report["graphics"] if g["id"] == "shared-mark")
    assert label["panel"] is None and marker["panel"] is None
    assert label["final_origin"][0] - marker["final_bounds"][2] == pytest.approx(6)
    if canvas_width == 260:
        assert report["shared_decoration_bounds"][0] > report["panels"][0]["panel_bounds"][2]
    else:
        assert label["shared_region"] == marker["shared_region"] == "bottom"
        assert label["final_bbox"][1] > report["panels"][0]["panel_bounds"][3]
        assert result["warnings"]
    assert result["final_size_pt"][0] == canvas_width
    assert report["remaining_collisions"] == 0


def test_shared_y_axis_facets_are_detected_without_inventing_ticks():
    doc = pymupdf.open()
    page = doc.new_page(width=420, height=200)
    for x in [40, 230]:
        page.draw_rect([x, 30, x + 150, 160])
        for offset in [30, 100]:
            page.draw_line([x + offset, 160], [x + offset, 163])
    for y in [60, 130]:
        page.draw_line([37, y], [40, y])
    panels = detect_panels(doc.tobytes(), LayoutConfig())
    assert len(panels) == 2
    assert panels[1]["y_ticks"] == []
    assert "shared_axis_sibling" in panels[1]["evidence"]


def test_percentage_ticks_keep_numerical_axis_attachment(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path)
    for text in result["texts"]:
        if text["id"].startswith("y-"):
            text["text"] += "%"
    report = optimize_scene(path, scene, result, pdf, LayoutConfig())
    labels = [g for g in report["graph"] if g["role"] == "YTickLabel"]
    assert len(labels) == 2
    assert all("evidence" not in g["tick"] for g in labels)


def test_pairwise_matrix_keeps_unticked_correlation_cells():
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=400)
    for x in [40, 230]:
        for y in [30, 220]:
            page.draw_rect([x, y, x + 150, y + 150])
    for delta in [30, 100]:
        page.draw_line([40 + delta, 370], [40 + delta, 373])
        page.draw_line([37, 220 + delta], [40, 220 + delta])
        page.draw_line([37, 30 + delta], [40, 30 + delta])
        page.draw_line([230 + delta, 370], [230 + delta, 373])
    panels = detect_panels(doc.tobytes(), LayoutConfig())
    assert len(panels) == 4
    unticked = next(p for p in panels if p["row"] == 0 and p["column"] == 1)
    assert not unticked["x_ticks"] and not unticked["y_ticks"]
    assert "matrix_cell_alignment" in unticked["evidence"]


def test_shared_heading_reserves_space_above_all_panels(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path, cols=2, width=400)
    box, origin = [100, 4, 300, 12], [100, 12]
    scene["texts"].append(
        dict(id="heading", logical=dict(glyphs=[dict(bbox=box, origin=origin)], rotation=0))
    )
    result["texts"].append(
        dict(
            id="heading",
            text="Shared heading",
            bbox_pt=box[:],
            expected_origins_pt=[origin[:]],
            anchor_pt=origin[:],
            sizes_pt=[8],
            anchor_kind="left",
            final_body_size_pt=8,
            original_body_size_pt=8,
        )
    )
    root = etree.parse(str(path))
    etree.SubElement(root.getroot()[0], f"{{{SVG}}}text", id="heading").text = "Shared heading"
    root.write(str(path))
    report = optimize_scene(path, scene, result, pdf, LayoutConfig())
    heading = next(g for g in report["graph"] if g["id"] == "heading")
    assert heading["panel"] is None
    assert heading["shared_region"] == "top"
    assert heading["final_bbox"][3] < min(p["panel_bounds"][1] for p in report["panels"])
    assert sum(heading["final_bbox"][::2]) / 2 == pytest.approx(200)
    assert result["final_size_pt"][0] == 400


def test_axis_titles_reserve_explicit_tick_lengths(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path, width=400)
    box, origin = [4, 60, 10, 110], [10, 110]
    scene["texts"].append(dict(id="title", logical=dict(glyphs=[dict(bbox=box, origin=origin)], rotation=90)))
    result["texts"].append(
        dict(
            id="title",
            text="Title",
            bbox_pt=[8, 120, 20, 220],
            expected_origins_pt=[[20, 220]],
            anchor_pt=[20, 220],
            sizes_pt=[16],
            anchor_kind="left",
            final_body_size_pt=16,
            original_body_size_pt=8,
        )
    )
    root = etree.parse(str(path))
    etree.SubElement(root.getroot()[0], f"{{{SVG}}}text", id="title").text = "Title"
    root.write(str(path))
    report = optimize_scene(path, scene, result, pdf, LayoutConfig())
    assert report["panels"][0]["graphic_extensions"][0] >= 3
    title = next(t for t in result["texts"] if t["id"] == "title")
    assert title["bbox_pt"][0] >= 0


def test_outlined_equation_keeps_vector_geometry_without_chart_detection(tmp_path):
    path, scene, result, _ = fixture_scene(tmp_path)
    root = etree.parse(str(path))
    for node in root.xpath('//*[local-name()="text"]'):
        node.getparent().remove(node)
    root.write(str(path))
    scene["texts"] = []
    result["texts"] = []
    document = pymupdf.open()
    document.new_page(width=200, height=200).draw_line((20, 30), (170, 30))
    before = path.read_bytes()
    report = optimize_scene(path, scene, result, document.tobytes(), LayoutConfig())
    assert report["strategy"] == "preserve_graphics_without_editable_text"
    assert path.read_bytes() == before
    assert report["original_graphic_objects"] == report["final_graphic_objects"] == 1
    assert result["warnings"]


def test_shared_axis_title_reserves_space_below_all_panels(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path, cols=2, width=400)
    box, origin = [100, 190, 300, 198], [100, 198]
    scene["texts"].append(
        dict(id="heading", logical=dict(glyphs=[dict(bbox=box, origin=origin)], rotation=0))
    )
    result["texts"].append(
        dict(
            id="heading",
            text="Shared heading",
            bbox_pt=box[:],
            expected_origins_pt=[origin[:]],
            anchor_pt=origin[:],
            sizes_pt=[8],
            anchor_kind="left",
            final_body_size_pt=8,
            original_body_size_pt=8,
        )
    )
    root = etree.parse(str(path))
    etree.SubElement(root.getroot()[0], f"{{{SVG}}}text", id="heading").text = "Shared heading"
    root.write(str(path))
    report = optimize_scene(path, scene, result, pdf, LayoutConfig())
    heading = next(g for g in report["graph"] if g["id"] == "heading")
    assert heading["panel"] is None
    assert heading["shared_region"] == "bottom"
    assert heading["final_bbox"][1] > max(p["panel_bounds"][3] for p in report["panels"])
    assert sum(heading["final_bbox"][::2]) / 2 == pytest.approx(200)
    assert result["final_size_pt"][0] == 400


def test_atomic_paint_group_bounds_keep_child_clip_and_parent_transform():
    from figureclean.layout import visible_svg_bounds

    root = etree.fromstring(f'''<svg xmlns="{SVG}">
      <defs><clipPath id="clip"><path d="M 0 0 H 20 V 20 H 0 Z"/></clipPath></defs>
      <g id="paint" transform="translate(8,4)">
        <path d="M -10 -10 H 30 V 30 H -10 Z" clip-path="url(#clip)"/>
      </g></svg>''')
    ids = {node.get("id"): node for node in root.iter() if node.get("id")}
    assert visible_svg_bounds(ids["paint"], ids) == pytest.approx([6, 3, 21, 18])


def test_boundary_tick_is_not_a_shared_axis_title():
    from figureclean.layout import shared_decoration_region

    panels = [
        dict(
            column=i,
            original_data_bounds=[20 + i * 100, 20, 110 + i * 100, 100],
            original_panel_bounds=[i * 100, 0, (i + 1) * 100, 130],
            evidence=[],
        )
        for i in range(2)
    ]
    assert shared_decoration_region([106, 105, 124, 112], panels) is None
    assert shared_decoration_region([80, 118, 160, 126], panels) == "bottom"


def test_external_colored_symbols_identify_parent_legend():
    doc = pymupdf.open()
    page = doc.new_page(width=250, height=200)
    page.draw_rect([30, 30, 180, 160])
    for delta in [30, 70]:
        page.draw_line([30 + delta, 160], [30 + delta, 163])
        page.draw_line([27, 30 + delta], [30, 30 + delta])
    for index, color in enumerate([(1, 0, 0), (0, 1, 0), (0, 0, 1)]):
        page.draw_circle([210, 60 + index * 15], 2, fill=color)
    panels = detect_panels(doc.tobytes(), LayoutConfig())
    from figureclean.layout import shared_decoration_region

    assert shared_decoration_region([217, 55, 240, 65], panels) == "right"
    assert shared_decoration_region([184, 55, 190, 65], panels) is None


def test_short_shared_title_in_facet_gap_is_not_a_numeric_tick():
    from figureclean.layout import shared_decoration_region

    panels = [
        dict(
            column=i,
            original_data_bounds=[20 + i * 100, 20, 110 + i * 100, 100],
            original_panel_bounds=[i * 100, 0, (i + 1) * 100, 130],
            evidence=[],
        )
        for i in range(2)
    ]
    box = [106, 118, 124, 126]
    assert shared_decoration_region(box, panels, text="Time") == "bottom"
    assert shared_decoration_region(box, panels, text="10") is None


def test_page_padding_does_not_assign_next_y_title_to_previous_facet():
    doc = pymupdf.open()
    page = doc.new_page(width=500, height=200)
    for left in [40, 200]:
        page.draw_rect([left, 30, left + 110, 160])
        for delta in [30, 70]:
            page.draw_line([left + delta, 160], [left + delta, 163])
            page.draw_line([left - 3, 30 + delta], [left, 30 + delta])
    page.insert_text([176, 120], "Second axis", fontsize=8, rotate=90)
    panels = detect_panels(doc.tobytes(), LayoutConfig())
    from figureclean.layout import owner

    assert owner([167, 75, 176, 120], panels)["id"] == panels[1]["id"]
    assert panels[0]["original_data_bounds"] == [40, 30, 150, 160]
    assert panels[1]["original_data_bounds"] == [200, 30, 310, 160]


@pytest.mark.parametrize(
    "path,expected", [("M 10 -10 V 30", [7.5, 0, 7.5, 15]), ("M -10 10 H 30", [0, 7.5, 15, 7.5])]
)
def test_zero_area_stroked_centerline_keeps_valid_clip(path, expected):
    from figureclean.layout import visible_svg_bounds

    root = etree.fromstring(f'''<svg xmlns="{SVG}">
      <defs><clipPath id="clip"><path d="M 0 0 H 20 V 20 H 0 Z"/></clipPath></defs>
      <path id="line" d="{path}" style="stroke:black;fill:none" clip-path="url(#clip)"/>
    </svg>''')
    ids = {node.get("id"): node for node in root.iter() if node.get("id")}
    assert visible_svg_bounds(ids["line"], ids) == pytest.approx(expected)


def test_fully_clipped_geometry_keeps_original_object_with_clip_cell():
    from figureclean.layout import visible_svg_bounds

    root = etree.fromstring(f'''<svg xmlns="{SVG}">
      <defs><clipPath id="clip"><path d="M 0 0 H 20 V 20 H 0 Z"/></clipPath></defs>
      <path id="line" d="M 100 -10 V 30" style="stroke:black;fill:none" clip-path="url(#clip)"/>
    </svg>''')
    before = etree.tostring(root)
    ids = {node.get("id"): node for node in root.iter() if node.get("id")}
    assert visible_svg_bounds(ids["line"], ids) == pytest.approx([0, 0, 15, 15])
    assert etree.tostring(root) == before


def test_conflict_report_is_model_specific_and_does_not_resize_input(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path, width=60, font_size=15)
    before = path.read_bytes()
    with pytest.raises(LayoutInfeasible) as caught:
        optimize_scene(
            path, scene, result, pdf, LayoutConfig(auto_reduce_tick_fonts=False, allow_size_expansion=False)
        )
    error = caught.value
    assert error.quality_status == "FAILED"
    diagnosis = error.issues[0]
    assert diagnosis["mathematical_infeasibility_proven"] is False
    assert diagnosis["current_size_pt"] == [60, 60]
    assert diagnosis["constraints"]
    assert diagnosis["size_estimate"]["width_pt"] > 60
    assert diagnosis["size_estimate"]["requires_user_authorization"]
    assert path.read_bytes() == before
    assert result["final_size_pt"] == [60, 60]


def test_partial_axis_backdrops_do_not_exclude_marginal_plots_and_headers():
    with pymupdf.open() as doc:
        page = doc.new_page(width=400, height=200)
        frames = [[23, 49, 151, 174], [223, 49, 351, 174]]
        for i, frame in enumerate(frames):
            page.draw_rect([i * 200, 49, i * 200 + 151, 200], fill=(1, 1, 1))
            page.draw_rect(frame)
        panels = detect_panels(doc.tobytes(), LayoutConfig(panels=frames))
    assert [p["original_panel_bounds"] for p in panels] == [[0, 0, 200, 200], [200, 0, 400, 200]]
    from figureclean.layout import owner

    assert owner([23, 2, 45, 10], panels)["id"] == panels[0]["id"]
    assert owner([352, 90, 380, 110], panels)["id"] == panels[1]["id"]


def test_dual_axis_titles_attach_to_axes_across_inferred_cell_boundary():
    """A right title may lie inside the next inferred grid cell."""
    from figureclean.layout import axis_title_owner, owner

    panels = [
        dict(
            id="left",
            original_panel_bounds=[0, 0, 215, 220],
            original_data_bounds=[28, 26, 206, 196],
            y_ticks=[{}],
            right_y_ticks=[{}],
        ),
        dict(
            id="right",
            original_panel_bounds=[215, 0, 450, 220],
            original_data_bounds=[252, 26, 430, 196],
            y_ticks=[{}],
            right_y_ticks=[{}],
        ),
    ]
    right_title = [217, 66, 224, 157]
    left_title = [232, 88, 238, 135]
    assert owner(right_title, panels)["id"] == "right"
    assert axis_title_owner(right_title, -90, panels)["id"] == "left"
    assert axis_title_owner(left_title, -90, panels)["id"] == "right"
    assert axis_title_owner(right_title, 0, panels) is None
    assert axis_title_owner([226, 80, 232, 120], -90, panels) is None


def test_vertical_in_plot_annotation_is_not_reassigned_to_neighbor_axis():
    from figureclean.layout import axis_title_owner

    panels = [
        dict(original_data_bounds=[0, 0, 100, 100], y_ticks=[{}], right_y_ticks=[{}]),
        dict(original_data_bounds=[120, 0, 220, 100], y_ticks=[{}], right_y_ticks=[{}]),
    ]
    assert axis_title_owner([85, 20, 90, 80], -90, panels) is None


def test_implicit_spacing_compacts_without_relaxing_fonts_or_width(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path, cols=2, width=90)
    sizes = [t["sizes_pt"][:] for t in result["texts"]]
    report = optimize_scene(path, scene, result, pdf, LayoutConfig())
    assert report["status"] == "feasible"
    assert report["spacing_adjustment"]["compacted"]
    assert result["final_size_pt"][0] == pytest.approx(90)
    assert [t["sizes_pt"] for t in result["texts"]] == sizes
    assert report["remaining_collisions"] == 0


def test_explicit_minimum_spacing_is_never_relaxed(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path, cols=2, width=90)
    source, before = path.read_bytes(), copy.deepcopy(result)
    with pytest.raises(LayoutInfeasible):
        optimize_scene(
            path,
            scene,
            result,
            pdf,
            LayoutConfig(min_text_gap_pt=1.5, auto_reduce_tick_fonts=False, allow_overlap_warnings=False),
        )
    assert path.read_bytes() == source
    assert result == before


def test_tick_clearance_uses_ink_tiers_without_lowering_gap():
    from figureclean.layout import horizontal_tick_separation

    a = dict(bounds=[0, 0, 10, 10], ink_boxes=[[0, 6, 4, 10], [6, 0, 10, 4]])
    b = dict(bounds=[0, 0, 10, 10], ink_boxes=[[0, 6, 4, 10], [6, 0, 10, 4]])
    assert horizontal_tick_separation(a, b, 1) == pytest.approx(5)


def test_crowded_ticks_shrink_without_changing_width_or_data_aspect(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path, width=60, font_size=15)
    report = optimize_scene(path, scene, result, pdf, LayoutConfig())
    assert report["status"] == "feasible"
    assert result["final_size_pt"][0] == 60
    assert result["axis_tick_font_adjustments"]
    assert report["data_aspect_ratio_error"] < 1e-9
    assert report["remaining_collisions"] == 0
    assert all(
        t["role"] in ("XTickLabel", "YTickLabel", "RightYTickLabel")
        for t in result["axis_tick_font_adjustments"]
    )


def test_unbound_annotation_overlaps_are_warnings_without_font_reduction(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path)
    root = etree.parse(str(path))
    group = root.xpath('//*[@id="figureclean-uniform-scale"]')[0]
    for ident in ("stat-a", "stat-b"):
        source = copy.deepcopy(scene["texts"][0])
        source["id"] = ident
        source["logical"]["glyphs"] = [dict(origin=[80, 80], bbox=[80, 74, 104, 80])]
        scene["texts"].append(source)
        text = copy.deepcopy(result["texts"][0])
        text.update(
            id=ident,
            text="5.31 h",
            bbox_pt=[80, 74, 104, 80],
            expected_origins_pt=[[80, 80]],
            anchor_pt=[80, 80],
        )
        result["texts"].append(text)
        etree.SubElement(group, f"{{{SVG}}}text", id=ident).text = "5.31 h"
    root.write(str(path))
    report = optimize_scene(path, scene, result, pdf, LayoutConfig())
    assert report["remaining_collisions"] > 0
    assert result["quality_status"] == "PASS_WITH_WARNINGS"
    assert result["warnings"]
    assert all(t["sizes_pt"] == [8] for t in result["texts"])
    assert len(result["texts"]) == 6
    assert not report["artboard_overflow"]
    assert result["final_size_pt"][0] == 200
    assert report["normalized_data_coordinate_error"] == 0


def test_authorized_size_expansion_is_reported_and_can_be_disabled(tmp_path):
    path, scene, result, pdf = fixture_scene(tmp_path, width=40, font_size=15)
    original_fonts = [t["sizes_pt"][:] for t in result["texts"]]
    report = optimize_scene(path, scene, result, pdf, LayoutConfig(auto_reduce_tick_fonts=False))
    assert result["final_size_pt"][0] > 40
    assert report["size_adjustment"]["original_size_pt"][0] == 40
    assert result["quality_status"] == "PASS_WITH_WARNINGS"
    assert [t["sizes_pt"] for t in result["texts"]] == original_fonts


@pytest.mark.parametrize("horizontal", [True, False])
def test_one_axis_bar_chart_has_evidenced_data_region(horizontal):
    with pymupdf.open() as doc:
        page = doc.new_page(width=220, height=220)
        bounds = [30, 30, 190, 170]
        page.draw_rect(bounds, color=(0, 0, 0))
        for i, length in enumerate([90, 120, 60]):
            if horizontal:
                page.draw_rect([30, 45 + i * 35, 30 + length, 60 + i * 35], color=None, fill=(0.8, 0.2, 0.3))
            else:
                page.draw_rect(
                    [45 + i * 35, 170 - length, 60 + i * 35, 170], color=None, fill=(0.8, 0.2, 0.3)
                )
        for tick in [60, 100, 140]:
            if horizontal:
                page.draw_line((tick, 170), (tick, 173))
            else:
                page.draw_line((27, tick), (30, tick))
        panels = detect_panels(doc.tobytes(), LayoutConfig())
    assert len(panels) == 1
    assert panels[0]["original_data_bounds"] == bounds
    assert ("horizontal_bar_series" if horizontal else "vertical_bar_series") in panels[0]["evidence"]
    assert panels[0]["y_ticks" if horizontal else "x_ticks"] == []


def test_colored_legend_boxes_do_not_prove_a_bar_axis():
    with pymupdf.open() as doc:
        page = doc.new_page(width=220, height=220)
        page.draw_rect([30, 30, 190, 170], color=(0, 0, 0))
        for i in range(3):
            page.draw_rect([50, 45 + i * 35, 65, 60 + i * 35], color=None, fill=(0.8, 0.2, 0.3))
        for tick in [60, 100, 140]:
            page.draw_line((tick, 170), (tick, 173))
        with pytest.raises(LayoutInfeasible, match="No sufficiently supported"):
            detect_panels(doc.tobytes(), LayoutConfig())


@pytest.mark.parametrize("legend_gap", [4, 6, 16])
def test_close_legend_does_not_capture_rightmost_axis_tick(tmp_path, legend_gap):
    from figureclean.layout import shared_right_decoration

    path, scene, result, pdf = fixture_scene(tmp_path)
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    page = doc[0]
    page.draw_line((170, 160), (170, 163))
    for y, color in zip([50, 80, 110], [(1, 0, 0), (0, 1, 0), (0, 0, 1)]):
        page.draw_rect((170 + legend_gap, y, 174 + legend_gap, y + 4), fill=color)
    panels = detect_panels(doc.tobytes(), LayoutConfig())
    assert len(panels) == 1
    assert 170 < panels[0]["shared_right_boundary"] < 170 + legend_gap
    assert not shared_right_decoration([170, 160, 170, 163], panels)
    assert shared_right_decoration([170 + legend_gap, 50, 174 + legend_gap, 54], panels)
    root = etree.parse(str(path))
    etree.SubElement(
        root.getroot()[0],
        f"{{{SVG}}}path",
        id="edge-tick",
        d="M170 160 V163",
        transform=f"scale({PX})",
        style="fill:none;stroke:#000000",
    )
    root.write(str(path))
    report = optimize_scene(path, scene, result, doc.tobytes(), LayoutConfig())
    tick = next(g for g in report["graphics"] if g["id"] == "edge-tick")
    panel = report["panels"][0]
    assert tick["panel"] == panel["id"]
    assert tick["final_bounds"][0] == pytest.approx(panel["data_bounds"][2])
    assert tick["final_bounds"][1] == pytest.approx(panel["data_bounds"][3])


def test_unrecognized_layout_preserves_geometry_and_requested_typography(tmp_path):
    svg, scene, result, pdf = fixture_scene(tmp_path)
    document = pymupdf.open()
    document.new_page(width=200, height=200)
    original = svg.read_bytes()
    before = copy.deepcopy(result)
    report = optimize_scene(
        svg, scene, result, document.tobytes(), LayoutConfig(unrecognized_layout="preserve")
    )
    assert svg.read_bytes() == original
    assert result["texts"] == before["texts"]
    assert result["final_size_pt"] == before["final_size_pt"]
    assert report["status"] == "retained_source_layout"
    assert not report["optimization_applied"]
    assert report["original_graphic_objects"] == report["final_graphic_objects"] == 1
    assert result["quality_status"] == "PASS_WITH_WARNINGS"


@pytest.mark.parametrize(
    "reason", ["Graphics exceed assigned panel", "Current layout model could not satisfy constraints"]
)
def test_layout_failure_warns_without_partial_scene_changes(tmp_path, monkeypatch, reason):
    import figureclean.layout as module

    svg, scene, result, pdf = fixture_scene(tmp_path)
    original = svg.read_bytes()
    before = copy.deepcopy(result)

    def fail(*args):
        svg.write_text("partial invalid scene")
        result["texts"].clear()
        raise LayoutInfeasible(reason)

    monkeypatch.setattr(module, "attempt_layout", fail)
    report = optimize_scene(svg, scene, result, pdf, LayoutConfig(unrecognized_layout="preserve"))
    assert svg.read_bytes() == original
    assert result["texts"] == before["texts"]
    assert result["final_size_pt"] == before["final_size_pt"]
    assert result["quality_status"] == "PASS_WITH_WARNINGS"
    assert report["recognition_failure"] == reason
    assert report["optimization_applied"] is False


def test_unexpected_programming_error_is_not_layout_warning(tmp_path, monkeypatch):
    import figureclean.layout as module

    svg, scene, result, pdf = fixture_scene(tmp_path)

    def fail(*args):
        raise RuntimeError("unexpected writer defect")

    monkeypatch.setattr(module, "attempt_layout", fail)
    with pytest.raises(RuntimeError, match="unexpected writer defect"):
        optimize_scene(svg, scene, result, pdf, LayoutConfig(unrecognized_layout="preserve"))
