"""SI whitespace corrections retain original glyph semantics and membership."""

from lxml import etree
import pytest
from figureclean.backends.native_ai import match_logical_svg
from test_proof_geometry import logical


@pytest.mark.parametrize("source,si", [("10−1.5", "10−1 .5"), ("dp,i+λ", "dp,i + λ"), ("a + b", "a  + b")])
def test_inferred_spaces_use_original_contiguous_glyphs(tmp_path, source, si):
    obj = logical(source, [10] * len(source), [0] * len(source))
    root = etree.Element("svg")
    t = etree.SubElement(
        root, "text", id="label", transform="matrix(1,0,0,1,0,0)", x=str(20 * 4 / 3), y=str(40 * 4 / 3)
    )
    t.text = si
    path = tmp_path / "in.svg"
    etree.ElementTree(root).write(str(path))
    groups, failures = match_logical_svg(path, obj.glyphs)
    assert not failures
    assert groups[0].text == source
    assert groups[0].glyphs == obj.glyphs


def test_non_whitespace_semantic_difference_rejected(tmp_path):
    obj = logical("10−4")
    root = etree.Element("svg")
    t = etree.SubElement(root, "text", id="label", transform="matrix(1,0,0,1,0,0)", x="26.667", y="53.333")
    t.text = "10− 5"
    path = tmp_path / "in.svg"
    etree.ElementTree(root).write(str(path))
    groups, failures = match_logical_svg(path, obj.glyphs)
    assert not groups and failures


@pytest.mark.parametrize("distance,expected", [(6.013, "R "), (100, "R")])
def test_omitted_space_preserved_only_at_nearby_source_boundary(tmp_path, distance, expected):
    obj = logical("R =", [10] * 3, [0] * 3)
    obj.glyphs[1].origin = (20 + distance, 40)
    root = etree.Element("svg")
    for index, text in [(0, "R"), (2, "=")]:
        g = obj.glyphs[index]
        node = etree.SubElement(
            root,
            "text",
            id=f"t{index}",
            transform="matrix(1,0,0,1,0,0)",
            x=str(g.origin[0] / 0.75),
            y=str(g.origin[1] / 0.75),
        )
        node.text = text
    path = tmp_path / "spaces.svg"
    etree.ElementTree(root).write(str(path))
    groups, failures = match_logical_svg(path, obj.glyphs)
    assert not failures
    assert len(groups) == 2
    assert groups[0].text == expected
    assert groups[1].text == "="
    ids = [g.id for group in groups for g in group.glyphs]
    assert len(ids) == len(set(ids))


def test_repeated_digits_do_not_match_across_distant_labels(tmp_path):
    obj = logical("111", [8] * 3, [0] * 3)
    obj.glyphs[2].origin = (90, 40)
    root = etree.Element("svg")
    for ident, text, x in [("eleven", "11", 26.013), ("one", "1", 90)]:
        node = etree.SubElement(
            root, "text", id=ident, transform="matrix(1,0,0,1,0,0)", x=str(x / 0.75), y=str(40 / 0.75)
        )
        node.text = text
    path = tmp_path / "repeated.svg"
    etree.ElementTree(root).write(str(path))
    groups, failures = match_logical_svg(path, obj.glyphs)
    assert not failures
    assert [g.source_glyph_ids for g in groups] == [[0, 1], [2]]


def test_space_after_superscript_keeps_following_baseline(tmp_path):
    obj = logical("1 h", [7, 10, 10], [5, 0, 0])
    root = etree.Element("svg")
    for index in [0, 2]:
        g = obj.glyphs[index]
        node = etree.SubElement(
            root,
            "text",
            id=f"t{index}",
            transform="matrix(1,0,0,1,0,0)",
            x=str(g.origin[0] / 0.75),
            y=str(g.origin[1] / 0.75),
        )
        node.text = g.unicode_text
    path = tmp_path / "script-space.svg"
    etree.ElementTree(root).write(str(path))
    groups, failures = match_logical_svg(path, obj.glyphs)
    assert not failures
    assert [g.text for g in groups] == ["1", " h"]
    assert groups[1].anchor == obj.glyphs[1].origin
    assert [r.baseline_shift for r in groups[1].runs] == [0, 0]


def test_center_anchor_disambiguates_overlapping_repeated_sequences(tmp_path):
    obj = logical("111", [6] * 3, [0] * 3)
    for glyph, x in zip(obj.glyphs, [100, 103, 114]):
        glyph.origin = (x, 40)
        glyph.advance_width = 3
    root = etree.Element("svg")
    for ident, text, x in [("pair", "11", 103), ("single", "1", 115.5)]:
        node = etree.SubElement(
            root,
            "text",
            id=ident,
            style="text-anchor:middle",
            transform="matrix(1,0,0,1,0,0)",
            x=str(x / 0.75),
            y=str(40 / 0.75),
        )
        node.text = text
    path = tmp_path / "center.svg"
    etree.ElementTree(root).write(str(path))
    groups, failures = match_logical_svg(path, obj.glyphs)
    assert not failures
    assert [obj.source_glyph_ids for obj in groups] == [[0, 1], [2]]


@pytest.mark.parametrize("alignment,anchor", [("start", 20), ("end", 56.065)])
def test_span_anchor_overrides_text_anchor(tmp_path, alignment, anchor):
    obj = logical("Growth", [10] * 6, [0] * 6)
    for glyph in obj.glyphs:
        glyph.advance_width = 6
    root = etree.Element("svg")
    node = etree.SubElement(
        root,
        "text",
        id="label",
        style="text-anchor:middle",
        transform="matrix(1,0,0,1,0,0)",
        x=str(anchor / 0.75),
        y=str(40 / 0.75),
    )
    etree.SubElement(node, "tspan", style=f"text-anchor:{alignment}").text = "Growth"
    path = tmp_path / "override.svg"
    etree.ElementTree(root).write(str(path))
    groups, failures = match_logical_svg(path, obj.glyphs)
    assert not failures
    assert groups[0].text == "Growth"


def test_si_positions_map_noncontiguous_source_without_changing_geometry(tmp_path):
    import json

    obj = logical("x2y", [10, 7, 10], [0, 4, 0])
    path = tmp_path / "fragment.svg"
    path.write_text(
        '<svg><text id="body" transform="matrix(1,0,0,1,0,0)" x="26.667" y="53.333">xy</text>'
        '<text id="script" transform="matrix(1,0,0,1,0,0)" '
        f'x="{obj.glyphs[1].origin[0] / 0.75}" y="{obj.glyphs[1].origin[1] / 0.75}">2</text></svg>'
    )
    sidecar = {
        "body": [
            {"text": g.unicode_text, "points_pt": [list(g.origin)]} for g in (obj.glyphs[0], obj.glyphs[2])
        ]
    }
    from pathlib import Path

    Path(str(path) + ".positions.json").write_text(json.dumps(sidecar))
    groups, failures = match_logical_svg(path, obj.glyphs)
    assert not failures
    assert groups[0].source_glyph_ids == [0, 2]
    assert groups[0].glyph_positions == [obj.glyphs[0].origin, obj.glyphs[2].origin]
    assert sorted(g.id for group in groups for g in group.glyphs) == [0, 1, 2]


def test_si_position_mapping_rejects_ambiguous_or_distant_glyph():
    import copy
    from figureclean.backends.native_ai import _position_group

    glyph = logical("x").glyphs[0]
    duplicate = copy.deepcopy(glyph)
    duplicate.id = 999
    character = {"text": "x", "points_pt": [glyph.origin]}
    assert _position_group([character], [glyph, duplicate], set()) is None
    character["points_pt"] = [(1000, 1000)]
    assert _position_group([character], [glyph], set()) is None


@pytest.mark.parametrize("rotated", [False, True])
def test_log_base_fc_repair_preserves_glyph_membership_and_script(rotated):
    from dataclasses import replace
    from test_proof_geometry import logical
    from figureclean.backends.native_ai import restore_log_fc_tokens

    whole = logical("log2FC", [10, 10, 10, 7, 10, 10], [0, 0, 0, -2, 0, 0])
    for glyph in whole.glyphs:
        glyph.advance_width = 6.013
        if rotated:
            x, y = glyph.origin
            glyph.origin = (y, -x)
            glyph.direction = (0, -1)
    parts = [
        replace(
            whole, id=name, text="".join(g.unicode_text for g in whole.glyphs[a:b]), glyphs=whole.glyphs[a:b]
        )
        for name, a, b in [("log", 0, 3), ("base", 3, 4), ("FC", 4, 6)]
    ]
    merged, repairs = restore_log_fc_tokens(parts, whole.glyphs)
    assert len(merged) == 1 and len(repairs) == 1
    assert merged[0].text == "log2FC"
    assert merged[0].source_glyph_ids == list(range(6))
    assert merged[0].glyphs == whole.glyphs
    assert merged[0].runs[3].font_size == 7
    assert merged[0].runs[3].baseline_shift == -2
    # A normal-sized numeric label is not a script association.
    whole.glyphs[3].font_size = 10
    assert restore_log_fc_tokens(parts, whole.glyphs)[1] == []


@pytest.mark.parametrize("rotated", [False, True])
def test_balanced_log_title_repair_retains_rich_text_and_rejects_distant_parts(rotated):
    from dataclasses import replace
    from test_proof_geometry import logical
    from figureclean.backends.native_ai import restore_log_expression_tokens

    text = "−log10(adjusted P value)"
    sizes = [10] * len(text)
    shifts = [0] * len(text)
    sizes[4:6] = [7, 7]
    shifts[4:6] = [-2, -2]
    whole = logical(text, sizes, shifts)
    for glyph in whole.glyphs:
        glyph.advance_width = 6.013
        if rotated:
            x, y = glyph.origin
            glyph.origin = (y, -x)
            glyph.direction = (0, -1)
    parts = [
        replace(whole, id=str(a), text=text[a:b], glyphs=whole.glyphs[a:b])
        for a, b in [(0, 7), (7, len(text) - 1), (len(text) - 1, len(text))]
    ]
    merged, repairs = restore_log_expression_tokens(parts, whole.glyphs)
    assert len(merged) == 1 and len(repairs) == 1
    assert merged[0].text == text
    assert merged[0].glyphs == whole.glyphs
    assert merged[0].runs[4].font_size == 7
    assert merged[0].runs[4].baseline_shift == -2
    assert merged[0].source_glyph_ids == [g.id for g in whole.glyphs]
    glyph = whole.glyphs[-1]
    glyph.origin = (glyph.origin[0] + 100, glyph.origin[1] + 100)
    retained, _ = restore_log_expression_tokens(parts, whole.glyphs)
    assert retained[-1] is parts[-1]
    assert len(retained) == 2


def test_script_membership_uses_source_geometry_after_si_baseline_normalization():
    from figureclean.backends.native_ai import _position_group

    glyph = logical("E", [2.18], [0]).glyphs[0]
    original = glyph.origin
    character = {"text": "E", "points_pt": [[original[0], original[1] + 1.876]]}
    assert _position_group([character], [glyph], set()) == [glyph]
    assert glyph.origin == original
    assert _position_group([character], [glyph], {glyph.id}) is None


def test_complete_baseline_sequence_recovers_reflow_without_claiming_scripts():
    from figureclean.backends.native_ai import _baseline_candidates

    obj = logical(
        "Pi(d)+Qi(d)", [10, 7, 10, 10, 10, 10, 10, 7, 10, 10, 10], [0, -2, 0, 0, 0, 0, 0, -2, 0, 0, 0]
    )
    candidates = _baseline_candidates("P (d) + Q (d)", obj.glyphs, set(), obj.anchor, "start")
    assert len(candidates) == 1
    assert "".join(g.unicode_text for g in candidates[0][1]) == "P(d)+Q(d)"
    assert not _baseline_candidates("P(d)+Q(x)", obj.glyphs, set(), obj.anchor, "start")


@pytest.mark.parametrize("script", [False, True])
def test_reflowed_spans_recover_reversed_source_runs_without_false_subscript(tmp_path, script):
    import json
    from pathlib import Path

    body = logical("HNRNPA3", [8] * 7, [0] * 7).glyphs
    note = logical("Growth = 0.06", [5.6 if script else 7.2] * 13, [-4] * 13).glyphs
    for g in note:
        g.id += 7
        g.origin = (g.origin[0] + 43, g.origin[1])
    root = etree.Element("svg")
    node = etree.SubElement(root, "text", id="label", transform="matrix(1,0,0,1,0,0)")
    etree.SubElement(node, "tspan").text = "HNRNPA3"
    etree.SubElement(node, "tspan", style="baseline-shift:sub").text = "Growth = 0.06"
    path = tmp_path / "reflow.svg"
    etree.ElementTree(root).write(str(path))
    positions = [
        {"text": g.unicode_text, "points_pt": [[g.origin[0] + (7 if g in body else 0), g.origin[1]]]}
        for g in body + note
    ]
    Path(str(path) + ".positions.json").write_text(json.dumps({"label": positions}))
    groups, failures = match_logical_svg(path, note + body)
    assert not failures
    assert len(groups) == (1 if script else 2)
    assert [g.id for obj in groups for g in obj.glyphs] == list(range(20))
    assert [g.origin for obj in groups for g in obj.glyphs] == [g.origin for g in body + note]
    if not script:
        assert [obj.text for obj in groups] == ["HNRNPA3", "Growth = 0.06"]


def test_span_recovery_rejects_ambiguous_source_and_semantic_changes():
    from dataclasses import replace
    from figureclean.backends.native_ai import _span_groups

    obj = logical("AB", [8, 8], [0, 0])
    node = etree.fromstring("<text><tspan>A</tspan><tspan>B</tspan></text>")
    points = [{"text": g.unicode_text, "points_pt": [g.origin]} for g in obj.glyphs]
    duplicated = obj.glyphs + [replace(g, id=g.id + 2) for g in obj.glyphs]
    assert _span_groups(node, points, duplicated, set()) is None
    assert _span_groups(node, points, obj.glyphs, {0}) is None
    points[1]["text"] = "C"
    assert _span_groups(node, points, obj.glyphs, set()) is None


def test_split_membership_materializes_all_geometry_objects(tmp_path, monkeypatch):
    from dataclasses import replace
    import pymupdf
    from figureclean.backends import proof_geometry

    whole = logical("AB", [10, 10], [0, -6])
    parts = [
        replace(
            whole,
            id=f"label-source-{i}",
            text=g.unicode_text,
            glyphs=[g],
            source_glyph_ids=[g.id],
            source_frame_ids=["label"],
        )
        for i, g in enumerate(whole.glyphs)
    ]
    monkeypatch.setattr(proof_geometry, "parse_glyphs", lambda data: whole.glyphs)
    monkeypatch.setattr(proof_geometry, "match_logical_svg", lambda *args: (parts, []))
    monkeypatch.setattr(proof_geometry, "restore_text_continuity", lambda *args: (parts, []))
    monkeypatch.setattr(proof_geometry, "resolve_missing_fonts", lambda obj, *args: (obj, []))
    monkeypatch.setattr(proof_geometry, "configured_text", lambda obj, *args: obj)
    monkeypatch.setattr(
        proof_geometry,
        "text_node",
        lambda obj, *args, **kwargs: (etree.Element("{http://www.w3.org/2000/svg}text", id=obj.id), {}),
    )
    svg = tmp_path / "in.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"><text id="label">AB</text></svg>')
    doc = pymupdf.open()
    doc.new_page(width=100, height=100)
    scene = proof_geometry.adapt(doc.tobytes(), svg, tmp_path / "out.svg", [])
    assert [t["id"] for t in scene["texts"]] == [p.id for p in parts]
    assert scene["logical_repairs"][0]["kind"] == "source_verified_si_span_split"
