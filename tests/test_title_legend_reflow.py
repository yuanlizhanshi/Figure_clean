"""Local reflow retains rich text, marker associations and source semantics."""

from copy import deepcopy
from dataclasses import replace

from lxml import etree
import pytest

from figureclean.title_wrap import wrap_title
from figureclean.legend_layout import space_legend_rows
from figureclean.backends.native_ai import restore_statistical_tokens
from test_proof_geometry import logical


def title():
    content = "alpha beta gamma"
    node = etree.Element("text")
    for char in content:
        etree.SubElement(node, "tspan", style="font-size:5px;baseline-shift:1px").text = char
    boxes = [[i * 3, -4, i * 3 + (0 if c == " " else 2), 0] for i, c in enumerate(content)]
    text = dict(
        id="title",
        text=content,
        glyph_ink_offsets_pt=boxes,
        bbox_pt=[10, 16, 54, 20],
        sizes_pt=[5] * len(content),
        expected_origins_pt=[[10 + i * 3, 20] for i in range(len(content))],
    )
    return node, text


def test_wrap_preserves_characters_styles_and_single_logical_object():
    node, text = title()
    styles = [s.get("style") for s in node]
    record = wrap_title(node, text, 17, 0.5, 1)
    assert record["lines"] == ["alpha ", "beta ", "gamma"]
    assert "".join(node.itertext()) == text["text"]
    assert [s.get("style") for s in node] == styles
    assert text["sizes_pt"] == [5] * len(text["text"])
    assert text["bbox_pt"][2] - text["bbox_pt"][0] <= 17
    assert text["expected_origins_pt"][6] == [10, 26]
    assert len(node.xpath("./tspan[@x]")) == 3


def test_unbreakable_title_is_unchanged():
    node, text = title()
    original = deepcopy(text)
    xml = etree.tostring(node)
    assert wrap_title(node, text, 5, 1, 1) is None
    assert text == original
    assert etree.tostring(node) == xml


def test_legend_moves_only_evidenced_marker_with_its_row():
    graph = [
        dict(id=str(i), shared_region="right", original_bbox=[10, i * 5, 30, i * 5 + 4]) for i in range(2)
    ]
    texts = {
        str(i): dict(
            bbox_pt=[10, i * 5, 30, i * 5 + 7], anchor_pt=[10, i * 5], expected_origins_pt=[[10, i * 5]]
        )
        for i in range(2)
    }
    nodes = {str(i): etree.Element("text") for i in range(2)}
    graphics = [
        dict(shared_region="right", bounds=[5, 6, 7, 8]),
        dict(shared_region=None, bounds=[5, 6, 7, 8]),
    ]
    data = deepcopy(graphics[1])
    changes = space_legend_rows(graph, texts, graphics, nodes, 1, 1)
    assert changes == [dict(id="1", shift_y_pt=3)]
    assert texts["1"]["bbox_pt"] == [10, 8, 30, 15]
    assert graphics[0]["legend_row_shift_pt"] == 3
    assert graphics[0]["legend_text_id"] == "1"
    assert graphics[1] == data
    assert space_legend_rows(graph, texts, graphics, nodes, 1, 1) == []
    assert graphics[0]["legend_row_shift_pt"] == 3


@pytest.mark.parametrize("fault", [None, "distance", "clip", "semantic"])
def test_expression_run_repair_requires_geometry_not_specific_variable_names(fault):
    content = "R = 0.96, p < 2.2e-16"
    if fault == "semantic":
        content = content.replace("p", "x")
    original = logical(content, [10] * len(content), [0] * len(content))
    for g in original.glyphs:
        g.advance_width = 6.013
    original.glyphs[0].font_name = "Arial-ItalicMT"
    if fault == "distance":
        original.glyphs[-1].origin = (500, 40)
    if fault == "clip":
        original.glyphs[-1].clip_context = ("other",)
    boundaries = [0, 2, 10, 12, len(content)]
    objects = [
        replace(original, id=f"t{i}", text=content[a:b], glyphs=original.glyphs[a:b])
        for i, (a, b) in enumerate(zip(boundaries, boundaries[1:]))
    ]
    groups, repairs = restore_statistical_tokens(objects, original.glyphs)
    if fault in ("distance", "clip"):
        assert groups[-1] is objects[-1]
        assert len(groups) > 1
        assert [g.id for obj in groups for g in obj.glyphs] == [g.id for g in original.glyphs]
    else:
        assert len(groups) == 1
        assert groups[0].text == content
        assert groups[0].glyphs == original.glyphs
        assert groups[0].runs[0].font_name == "Arial-ItalicMT"
        assert groups[0].glyph_positions == [g.origin for g in original.glyphs]


@pytest.mark.parametrize("role", ["XTickLabel", "YTickLabel", "RightYTickLabel"])
def test_tick_reduction_preserves_scripts_and_excludes_other_text(role):
    from figureclean.tick_typography import shrink_axis_ticks

    _, t = title()
    t.update(final_body_size_pt=8, sizes_pt=[8, 5.6], expected_origins_pt=[[10, 20], [14, 17]])
    other = deepcopy(t)
    texts = {"tick": t, "title": other}
    nodes = {k: etree.Element("text") for k in texts}
    graph = [dict(id="tick", panel="p", role=role), dict(id="title", panel="p", role="XAxisTitle")]
    before = deepcopy(other)
    result = {}
    shrink_axis_ticks(graph, texts, nodes, 1, [0, 0], {("p", role): 0.5}, result)
    assert t["sizes_pt"] == [4, 2.8]
    assert t["expected_origins_pt"][0] == [10, 20]
    assert t["expected_origins_pt"][1] == [12, 18.5]
    assert other == before
    assert "Below the 5 pt threshold" in result["warnings"][0]
