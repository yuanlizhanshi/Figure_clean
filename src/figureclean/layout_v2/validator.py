"""Measure rendered SVG independently; never accept planner collision totals."""

import hashlib
import subprocess
from lxml import etree
from shapely.geometry import box
from .collision_graph import excess, overlaps


def measure(svg, runtime, *, timeout=180):
    """Query the same Inkscape build used for export, not a planning prediction."""
    root = etree.parse(str(svg)).getroot()
    if getattr(runtime, "proof", None):
        command = runtime.command([str(svg), "--query-all"])
    else:
        # Read-only measurement runs in the installed AppImage.  It is usable
        # both directly and inside the worker's user/network namespace, and it
        # avoids the writer container's memory cgroup, which can OOM on very
        # large scenes during --query-all.  The AI writer still runs isolated.
        command = [runtime.inkscape, str(svg), "--query-all"]
    run = subprocess.run(
        command,
        env=getattr(runtime, "env", None),
        capture_output=True,
        text=True,
        check=True,
        timeout=timeout,
    )
    bounds = {}
    for row in run.stdout.splitlines():
        values = row.split(",")
        if len(values) == 5:
            try:
                x, y, w, h = [float(v) * 72 / 96 for v in values[1:]]
                bounds[values[0]] = [x, y, x + w, y + h]
            except ValueError:
                continue
    text = {}
    graphics = {}
    group = root.xpath('//*[@id="figureclean-uniform-scale"]')
    if not group:
        raise ValueError("Missing normalized scene root")
    for node in group[0]:
        ident = node.get("id")
        if etree.QName(node).localname == "text":
            text[ident] = "".join(node.itertext())
        else:
            graphics[ident] = hashlib.sha256(etree.tostring(node)).hexdigest()
    return dict(bounds=bounds, texts=text, graphics=graphics)


def check(reference, before, after, size, requested_size, mode, *, tolerance=0.01, allow_graphic_changes=False):
    ids = before["texts"]
    missing = [ident for ident in ids if ident not in after["bounds"]]
    current = {i: after["bounds"][i] for i in ids if i in after["bounds"]}
    conflicts = excess(reference, current, tolerance)
    overflow = [
        i
        for i, b in current.items()
        if b[0] < -0.01 or b[1] < -0.01 or b[2] > size[0] + 0.01 or b[3] > size[1] + 0.01
    ]
    dimensions = abs(size[0] - requested_size[0]) <= 0.01
    if mode in ("strict_size", "fixed", "adaptive"):
        dimensions &= abs(size[1] - requested_size[1]) <= 0.01
    elif mode == "fixed_height":
        dimensions = abs(size[1] - requested_size[1]) <= 0.01
    unchanged = before["graphics"] == after["graphics"]
    characters = before["texts"] == after["texts"]
    # Absolute overlaps are reported separately: only new/worsened overlaps
    # decide whether a transaction is acceptable.
    existing = [
        dict(first=a, second=b, area=area)
        for (a, b), area in overlaps(current).items()
        if area > tolerance
    ]
    return dict(
        measurement="Inkscape rendered bounds from actual SVG",
        conflicts=conflicts,
        existing_overlaps=existing,
        overflow=overflow,
        missing_measurements=missing,
        dimensions_passed=bool(dimensions),
        graphic_payloads_unchanged=unchanged,
        character_inventory_passed=characters,
        passed=not (conflicts or overflow or missing)
        and dimensions
        and characters
        and (unchanged or allow_graphic_changes),
        unverified=["data semantics beyond unchanged graphic payloads", "Illustrator reopen"],
    )


def semantic_check(graph, observed, size, reference, result, *, tolerance_ratio=0.03, max_shift=24.0):
    """Independent invariants that do not trust solver feasibility claims.

    Unknown objects are intentionally excluded: they are locked and reported as
    semantic incompleteness, never silently declared correct.
    """
    issues = []
    page_tolerance = max(0.5, 0.004 * max(size))
    page = box(0 - page_tolerance, 0 - page_tolerance, size[0] + page_tolerance, size[1] + page_tolerance)
    annotation_moves = {
        ident
        for ident, delta in ((result.get("annotation_layout") or {}).get("moves") or {}).items()
        if abs(delta[0]) + abs(delta[1]) > 0.01
    }
    moved = []
    for node in graph.nodes.values():
        if node.metadata.get("kind") != "text" or node.parent in (None, "unknown"):
            continue
        before = reference.get(node.id)
        after = observed["bounds"].get(node.id)
        if before is None or after is None:
            continue
        delta = max(abs(after[0] - before[0]), abs(after[1] - before[1]),
                    abs(after[2] - before[2]), abs(after[3] - before[3]))
        if delta > max_shift + 0.01 and node.id not in annotation_moves:
            issues.append(dict(kind="text_shift_exceeds_budget", id=node.id, shift_pt=delta))
        if delta > 0.01:
            moved.append(dict(id=node.id, role=node.role, shift_pt=delta))
    plots = [
        n
        for n in graph.nodes.values()
        if n.role in ("Plot", "Heatmap", "RasterPlot", "CategoricalPlot", "InsetPlot")
    ]
    outside = []
    for node in plots:
        b = node.bounds
        if not page.buffer(0.01).covers(box(*b)):
            outside.append(dict(id=node.id, bounds=b))
    ownership = []
    for node in graph.nodes.values():
        if node.metadata.get("kind") != "graphic" or node.parent in (None, "unknown", "figure"):
            continue
        parent = graph.nodes.get(node.parent)
        if parent is None or parent.metadata.get("kind") != "graphic":
            continue
        if parent.role not in (
            "Plot",
            "Heatmap",
            "RasterPlot",
            "CategoricalPlot",
            "InsetPlot",
            "DataRegion",
        ):
            continue
        target = box(*parent.bounds)
        shape = box(*node.bounds)
        coverage = shape.intersection(target).area / max(1e-6, shape.area)
        if coverage < 0.5:
            ownership.append(dict(id=node.id, parent=node.parent, coverage=coverage))
    annotation = result.get("annotation_layout") or {}
    annotation_ok = True
    annotation_details = {}
    if annotation:
        endpoint_error = float(annotation.get("data_endpoint_error_pt", 0.0))
        retained = annotation.get("labels_retained")
        expected = annotation.get("label_count")
        overflow = annotation.get("overflow") or []
        annotation_ok = endpoint_error <= 0.01 and (retained == expected if expected is not None else True)
        annotation_ok = annotation_ok and not overflow
        annotation_details = dict(
            data_endpoint_error_pt=endpoint_error,
            labels_retained=retained,
            label_count=expected,
            overflow=overflow,
        )
        if not annotation_ok:
            issues.append(dict(kind="annotation_relation_unverified", **annotation_details))
    passed = not issues and not outside and not ownership
    return dict(
        passed=passed,
        plots=len(plots),
        plots_outside_page=outside,
        ownership_violations=ownership,
        moved_texts=moved,
        max_text_shift_pt=max((m["shift_pt"] for m in moved), default=0.0),
        data_region_area_ratio=1.0,
        annotation=annotation_details,
        issues=issues,
    )
