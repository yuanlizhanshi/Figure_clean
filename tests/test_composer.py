"""Canonical project, asset isolation and native export boundary regressions."""

import copy
import json
import zipfile
from types import SimpleNamespace

import pymupdf
import pytest
from figureclean import FigureComposer
from figureclean.compose import MM


def source(tmp_path):
    path = tmp_path / "source.pdf"
    with pymupdf.open() as doc:
        for width, height in [(200, 100), (100, 300)]:
            page = doc.new_page(width=width, height=height)
            page.insert_text((10, 20), "Scientific panel")
        doc.save(path)
    return path


def test_project_roundtrip_and_independent_instances(tmp_path):
    path = source(tmp_path)
    original = path.read_bytes()
    fig = FigureComposer(183, 210, workspace=tmp_path / "work")
    a = fig.add_pdf(path, page=2, x_mm=12.5, width_mm=40)
    b = fig.add_panel(a["source_id"], width_mm=20)
    a["typography_config"]["min_font_size_pt"] = 6
    assert not b["typography_config"]
    assert a["x_pt"] == 12.5 * MM
    assert a["height_pt"] == pytest.approx(120 * MM)
    fig.project["guides"] = [dict(axis="x", pt=10)]
    fig.project["shapes"] = [dict(id="label", type="text", panel_id=a["id"], text="A", x_pt=0, y_pt=-5)]
    saved = tmp_path / "Figure.figureclean"
    fig.save_project(saved)
    restored = FigureComposer.open_project(saved, workspace=tmp_path / "restored")
    assert restored.project == fig.project
    assert path.read_bytes() == original
    path.unlink()
    assert restored.validate()


def test_project_rejects_zip_traversal(tmp_path):
    archive = tmp_path / "bad.figureclean"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("project.json", json.dumps(dict(sources={"bad": {"file": "../escape.pdf"}})))
        z.writestr("../escape.pdf", b"bad")
    with pytest.raises(ValueError, match="Unsafe"):
        FigureComposer.open_project(archive, workspace=tmp_path / "work")
    assert not (tmp_path / "escape.pdf").exists()


def test_panel_cleanup_options_validate_and_default_true(tmp_path):
    from figureclean.composer import panel_cleanup

    assert panel_cleanup({}) == dict(
        remove_backgrounds=True, remove_duplicates=True, release_text_clipping=True
    )
    assert panel_cleanup(
        {"cleanup_config": {"remove_duplicates": False, "release_text_clipping": False}}
    ) == dict(remove_backgrounds=True, remove_duplicates=False, release_text_clipping=False)
    fig = FigureComposer(workspace=tmp_path / "work")
    panel = fig.add_pdf(source(tmp_path))
    panel["cleanup_config"] = {"remove_backgrounds": False}
    fig.validate()
    panel["cleanup_config"] = {"unknown": True}
    with pytest.raises(ValueError, match="Unknown cleanup option"):
        fig.validate()
    panel["cleanup_config"] = {"remove_duplicates": "yes"}
    with pytest.raises(ValueError, match="Cleanup options must be booleans"):
        fig.validate()


@pytest.mark.parametrize("key,value", [("x_pt", float("nan")), ("width_pt", 0), ("height_pt", -1)])
def test_invalid_geometry(tmp_path, key, value):
    fig = FigureComposer(workspace=tmp_path / "work")
    panel = fig.add_pdf(source(tmp_path))
    panel[key] = value
    with pytest.raises(ValueError):
        fig.validate()


def test_failed_panel_never_replaces_output(tmp_path, monkeypatch):
    fig = FigureComposer(workspace=tmp_path / "work")
    fig.add_pdf(source(tmp_path))
    output = tmp_path / "figure.ai"
    output.write_bytes(b"previous result")

    def fail(*args):
        raise ValueError("Unsupported fixture")

    monkeypatch.setattr("figureclean.composer.NativeRuntime", lambda: SimpleNamespace(fonts=[]))
    monkeypatch.setattr(fig, "prepare_panel", fail)
    with pytest.raises(ValueError, match="page 1.*Unsupported"):
        fig.export_ai(output)
    assert output.read_bytes() == b"previous result"


def test_api_snapshot_rejects_source_escape(tmp_path):
    pytest.importorskip("fastapi")
    from figureclean.web.composer_server import snapshot

    fig = FigureComposer(workspace=tmp_path / "work")
    fig.add_pdf(source(tmp_path))
    project = copy.deepcopy(fig.project)
    next(iter(project["sources"].values()))["file"] = "../source.pdf"
    with pytest.raises(ValueError, match="Invalid or missing"):
        snapshot(fig, project)


def test_label_whole_style_reaches_export_font(tmp_path):
    from pathlib import Path

    from lxml import etree

    from figureclean.backends.proof_geometry import FontCatalog

    faces = [
        Path("/mnt/c/Windows/Fonts") / name
        for name in ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf")
    ]
    if not all(face.is_file() for face in faces):
        pytest.skip("Licensed Arial test fixture not installed")
    fig = FigureComposer(183, 210, workspace=tmp_path / "work")
    panel = fig.add_pdf(source(tmp_path))
    shape = dict(
        id="label",
        type="text",
        panel_id=panel["id"],
        text="a",
        x_pt=0,
        y_pt=-5,
        font_family="Arial",
        font_size_pt=12,
        font_weight="bold",
        font_style="italic",
        visible=True,
    )
    root = etree.Element("{http://www.w3.org/2000/svg}svg")
    combined = {"texts": []}
    assert fig._shape(root, shape, FontCatalog(faces), combined) == 1
    span = root.find(".//{http://www.w3.org/2000/svg}tspan")
    assert "font-style:italic" in span.get("style")
    assert "font-weight:bold" in span.get("style")
    assert "font-size:16.0px" in span.get("style")
    assert combined["texts"][0]["fonts"] == ["Arial-BoldItalicMT"]


def test_formatted_panel_resize_preserves_relative_geometry(tmp_path):
    from lxml import etree
    from figureclean.composer import scale_formatted_panel

    target = tmp_path / "scene.svg"
    target.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"><defs/><g><text font-size="8">Ab</text></g></svg>'
    )
    result = {
        "final_size_pt": [100, 50],
        "texts": [
            {"sizes_pt": [8, 5.6], "expected_origins_pt": [[10, 20], [15, 17]], "fonts": ["Arial", "Arial"]}
        ],
        "configs": {"target_font_size_pt": 8},
    }
    scale_formatted_panel(target, result, 2)
    assert result["final_size_pt"] == [200, 100]
    assert result["texts"][0]["sizes_pt"] == [16, 11.2]
    assert result["texts"][0]["expected_origins_pt"] == [[20, 40], [30, 34]]
    assert result["configs"]["target_font_size_pt"] == 8
    root = etree.parse(str(target)).getroot()
    assert root[-1].get("transform") == "scale(2)"
    assert root[0].tag.endswith("defs")


def test_backend_file_digest_invalidates_after_edit(tmp_path):
    from figureclean.backends.proof_runtime import _file_digest

    path = tmp_path / "source.py"
    path.write_text("one")

    def key():
        st = path.stat()
        return str(path), st.st_size, st.st_mtime_ns, st.st_ctime_ns

    first = _file_digest(*key())
    assert _file_digest(*key()) == first
    path.write_text("two")
    assert _file_digest(*key()) != first


def test_expanded_preview_reconciliation_does_not_scale_fonts_twice(tmp_path):
    from figureclean.composer import reconcile_panel_width

    target = tmp_path / "expanded.svg"
    target.write_text('<svg xmlns="http://www.w3.org/2000/svg"><text font-size="8">Ab</text></svg>')
    original = dict(
        final_size_pt=[120, 80], texts=[dict(sizes_pt=[8, 5.6], expected_origins_pt=[[10, 20], [15, 17]])]
    )
    initial = copy.deepcopy(original)
    reconcile_panel_width(target, initial, 100, 100)
    assert initial == original
    reconciled = copy.deepcopy(original)
    reconcile_panel_width(target, reconciled, 120, 100)
    assert reconciled == original
    resized = copy.deepcopy(original)
    reconcile_panel_width(target, resized, 60, 100)
    assert resized["final_size_pt"] == [60, 40]
    assert resized["texts"][0]["sizes_pt"] == [4, 2.8]


def test_composition_overlap_warning_accounts_for_rotation_and_visibility():
    from figureclean.composer import panel_overlap_warnings

    a = dict(id="a", x_pt=0, y_pt=0, width_pt=10, height_pt=10)
    b = dict(id="b", x_pt=15, y_pt=0, width_pt=10, height_pt=10, rotation_deg=90)
    assert panel_overlap_warnings([a, b])[0]["area_pt2"] == pytest.approx(50)
    b["visible"] = False
    assert panel_overlap_warnings([a, b]) == []
