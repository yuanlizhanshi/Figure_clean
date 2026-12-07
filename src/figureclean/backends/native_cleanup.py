"""Final SVG paint cleanup without rasterizing text or vector artwork.

Rectangular clips are resolved using analytic rectangles, GEOS stroke geometry,
and alpha coverage on existing bitmap pixels. Unknown geometry keeps its clip.
"""

import base64
import io
import math
import os
from pathlib import Path
import re
import subprocess
import time

from fontTools.pens.recordingPen import RecordingPen
from fontTools.svgLib.path import parse_path
from lxml import etree
import numpy as np
from PIL import Image
from shapely.affinity import affine_transform
from shapely.geometry import Polygon, LineString, box
from shapely.ops import unary_union

from .proof_geometry import properties, set_properties, XLINK
from ..parsers.graphics_state import multiply

IDENTITY = (1, 0, 0, 1, 0, 0)


def matrix(value):
    from ..layout import transform_matrix

    return transform_matrix(value)


def transformed(shape, m):
    a, b, c, d, e, f = m
    return affine_transform(shape, [a, c, b, d, e, f])


def world(node):
    m = IDENTITY
    for n in list(node.iterancestors())[::-1] + [node]:
        m = multiply(m, matrix(n.get("transform")))
    return m


def lines(node):
    """Read exact polygonal paths only; Bezier curves are deliberately unsupported."""
    if etree.QName(node).localname == "rect":
        if float(node.get("rx", 0)) or float(node.get("ry", 0)):
            return None
        x, y, w, h = [float(node.get(k, 0)) for k in ["x", "y", "width", "height"]]
        return [([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], True)]
    if etree.QName(node).localname != "path":
        return None
    pen = RecordingPen()
    parse_path(node.get("d", ""), pen)
    paths = []
    current = []
    for op, args in pen.value:
        if op == "moveTo":
            if current:
                paths.append((current, False))
            current = [args[0]]
        elif op == "lineTo":
            current.append(args[0])
        elif op in ("closePath", "endPath"):
            if current:
                if op == "closePath" and current[-1] != current[0]:
                    current.append(current[0])
                paths.append((current, op == "closePath"))
                current = []
        else:
            return None
    if current:
        paths.append((current, False))
    return paths


def rectangle(node):
    paths = lines(node)
    if not paths or len(paths) != 1 or not paths[0][1]:
        return None
    p = Polygon(paths[0][0])
    if not p.is_valid or p.area <= 0 or p.symmetric_difference(box(*p.bounds)).area > 1e-8:
        return None
    return p


def clip_box(node, ids):
    ref = properties(node).get("clip-path", "")
    match = re.fullmatch(r"url\(#([^)]*)\)", ref)
    clip = ids.get(match[1]) if match else None
    if clip is None or clip.get("clipPathUnits", "userSpaceOnUse") != "userSpaceOnUse" or len(clip) != 1:
        return None
    child = clip[0]
    shape = rectangle(child)
    if shape is None:
        return None
    m = multiply(matrix(clip.get("transform")), matrix(child.get("transform")))
    shape = transformed(shape, m)
    if shape.symmetric_difference(box(*shape.bounds)).area > 1e-8:
        return None
    return shape


def clear_clip(node):
    node.attrib.pop("clip-path", None)
    style = {
        k: v
        for k, v in (part.split(":", 1) for part in node.get("style", "").split(";") if ":" in part)
        if k != "clip-path"
    }
    if style:
        node.set("style", ";".join(f"{k}:{v}" for k, v in style.items()))
    else:
        node.attrib.pop("style", None)


def path_data(shape):
    if shape.geom_type == "Polygon":
        polygons = [shape]
    elif shape.geom_type == "MultiPolygon":
        polygons = list(shape.geoms)
    else:
        raise ValueError("Unsupported clipped stroke geometry")
    parts = []
    for polygon in polygons:
        for ring in [polygon.exterior, *polygon.interiors]:
            points = list(ring.coords)
            parts.append("M " + " L ".join(f"{x:.15g},{y:.15g}" for x, y in points) + " Z")
    return " ".join(parts)


def paint_shape(node):
    paths = lines(node)
    if paths is None:
        return None
    p = properties(node)
    shapes = []
    if p.get("fill", "black") != "none":
        # Compound fill winding is intentionally not inferred here.
        if len(paths) != 1 or not paths[0][1]:
            return None
        poly = Polygon(paths[0][0])
        if not poly.is_valid:
            return None
        shapes.append(poly)
    if p.get("stroke", "none") != "none":
        if p.get("stroke-dasharray", "none") != "none":
            return None
        width = float(p.get("stroke-width", "1").removesuffix("px"))
        caps = {"butt": 2, "round": 1, "square": 3}
        joins = {"miter": 2, "round": 1, "bevel": 3}
        for pts, _ in paths:
            if len(pts) < 2:
                continue
            shapes.append(
                LineString(pts).buffer(
                    width / 2,
                    cap_style=caps[p.get("stroke-linecap", "butt")],
                    join_style=joins[p.get("stroke-linejoin", "miter")],
                    mitre_limit=float(p.get("stroke-miterlimit", 4)),
                    quad_segs=32,
                )
            )
    return unary_union(shapes) if shapes else None


def alpha_clip(node, clip):
    href = node.get(f"{{{XLINK}}}href", node.get("href", ""))
    if not href.startswith("data:image/png;base64,"):
        return None
    with Image.open(io.BytesIO(base64.b64decode(href.split(",", 1)[1]))) as image:
        rgba = np.array(image.convert("RGBA"))
    h, w = rgba.shape[:2]
    x, y, iw, ih = [float(node.get(k, 0)) for k in ["x", "y", "width", "height"]]
    if iw <= 0 or ih <= 0 or node.get("preserveAspectRatio", "") != "none":
        return None
    left, top, right, bottom = clip.bounds
    # Exact rectangle/pixel area coverage; RGB and image dimensions are untouched.
    xx = x + np.arange(w) * iw / w
    yy = y + np.arange(h) * ih / h
    cx = np.clip((np.minimum(xx + iw / w, right) - np.maximum(xx, left)) / (iw / w), 0, 1)
    cy = np.clip((np.minimum(yy + ih / h, bottom) - np.maximum(yy, top)) / (ih / h), 0, 1)
    old = rgba[:, :, 3].copy()
    rgba[:, :, 3] = np.rint(old.astype(float) * cy[:, None] * cx[None, :]).astype(np.uint8)
    count = int(np.count_nonzero(old != rgba[:, :, 3]))
    if count:
        output = io.BytesIO()
        Image.fromarray(rgba).save(output, format="PNG")
        node.set(f"{{{XLINK}}}href", "data:image/png;base64," + base64.b64encode(output.getvalue()).decode())
    clear_clip(node)
    m = world(node)
    pixel_pt = max(math.hypot(m[0], m[1]) * iw / w, math.hypot(m[2], m[3]) * ih / h) * 0.75
    return dict(
        kind="existing_raster_clip_to_alpha",
        id=node.get("id"),
        modified_alpha_pixels=count,
        rgb_unchanged=True,
        maximum_pixel_extent_pt=pixel_pt,
    )


def leaves(root):
    for n in root.iter():
        if not isinstance(n.tag, str):
            continue
        if any(etree.QName(a).localname in ("defs", "clipPath", "mask", "text") for a in n.iterancestors()):
            continue
        if etree.QName(n).localname in (
            "path",
            "rect",
            "image",
            "text",
            "use",
            "circle",
            "ellipse",
            "line",
            "polygon",
            "polyline",
        ):
            yield n


def stretched_stroke_ids(root):
    """Stroked leaves whose cumulative transform is non-uniform or skewed.

    The native writer rejects these because a non-uniformly stretched stroke is
    not representable as a uniform stroke width. Inkscape can expand them to
    exact filled outlines without rasterizing anything.
    """
    found = []
    for node in leaves(root):
        if etree.QName(node).localname not in {
            "path",
            "rect",
            "circle",
            "ellipse",
            "line",
            "polygon",
            "polyline",
        }:
            continue
        if properties(node).get("stroke", "none") in ("none", "", None):
            continue
        identifier = node.get("id")
        if not identifier or any(separator in identifier for separator in ";,"):
            continue
        transform = world(node)
        sx = math.hypot(transform[0], transform[1])
        sy = math.hypot(transform[2], transform[3])
        if sx <= 0 or sy <= 0:
            continue
        skew = abs(transform[0] * transform[2] + transform[1] * transform[3]) / (sx * sy)
        if abs(sx - sy) / max(sx, sy) > 1e-5 or skew > 1e-5:
            found.append(identifier)
    return found


def stroke_to_path(source, target, identifiers, inkscape, env):
    """Expand selected strokes to filled paths with Inkscape; leave text intact."""
    if not identifiers:
        return []
    actions = ";".join(f"select-by-id:{identifier};object-stroke-to-path" for identifier in identifiers)
    timeout = float(os.environ.get("FIGURECLEAN_QUERY_TIMEOUT", "180"))
    process = subprocess.run(
        [
            inkscape,
            str(source),
            f"--actions={actions}",
            "--export-plain-svg",
            "--export-filename=" + str(target),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if process.returncode:
        raise RuntimeError(
            f"Inkscape stroke-to-path failed: {(process.stderr or process.stdout)[-2000:]}"
        )
    return list(identifiers)


def clean_svg(
    source,
    target,
    inkscape,
    env,
    remove_backgrounds=True,
    allow_stroke_to_fill=False,
    promote_text_opacity=True,
    timings=None,
):
    """Clean supported paints; record all removals and retained unsupported clips."""
    timings = {} if timings is None else timings
    root = etree.parse(str(source)).getroot()
    ids = {n.get("id"): n for n in root.iter() if n.get("id")}
    # Query unclipped group contents for text bounds and paint-order protection.
    query = etree.fromstring(etree.tostring(root))
    span_queries = {}
    for index, (original, probe) in enumerate(zip(root.iter(), query.iter())):
        if not isinstance(original.tag, str) or etree.QName(original).localname != "tspan":
            continue
        identifier = probe.get("id") or f"figureclean-opacity-probe-{index}"
        while identifier in ids and probe.get("id") != identifier:
            identifier += "_"
        probe.set("id", identifier)
        span_queries[original] = identifier
    for n in query.xpath('//*[local-name()="g"]'):
        clear_clip(n)
    query_path = Path(target).with_suffix(".query.svg")
    query_path.write_bytes(etree.tostring(query))
    query_started = time.perf_counter()
    proc = subprocess.run(
        [inkscape, str(query_path), "--query-all"],
        env=env,
        capture_output=True,
        text=True,
        timeout=float(os.environ.get("FIGURECLEAN_QUERY_TIMEOUT", "180")),
        check=True,
    )
    timings["query_all"] = round(time.perf_counter() - query_started, 4)
    bounds = {}
    for row in proc.stdout.splitlines():
        parts = row.split(",")
        if len(parts) == 5:
            try:
                x, y, w, h = map(float, parts[1:])
                bounds[parts[0]] = box(x, y, x + w, y + h)
            except ValueError:
                pass
    changes = []
    mark = time.perf_counter()
    for text in root.xpath('//*[local-name()="text"]') if promote_text_opacity else []:
        spans = list(text)
        if (
            not spans
            or (text.text or "").strip()
            or any(
                etree.QName(span).localname != "tspan" or len(span) or (span.tail or "").strip()
                for span in spans
            )
        ):
            continue
        alpha = [float(properties(span).get("opacity", 1)) for span in spans]
        if not 0 <= alpha[0] < 1 or any(value != alpha[0] for value in alpha):
            continue
        boxes = [bounds.get(span_queries.get(span)) for span in spans if (span.text or "").strip()]
        # Group opacity is equivalent only for disjoint painted glyphs. Bounds
        # come from the renderer after typography, not from source advances.
        if any(b is None for b in boxes) or any(
            a.intersection(b).area > 1e-8 for i, a in enumerate(boxes) for b in boxes[i + 1 :]
        ):
            continue
        set_properties(text, opacity=float(properties(text).get("opacity", 1)) * alpha[0])
        for span in spans:
            set_properties(span, opacity=1)
        changes.append(
            dict(kind="uniform_disjoint_text_opacity_promoted", id=text.get("id"), opacity=alpha[0])
        )
    timings["text_opacity"] = round(time.perf_counter() - mark, 4)
    mark = time.perf_counter()
    prior = []
    for n in list(leaves(root)):
        p = properties(n)
        ident = n.get("id")
        b = bounds.get(ident)
        white = (
            p.get("fill") in ("#ffffff", "white")
            and p.get("stroke", "none") in ("none", "#ffffff", "white")
            and float(p.get("opacity", 1)) == float(p.get("fill-opacity", 1)) == 1
        )
        if (
            remove_backgrounds
            and white
            and rectangle(n) is not None
            and b is not None
            and not any(other is None or other.intersection(b).area > 1e-8 for other in prior)
        ):
            n.getparent().remove(n)
            changes.append(dict(kind="unoccluding_white_rectangle_removed", id=ident))
            continue
        prior.append(b)
    for n in list(leaves(root)):
        clip = clip_box(n, ids)
        if clip is None:
            continue
        tag = etree.QName(n).localname
        if tag == "image":
            change = alpha_clip(n, clip)
            if change:
                changes.append(change)
            continue
        p = properties(n)
        shape = paint_shape(n)
        if shape is None:
            continue
        if clip.buffer(1e-10).covers(shape):
            clear_clip(n)
            changes.append(dict(kind="redundant_clip_removed", id=n.get("id")))
        elif p.get("fill", "black") == "none" and p.get("stroke", "none") != "none":
            # Equal vector coverage does not guarantee equal PDF rasterization:
            # replacing thin clipped strokes by filled rings changes edge
            # antialiasing. Keep the necessary clip in fidelity-first exports.
            if not allow_stroke_to_fill:
                continue
            clipped = shape.intersection(clip)
            if clipped.is_empty or clipped.geom_type not in ("Polygon", "MultiPolygon"):
                continue
            n.set("d", path_data(clipped))
            set_properties(
                n,
                fill=p["stroke"],
                fill_opacity=p.get("stroke-opacity", 1),
                fill_rule="evenodd",
                stroke="none",
            )
            clear_clip(n)
            changes.append(
                dict(
                    kind="clipped_stroke_to_vector_fill",
                    id=n.get("id"),
                    expected_bounds_pt=[v * 0.75 for v in transformed(clipped, world(n)).bounds],
                )
            )
    timings["leaf_analysis"] = round(time.perf_counter() - mark, 4)
    mark = time.perf_counter()
    # Bounds depend only on the final leaf geometry, so compute them once even
    # when many nested clip groups contain the same leaves.
    leaf_bounds = {}

    def bounds_of(n):
        key = id(n)
        if key in leaf_bounds:
            return leaf_bounds[key]
        tag = etree.QName(n).localname
        if tag == "text":
            b = bounds.get(n.get("id"))
        elif tag == "image":
            x, y, w, h = [float(n.get(k, 0)) for k in ["x", "y", "width", "height"]]
            b = transformed(box(x, y, x + w, y + h), world(n))
        else:
            shape = paint_shape(n)
            if shape is None and properties(n).get("stroke", "none") == "none":
                # An outlined compound path's envelope is a conservative bound.
                from fontTools.pens.boundsPen import BoundsPen

                pen = BoundsPen(None)
                parse_path(n.get("d", ""), pen)
                shape = box(*pen.bounds) if pen.bounds else None
            b = transformed(shape, world(n)) if shape is not None else None
        leaf_bounds[key] = b
        return b

    clip_groups = root.xpath('//*[local-name()="g"][@clip-path]')
    clip_ids = {id(group) for group in clip_groups}
    envelopes = {id(group): None for group in clip_groups}
    unsafe = {id(group): False for group in clip_groups}
    for n in leaves(root):
        b = bounds_of(n)
        ancestors = [ancestor for ancestor in n.iterancestors() if id(ancestor) in clip_ids]
        if not ancestors:
            continue
        if b is None:
            for ancestor in ancestors:
                unsafe[id(ancestor)] = True
            continue
        x0, y0, x1, y1 = b.bounds
        for ancestor in ancestors:
            key = id(ancestor)
            current = envelopes[key]
            if current is None:
                envelopes[key] = [x0, y0, x1, y1]
            else:
                current[0], current[1] = min(current[0], x0), min(current[1], y0)
                current[2], current[3] = max(current[2], x1), max(current[3], y1)
    # Group viewports are redundant only if every remaining leaf fits without
    # them. A group's leaf envelope is conservative: visually identical output
    # may retain a clip that an exact shape test would remove.
    for group in reversed(clip_groups):
        clip = clip_box(group, ids)
        if clip is None or unsafe[id(group)]:
            continue
        envelope = envelopes[id(group)]
        region = transformed(clip, world(group)).buffer(1e-7)
        safe = envelope is None or region.covers(box(*envelope))
        if safe:
            clear_clip(group)
            changes.append(dict(kind="redundant_group_viewport_removed", id=group.get("id")))
    referenced = {
        match.group(1)
        for n in root.iter()
        for value in n.attrib.values()
        for match in re.finditer(r"url\(#([^)]+)\)", value)
    }
    for clip in list(root.xpath('//*[local-name()="clipPath"]')):
        if clip.get("id") not in referenced:
            clip.getparent().remove(clip)
    remaining = [
        dict(id=n.get("id"), clip=properties(n).get("clip-path"))
        for n in root.iter()
        if properties(n).get("clip-path", "none") != "none"
    ]
    timings["group_clips"] = round(time.perf_counter() - mark, 4)
    mark = time.perf_counter()
    Path(target).write_bytes(etree.tostring(root, xml_declaration=True, encoding="utf-8"))
    query_path.unlink(missing_ok=True)
    timings["write"] = round(time.perf_counter() - mark, 4)
    return dict(
        changes=changes,
        remaining_clips=remaining,
        remaining_clip_count=len(remaining),
        text_rasterized=False,
        vector_rasterized=False,
    )
