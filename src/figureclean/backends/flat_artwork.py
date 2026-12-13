"""Resolve export clipping into painted geometry and remove structural groups.

Skia PathOps retains curves when intersecting fills and outlined strokes. Text
is never outlined. Unsupported compositing is rejected rather than discarded.
"""

from copy import deepcopy
from pathlib import Path
import re
import subprocess

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.svgLib.path import parse_path
from lxml import etree
import numpy as np
import pathops

from .native_cleanup import alpha_clip, clear_clip, matrix, world
from .proof_geometry import SVG, properties, set_properties, fold_image_masks


def inverse(m):
    a, b, c, d, e, f = m
    out = np.linalg.inv([[a, c, e], [b, d, f], [0, 0, 1]])
    return tuple(out[i, j] for i, j in [(0, 0), (1, 0), (0, 1), (1, 1), (0, 2), (1, 2)])


def geometry(node, rule="fill-rule"):
    tag = etree.QName(node).localname
    if tag == "path":
        data = node.get("d", "")
    elif tag == "rect" and not float(node.get("rx", 0)) and not float(node.get("ry", 0)):
        x, y, w, h = (float(node.get(k, 0)) for k in ("x", "y", "width", "height"))
        data = f"M{x},{y} h{w} v{h} h{-w} Z"
    else:
        raise ValueError(f"Cannot flatten clipped {tag}: {node.get('id')}")
    result = pathops.Path()
    parse_path(data, result.getPen())
    if properties(node).get(rule) == "evenodd":
        result.fillType = pathops.FillType.EVEN_ODD
    return result


def boolean(a, b, operation=pathops.PathOp.INTERSECTION):
    a, b = pathops.Path(a), pathops.Path(b)
    a.convertConicsToQuads(0.001)
    b.convertConicsToQuads(0.001)
    return pathops.op(a, b, operation)


def rectangle_contains_path(region, shape):
    """Prove containment without Boolean operations on already enclosed artwork."""
    segments = list(region.segments)
    if not 5 <= len(segments) <= 6 or segments[0][0] != "moveTo" or segments[-1][0] != "closePath":
        return False
    if any(command != "lineTo" for command, _ in segments[1:-1]):
        return False
    points = [tuple(args[0]) for command, args in segments[:-1]]
    if points[-1] == points[0]:
        points.pop()
    if len(points) != 4 or len(set(points)) != 4:
        return False
    if any(a[0] != b[0] and a[1] != b[1] for a, b in zip(points, points[1:] + points[:1])):
        return False
    left, top, right, bottom = region.bounds
    x0, y0, x1, y1 = shape.bounds
    return left <= x0 <= x1 <= right and top <= y0 <= y1 <= bottom


def svg_path(path):
    path = pathops.Path(path)
    path.convertConicsToQuads(0.001)
    pen = SVGPathPen(None)
    path.draw(pen)
    return pen.getCommands()


def resolve_atomic_knockout(node):
    """Disjoint vector paints for the adapter's atomic PDF fill/stroke pair.

    Stroke shape knocks out the fill, including when stroke opacity is zero.
    Arbitrary knockout groups are deliberately not interpreted as atomic paths.
    """
    children = list(node)
    if len(children) != 2 or float(properties(node).get("opacity", 1)) != 1:
        return False
    fill, stroke = children
    fp, sp = properties(fill), properties(stroke)
    if (
        any(c.tag != f"{{{SVG}}}path" for c in children)
        or any(c.get("data-figureclean-pdf-knockout") != "true" for c in children)
        or fill.get("d") != stroke.get("d")
        or fill.get("transform") != stroke.get("transform")
        or fp.get("stroke", "none") != "none"
        or sp.get("fill", "black") != "none"
        or sp.get("stroke", "none") == "none"
        or any(
            p.get(k, "none") != "none"
            for p in (fp, sp)
            for k in ("filter", "mask", "marker", "marker-start", "marker-end", "marker-mid")
        )
        or fp.get("clip-path", "none") != sp.get("clip-path", "none")
    ):
        return False
    outline = geometry(stroke)
    dash = sp.get("stroke-dasharray", "none")
    outline.stroke(
        float(sp.get("stroke-width", "1").removesuffix("px")),
        {
            "butt": pathops.LineCap.BUTT_CAP,
            "round": pathops.LineCap.ROUND_CAP,
            "square": pathops.LineCap.SQUARE_CAP,
        }[sp.get("stroke-linecap", "butt")],
        {
            "miter": pathops.LineJoin.MITER_JOIN,
            "round": pathops.LineJoin.ROUND_JOIN,
            "bevel": pathops.LineJoin.BEVEL_JOIN,
        }[sp.get("stroke-linejoin", "miter")],
        float(sp.get("stroke-miterlimit", 4)),
        None if dash == "none" else [float(v) for v in re.split(r"[ ,]+", dash.strip())],
        float(sp.get("stroke-dashoffset", 0)),
    )
    remainder = boolean(geometry(fill), outline, pathops.PathOp.DIFFERENCE)
    fill.set("d", svg_path(remainder))
    stroke.set("d", svg_path(outline))
    set_properties(fill, fill_rule="nonzero")
    set_properties(stroke, fill=sp["stroke"], stroke="none", fill_rule="nonzero")
    stroke.attrib.pop("data-figureclean-fill-rgb", None)
    if stroke.get("data-figureclean-stroke-rgb"):
        stroke.set("data-figureclean-fill-rgb", stroke.get("data-figureclean-stroke-rgb"))
    node.attrib.pop("{urn:x-proof:document:1}knockout", None)
    return True


def flatten_artwork(source, target, inkscape, env, *, warn_page_text_clip=False, retain_all_text_clips=False, crop_windows=None):
    """Produce ungrouped artwork or fail without changing the source file."""
    root = etree.parse(str(source)).getroot()
    changes = fold_image_masks(root)
    ids = {n.get("id"): n for n in root.iter() if n.get("id")}
    if root.xpath('//*[local-name()="style"]'):
        raise ValueError("Flat export requires resolved CSS styles")
    probe_root = deepcopy(root)
    for probe in probe_root.iter():
        if isinstance(probe.tag, str):
            clear_clip(probe)
    query_path = Path(target).with_suffix(".unclipped-query.svg")
    query_path.write_bytes(etree.tostring(probe_root))
    try:
        query = subprocess.run(
            [inkscape, str(query_path), "--query-all"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
            timeout=180,
        )
    finally:
        query_path.unlink(missing_ok=True)
    bounds = {}
    for row in query.stdout.splitlines():
        parts = row.split(",")
        if len(parts) == 5:
            try:
                x, y, w, h = map(float, parts[1:])
                bounds[parts[0]] = (x, y, x + w, y + h)
            except ValueError:
                pass
    output = []
    crop_defs = {}
    group_count = 0
    # Non-inherited compositing must not be pushed into overlapping children.
    excluded = {
        "id",
        "style",
        "transform",
        "clip-path",
        "mask",
        "opacity",
        "filter",
        "mix-blend-mode",
        "isolation",
    }

    def visit(node, inherited, clips):
        nonlocal group_count
        if not isinstance(node.tag, str):
            return
        tag = etree.QName(node).localname
        if tag in {"defs", "metadata", "namedview", "title", "desc"}:
            return
        own = properties(node)
        style = {
            **inherited,
            **{
                k: v
                for k, v in own.items()
                if k not in excluded
                and (
                    k.startswith("font-")
                    or k
                    in {
                        "fill",
                        "fill-opacity",
                        "fill-rule",
                        "stroke",
                        "stroke-width",
                        "stroke-opacity",
                        "stroke-linecap",
                        "stroke-linejoin",
                        "stroke-miterlimit",
                        "stroke-dasharray",
                        "stroke-dashoffset",
                        "color",
                        "display",
                        "visibility",
                        "text-anchor",
                        "letter-spacing",
                        "word-spacing",
                    }
                )
            },
        }
        for key in ("mask", "filter"):
            if own.get(key, "none") != "none":
                raise ValueError(f"Cannot remove {key} without changing appearance: {node.get('id')}")
        active = list(clips)
        ref = own.get("clip-path", "none")
        if ref != "none":
            match = re.fullmatch(r"url\(#([^)]*)\)", ref)
            clip = ids.get(match[1]) if match else None
            if clip is None or clip.get("clipPathUnits", "userSpaceOnUse") != "userSpaceOnUse":
                raise ValueError(f"Unsupported clip coordinates: {node.get('id')}")
            shapes = []
            for child in clip:
                if properties(child).get("clip-path", "none") != "none":
                    raise ValueError("Nested clip definitions need explicit resolution")
                shapes.append(geometry(child, "clip-rule").transform(*matrix(child.get("transform"))))
            if not shapes:
                raise ValueError("Empty clip definition")
            shape = shapes[0]
            for other in shapes[1:]:
                shape = boolean(shape, other, pathops.PathOp.UNION)
            active.append(shape.transform(*matrix(clip.get("transform"))).transform(*world(node)))
        if tag in {"g", "svg"}:
            if own.get("{urn:x-proof:document:1}knockout", "off") != "off":
                if not resolve_atomic_knockout(node):
                    raise ValueError(f"Cannot flatten knockout group safely: {node.get('id')}")
                changes.append(dict(kind="atomic_knockout_disjoint_vector_paints", id=node.get("id")))
            if (
                float(own.get("opacity", 1)) != 1
                or own.get("mix-blend-mode", "normal") != "normal"
                or own.get("isolation", "auto") != "auto"
            ):
                raise ValueError(
                    f"Cannot flatten group compositing without changing appearance: {node.get('id')}"
                )
            group_count += tag == "g"
            start = len(output)
            for child in node:
                visit(child, style, active)
            # Intentional Composer windows must survive ordinary clip cleanup:
            # retain hidden vectors and editable text under one native mask.
            key = node.get("id")
            if crop_windows and key in crop_windows:
                x, y, w, h = crop_windows[key]
                a, b, c, d, tx, ty = world(node)
                points = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
                coords = [f"{a*u+c*v+tx:.15g} {b*u+d*v+ty:.15g}" for u, v in points]
                clip_id = key + "_crop"
                clip = etree.Element(f"{{{SVG}}}clipPath", id=clip_id)
                etree.SubElement(clip, f"{{{SVG}}}path", d="M" + " L".join(coords) + " Z")
                crop_defs[key] = clip
                group = etree.Element(f"{{{SVG}}}g", id=key, attrib={"clip-path": f"url(#{clip_id})"})
                group.extend(output[start:])
                output[start:] = [group]
            return
        if tag not in {"path", "rect", "text", "image", "circle", "ellipse", "line", "polygon", "polyline"}:
            raise ValueError(f"Unresolved artwork element: {tag}")
        clone = deepcopy(node)
        clone.set("transform", "matrix(" + " ".join(format(v, ".15g") for v in world(node)) + ")")
        # Preserve inherited paint and text styles while keeping local geometry.
        set_properties(clone, **{k: v for k, v in inherited.items() if k not in own})
        clear_clip(clone)
        for ancestor in [node, *node.iterancestors()]:
            space = ancestor.get("{http://www.w3.org/XML/1998/namespace}space")
            if space is not None:
                clone.set("{http://www.w3.org/XML/1998/namespace}space", space)
                break
        region = None
        for clip in active:
            local = clip.transform(*inverse(world(node)))
            region = local if region is None else boolean(region, local)
        if region is None:
            output.append(clone)
            return
        if tag == "text":
            b = bounds.get(node.get("id"))
            if b is None:
                raise ValueError(f"Missing text bounds: {node.get('id')}")
            rect = etree.Element(
                f"{{{SVG}}}rect", x=str(b[0]), y=str(b[1]), width=str(b[2] - b[0]), height=str(b[3] - b[1])
            )
            probe = geometry(rect)
            probe_area = max(abs(probe.area), 1e-9)
            for clip in active:
                outside = boolean(probe, clip, pathops.PathOp.DIFFERENCE)
                outside_area = abs(outside.area)
                # A clip that removes only a rounding-level sliver of the text
                # box is not hiding glyph content.  Larger excursions are a
                # policy decision: the V2 path retains complete editable text
                # and records the released clip as a warning instead of failing
                # the whole export or deleting characters.
                if outside_area <= max(1e-4, 0.002 * probe_area):
                    changes.append(
                        dict(
                            kind="text_clip_rounding_released",
                            id=node.get("id"),
                            outside_area_pt2=outside_area,
                        )
                    )
                    continue
                refs = [
                    properties(parent).get("clip-path", "none")
                    for parent in [node, *node.iterancestors()]
                    if properties(parent).get("clip-path", "none") != "none"
                ]
                viewport_only = refs and all(
                    re.fullmatch(r"url\(#panel\d+_viewport\)", ref) for ref in refs
                )
                if retain_all_text_clips or (warn_page_text_clip and viewport_only):
                    changes.append(
                        dict(
                            kind="text_clip_released_with_warning",
                            id=node.get("id"),
                            outside_area_pt2=outside_area,
                            warning=f"{node.get('id')}: text crosses a clip boundary "
                            f"({outside_area:.4g} pt² of {probe_area:.4g} pt²) and lies outside the panel. "
                            "Retained the complete editable text and released clipping; previously hidden "
                            "text may be visible. Review placement.",
                        )
                    )
                    break
                raise ValueError(
                    f"Partially clipped editable text cannot be released safely: {node.get('id')} "
                    f"({outside_area:.4g} pt² of {probe_area:.4g} pt²)"
                )
            output.append(clone)
            return
        if tag == "image":
            from shapely.geometry import box

            left, top, right, bottom = region.bounds
            rect = etree.Element(
                f"{{{SVG}}}rect", x=str(left), y=str(top), width=str(right - left), height=str(bottom - top)
            )
            difference = boolean(region, geometry(rect), pathops.PathOp.XOR)
            if abs(difference.area) > 1e-5 or alpha_clip(clone, box(left, top, right, bottom)) is None:
                raise ValueError(f"Unsupported image crop: {node.get('id')}")
            changes.append(dict(kind="image_clip_baked_into_alpha", id=node.get("id")))
            output.append(clone)
            return
        path = geometry(clone)
        paint = properties(clone)
        if any(
            paint.get(k, "none") != "none" for k in ("marker", "marker-start", "marker-mid", "marker-end")
        ) or paint.get("paint-order", "normal") not in ("normal", "fill stroke markers"):
            raise ValueError(f"Unsupported clipped paint ordering/markers: {node.get('id')}")
        parts = []
        if paint.get("fill", "black") != "none":
            parts.append((path, paint.get("fill", "black"), paint.get("fill-opacity", "1"), "fill"))
        if paint.get("stroke", "none") != "none":
            stroke = pathops.Path(path)
            dash = paint.get("stroke-dasharray", "none")
            dash = None if dash == "none" else [float(v) for v in re.split(r"[ ,]+", dash.strip())]
            stroke.stroke(
                float(paint.get("stroke-width", "1").removesuffix("px")),
                {
                    "butt": pathops.LineCap.BUTT_CAP,
                    "round": pathops.LineCap.ROUND_CAP,
                    "square": pathops.LineCap.SQUARE_CAP,
                }[paint.get("stroke-linecap", "butt")],
                {
                    "miter": pathops.LineJoin.MITER_JOIN,
                    "round": pathops.LineJoin.ROUND_JOIN,
                    "bevel": pathops.LineJoin.BEVEL_JOIN,
                }[paint.get("stroke-linejoin", "miter")],
                float(paint.get("stroke-miterlimit", 4)),
                dash,
                float(paint.get("stroke-dashoffset", 0)),
            )
            parts.append((stroke, paint["stroke"], paint.get("stroke-opacity", "1"), "stroke"))
        if all(
            rectangle_contains_path(region, shape)
            or abs(boolean(shape, region, pathops.PathOp.DIFFERENCE).area) < 1e-7
            for shape, _, _, _ in parts
        ):
            output.append(clone)
            return
        if len(parts) > 1 and float(paint.get("opacity", 1)) != 1:
            raise ValueError(f"Overlapping fill/stroke opacity needs compositing: {node.get('id')}")
        for index, (shape, color, opacity, channel) in enumerate(parts):
            clipped = boolean(shape, region)
            if not list(clipped.segments):
                continue
            replacement = deepcopy(clone)
            replacement.tag = f"{{{SVG}}}path"
            replacement.set("d", svg_path(clipped))
            if channel == "stroke":
                replacement.attrib.pop("data-figureclean-fill-rgb", None)
                if clone.get("data-figureclean-stroke-rgb"):
                    replacement.set("data-figureclean-fill-rgb", clone.get("data-figureclean-stroke-rgb"))
            if index:
                replacement.set("id", node.get("id", "paint") + "__stroke")
            set_properties(replacement, fill=color, fill_opacity=opacity, fill_rule="nonzero", stroke="none")
            output.append(replacement)
        changes.append(dict(kind="clip_resolved_to_vector_geometry", id=node.get("id")))

    visit(root, {}, [])
    for child in list(root):
        root.remove(child)
    # Resource definitions are retained; unused mask/clip definitions are not.
    defs = etree.SubElement(root, f"{{{SVG}}}defs")
    for node in ids.values():
        if etree.QName(node).localname in {"linearGradient", "radialGradient", "pattern"} and not any(
            etree.QName(a).localname in {"linearGradient", "radialGradient", "pattern"}
            for a in node.iterancestors()
        ):
            defs.append(deepcopy(node))
    if crop_windows and set(crop_defs) != set(crop_windows):
        raise ValueError("Could not preserve all panel crop masks")
    defs.extend(crop_defs.values())
    root.extend(output)
    root.attrib.pop("transform", None)
    Path(target).write_bytes(etree.tostring(root, xml_declaration=True, encoding="UTF-8"))
    return dict(
        changes=changes,
        flattened_groups=group_count,
        remaining_clip_count=len(crop_defs),
        remaining_group_count=len(crop_defs),
        crop_masks=list(crop_defs),
        remaining_mask_count=0,
        text_rasterized=False,
        vector_rasterized=False,
    )
