"""Adapter invariants and independently observed Illustrator acceptance."""

import base64
import io
import json
from pathlib import Path

from lxml import etree
from PIL import Image
import pytest

from figureclean.backends.proof_geometry import (
    SVG,
    XLINK,
    FontCatalog,
    fold_image_masks,
    split_paint_alpha,
    text_node,
    resolve_missing_fonts,
)
from figureclean.text.glyph_parser import Glyph
from figureclean.text.native_models import RichTextObject, RichTextRun


@pytest.fixture
def fonts():
    path = Path("/mnt/c/Windows/Fonts/arial.ttf")
    if not path.exists():
        pytest.skip("Licensed Arial test fixture not installed")
    return FontCatalog([path])


def test_missing_font_resolution_is_explicit_and_preserves_source(fonts):
    obj = logical("A", [10], [0])
    obj.glyphs[0].font_name = obj.runs[0].font_name = "Helvetica"
    with pytest.raises(ValueError, match="Missing exact original"):
        resolve_missing_fonts(obj, fonts, None, {"Helvetica": 0})
    changed, report = resolve_missing_fonts(obj, fonts, "Arial", {"Helvetica": 0})
    assert changed.glyphs[0].font_name == "ArialMT"
    assert obj.glyphs[0].font_name == "Helvetica"
    assert report[0]["source_font"] == "Helvetica"
    assert fonts.character(changed.glyphs[0])["gid"] != 999999


def test_font_fallback_rejects_missing_glyph_and_unknown_style(fonts):
    obj = logical("\U0010ffff", [10], [0])
    obj.glyphs[0].font_name = "Unavailable"
    with pytest.raises(ValueError, match="style evidence"):
        resolve_missing_fonts(obj, fonts, "Arial", {})
    with pytest.raises(ValueError, match="covers"):
        resolve_missing_fonts(obj, fonts, "Arial", {"Unavailable": 0})


def logical(text="10−4", sizes=(10, 10, 7, 7), shifts=(0, 0, 4, 4)):
    glyphs = []
    for i, (char, size, shift) in enumerate(zip(text, sizes, shifts)):
        glyphs.append(
            Glyph(
                i,
                0,
                char,
                999999,
                "ArialMT",
                size,
                (20 + i * 6.013, 40 - shift),
                (20 + i * 6.013, 30 - shift, 26 + i * 6.013, 42 - shift),
                (1, 0),
                (0, 0, 0),
                1,
                0,
            )
        )
    return RichTextObject(
        "label",
        text,
        [RichTextRun(g.unicode_text, g.font_name, g.font_size, s, g.fill) for g, s in zip(glyphs, shifts)],
        (20, 40),
        0,
        [g.origin for g in glyphs],
        [g.id for g in glyphs],
        [],
        (),
        0,
        1,
        glyphs,
    )


def test_real_script_size_and_baseline_survive_without_independent_positions(fonts):
    node, audit = text_node(logical(), fonts)
    assert "".join(node.itertext()) == "10−4"
    assert [a["size"] for a in audit] == [10, 10, 7, 7]
    assert [a["baseline_shift"] for a in audit] == [0, 0, 4, 4]
    assert all("x" not in n.attrib and "y" not in n.attrib for n in node)
    assert "font-size:9.33333333333px" in node[2].get("style")


def test_full_font_gid_never_uses_pdf_subset_index(fonts):
    _, audit = text_node(logical(), fonts)
    assert all(0 < a["full_font_gid"] < fonts.fonts["ArialMT"]["maxp"].numGlyphs for a in audit)
    assert all(a["subset_gid"] == 999999 for a in audit)


def test_tracking_quantization_does_not_accumulate_error(fonts):
    obj = logical("0123456789" * 8, [8] * 80, [0] * 80)
    _, audit = text_node(obj, fonts)
    assert max(abs(a["predicted_origin_error"]) for a in audit) <= 0.004000001


def test_missing_font_is_a_hard_failure(fonts):
    obj = logical()
    obj.glyphs[0].font_name = "Unavailable-Scientific-Font"
    with pytest.raises(KeyError):
        text_node(obj, fonts)


def embed(image):
    out = io.BytesIO()
    image.save(out, format="PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def masked_image(unaligned=False):
    root = etree.Element(f"{{{SVG}}}svg")
    defs = etree.SubElement(root, f"{{{SVG}}}defs")
    mask = etree.SubElement(defs, f"{{{SVG}}}mask", id="m", maskUnits="userSpaceOnUse", width="1", height="1")
    gray = Image.new("L", (2, 2))
    gray.putdata([0, 64, 128, 255])
    m = etree.SubElement(mask, f"{{{SVG}}}image", width="1", height="1")
    m.set(f"{{{XLINK}}}href", embed(gray))
    if unaligned:
        m.set("transform", "translate(.1,0)")
    image = etree.SubElement(root, f"{{{SVG}}}image", id="i", width="1", height="1", mask="url(#m)")
    image.set(f"{{{XLINK}}}href", embed(Image.new("RGBA", (2, 2), (10, 80, 230, 255))))
    return root, image


def test_aligned_raster_mask_retains_rgb_and_exact_alpha():
    root, node = masked_image()
    changes = fold_image_masks(root)
    pixels = Image.open(io.BytesIO(base64.b64decode(node.get(f"{{{XLINK}}}href").split(",")[1])))
    assert list(pixels.getdata()) == [(10, 80, 230, a) for a in [0, 64, 128, 255]]
    assert len(changes) == 1 and node.get("mask") is None


def test_unknown_mask_alignment_is_not_silently_deleted():
    root, node = masked_image(True)
    before = etree.tostring(root)
    assert fold_image_masks(root) == []
    assert etree.tostring(root) == before


@pytest.mark.parametrize("opacity,groups", [(1, 0), (0.4, 1)])
def test_separate_paint_alpha_keeps_compositing_boundary(opacity, groups):
    root = etree.fromstring(
        f'<svg xmlns="{SVG}"><path id="p" d="M0 0H10V10H0Z" fill="red" stroke="blue" fill-opacity=".6" stroke-opacity=".8" opacity="{opacity}"/></svg>'
    )
    split_paint_alpha(root)
    assert len(root.xpath('//*[local-name()="path"]')) == 2
    assert len(root.xpath('//*[local-name()="g"]')) == groups
    assert {n.get("d") for n in root.xpath('//*[local-name()="path"]')} == {"M0 0H10V10H0Z"}


def test_actual_illustrator_correlation_acceptance():
    folder = (
        Path(__file__).resolve().parents[1] / "archive/2026-12-04/benchmarks/proof_native_v42/correlation"
    )
    if not (folder / "acceptance.json").exists():
        pytest.skip("Local Illustrator observation artifact absent")
    report = json.loads((folder / "acceptance.json").read_text())
    s = report["summary"]
    assert s["passed"] and (s["logical_objects"], s["rich_objects"], s["editable_characters"]) == (
        16,
        12,
        117,
    )
    assert s["glyph_max_displacement_pt"] <= 0.05 and s["font_substitutions"] == 0
    assert s["matched_vector_drawings"] == 41 and s["native_raster_images"] == 1
    observation = json.loads((folder / "correlation_clean.ai.json").read_text())
    stat = next(f for f in observation["frames"] if f["contents"].startswith("R ="))
    assert all(c["font"] == "Arial-ItalicMT" for c in stat["characters"] if c["text"] in ("R", "p"))


def test_font_limits_preserve_script_ratio_and_original(fonts):
    from figureclean.backends.proof_geometry import configured_text

    original = logical()
    styled = configured_text(original, fonts, "Arial", 12, 14)
    assert [g.font_size for g in styled.glyphs] == pytest.approx([12, 12, 8.4, 8.4])
    assert [r.baseline_shift for r in styled.runs] == pytest.approx([0, 0, 4.8, 4.8])
    assert [g.font_size for g in original.glyphs] == [10, 10, 7, 7]
    assert [g.font_size for g in configured_text(original, fonts, None, 6, 12).glyphs] == [10, 10, 7, 7]
    assert [g.font_size for g in configured_text(original, fonts, None, None, 6).glyphs] == pytest.approx(
        [6, 6, 4.2, 4.2]
    )


def test_unknown_stroke_width_does_not_crash_or_delete():
    from figureclean.backends.proof_geometry import remove_unoccluding_white_panels

    root = etree.fromstring(
        f'<svg xmlns="{SVG}"><path id="p" transform="scale(1.33333)" style="fill:#ffffff;stroke:#ffffff"/></svg>'
    )
    scene = dict(
        texts=[], graphics=[dict(id="p", type="path", pdf_source=dict(width=None, bounds=[0, 0, 10, 10]))]
    )
    assert remove_unoccluding_white_panels(root, scene) == []
    assert len(root) == 1


def test_verified_first_white_page_background_can_be_removed():
    from figureclean.backends.proof_geometry import remove_unoccluding_white_panels

    root = etree.fromstring(
        f'<svg xmlns="{SVG}"><path id="p" transform="scale(1.33333)" style="fill:#ffffff;stroke:#ffffff"/></svg>'
    )
    scene = dict(
        texts=[],
        graphics=[
            dict(
                id="p",
                type="path",
                pdf_source=dict(width=None, bounds=[0, 0, 10, 10], seqno=0, fill=[1, 1, 1], drawing=0),
            )
        ],
    )
    assert len(remove_unoccluding_white_panels(root, scene)) == 1
    assert len(root) == 0


def test_metric_substitution_requires_measured_advance_compatibility(fonts):
    obj = logical("A", [10], [0])
    obj.glyphs[0].font_name = obj.runs[0].font_name = "MissingFace"
    policy = {"strategy": "metric_compatible_substitution", "family": "Arial"}
    obj.glyphs[0].advance_width = 100
    with pytest.raises(ValueError, match="compatible advance"):
        resolve_missing_fonts(obj, fonts, "Arial", {"MissingFace": 0}, policy)
    face = fonts.fonts["ArialMT"]
    obj.glyphs[0].advance_width = face["hmtx"]["A"][0] / face["head"].unitsPerEm * 10
    changed, report = resolve_missing_fonts(obj, fonts, "Arial", {"MissingFace": 0}, policy)
    assert changed.glyphs[0].font_name == "ArialMT"
    assert report[0]["advance_difference_pt"] == pytest.approx(0)
    assert report[0]["target_glyph_ids"] == [face.getGlyphID("A")]


def test_strict_policy_overrides_default_fallback_family(fonts):
    obj = logical("A", [10], [0])
    obj.glyphs[0].font_name = "MissingFace"
    with pytest.raises(ValueError, match="Missing exact original"):
        resolve_missing_fonts(obj, fonts, "Arial", {"MissingFace": 0}, {"strategy": "strict_original"})


def test_atomic_pdf_paints_keep_knockout_group():
    root = etree.fromstring(
        f'<svg xmlns="{SVG}"><path id="p" data-figureclean-pdf-knockout="true" '
        'd="M0 0H10V10H0Z" fill="red" stroke="blue" fill-opacity=".6" stroke-opacity=".8"/></svg>'
    )
    report = split_paint_alpha(root)
    group = root[0]
    assert group.tag == f"{{{SVG}}}g"
    assert group.get("{urn:x-proof:document:1}knockout") == "on"
    assert len(group) == 2
    assert report[0]["knockout"] is True


def test_unattached_space_is_audited_but_visible_unmatched_glyph_fails(tmp_path, monkeypatch):
    import pymupdf
    from figureclean.backends import proof_geometry as adapter

    svg = tmp_path / "empty.svg"
    svg.write_text(f'<svg xmlns="{SVG}" width="100pt" height="100pt"/>')
    with pymupdf.open() as doc:
        doc.new_page(width=100, height=100)
        data = doc.tobytes()
    monkeypatch.setattr(adapter, "parse_glyphs", lambda _: logical(" ").glyphs)
    scene = adapter.adapt(data, svg, tmp_path / "space.svg", [])
    assert [g["text"] for g in scene["omitted_source_whitespace"]] == [" "]
    monkeypatch.setattr(adapter, "parse_glyphs", lambda _: logical("A").glyphs)
    with pytest.raises(ValueError, match="Incomplete SI membership"):
        adapter.adapt(data, svg, tmp_path / "visible.svg", [])


def test_automatic_font_fallback_preserves_positions_between_separate_scripts(tmp_path, monkeypatch, fonts):
    import copy
    import pymupdf
    from figureclean.backends import proof_geometry as adapter

    obj = logical("AB", [10, 10], [0, 0])
    obj.glyphs[1].origin = (32, 40)
    for glyph in obj.glyphs:
        glyph.font_name = "UnavailableFont"
    resolved = copy.deepcopy(obj)
    for glyph, run in zip(resolved.glyphs, resolved.runs):
        glyph.font_name = run.font_name = "ArialMT"
    monkeypatch.setattr(adapter, "parse_glyphs", lambda _: obj.glyphs)
    monkeypatch.setattr(adapter, "match_logical_svg", lambda *a: ([obj], []))
    monkeypatch.setattr(adapter, "restore_text_continuity", lambda objects, _: (objects, []))
    monkeypatch.setattr(adapter, "resolve_missing_fonts", lambda *a: (resolved, []))
    original = adapter.text_node
    seen = []

    def capture(*args, **kwargs):
        seen.append(kwargs["reflow"])
        return original(*args, **kwargs)

    monkeypatch.setattr(adapter, "text_node", capture)
    source = tmp_path / "source.svg"
    source.write_text(f'<svg xmlns="{SVG}"><text id="{obj.id}">AB</text></svg>')
    with pymupdf.open() as doc:
        doc.new_page()
        data = doc.tobytes()
    scene = adapter.adapt(data, source, tmp_path / "out.svg", [f["path"] for f in fonts.audit])
    assert seen == [False]
    assert scene["texts"][0]["geometry"][0]["tracking"] != 0
