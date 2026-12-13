"""Composer crops leave the source intact and preserve deliberate native masks."""

from types import SimpleNamespace

import pymupdf
import pytest
from lxml import etree

from figureclean import FigureComposer
from figureclean.backends import flat_artwork
from figureclean.backends.proof_geometry import SVG


@pytest.fixture
def figure(tmp_path):
    with pymupdf.open() as pdf:
        pdf.new_page(width=200, height=100).insert_text((40, 40), "Example")
        pdf.save(tmp_path / "source.pdf")
    fig = FigureComposer(workspace=tmp_path / "work")
    fig.add_pdf(tmp_path / "source.pdf")
    return fig


@pytest.mark.parametrize(
    "edges",
    [
        [],
        [0, 0, 1],
        [False, 0, 1, 1],
        [-1, 0, 1, 1],
        [0, 0, 2, 1],
        [0.5, 0, 0.5, 1],
        [0, 0.9, 1, 0.1],
        [0, 0, float("nan"), 1],
    ],
)
def test_invalid_crop(figure, edges):
    figure.project["panels"][0]["crop"] = edges
    with pytest.raises(ValueError, match="Crop"):
        figure.validate()


def test_per_instance_crop_round_trip(figure, tmp_path):
    panel = figure.project["panels"][0]
    original = (tmp_path / "source.pdf").read_bytes()
    figure.add_panel(panel["source_id"])
    panel.update(crop=[0.25, 0.1, 0.75, 0.9], width_pt=100, height_pt=80, rotation_deg=15)
    figure.set_typography(font_size_pt=8)
    saved = tmp_path / "crop.figureclean"
    figure.save_project(saved)
    restored = FigureComposer.open_project(saved, workspace=tmp_path / "restored")
    first, second = restored.project["panels"]
    assert first["crop"] == panel["crop"] and first["formatting_width_pt"] == 200
    assert second.get("crop") is None
    source = restored.project["sources"][first["source_id"]]
    assert (restored.workspace / source["file"]).read_bytes() == original


def test_crop_mask_uses_world_coordinates_and_retains_hidden_text(tmp_path, monkeypatch):
    source, target = tmp_path / "input.svg", tmp_path / "flat.svg"
    source.write_text(
        f'<svg xmlns="{SVG}"><g id="panel0_scope" transform="matrix(0 1 -1 0 80 10)">'
        '<text x="0" y="0">Outside</text><path d="M0 0 L100 0 L100 50 Z"/></g>'
        '<text x="0" y="2">Label</text></svg>'
    )
    monkeypatch.setattr(flat_artwork.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=""))
    report = flat_artwork.flatten_artwork(
        source, target, "inkscape", {}, crop_windows={"panel0_scope": (10, 5, 50, 20)}
    )
    root = etree.parse(target).getroot()
    assert report["remaining_clip_count"] == 1
    assert root[0][0][0].get("d") == "M75 20 L75 70 L55 70 L55 20 Z"
    assert root[1].get("clip-path") == "url(#panel0_scope_crop)"
    assert root[1][0].text == "Outside"
    assert root[2].text == "Label"
    with pytest.raises(ValueError, match="crop masks"):
        flat_artwork.flatten_artwork(source, target, "inkscape", {}, crop_windows={"missing": (0, 0, 1, 1)})
