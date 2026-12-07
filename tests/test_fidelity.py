"""Independent synthetic geometry catches lost and shifted primitives."""

import pymupdf

from figureclean.fidelity import path_snapshot, compare_path_snapshots, verify_marker_centers


def test_path_geometry_and_style_changes_detected():
    first, second = pymupdf.open(), pymupdf.open()
    p, q = first.new_page(), second.new_page()
    p.draw_line((10, 20), (50, 60), color=(1, 0, 0), width=0.5)
    q.draw_line((10, 20), (50, 60), color=(0, 0, 1), width=0.5)
    assert compare_path_snapshots(path_snapshot(p), path_snapshot(q))["status"] == "FAILED"


def test_translation_reference_and_path_split():
    first, second = pymupdf.open(), pymupdf.open()
    p, q = first.new_page(), second.new_page()
    shape = p.new_shape()
    shape.draw_line((10, 20), (50, 60))
    shape.draw_line((50, 60), (70, 80))
    shape.finish(closePath=False)
    shape.commit()
    q.draw_line((20, 30), (60, 70))
    q.draw_line((60, 70), (80, 90))
    report = compare_path_snapshots(path_snapshot(p, (1, 0, 0, 1, 10, 10)), path_snapshot(q))
    assert report["status"] == "PASS"


def test_data_centers_use_unique_assignments():
    doc = pymupdf.open()
    page = doc.new_page()
    for x, y in [(30, 40), (60, 70)]:
        page.draw_circle((x, y), 2, fill=(0, 0, 0))
    assert verify_marker_centers(page, [[30, 40], [60, 70]])["status"] == "PASS"
    assert verify_marker_centers(page, [[30, 40], [30, 40]])["status"] == "FAILED"


def test_marker_paint_validator_detects_alpha_and_color_changes():
    from figureclean.fidelity import verify_marker_paints

    doc = pymupdf.open()
    page = doc.new_page()
    page.draw_circle((30, 40), 2, fill=(0.1, 0.4, 0.7), fill_opacity=0.6, color=None)
    assert verify_marker_paints(page, [[30, 40]], [[0.1, 0.4, 0.7, 0.6]])["status"] == "PASS"
    assert verify_marker_paints(page, [[30, 40]], [[0.1, 0.4, 0.7, 1]])["status"] == "FAILED"
    assert verify_marker_paints(page, [[30, 40]], [[0.2, 0.4, 0.7, 0.6]])["status"] == "FAILED"
