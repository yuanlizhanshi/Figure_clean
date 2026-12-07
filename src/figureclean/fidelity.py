"""Primitive-level PDF evidence independent of native PathItem counts."""

from collections import Counter
import hashlib
import json
import math


def _point(point, matrix):
    a, b, c, d, e, f = matrix
    return [a * point.x + c * point.y + e, b * point.x + d * point.y + f]


def path_snapshot(page, matrix=(1, 0, 0, 1, 0, 0)):
    """Extract painted segments and style evidence with an expected affine map."""
    a, b, c, d, _, _ = matrix
    sx, sy = math.hypot(a, b), math.hypot(c, d)
    if abs(sx - sy) > 1e-9 or abs(a * c + b * d) > 1e-9:
        raise ValueError("Primitive stroke comparison requires a similarity transform")
    records, unsupported = [], []
    clips = {}
    groups = {}
    for drawing in page.get_drawings(extended=True):
        level = drawing.get("level", 0)
        clips = {depth: value for depth, value in clips.items() if depth < level}
        groups = {depth: value for depth, value in groups.items() if depth < level}
        kind = drawing["type"]
        items = []
        for item in drawing.get("items", []):
            operation = item[0]
            if operation == "re":
                rect = item[1]
                points = [rect.tl, rect.tr, rect.br, rect.bl]
                if item[2] < 0:
                    points.reverse()
                items.extend(
                    ("l", [_point(points[i], matrix), _point(points[(i + 1) % 4], matrix)]) for i in range(4)
                )
            elif operation == "qu":
                quad = item[1]
                points = [quad.ul, quad.ur, quad.lr, quad.ll]
                items.extend(
                    ("l", [_point(points[i], matrix), _point(points[(i + 1) % 4], matrix)]) for i in range(4)
                )
            elif operation in ("l", "c"):
                items.append((operation, [_point(point, matrix) for point in item[1:]]))
            else:
                unsupported.append(operation)
        if kind == "clip":
            clips[level] = dict(items=items, even_odd=drawing.get("even_odd"))
            continue
        if kind == "group":
            groups[level] = dict(
                opacity=drawing.get("opacity"),
                blendmode=drawing.get("blendmode"),
                isolated=drawing.get("isolated"),
                knockout=drawing.get("knockout"),
            )
            continue
        style = {
            key: drawing.get(key)
            for key in (
                "color",
                "fill",
                "fill_opacity",
                "stroke_opacity",
                "lineCap",
                "lineJoin",
                "even_odd",
                "closePath",
                "dashes",
            )
        }
        style["width"] = drawing.get("width", 0) * sx if drawing.get("width") is not None else None
        records.append(
            dict(
                items=items,
                style=style,
                clip_context=list(clips.values()),
                group_context=list(groups.values()),
                sequence=drawing.get("seqno"),
            )
        )
    return dict(records=records, unsupported=sorted(set(unsupported)))


def _quantize(value, tolerance):
    if isinstance(value, float):
        return round(value / tolerance)
    if isinstance(value, (list, tuple)):
        return [_quantize(item, tolerance) for item in value]
    if isinstance(value, dict):
        return {key: _quantize(item, tolerance) for key, item in value.items()}
    return value


def compare_path_snapshots(expected, actual, tolerance_pt=0.001):
    """Compare independent painted primitives; preserve explicit coverage gaps."""
    if not math.isfinite(tolerance_pt) or tolerance_pt <= 0:
        raise ValueError("Tolerance must be positive and finite")

    def signatures(snapshot):
        result = Counter()
        for record in snapshot["records"]:
            # Open stroked segments may be split into multiple PDF paint operators.
            # Filled paths retain contour boundaries because winding changes paint.
            groups = (
                [record["items"]]
                if record["style"]["fill"] is not None
                else [[segment] for segment in record["items"]]
            )
            for group in groups:
                evidence = dict(
                    items=group,
                    style=record["style"],
                    clip=record["clip_context"],
                    graphics_state=record["group_context"],
                )
                key = json.dumps(_quantize(evidence, tolerance_pt), sort_keys=True)
                result[hashlib.sha256(key.encode()).hexdigest()] += 1
        return result

    wanted, found = signatures(expected), signatures(actual)
    missing, unexpected = sum((wanted - found).values()), sum((found - wanted).values())
    gaps = sorted(set(expected["unsupported"] + actual["unsupported"]))
    return dict(
        status="UNVERIFIED" if gaps else ("PASS" if missing == unexpected == 0 else "FAILED"),
        check="painted_path_primitives",
        tolerance_pt=tolerance_pt,
        missing_primitives=missing,
        unexpected_primitives=unexpected,
        expected_primitives=sum(wanted.values()),
        actual_primitives=sum(found.values()),
        unsupported_operators=gaps,
        limitations=[
            "Quantized geometry comparison; not a complete visual equivalence proof",
            "Raster images, text, and overlapping object stacking need separate checks",
            "Equivalent filled-path tessellations require an additional geometric union check",
        ],
    )


def verify_marker_centers(page, expected_centers, tolerance_pt=0.05):
    """Compare known synthetic marker centers against actual closed-path centers."""
    import numpy as np
    from scipy.optimize import linear_sum_assignment

    candidates = []
    for drawing in page.get_drawings():
        rect = drawing["rect"]
        if drawing.get("fill") is not None and 0 < rect.width < 30 and 0 < rect.height < 30:
            candidates.append([(rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2])
    if len(candidates) < len(expected_centers):
        return dict(
            status="FAILED",
            reason="Missing marker candidates",
            expected=len(expected_centers),
            actual=len(candidates),
        )
    if not expected_centers:
        return dict(status="PASS", matched=0, maximum_displacement_pt=0)
    distance = np.linalg.norm(
        np.asarray(expected_centers)[:, None, :] - np.asarray(candidates)[None, :, :], axis=2
    )
    rows, columns = linear_sum_assignment(distance)
    maximum = float(distance[rows, columns].max())
    return dict(
        status="PASS" if maximum <= tolerance_pt else "FAILED",
        matched=len(rows),
        maximum_displacement_pt=maximum,
        tolerance_pt=tolerance_pt,
    )


def verify_marker_paints(page, expected_centers, expected_rgba, tolerance_pt=0.05, color_tolerance=2e-4):
    """Check synthetic marker RGB and fill alpha through normal transparency groups."""
    import numpy as np
    from scipy.optimize import linear_sum_assignment

    if len(expected_centers) != len(expected_rgba):
        raise ValueError("Ground-truth centers and colors must have equal length")
    candidates, groups = [], {}
    for drawing in page.get_drawings(extended=True):
        level = drawing.get("level", 0)
        groups = {depth: value for depth, value in groups.items() if depth < level}
        if drawing["type"] == "group":
            groups[level] = drawing
            continue
        rect = drawing.get("rect")
        if drawing.get("fill") is None or rect is None or not (0 < rect.width < 30 and 0 < rect.height < 30):
            continue
        opacity = drawing.get("fill_opacity", 1)
        supported = True
        for group in groups.values():
            opacity *= group.get("opacity", 1)
            supported &= group.get("blendmode", "Normal") == "Normal"
        candidates.append(
            dict(
                center=[(rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2],
                rgba=[*drawing["fill"], opacity],
                supported=supported,
            )
        )
    if len(candidates) < len(expected_centers):
        return dict(status="FAILED", reason="Missing filled markers")
    if not expected_centers:
        return dict(status="PASS", matched=0)
    distances = np.linalg.norm(
        np.asarray(expected_centers)[:, None] - np.asarray([c["center"] for c in candidates])[None], axis=2
    )
    rows, columns = linear_sum_assignment(distances)
    errors = np.abs(np.asarray(expected_rgba)[rows] - np.asarray([c["rgba"] for c in candidates])[columns])
    supported = all(candidates[i]["supported"] for i in columns)
    passed = distances[rows, columns].max() <= tolerance_pt and errors.max() <= color_tolerance
    return dict(
        status=("PASS" if passed else "FAILED") if supported else "UNVERIFIED",
        matched=len(rows),
        maximum_displacement_pt=float(distances[rows, columns].max()),
        maximum_rgb_error=float(errors[:, :3].max()),
        maximum_alpha_error=float(errors[:, 3].max()),
        color_tolerance=color_tolerance,
        scope="Marker RGB and effective fill alpha; overlap compositing requires a separate visual check",
    )


def visible_path_bounds(page):
    """Bound path centerlines/fills in their real PDF clipping contexts.

    PDF drawing rectangles include off-clip geometry. Compare them with the
    clipped SVG evidence only after applying the active nested scissors. This
    does not replace the original curves or weaken their separate shape audit.
    """
    bounds = []
    clips = {}
    for drawing in page.get_drawings(extended=True):
        level = drawing.get("level", 0)
        clips = {depth: value for depth, value in clips.items() if depth < level}
        if drawing["type"] == "clip":
            if drawing.get("scissor") is not None:
                clips[level] = list(drawing["scissor"])
            continue
        if drawing["type"] == "group" or drawing.get("rect") is None:
            continue
        rect = list(drawing["rect"])
        for clip in clips.values():
            intersection = [
                max(rect[0], clip[0]),
                max(rect[1], clip[1]),
                min(rect[2], clip[2]),
                min(rect[3], clip[3]),
            ]
            # Zero-area bounds are legitimate stroked horizontal/vertical paths.
            rect = (
                intersection
                if intersection[0] <= intersection[2] and intersection[1] <= intersection[3]
                else list(clip)
            )
        bounds.append(rect)
    return bounds
