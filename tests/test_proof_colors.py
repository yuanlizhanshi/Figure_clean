"""Numeric RGB channels must survive both legacy queries and native output."""

import os
from pathlib import Path
import tempfile

from lxml import etree
import pymupdf
import pytest

from figureclean.backends.proof_colors import prepare_writer_colors
from figureclean.backends.proof_geometry import properties


def test_recorded_rgb_does_not_reenable_disabled_paint(tmp_path):
    source, target = tmp_path / "source.svg", tmp_path / "target.svg"
    source.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"><path id="p" '
        'data-figureclean-fill-rgb="0.267004 0.004874 0.329415" '
        'data-figureclean-stroke-rgb="0.267004 0.004874 0.329415" '
        'style="fill:#440154;stroke:none"/></svg>'
    )
    changes = prepare_writer_colors(source, target)
    node = etree.parse(str(target)).getroot()[0]
    assert properties(node)["fill"] == "color(srgb 0.267004 0.004874 0.329415)"
    assert properties(node)["stroke"] == "none"
    assert len(changes) == 1


def test_percentage_color_preserves_fractional_channels(tmp_path):
    source, target = tmp_path / "source.svg", tmp_path / "target.svg"
    source.write_text('<svg><path style="fill:rgb(26.7004%,0.4874%,32.9415%)"/></svg>')
    changes = prepare_writer_colors(source, target)
    assert changes[0]["rgb"] == pytest.approx([0.267004, 0.004874, 0.329415])


def test_native_writer_retains_float_rgb():
    from figureclean.backends.proof_runtime import NativeRuntime

    if (
        not os.environ.get("FIGURECLEAN_PROOF")
        and not Path.home().joinpath(".local/opt/figureclean/proof-build/build/bin/inkscape").exists()
    ):
        pytest.skip("Pinned local PROOF build is unavailable")
    runtime = NativeRuntime()
    with tempfile.TemporaryDirectory(prefix="color-regression-", dir=runtime.work) as directory:
        source, output = Path(directory) / "source.svg", Path(directory) / "out.ai"
        source.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="30pt" height="30pt" viewBox="0 0 30 30">'
            '<path d="M5 5 H25 V25 H5 Z" style="fill:rgb(26.7004%,0.4874%,32.9415%);stroke:none"/></svg>'
        )
        runtime.write(source, output, cleanup=False)
        with pymupdf.open(output) as document:
            assert document[0].get_drawings()[0]["fill"] == pytest.approx(
                [0.267004, 0.004874, 0.329415], abs=1e-6
            )


def test_native_preview_preserves_atomic_fill_stroke_knockout():
    from figureclean.backends.proof_runtime import NativeRuntime
    import numpy as np

    if (
        not os.environ.get("FIGURECLEAN_PROOF")
        and not Path.home().joinpath(".local/opt/figureclean/proof-build/build/bin/inkscape").exists()
    ):
        pytest.skip("Pinned local PROOF build is unavailable")
    runtime = NativeRuntime()
    with tempfile.TemporaryDirectory(prefix="knockout-regression-", dir=runtime.work) as directory:
        source, output = Path(directory) / "source.svg", Path(directory) / "out.ai"
        source.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:proof="urn:x-proof:document:1" '
            'width="70pt" height="70pt" viewBox="0 0 93.3333333333333 93.3333333333333"><g transform="scale(1.33333333333333)" proof:knockout="on">'
            '<path d="M10 10H50V50H10Z" fill="#ff0000" stroke="none" opacity="0.5"/>'
            '<path d="M10 10H50V50H10Z" fill="none" stroke="#0000ff" stroke-width="8" opacity="0.8"/>'
            "</g></svg>"
        )
        runtime.write(source, output, cleanup=False)
        reference = pymupdf.open()
        page = reference.new_page(width=70, height=70)
        page.draw_rect(
            [10, 10, 50, 50], fill=(1, 0, 0), color=(0, 0, 1), width=8, fill_opacity=0.5, stroke_opacity=0.8
        )
        with pymupdf.open(output) as native:
            assert any(g.get("knockout") for g in native[0].get_drawings(extended=True))
            expected = page.get_pixmap(matrix=pymupdf.Matrix(4, 4))
            actual = native[0].get_pixmap(matrix=pymupdf.Matrix(4, 4))
            a = np.frombuffer(expected.samples, dtype=np.uint8).reshape(expected.height, expected.width, 3)
            b = np.frombuffer(actual.samples, dtype=np.uint8).reshape(actual.height, actual.width, 3)
            for x, y in [(12, 30), (8, 30), (30, 30), (2, 2)]:
                assert np.max(np.abs(a[y * 4, x * 4].astype(int) - b[y * 4, x * 4].astype(int))) <= 2
        reference.close()
