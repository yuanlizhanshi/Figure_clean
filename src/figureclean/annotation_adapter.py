"""Bind reference annotations to existing PDF paths and update SVG atomically."""

import copy
import math
from pathlib import Path

import numpy as np
import pymupdf
from lxml import etree
from PIL import Image
from shapely.geometry import box, Point

from .annotations import AnnotationConfig, DensityMap, boundary_endpoint, optimize_annotations
from .backends.proof_geometry import PX
from .layout import LayoutConfig, detect_panels, transform_matrix


def raster_density(pdf_bytes, size, scale, offset):
    """Read image pixels and alpha, without treating the image rectangle as ink."""
    w, h = size
    resolution = min(2.0, math.sqrt(4_000_000 / (w * h)))
    canvas = Image.new(
        "RGBA", (max(1, round(w * resolution)), max(1, round(h * resolution))), (255, 255, 255, 255)
    )
    warnings = []
    sparse_ink = []
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        for info in doc[0].get_image_info(xrefs=True):
            xref = info["xref"]
            if not xref:
                warnings.append("Inline raster density not decoded; no rectangular obstacle substituted")
                continue
            mask_type, mask_value = doc.xref_get_key(xref, "SMask")
            mask_xref = int(mask_value.split()[0]) if mask_type == "xref" else None
            pix = pymupdf.Pixmap(doc, xref)
            if pix.colorspace and pix.colorspace.n != 3:
                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
            # Decode straight RGB and the separate PDF alpha samples directly.
            # PNG encode/decode previously dominated this diagnostic stage.
            im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("RGBA")
            if mask_xref:
                mask = pymupdf.Pixmap(doc, mask_xref)
                alpha = Image.frombytes("L", (mask.width, mask.height), mask.samples)
                if alpha.size != im.size:
                    alpha = alpha.resize(im.size, Image.Resampling.BILINEAR)
                im.putalpha(alpha)
            a, b, c, d, e, f = info["transform"]
            matrix = np.array(
                [[a / im.width, c / im.height, e], [b / im.width, d / im.height, f], [0, 0, 1.0]]
            )
            outer = np.array(
                [
                    [scale * resolution, 0, offset[0] * resolution],
                    [0, scale * resolution, offset[1] * resolution],
                    [0, 0, 1.0],
                ]
            )
            inverse = np.linalg.inv(outer @ matrix)
            mapped = im.transform(
                canvas.size, Image.Transform.AFFINE, tuple(inverse[:2].ravel()), Image.Resampling.BILINEAR
            )
            canvas = Image.alpha_composite(canvas, mapped)
            # A sparse, separate alpha layer may carry highlight ink. Protect
            # its actual occupied pixels, without assigning point identities.
            if mask_xref:
                from scipy.ndimage import label, find_objects
                from shapely.ops import unary_union

                mask = np.asarray(mapped)[..., 3] > 127
                labels, count = label(mask)
                components = find_objects(labels)
                compact = all(
                    max(part[0].stop - part[0].start, part[1].stop - part[1].start) <= 0.08 * min(canvas.size)
                    for part in components
                )
                if 0 < count <= 16 and mask.mean() < 0.02 and compact:
                    spans = []
                    for y, row in enumerate(mask):
                        changes = np.diff(np.pad(row.astype(int), (1, 1)))
                        for x0, x1 in zip(np.flatnonzero(changes == 1), np.flatnonzero(changes == -1)):
                            spans.append(
                                box(x0 / resolution, y / resolution, x1 / resolution, (y + 1) / resolution)
                            )
                    sparse_ink.append(
                        (
                            unary_union(spans),
                            dict(
                                id="raster-alpha-" + str(xref),
                                source="sparse alpha-layer visual ink; not point identities",
                                pixel_size_pt=1 / resolution,
                            ),
                        )
                    )
    rgb = np.asarray(canvas)[..., :3] / 255.0
    # White/transparent background contributes zero; colors contribute visual ink.
    density = 1 - rgb.mean(axis=2)
    result = DensityMap(density, (0, 0, w, h))
    result.protected_ink = sparse_ink
    return result, warnings


def _match_path_geometry(graphic, drawings):
    """Recover missing provenance by matching every control point, never proximity."""
    from fontTools.pens.recordingPen import RecordingPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.svgLib.path import parse_path

    attrs = graphic.get("attributes", {})
    if graphic.get("type") != "path" or not attrs.get("d"):
        return None
    a, b, c, d, e, f = transform_matrix(attrs.get("transform"))
    pen = RecordingPen()
    parse_path(attrs["d"], TransformPen(pen, tuple(v / PX for v in (a, b, c, d, e, f))))
    segments = []
    start = None
    for op, points in pen.value:
        if op == "moveTo":
            start = points[0]
        elif op in ("lineTo", "curveTo"):
            segments.append(("l" if op == "lineTo" else "c", start, *points))
            start = points[-1]
        elif op == "closePath":
            return None
    matches = []
    for index, drawing in enumerate(drawings):
        items = drawing["items"]
        if len(items) != len(segments) or not segments:
            continue
        if all(
            a[0] == b[0] and len(a) == len(b) and all(math.dist(p, q) < 0.02 for p, q in zip(a[1:], b[1:]))
            for a, b in zip(segments, items)
        ):
            matches.append(index)
    return matches[0] if len(matches) == 1 else None


def build_annotation_graph(scene, reference, final, pdf_bytes, config=None, panels=None):
    """Associate short open paths by unique text-side endpoint evidence only.

    ``panels`` may carry already recovered V2 regions (original PDF bounds);
    otherwise the conservative legacy detector is consulted.
    """
    config = config or AnnotationConfig()
    scale = final["scale"]
    off = final["offset_pt"]
    if panels is None:
        try:
            panels = detect_panels(pdf_bytes, LayoutConfig(panels=config.panels))
        except ValueError:
            panels = []
    a = {t["id"]: t for t in reference["texts"]}
    source = {t["id"]: t for t in scene["texts"]}
    records = []
    layout_panels = {p["id"]: p for p in final.get("optimization", {}).get("panels", [])}
    for t in final["texts"]:
        rb = a[t["id"]]["bbox_pt"]
        parent = next(
            (
                p
                for p in panels
                if box(*p["original_data_bounds"]).covers(Point(*[(rb[i] + rb[i + 2]) / 2 for i in (0, 1)]))
            ),
            None,
        )
        bounds = parent["original_data_bounds"] if parent else [0, 0, *scene["page_size"]]
        ds, do = scale, off
        placed = layout_panels.get(parent["id"]) if parent else None
        if placed:
            ds = placed["data_scale"]
            do = [placed["data_bounds"][i] - bounds[i] * ds for i in (0, 1)]

        def local_transform(p):
            return [p[i] * ds + do[i] for i in (0, 1)]

        records.append(
            dict(
                id=t["id"],
                text=t["text"],
                reference_bbox=[rb[i] * ds + do[i % 2] for i in range(4)],
                bbox=list(t["bbox_pt"]),
                panel_bounds=local_transform(bounds[:2]) + local_transform(bounds[2:]),
                data_scale=ds,
                data_offset=do,
                parent_panel=parent["id"] if parent else None,
                original_anchor=a[t["id"]]["anchor_pt"],
                original_font_runs=source[t["id"]].get("geometry", []),
                original_text_attributes=source[t["id"]].get("original_svg_attributes", {}),
                rotation=source[t["id"]]["logical"]["rotation"],
                target=None,
                leader_id=None,
                confidence=0.0,
                locked=True,
                reason="No reliable leader association",
            )
        )
    proposals = []
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        # Geometry provenance indexes painted records from the extended stream.
        # The non-extended API can omit painted records inside clipping groups.
        drawings = [d for d in doc[0].get_drawings(extended=True) if d["type"] in ("f", "s", "fs")]
        for graphic in scene["graphics"]:
            index = graphic.get("pdf_source", {}).get("drawing")
            provenance = graphic.get("pdf_source", {})
            if index is not None and (
                not 0 <= index < len(drawings) or drawings[index].get("seqno") != provenance.get("seqno")
            ):
                index = None
            if index is None:
                index = _match_path_geometry(graphic, drawings)
            if index is None:
                continue
            drawing = drawings[index]
            items = drawing["items"]
            if (
                drawing["type"] != "s"
                or drawing.get("closePath")
                or not items
                or any(i[0] not in ("l", "c") for i in items)
            ):
                continue
            points = [list(items[0][1])] + [list(i[-1]) for i in items]
            if any(math.dist(items[k][-1], items[k + 1][1]) > 0.01 for k in range(len(items) - 1)):
                continue
            length = sum(math.dist(p, q) for p, q in zip(points, points[1:]))
            if length > max(scene["page_size"]) * 0.25:
                continue
            options = []
            for r in records:
                if r["parent_panel"] is None or abs(r["rotation"]) > 1e-4:
                    continue
                rb = box(*a[r["id"]]["bbox_pt"])
                h = rb.bounds[3] - rb.bounds[1]
                ds = [rb.distance(Point(p)) for p in (points[0], points[-1])]
                near = int(ds[1] < ds[0])
                far = 1 - near
                if ds[near] <= max(1.0, h * 0.6) and ds[far] - ds[near] >= max(0.5, h * 0.12):
                    options.append((ds[near], r, near))
            options.sort(key=lambda x: x[0])
            if not options or len(options) > 1 and options[1][0] - options[0][0] < 1.0:
                continue
            distance, r, near = options[0]
            proposals.append((r["id"], graphic["id"], drawing, near, points, distance))
    counts = {i: sum(p[0] == i for p in proposals) for i in {p[0] for p in proposals}}
    for ident, path, drawing, near, points, distance in proposals:
        if counts[ident] != 1:
            continue
        r = next(r for r in records if r["id"] == ident)
        if near:
            points = list(reversed(points))

        def local_transform(p):
            return [p[i] * r["data_scale"] + r["data_offset"][i] for i in (0, 1)]

        r.update(
            target=local_transform(points[-1]),
            leader_points=[local_transform(p) for p in points],
            leader_id=path,
            confidence=0.9,
            locked=ident in config.locked,
            reason="Unique open-path text endpoint; target is data-side line endpoint, not inferred point",
            pdf_items=[[i[0]] + [list(p) for p in i[1:]] for i in drawing["items"]],
            text_at_start=not bool(near),
            endpoint_distance_pt=distance,
            style=copy.deepcopy(next(g for g in scene["graphics"] if g["id"] == path)["attributes"]),
        )
    # Small filled triangles at a matched leader endpoint are arrowheads, not
    # nearest-neighbor data targets. Ambiguous shared heads lock the association.
    head_proposals = []
    for graphic in scene["graphics"]:
        index = graphic.get("pdf_source", {}).get("drawing")
        if (
            index is None
            or not 0 <= index < len(drawings)
            or drawings[index].get("seqno") != graphic["pdf_source"].get("seqno")
        ):
            continue
        drawing = drawings[index]
        if (
            drawing.get("fill") is None
            or not 2 <= len(drawing["items"]) <= 3
            or any(i[0] != "l" for i in drawing["items"])
        ):
            continue
        vertices = {tuple(p) for i in drawing["items"] for p in i[1:]}
        if len(vertices) != 3 or max(drawing["rect"].width, drawing["rect"].height) > 8:
            continue
        from shapely.geometry import Polygon

        shape = Polygon(list(vertices))
        for r in records:
            if not r["leader_id"]:
                continue
            for side, endpoint in (("text", r["leader_points"][0]), ("data", r["target"])):
                original = [(endpoint[i] - r["data_offset"][i]) / r["data_scale"] for i in (0, 1)]
                if shape.distance(Point(original)) <= 0.25:
                    head_proposals.append((graphic["id"], r, side))
    for ident, r, side in head_proposals:
        if sum(p[0] == ident for p in head_proposals) != 1:
            r.update(locked=True, reason="Ambiguous arrowhead ownership")
        else:
            r.setdefault("arrowheads", []).append(dict(id=ident, side=side))
    for r in records:
        manual = config.targets.get(r["id"])
        if manual is not None:
            if len(manual) != 2 or not all(math.isfinite(v) for v in manual):
                raise ValueError("Manual targets must be original PDF point coordinates")
            r.update(
                target=[manual[i] * r["data_scale"] + r["data_offset"][i] for i in (0, 1)],
                confidence=1.0,
                reason="User-specified target",
                locked=r["id"] in config.locked,
            )
            if not r["leader_id"]:
                start = boundary_endpoint(a[r["id"]]["bbox_pt"], manual)
                r.update(
                    leader_id="figureclean-leader-" + r["id"],
                    new_leader=True,
                    text_at_start=True,
                    pdf_items=[["l", start, list(manual)]],
                    leader_points=[
                        [start[i] * r["data_scale"] + r["data_offset"][i] for i in (0, 1)],
                        r["target"],
                    ],
                )
            else:
                r["leader_points"][-1] = r["target"]
    # Only reliably bound annotations are constrained to their data region.
    # Axis titles and unbound statistics remain collision obstacles, but their
    # legal boundary is the final page, including height added by outer layout.
    for record in records:
        if record["target"] is None:
            record["panel_bounds"] = [0, 0, *final["final_size_pt"]]
    return records


def _matrix(node, ancestors=True):
    m = np.eye(3)
    nodes = list(reversed(list(node.iterancestors()))) + [node] if ancestors else [node]
    for n in nodes:
        a, b, c, d, e, f = transform_matrix(n.get("transform"))
        m = m @ np.array([[a, c, e], [b, d, f], [0, 0, 1.0]])
    return m


def protected_marker_shapes(pdf_bytes, graph, explicit=()):
    """Protect distinct large vector marks; do not invent raster point identities."""
    from shapely.affinity import scale as shape_scale

    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        candidates = [
            (i, d)
            for i, d in enumerate(doc[0].get_drawings())
            if d.get("fill") is not None
            and len(d["items"]) == 4
            and all(item[0] == "c" for item in d["items"])
            and 0.5 < d["rect"].width < 20
            and 0.75 < d["rect"].width / max(0.001, d["rect"].height) < 1.33
        ]
    median = float(np.median([d["rect"].width for _, d in candidates])) if candidates else 0
    sources = [(str(i), list(d["rect"])) for i, d in candidates if d["rect"].width > 1.5 * median]
    sources += [("manual-" + str(i), list(b)) for i, b in enumerate(explicit)]
    shapes = []
    evidence = []
    for ident, b in sources:
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        owners = {
            r["parent_panel"]: r
            for r in graph
            if r["parent_panel"]
            and box(*r["panel_bounds"]).covers(
                Point(cx * r["data_scale"] + r["data_offset"][0], cy * r["data_scale"] + r["data_offset"][1])
            )
        }
        if len(owners) != 1:
            continue
        r = next(iter(owners.values()))
        ds = r["data_scale"]
        off = r["data_offset"]
        bounds = [b[i] * ds + off[i % 2] for i in range(4)]
        center = Point((bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2)
        shape = shape_scale(
            center.buffer(1, resolution=24), (bounds[2] - bounds[0]) / 2, (bounds[3] - bounds[1]) / 2
        )
        shapes.append(shape)
        evidence.append(
            dict(
                id=ident,
                bounds_pt=bounds,
                source="explicit" if ident.startswith("manual") else "large vector round mark",
            )
        )
    for r in graph:
        matches = [
            e["id"]
            for shape, e in zip(shapes, evidence)
            if r["target"] and shape.buffer(0.5).covers(Point(r["target"]))
        ]
        r["target_marker"] = matches[0] if len(matches) == 1 else None
    return shapes, evidence


def apply_annotation_layout(svg, scene, reference, result, pdf_bytes, config=None, panels=None):
    """Commit rich text and leader edits together after all associations validate."""
    config = config or AnnotationConfig()
    graph = build_annotation_graph(scene, reference, result, pdf_bytes, config, panels=panels)
    unknown = (set(config.locked) | set(config.targets) | set(config.positions)) - {r["id"] for r in graph}
    if unknown:
        raise ValueError("Unknown annotation text identifiers: " + ", ".join(sorted(unknown)))
    placed = result.get("optimization", {}).get("panels", [])
    if len(placed) == 1:
        p = placed[0]
        ds = p["data_scale"]
        off = [p["data_bounds"][i] - p["original_data_bounds"][i] * ds for i in (0, 1)]
        density, warnings = raster_density(pdf_bytes, result["final_size_pt"], ds, off)
    elif placed and config.componentwise:
        from .layout_v2.geometry import TransformedDensity

        source_density, warnings = raster_density(pdf_bytes, scene["page_size"], 1, (0, 0))
        density = {}
        if source_density is not None:
            for p in placed:
                ds = p["data_scale"]
                off = [p["data_bounds"][i] - p["original_data_bounds"][i] * ds for i in (0, 1)]
                density[p["id"]] = TransformedDensity(source_density, ds, off, p["original_data_bounds"])
    elif placed:
        density = None
        warnings = ["Multi-panel raster density deferred; no rectangle substituted"]
    else:
        density, warnings = raster_density(
            pdf_bytes, result["final_size_pt"], result["scale"], result["offset_pt"]
        )
    manual_moves = {}
    for r in graph:
        if r["id"] in config.positions:
            if r["target"] is None:
                raise ValueError("Bind a leader target before dragging an annotation")
            requested = config.positions[r["id"]]
            if len(requested) != 2 or not all(math.isfinite(v) for v in requested):
                raise ValueError("Manual annotation position must be finite original PDF coordinates")
            origin = next(t for t in result["texts"] if t["id"] == r["id"])["expected_origins_pt"][0]
            delta = [requested[i] * r["data_scale"] + r["data_offset"][i] - origin[i] for i in (0, 1)]
            r["bbox"] = [v + delta[i % 2] for i, v in enumerate(r["bbox"])]
            if not box(*r["panel_bounds"]).covers(box(*r["bbox"])):
                raise ValueError("Dragged annotation exceeds its data panel")
            r["locked"] = True
            manual_moves[r["id"]] = delta
    protected, marker_evidence = protected_marker_shapes(pdf_bytes, graph, config.protected_markers)
    maps = list(density.values()) if isinstance(density, dict) else [density]
    for density_map in maps:
        for shape, evidence in getattr(density_map, "protected_ink", []):
            protected.append(shape)
            marker_evidence.append(evidence)
    report = optimize_annotations(graph, density=density, protected=protected, config=config)
    movable = {r["id"] for r in graph if not r["locked"] and r["target"] is not None}
    retry = any(
        c["excess_area_pt2"] > config.area_tolerance_pt2 and (c["first"] in movable or c["second"] in movable)
        for c in report["after"]
    )
    retry = retry or bool(set(report["overflow"]) & movable)
    if retry and config.mode != "preserve" and report["seconds"] < config.time_limit:
        from dataclasses import replace

        wider = replace(
            config,
            distance_multipliers=tuple(config.distance_multipliers) + (4.0,),
            max_candidates=min(65, config.max_candidates + 8),
            time_limit=config.time_limit - report["seconds"],
        )
        expanded = optimize_annotations(graph, density=density, protected=protected, config=wider)
        if expanded["after_excess_area_pt2"] < report["after_excess_area_pt2"]:
            expanded["initial_search"] = report
            report = expanded
        report["expanded_search_attempted"] = True
    for ident, delta in manual_moves.items():
        report["moves"][ident] = delta
    if manual_moves:
        distances = [math.hypot(*v) for v in report["moves"].values()]
        report["manual_position_updates"] = manual_moves
        report["max_displacement_pt"] = max(distances, default=0)
        report["mean_displacement_pt"] = sum(distances) / max(1, len(distances))

    root = etree.parse(str(svg)).getroot()
    staged = copy.deepcopy(result["texts"])
    staged_texts = {t["id"]: t for t in staged}
    changed_paths = {}
    for r in graph:
        dx, dy = report["moves"][r["id"]]
        if abs(dx) + abs(dy) < 1e-9 and not r.get("new_leader") and r["id"] not in config.targets:
            continue
        if (r["locked"] and r["id"] not in manual_moves) or not r["leader_id"]:
            raise ValueError("Attempt to move an unassociated annotation")
        node = root.xpath("//*[@id=$id]", id=r["id"])[0]
        parent = _matrix(node.getparent())
        local = np.linalg.inv(parent[:2, :2]) @ np.array([dx * PX, dy * PX])
        node.set("transform", f"translate({local[0]:.15g},{local[1]:.15g}) " + node.get("transform", ""))
        t = staged_texts[r["id"]]
        t["bbox_pt"] = [v + (dx, dy)[i % 2] for i, v in enumerate(t["bbox_pt"])]
        t["anchor_pt"] = [t["anchor_pt"][0] + dx, t["anchor_pt"][1] + dy]
        t["expected_origins_pt"] = [[p[0] + dx, p[1] + dy] for p in t["expected_origins_pt"]]
        t["intentional_change"] = True
        if r.get("new_leader"):
            line = etree.Element(
                "{http://www.w3.org/2000/svg}path",
                id=r["leader_id"],
                style="fill:none;stroke:#555555;stroke-width:0.5",
            )
            node.addprevious(line)
        else:
            line = root.xpath("//*[@id=$id]", id=r["leader_id"])[0]
        if etree.QName(line).localname != "path":
            raise ValueError("Leader must remain an editable vector path")
        inv = np.linalg.inv(_matrix(line))
        endpoint = boundary_endpoint(t["bbox_pt"], r["target"])
        items = copy.deepcopy(r["pdf_items"])
        scale = r["data_scale"]
        off = r["data_offset"]
        # Convert PDF geometry to final physical coordinates, preserving controls.
        for item in items:
            for k in range(1, len(item)):
                item[k] = [item[k][i] * scale + off[i] for i in (0, 1)]
        idx, pt = (0, 1) if r["text_at_start"] else (-1, -1)
        old = items[idx][pt]
        delta = np.array(endpoint) - old
        items[idx][pt] = endpoint
        if items[idx][0] == "c":
            control = 2 if r["text_at_start"] else -2
            items[idx][control] = (np.array(items[idx][control]) + delta).tolist()
        # Enforce the original (or explicitly supplied) data endpoint.
        di, dp = (-1, -1) if r["text_at_start"] else (0, 1)
        items[di][dp] = r["target"]

        def coord(p):
            return (inv @ np.array([p[0] * PX, p[1] * PX, 1]))[:2]

        start = coord(items[0][1])
        commands = [f"M {start[0]:.15g},{start[1]:.15g}"]
        for item in items:
            coords = [coord(p) for p in item[2:]]
            commands.append(
                ("L" if item[0] == "l" else "C") + " " + " ".join(f"{p[0]:.15g},{p[1]:.15g}" for p in coords)
            )
        line.set("d", " ".join(commands))
        changed_paths[r["leader_id"]] = dict(data_endpoint=r["target"], text_endpoint=endpoint)
        for head in r.get("arrowheads", []):
            # The fixed data-side head needs no transform unless the user has
            # explicitly reassigned the data endpoint.
            at_start = r["text_at_start"] if head["side"] == "text" else not r["text_at_start"]
            segment_index, tip_index, neighbor = (0, 1, 2) if at_start else (-1, -1, -2)
            old_segment = r["pdf_items"][segment_index]
            old_tip = np.array([old_segment[tip_index][i] * scale + off[i] for i in (0, 1)])
            old_neighbor = np.array([old_segment[neighbor][i] * scale + off[i] for i in (0, 1)])
            new_tip = np.array(items[segment_index][tip_index])
            new_neighbor = np.array(items[segment_index][neighbor])
            old_direction = old_neighbor - old_tip
            new_direction = new_neighbor - new_tip
            angle = math.atan2(new_direction[1], new_direction[0]) - math.atan2(
                old_direction[1], old_direction[0]
            )
            if np.linalg.norm(new_tip - old_tip) < 1e-9 and abs(angle) < 1e-9:
                continue
            arrow = root.xpath("//*[@id=$id]", id=head["id"])[0]
            rotation = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
            world = np.eye(3)
            world[:2, :2] = rotation
            world[:2, 2] = (new_tip - rotation @ old_tip) * PX
            parent = _matrix(arrow.getparent())
            local = np.linalg.inv(parent) @ world @ parent
            values = (local[0, 0], local[1, 0], local[0, 1], local[1, 1], local[0, 2], local[1, 2])
            arrow.set(
                "transform",
                "matrix(" + ",".join(f"{v:.15g}" for v in values) + ") " + arrow.get("transform", ""),
            )
            changed_paths[head["id"]] = dict(
                data_endpoint=new_tip.tolist(), text_endpoint=new_tip.tolist(), type="arrowhead"
            )
    for g in result.get("optimization", {}).get("graphics", []):
        if g["id"] in changed_paths:
            from fontTools.svgLib.path import parse_path
            from fontTools.pens.boundsPen import BoundsPen
            from fontTools.pens.transformPen import TransformPen

            line = root.xpath("//*[@id=$id]", id=g["id"])[0]
            m = _matrix(line) / PX
            pen = BoundsPen(None)
            parse_path(
                line.get("d"), TransformPen(pen, (m[0, 0], m[1, 0], m[0, 1], m[1, 1], m[0, 2], m[1, 2]))
            )
            g["final_bounds"] = list(pen.bounds)
    from .annotations import leader_shape

    initial_lines = {r["id"]: leader_shape(r, r["bbox"]) for r in graph}
    final_lines = {
        r["id"]: leader_shape(r, report["final_boxes"][r["id"]], report["moves"][r["id"]]) for r in graph
    }
    ids = list(initial_lines)

    def crossings(lines):
        return {
            (a, b)
            for i, a in enumerate(ids)
            for b in ids[i + 1 :]
            if lines[a] is not None and lines[b] is not None and lines[a].crosses(lines[b])
        }

    report["leader_text_conflicts"] = []
    for r in graph:
        line = final_lines[r["id"]]
        if line is None:
            continue
        for other in graph:
            if other["id"] == r["id"]:
                continue
            old = initial_lines[r["id"]].intersection(box(*other["reference_bbox"])).length
            new = line.intersection(box(*report["final_boxes"][other["id"]])).length
            if new > old + 0.01:
                report["leader_text_conflicts"].append(
                    dict(
                        leader=r["leader_id"], text=other["id"], reference_length_pt=old, final_length_pt=new
                    )
                )
    report["new_leader_crossings"] = len(crossings(final_lines) - crossings(initial_lines))
    report["original_leader_crossings"] = len(crossings(initial_lines))
    report["annotation_conflicts_before"] = [
        c for c in report["before"] if c["first"] in movable or c["second"] in movable
    ]
    report["annotation_conflicts_after"] = [
        c for c in report["after"] if c["first"] in movable or c["second"] in movable
    ]
    report["protected_ink_coverage"] = [
        dict(
            id=r["id"],
            reference_area_pt2=sum(box(*r["reference_bbox"]).intersection(p).area for p in protected),
            typography_area_pt2=sum(box(*r["bbox"]).intersection(p).area for p in protected),
            final_area_pt2=sum(box(*report["final_boxes"][r["id"]]).intersection(p).area for p in protected),
        )
        for r in graph
        if r["target"] is not None
    ]
    report["background_coverage"] = (
        [
            dict(
                id=r["id"],
                reference=density.cost(r["reference_bbox"]),
                typography=density.cost(r["bbox"]),
                final=density.cost(report["final_boxes"][r["id"]]),
                interpretation="Visual ink density, not point count; never a failure gate",
            )
            for r in graph
            if r["target"] is not None
        ]
        if density
        else []
    )
    report.update(
        graph=graph,
        protected_marker_evidence=marker_evidence,
        updated_leaders=changed_paths,
        density_warnings=warnings,
        occupancy_layers=dict(
            text="shaped font outline bounds",
            background="image pixels and alpha; soft cost only",
            protected_markers="explicit regions, larger vector marks and sparse raster alpha ink; raster identity UNVERIFIED",
            structural="panel boundary and locked external text",
            leaders="vector polyline endpoint geometry",
        ),
        limitations=[
            "Raster marker identity and association accuracy require independent ground truth.",
            "Bezier collision geometry is flattened at 0.01 pt; native Bezier controls remain editable.",
            "Only uniquely attached triangular arrowheads are updated; ambiguous/unbound annotations remain locked.",
        ],
    )
    temp = Path(str(svg) + ".annotation.tmp")
    etree.ElementTree(root).write(str(temp), encoding="utf-8", xml_declaration=True)
    temp.replace(svg)
    result["texts"] = staged
    result["annotation_layout"] = report
    return report
