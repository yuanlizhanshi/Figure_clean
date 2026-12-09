"""Natural typography removes PDF compensation without moving scientific boundaries."""

from pathlib import Path
from lxml import etree
import pytest
from figureclean.backends.proof_geometry import FontCatalog, SVG, properties, set_properties
from figureclean.text.spacing import normalize_spacing
from figureclean.scaling import TypographyConfig


@pytest.fixture
def catalog():
    font = Path("/mnt/c/Windows/Fonts/arial.ttf")
    if not font.exists():
        pytest.skip("Arial unavailable")
    return FontCatalog([font])


def text_node(text):
    node = etree.Element("{" + SVG + "}text")
    for i, c in enumerate(text):
        span = etree.SubElement(node, "{" + SVG + "}tspan")
        span.text = c
        set_properties(
            span,
            font_size="10px",
            baseline_shift="0px",
            letter_spacing=f"{(i % 3 - 1) * 0.5}px",
            fill="#000000",
        )
    return node


def test_natural_font_pairs_replace_irregular_compensation(catalog):
    node = text_node("Transcription")
    result = normalize_spacing(node, ["ArialMT"] * len(node), catalog)
    assert result["changes"] and not result["skipped"]
    assert all(x["new_tracking"] == 0 for x in result["changes"] if x["pair"] not in ("Tr",))
    assert "".join(node.itertext()) == "Transcription"
    assert normalize_spacing(node, ["ArialMT"] * len(node), catalog)["changes"] == []


def test_scripts_and_math_operator_boundaries_keep_source_gaps(catalog):
    node = text_node("RNA h−1=x")
    set_properties(node[5], font_size="7px", baseline_shift="3px")
    set_properties(node[6], font_size="7px", baseline_shift="3px")
    before = [properties(s).copy() for s in node]
    report = normalize_spacing(node, ["ArialMT"] * len(node), catalog)
    assert all(x["index"] in (0, 1, 2, 3) for x in report["changes"])
    for i in range(4, len(node)):
        assert properties(node[i]) == before[i]


def test_spacing_mode_defaults_and_validation():
    assert TypographyConfig().spacing_mode == "natural"
    assert TypographyConfig(spacing_mode="preserve").spacing_mode == "preserve"
    with pytest.raises(ValueError, match="Spacing mode"):
        TypographyConfig(spacing_mode="stretch")


def test_missing_unicode_coverage_preserves_original_spacing(catalog):
    node = text_node("A\U00020000")
    before = [properties(s).copy() for s in node]
    result = normalize_spacing(node, ["ArialMT"] * len(node), catalog)
    assert not result["changes"]
    assert result["skipped"]
    assert [properties(s) for s in node] == before


def test_font_boundary_is_not_normalized(catalog):
    node = text_node("AB")
    before = [properties(s).copy() for s in node]
    result = normalize_spacing(node, ["ArialMT", "DifferentFace"], catalog)
    assert not result["changes"]
    assert [properties(s) for s in node] == before
