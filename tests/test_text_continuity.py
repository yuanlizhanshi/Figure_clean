"""Content-independent continuity and false-merge regression cases."""

from dataclasses import replace
import pytest
from test_proof_geometry import logical
from figureclean.backends.native_ai import restore_text_continuity


def fragments(text, cuts, scripts=(), rotated=False):
    sizes, shifts = [10] * len(text), [0] * len(text)
    for a, b, shift in scripts:
        sizes[a:b], shifts[a:b] = [7] * (b - a), [shift] * (b - a)
    whole = logical(text, sizes, shifts)
    for g in whole.glyphs:
        g.advance_width = 6.013
        if rotated:
            x, y = g.origin
            g.origin, g.direction = (y, -x), (0, -1)
    bounds = [0, *cuts, len(text)]
    return whole, [
        replace(whole, id=f"t{i}", text=text[a:b], glyphs=whole.glyphs[a:b])
        for i, (a, b) in enumerate(zip(bounds, bounds[1:]))
    ]


@pytest.mark.parametrize("rotated", [False, True])
@pytest.mark.parametrize(
    "text,cuts,scripts",
    [
        ("Expression (normalized intensity)", [12, 32], ()),
        ("Mean signal [a.u.]", [13, 17], ()),
        ("β = 0.12, q < 0.01", [2, 10, 12], ()),
        ("SO42− concentration", [2, 3, 5], ((2, 3, -2), (3, 5, 3))),
        ("χ2 statistic", [1, 2], ((1, 2, 3),)),
        ("H2O abundance", [1, 2, 4], ((1, 2, -2),)),
        ("Relative abundance", [9], ()),
    ],
)
def test_general_rich_text_has_one_group_without_named_expression_rules(text, cuts, scripts, rotated):
    whole, parts = fragments(text, cuts, scripts, rotated)
    if text.startswith("β"):
        whole.glyphs[0].font_name = "Arial-ItalicMT"
    groups, audit = restore_text_continuity(parts, whole.glyphs)
    assert len(groups) == 1
    assert groups[0].text == text
    assert groups[0].glyphs == whole.glyphs
    assert groups[0].glyph_positions == [g.origin for g in whole.glyphs]
    assert [r.font_size for r in groups[0].runs] == [g.font_size for g in whole.glyphs]
    assert audit[0]["evidence"]
    again, changes = restore_text_continuity(groups, whole.glyphs)
    assert again == groups and not changes


@pytest.mark.parametrize(
    "fault",
    [
        "ticks",
        "gap",
        "baseline",
        "clip",
        "scope",
        "rotation",
        "order",
        "paint",
        "missing_metrics",
        "intervening_artwork",
    ],
)
def test_independent_labels_remain_separate(fault):
    text = "1020" if fault == "ticks" else "AlphaBeta"
    whole, parts = fragments(text, [2 if fault == "ticks" else 5])
    right = parts[1]
    for g in right.glyphs:
        if fault == "gap":
            g.origin = (g.origin[0] + 10, g.origin[1])
        if fault == "baseline":
            g.origin = (g.origin[0], g.origin[1] + 10)
        if fault == "clip":
            g.clip_context = ("other",)
        if fault == "scope":
            g.resource_scope = "form2"
        if fault == "rotation":
            g.direction = (0, -1)
        if fault == "intervening_artwork":
            g.draw_order = 2
        if fault == "paint":
            g.fill = (1, 0, 0)
    source = whole.glyphs[:]
    if fault == "order":
        source.insert(5, replace(source[0], id=100))
    if fault == "missing_metrics":
        parts[0].glyphs[-1].advance_width = None
    groups, audit = restore_text_continuity(parts, source)
    assert groups == parts and audit == []


def test_font_change_does_not_split_a_continuous_word():
    whole, parts = fragments("MixedStyle", [5])
    for g in parts[1].glyphs:
        g.font_name = "Arial-ItalicMT"
        g.draw_order = 1
    groups, audit = restore_text_continuity(parts, whole.glyphs)
    assert len(groups) == 1
    assert groups[0].runs[-1].font_name == "Arial-ItalicMT"
    assert audit[0]["evidence"][0]["kind"] == "font_run_transition"
