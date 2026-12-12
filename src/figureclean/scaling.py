"""Uniform scene scaling and independent, anchor-preserving typography.

Transform compensation follows Scientific Inkscape ScalePlots.scale_plot
(9abe53733c4de94bbabaea96b7fc1366ed147c8a, GPL-2.0-or-later).
The existing SI parser and PROOF writer remain authoritative.
"""

from dataclasses import asdict, dataclass, field
import copy
import hashlib
import json
import logging
import math
from pathlib import Path
import re
import tempfile

from fontTools.pens.boundsPen import BoundsPen
from PIL import ImageColor
from lxml import etree
import numpy as np
import pymupdf
from scipy.spatial import cKDTree

from .backends.proof_geometry import FontCatalog, PX, SVG, properties, set_properties
from .backends.proof_runtime import NativeRuntime
from .backends.proof_export import native_check

PT_PER_MM = 72 / 25.4
UNITS = {"mm": PT_PER_MM, "cm": PT_PER_MM * 10, "inch": 72, "pt": 1}
logger = logging.getLogger("figureclean.scaling")


def positive(value, name):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ValueError(f"{name} must be finite and positive")


@dataclass
class ScaleConfig:
    target_width_mm: float | None = None
    target_height_mm: float | None = None
    percentage: float | None = None
    reference: str = "page"
    margin_mm: float = 0
    lock_aspect_ratio: bool = True

    def __post_init__(self):
        values = [self.target_width_mm, self.target_height_mm, self.percentage]
        if sum(v is not None for v in values) > 1:
            raise ValueError("Choose width, height or percentage, not multiple constraints")
        for v in values:
            if v is not None:
                positive(v, "Target dimension/percentage")
        if self.reference not in {"page", "artwork"} or not self.lock_aspect_ratio:
            raise ValueError("Only uniform page/artwork scaling is supported")
        if not math.isfinite(self.margin_mm) or self.margin_mm < 0:
            raise ValueError("Margins must be finite and nonnegative")

    def geometry(self, bounds):
        x0, y0, x1, y1 = bounds
        w, h = x1 - x0, y1 - y0
        positive(w, "Reference width")
        positive(h, "Reference height")
        margin = self.margin_mm * PT_PER_MM
        scale = (self.percentage or 100) / 100
        if self.target_width_mm is not None:
            scale = (self.target_width_mm * PT_PER_MM - 2 * margin) / w
        if self.target_height_mm is not None:
            scale = (self.target_height_mm * PT_PER_MM - 2 * margin) / h
        positive(scale, "Scale after subtracting margins")
        return (
            scale,
            (margin - scale * x0, margin - scale * y0),
            (w * scale + 2 * margin, h * scale + 2 * margin),
        )


@dataclass
class TypographyConfig:
    mode: str = "proportional"
    spacing_mode: str = "natural"
    target_font_size_pt: float = 8
    font_scale: float = 1
    min_font_size_pt: float | None = None
    max_font_size_pt: float | None = None
    # Axis ticks have an independent policy: apply the preferred size first,
    # then (only if authorized) reduce uniformly along one axis to avoid
    # overlap.  Body-size minimums do not silently override this policy.
    preferred_tick_font_size_pt: float | None = None
    min_tick_font_size_pt: float | None = 5.0
    allow_tick_font_reduction: bool = False
    font_family: str | None = None
    font_weight: str | None = None
    text_color: str | None = None
    font_size_mapping: dict = field(default_factory=dict)
    role_font_sizes: dict = field(
        default_factory=lambda: dict(
            panel_label=10, axis_label=8, tick_label=6, legend_title=8, legend_label=7, annotation=7
        )
    )
    roles: dict = field(default_factory=dict)
    anchors: dict = field(default_factory=dict)
    filters: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.mode not in {"proportional", "preserve", "target", "relative", "mapping", "preset"}:
            raise ValueError("Unknown typography mode")
        if self.spacing_mode not in {"natural", "preserve"}:
            raise ValueError("Spacing mode must be natural or preserve")
        positive(self.target_font_size_pt, "Font size")
        positive(self.font_scale, "Font scale")
        for name in (
            "min_font_size_pt",
            "max_font_size_pt",
            "preferred_tick_font_size_pt",
            "min_tick_font_size_pt",
        ):
            if getattr(self, name) is not None:
                positive(getattr(self, name), name)
        if (
            self.min_font_size_pt is not None
            and self.max_font_size_pt is not None
            and self.min_font_size_pt > self.max_font_size_pt
        ):
            raise ValueError("Minimum font size must not exceed maximum")
        if not isinstance(self.allow_tick_font_reduction, bool):
            raise ValueError("Tick font reduction must be a Boolean")
        if (
            self.preferred_tick_font_size_pt is not None
            and self.min_tick_font_size_pt is not None
            and self.min_tick_font_size_pt > self.preferred_tick_font_size_pt
        ):
            raise ValueError("Minimum tick font size must not exceed the preferred tick size")
        self.font_size_mapping = {float(k): float(v) for k, v in self.font_size_mapping.items()}
        for k, v in self.font_size_mapping.items():
            positive(k, "Original font size")
            positive(v, "Mapped font size")
        for v in self.role_font_sizes.values():
            positive(v, "Role font size")
        if self.font_weight not in {None, "normal", "bold"}:
            raise ValueError("Weight must be normal or bold")
        if self.text_color and not re.fullmatch(r"#[0-9a-fA-F]{6}", self.text_color):
            raise ValueError("Text color must be #RRGGBB")
        if set(self.filters) - {"font", "size", "weight", "color", "text", "role"}:
            raise ValueError("Unknown typography filter")
        if any(
            a not in {"left", "center-baseline", "right", "center", "top", "bottom"}
            for a in self.anchors.values()
        ):
            raise ValueError("Unknown anchor override")


@dataclass
class StrokeConfig:
    mode: str = "proportional"
    target_width_pt: float = 0.5
    width_mapping: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.mode not in {"proportional", "preserve", "target", "mapping"}:
            raise ValueError("Unknown stroke mode")
        positive(self.target_width_pt, "Stroke width")
        self.width_mapping = {float(k): float(v) for k, v in self.width_mapping.items()}
        for k, v in self.width_mapping.items():
            positive(k, "Original stroke width")
            positive(v, "Mapped stroke width")


def color_key(value):
    """Canonicalize SVG RGB percentages and user hex colors for filtering."""
    value = str(value).strip()
    if value.startswith("rgb(") and "%" in value:
        return tuple(round(float(v.strip().rstrip("%")) * 2.55) for v in value[4:-1].split(","))
    return ImageColor.getrgb(value)[:3]


def mapped(mapping, original, default):
    match = [v for k, v in mapping.items() if abs(float(k) - original) <= 0.01]
    if len(match) > 1:
        raise ValueError(f"Ambiguous size mapping for {original}")
    return match[0] if match else default


def number(value):
    """Parse normalized SVG user units, refusing unknown physical units."""
    return float(re.sub(r"px$", "", str(value)))


def glyph_bounds(font, character, size):
    name = font.getBestCmap().get(ord(character))
    if name is None:
        raise ValueError(f"Missing Unicode character {character!r} in {font['name'].getDebugName(6)}")
    pen = BoundsPen(font.getGlyphSet())
    font.getGlyphSet()[name].draw(pen)
    k = size / font["head"].unitsPerEm
    box = pen.bounds or (0, 0, 0, 0)
    return (box[0] * k, -box[3] * k, box[2] * k, -box[1] * k), font["hmtx"][name][0] * k


def union(boxes):
    return [
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    ]


def local_layout(node, faces, catalog, *, include_boxes=False):
    cursor, boxes, origins = 0.0, [], []
    for span, face in zip(node, faces):
        p = properties(span)
        size = number(p["font-size"]) / PX
        shift = number(p.get("baseline-shift", 0)) / PX
        spacing = number(p.get("letter-spacing", 0)) / PX
        for char in span.text or "":
            b, advance = glyph_bounds(catalog.fonts[face], char, size)
            boxes.append([b[0] + cursor, b[1] - shift, b[2] + cursor, b[3] - shift])
            origins.append([cursor, -shift])
            cursor += advance + spacing
    return (union(boxes), cursor, origins, boxes) if include_boxes else (union(boxes), cursor, origins)


def anchor_local(kind, bbox, width):
    if kind == "right":
        return width, 0
    if kind == "center-baseline":
        return width / 2, 0
    if kind in {"center", "top", "bottom"}:
        return (bbox[0] + bbox[2]) / 2, {
            "center": (bbox[1] + bbox[3]) / 2,
            "top": bbox[1],
            "bottom": bbox[3],
        }[kind]
    return 0, 0


def transform_point(point, origin, direction):
    x, y = point
    dx, dy = direction
    return [origin[0] + dx * x - dy * y, origin[1] + dy * x + dx * y]


def global_box(box, origin, direction, scale, offset):
    points = [transform_point((x, y), origin, direction) for x in (box[0], box[2]) for y in (box[1], box[3])]
    return [
        min(p[0] for p in points) * scale + offset[0],
        min(p[1] for p in points) * scale + offset[1],
        max(p[0] for p in points) * scale + offset[0],
        max(p[1] for p in points) * scale + offset[1],
    ]


def overlap_pairs(boxes):
    """Use a spatial index; positive-area intersections only."""
    if not boxes:
        return set()
    a = np.asarray(boxes)
    centers = (a[:, :2] + a[:, 2:]) / 2
    radii = np.linalg.norm((a[:, 2:] - a[:, :2]) / 2, axis=1)
    tree = cKDTree(centers)
    result = set()
    for i, center in enumerate(centers):
        for j in tree.query_ball_point(center, radii[i] + max(radii)):
            if j > i and np.all(np.minimum(a[i, 2:], a[j, 2:]) - np.maximum(a[i, :2], a[j, :2]) > 0.01):
                result.add((i, j))
    return result


def infer_axis_anchor(record, scene, bbox, width):
    """Infer only labels adjacent to an explicit straight axis; otherwise abstain."""
    glyphs = record["logical"]["glyphs"]
    box = global_box(bbox, glyphs[0]["origin"], glyphs[0]["direction"], 1, (0, 0))
    text = record["logical"]["text"].strip()
    numeric = bool(re.fullmatch(r"[0-9.,+−–eE×^ -]+", text))
    size = max(g["font_size"] for g in glyphs)
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    candidates = []
    candidates_graphics = list(scene["graphics"])
    for graphic in scene["graphics"]:
        src = graphic.get("pdf_source", {})
        b = src.get("bounds")
        if (
            b
            and "('re'," in src.get("geometry", "")
            and src.get("stroke") not in (None, [1, 1, 1], (1, 1, 1))
        ):
            x0, y0, x1, y1 = b
            candidates_graphics.extend(
                {"pdf_source": dict(src, bounds=edge)}
                for edge in [(x0, y0, x1, y0), (x0, y1, x1, y1), (x0, y0, x0, y1), (x1, y0, x1, y1)]
            )
    for graphic in candidates_graphics:
        source = graphic.get("pdf_source", {})
        b = source.get("bounds")
        if not b or source.get("stroke") is None:
            continue
        x0, y0, x1, y1 = b
        if y1 - y0 < 0.01 and x1 - x0 > 5 * size:
            gap = box[1] - y1
            if numeric and x0 - size <= cx <= x1 + size and -0.1 <= gap <= 2 * size:
                candidates.append((gap, "center-baseline", "tick_label"))
            elif abs(cx - (x0 + x1) / 2) < size and 0 <= gap <= 4 * size:
                candidates.append((gap, "center-baseline", "axis_label"))
        if x1 - x0 < 0.01 and y1 - y0 > 5 * size:
            gap = x0 - box[2]
            if numeric and y0 - size <= cy <= y1 + size and -0.1 <= gap <= 2 * size:
                candidates.append((gap, "right", "tick_label"))
            elif (
                abs(glyphs[0]["direction"][1]) > 0.99
                and abs(cy - (y0 + y1) / 2) < size
                and 0 <= gap <= 4 * size
            ):
                candidates.append((gap, "center-baseline", "axis_label"))
    if candidates:
        _, anchor, role = min(candidates)
        return anchor, 0.75, role
    return "left", 0.25, "unknown"


def infer_tick_anchor(record, scene, bbox, width):
    """Match numeric labels to repeated short tick strokes, without requiring a frame match."""
    glyphs = record["logical"]["glyphs"]
    if abs(glyphs[0]["direction"][0] - 1) > 0.001 or not re.fullmatch(
        r"[0-9.,+−–eE×^ -]+", record["logical"]["text"].strip()
    ):
        return None
    size = max(g["font_size"] for g in glyphs)
    box = global_box(bbox, glyphs[0]["origin"], (1, 0), 1, (0, 0))
    strokes = []
    for graphic in scene["graphics"]:
        src = graphic.get("pdf_source", {})
        b = src.get("bounds")
        if not b or src.get("stroke") is None or src.get("fill") is not None:
            continue
        dx, dy = b[2] - b[0], b[3] - b[1]
        if min(dx, dy) < 0.01 and 0.05 < max(dx, dy) <= size:
            strokes.append(("x" if dx < 0.01 else "y", b, src.get("stroke")))
    matches = []
    for axis, b, color in strokes:
        cross = 1 if axis == "x" else 0
        peers = [
            other
            for direction, other, ink in strokes
            if direction == axis
            and ink == color
            and abs(other[cross] - b[cross]) < 0.02
            and abs(other[cross + 2] - b[cross + 2]) < 0.02
            and abs(other[1 - cross] - b[1 - cross]) > size
        ]
        if not peers:
            continue
        if axis == "x":
            residual = abs(glyphs[0]["origin"][0] + width / 2 - b[0])
            gap = box[1] - b[3]
        else:
            residual = abs(glyphs[0]["origin"][1] - b[1])
            gap = b[0] - box[2]
        if residual <= size and -0.1 <= gap <= 2 * size:
            matches.append((residual, axis, b))
    matches.sort(key=lambda item: item[0])
    if not matches or (len(matches) > 1 and matches[1][0] - matches[0][0] < 0.25 * size):
        return None
    return matches[0][1], list(matches[0][2])


def tick_anchor(axis, node, faces, catalog, bbox, width):
    """Keep X labels below the axis and Y labels aligned by their baseline-sized body."""
    if axis == "x":
        return width / 2, bbox[1]
    body = [
        glyph_bounds(catalog.fonts[face], char, number(properties(span)["font-size"]) / PX)[0]
        for span, face in zip(node, faces)
        if abs(number(properties(span).get("baseline-shift", 0))) < 0.01
        for char in span.text or ""
    ]
    bounds = union(body) if body else bbox
    return width, (bounds[1] + bounds[3]) / 2


def graphic_overlap_warnings(scene, old_boxes, new_boxes, scale, offset):
    """Conservative line/small-object intersections; never infer data semantics."""
    boxes, ids, kinds = [], [], []
    for graphic in scene["graphics"]:
        source = graphic.get("pdf_source", {})
        b = source.get("bounds")
        if not b or source.get("stroke") is None:
            continue
        width, height = b[2] - b[0], b[3] - b[1]
        line = min(width, height) < 0.01 and max(width, height) > 10
        small = max(width, height) <= 16
        if not (line or small):
            continue
        pad = (source.get("width") or 0) / 2
        boxes.append(
            [
                (b[0] - pad) * scale + offset[0],
                (b[1] - pad) * scale + offset[1],
                (b[2] + pad) * scale + offset[0],
                (b[3] + pad) * scale + offset[1],
            ]
        )
        ids.append(graphic["id"])
        kinds.append("axis_or_line" if line else "small_graphic_or_legend_symbol")

    def crossing(text_boxes):
        # Only text/graphic pairs contribute. Computing graphic/graphic pairs
        # first is quadratic in marker count and discards all that work.
        if not boxes:
            return set()
        graphics = np.asarray(boxes)
        pairs = set()
        for i, box in enumerate(text_boxes):
            overlap = np.minimum(box[2:], graphics[:, 2:]) - np.maximum(box[:2], graphics[:, :2])
            pairs.update((i, int(j)) for j in np.flatnonzero(np.all(overlap > 0.01, axis=1)))
        return pairs

    before, after = crossing(old_boxes), crossing(new_boxes)
    return [
        dict(text=scene["texts"][i]["id"], graphic=ids[j], kind=kinds[j]) for i, j in sorted(after - before)
    ]


def normalize_scene(source, scene, output, scale_config, typography, stroke, catalog, bounds=None):
    """Create a fresh transformed scene; never mutate or rescale a previous result."""
    root = etree.parse(str(source)).getroot()
    w, h = scene["page_size"]
    scale, offset, size = scale_config.geometry(bounds or (0, 0, w, h))
    audit, old_boxes, new_boxes, source_boxes = [], [], [], []
    for record in scene["texts"]:
        node = root.xpath("//*[@id=$id]", id=record["id"])[0]
        original = copy.deepcopy(node)
        glyphs = record["logical"]["glyphs"]
        faces = [g["font"] for g in record["geometry"]]
        body = [g["size"] for g in record["geometry"] if abs(g["baseline_shift"]) < 0.01]
        base = max(body or [g["size"] for g in record["geometry"]])
        role = typography.roles.get(record["id"], "unknown")
        attrs = record["original_svg_attributes"]
        source_anchor = record.get(
            "source_text_anchor", properties(etree.Element("text", attrib=attrs)).get("text-anchor", "start")
        )
        kind = typography.anchors.get(
            record["id"], {"middle": "center-baseline", "end": "right"}.get(source_anchor, "left")
        )
        confidence = (
            1.0
            if record["id"] in typography.anchors
            else (0.9 if source_anchor in ("middle", "end") else 0.25)
        )
        old_bbox, old_width, _ = local_layout(original, faces, catalog)
        tick = None
        if record["id"] not in typography.anchors and source_anchor in (None, "start"):
            kind, confidence, inferred_role = infer_axis_anchor(record, scene, old_bbox, old_width)
            if role == "unknown":
                role = inferred_role
        if record["id"] not in typography.anchors:
            tick = infer_tick_anchor(record, scene, old_bbox, old_width)
            if tick:
                kind, confidence, role = "tick-" + tick[0], 0.9, "tick_label"
        selected = True
        for key, value in typography.filters.items():
            actual = {
                "font": faces[0],
                "size": base,
                "text": record["logical"]["text"],
                "role": role,
                "weight": properties(node[0]).get("font-weight"),
                "color": properties(node[0]).get("fill"),
            }[key]
            selected &= (
                abs(float(value) - base) <= 0.01
                if key == "size"
                else color_key(value) == color_key(actual)
                if key == "color"
                else str(value) in str(actual)
            )
        target = base * scale
        if selected:
            target = {
                "proportional": base * scale,
                "preserve": base,
                "target": typography.target_font_size_pt,
                "relative": base * typography.font_scale,
                "mapping": mapped(typography.font_size_mapping, base, base * scale),
                "preset": typography.role_font_sizes.get(role, base * scale),
            }[typography.mode]
            if role == "tick_label":
                # Tick text has its own size contract.  The requested/body
                # preferred size applies first; body minimums do not silently
                # override it.  Reduction to the tick lower bound is a later,
                # explicitly authorized stage.
                preferred = typography.preferred_tick_font_size_pt
                if preferred is None and typography.min_font_size_pt is not None:
                    preferred = typography.min_font_size_pt
                if preferred is not None:
                    target = preferred
            else:
                # Clamp final physical body size, after geometry scaling.
                # Scripts retain ratios.
                if typography.min_font_size_pt is not None:
                    target = max(target, typography.min_font_size_pt)
                if typography.max_font_size_pt is not None:
                    target = min(target, typography.max_font_size_pt)
        ratio = target / base / scale
        new_faces = list(faces)
        for i, span in enumerate(node):
            p = properties(span)
            values = {
                k.replace("-", "_"): f"{number(p[k]) * ratio:.14g}px"
                for k in ("font-size", "baseline-shift", "letter-spacing")
                if k in p
            }
            if selected and (typography.font_family or typography.font_weight):
                font = catalog.fonts[faces[i]]
                family = typography.font_family or (
                    font["name"].getDebugName(16) or font["name"].getDebugName(1)
                )
                flags = font["head"].macStyle & 3
                if typography.font_weight:
                    flags = (flags & 2) | (typography.font_weight == "bold")
                candidates = [
                    ps
                    for ps, f in catalog.fonts.items()
                    if (f["name"].getDebugName(16) or f["name"].getDebugName(1)).casefold()
                    == family.casefold()
                    and f["head"].macStyle & 3 == flags
                ]
                if not candidates:
                    raise ValueError(f"Missing exact font face: {family}, style={flags}")
                new_faces[i] = candidates[0]
                values.update(
                    font_family=family,
                    font_weight="bold" if flags & 1 else "normal",
                    font_style="italic" if flags & 2 else "normal",
                )
            if selected and typography.text_color:
                values["fill"] = typography.text_color
            set_properties(span, **values)
        spacing_audit = dict(mode=typography.spacing_mode, changes=[], skipped=[])
        source_ids = [g["id"] for g in record["logical"]["glyphs"]]
        separate_components = any(
            isinstance(a, int) and isinstance(b, int) and b != a + 1
            for a, b in zip(source_ids, source_ids[1:])
        )
        if selected and typography.spacing_mode == "natural" and separate_components:
            spacing_audit["skipped"].append(
                dict(reason="Source gaps may reserve positions for independently recovered components")
            )
        elif selected and typography.spacing_mode == "natural":
            from .text.spacing import normalize_spacing

            spacing_audit = normalize_spacing(node, new_faces, catalog)
        new_bbox, new_width, local_origins, ink_boxes = local_layout(
            node, new_faces, catalog, include_boxes=True
        )
        old_anchor = anchor_local(kind, old_bbox, old_width)
        new_anchor = anchor_local(kind, new_bbox, new_width)
        if tick:
            old_anchor = tick_anchor(tick[0], original, faces, catalog, old_bbox, old_width)
            new_anchor = tick_anchor(tick[0], node, new_faces, catalog, new_bbox, new_width)
        local_offset = [a - b for a, b in zip(old_anchor, new_anchor)]
        origin = glyphs[0]["origin"]
        direction = glyphs[0]["direction"]
        new_origin = transform_point(local_offset, origin, direction)
        node.set(
            "transform",
            f"translate({new_origin[0] * PX:.15g},{new_origin[1] * PX:.15g}) rotate({-record['logical']['rotation']:.15g})",
        )
        anchor = transform_point(old_anchor, origin, direction)
        old_boxes.append(global_box(old_bbox, origin, direction, scale, offset))
        new_boxes.append(global_box(new_bbox, new_origin, direction, scale, offset))
        expected = [
            [v * scale + off for v, off in zip(transform_point(p, new_origin, direction), offset)]
            for p in local_origins
        ]
        source_bbox = [
            min(g["bbox"][0] for g in glyphs),
            min(g["bbox"][1] for g in glyphs),
            max(g["bbox"][2] for g in glyphs),
            max(g["bbox"][3] for g in glyphs),
        ]
        source_boxes.append([v * scale + offset[i % 2] for i, v in enumerate(source_bbox)])
        audit.append(
            dict(
                id=record["id"],
                text=record["logical"]["text"],
                role=role,
                anchor_kind=kind,
                anchor_confidence=confidence,
                anchor_pt=[v * scale + off for v, off in zip(anchor, offset)],
                tick_reference_bounds_pt=(
                    [v * scale + offset[i % 2] for i, v in enumerate(tick[1])] if tick else None
                ),
                original_body_size_pt=base,
                final_body_size_pt=target,
                bbox_pt=new_boxes[-1],
                glyph_ink_offsets_pt=[
                    [
                        v - expected[0][i % 2]
                        for i, v in enumerate(global_box(b, new_origin, direction, scale, offset))
                    ]
                    for b in ink_boxes
                ],
                ink_offsets_pt=[
                    [
                        v - expected[0][i % 2]
                        for i, v in enumerate(global_box(b, new_origin, direction, scale, offset))
                    ]
                    for b in ink_boxes
                    if b[2] > b[0] and b[3] > b[1]
                ],
                reference_bbox_pt=old_boxes[-1],
                source_bbox_pt=source_boxes[-1],
                fonts=new_faces,
                sizes_pt=[number(properties(s)["font-size"]) / PX * scale for s in node],
                expected_origins_pt=expected,
                original_scaled_origins_pt=[
                    [v * scale + off for v, off in zip(g["origin"], offset)] for g in glyphs
                ],
                spacing=spacing_audit,
                intentional_change=bool(spacing_audit["changes"])
                or not math.isclose(ratio, 1)
                or faces != new_faces
                or bool(typography.text_color),
                rich_runs=len({(g["font"], g["size"], g["baseline_shift"]) for g in record["geometry"]}),
            )
        )
    stroke_changes = []
    if stroke.mode != "proportional":
        # The geometry adapter records original physical widths, independent of SVG transforms.
        sources = {g["id"]: g.get("pdf_source", {}) for g in scene["graphics"]}
        for node in root.xpath('//*[local-name()="path"]'):
            p = properties(node)
            if p.get("stroke", "none") == "none":
                continue
            ident = node.get("id", "")
            info = sources.get(ident, sources.get(re.sub(r"-(fill|stroke)$", "", ident), {}))
            width = info.get("width")
            if width is None or width <= 0:
                raise ValueError(f"Cannot safely normalize stroke without physical width provenance: {ident}")
            target = {
                "preserve": width,
                "target": stroke.target_width_pt,
                "mapping": mapped(stroke.width_mapping, width, width * scale),
            }[stroke.mode]
            ratio = target / (width * scale)
            values = {"stroke_width": number(p.get("stroke-width", "1")) * ratio}
            for key in ("stroke-dasharray", "stroke-dashoffset"):
                if p.get(key, "none") != "none":
                    values[key.replace("-", "_")] = " ".join(
                        str(number(v) * ratio) for v in re.split(r"[ ,]+", p[key])
                    )
            set_properties(node, **values)
            stroke_changes.append(dict(id=ident, original_pt=width, final_pt=target))
    group = etree.Element(
        f"{{{SVG}}}g",
        id="figureclean-uniform-scale",
        transform=f"translate({offset[0] * PX:.15g},{offset[1] * PX:.15g}) scale({scale:.15g})",
    )
    for node in list(root):
        if etree.QName(node).localname not in {"defs", "metadata", "namedview"}:
            group.append(node)
    root.append(group)
    root.set("width", f"{size[0]:.15g}pt")
    root.set("height", f"{size[1]:.15g}pt")
    root.set("viewBox", f"0 0 {size[0] * PX:.15g} {size[1] * PX:.15g}")
    etree.ElementTree(root).write(str(output), encoding="utf-8", xml_declaration=True)
    old, new = overlap_pairs(old_boxes), overlap_pairs(new_boxes)
    # Scenario A for export acceptance is the source glyph footprint under the
    # target scaling, not the typography stage's own prediction.  Otherwise
    # full-font outlines can report an overlap as new even when the source
    # already had it.
    source_overlaps = overlap_pairs(source_boxes)
    return dict(
        scale=scale,
        offset_pt=offset,
        original_size_pt=[w, h],
        upstream=dict(
            project="Scientific Inkscape",
            commit="9abe53733c4de94bbabaea96b7fc1366ed147c8a",
            license="GPL-2.0-or-later",
            reused="Existing parser; ScalePlots global-transform and reference-point compensation adapted",
        ),
        final_size_pt=size,
        texts=audit,
        strokes=stroke_changes,
        layout=dict(
            mode="strict_anchor",
            bounds_source="full-font glyph outlines",
            original_text_overlaps=sorted(source_overlaps),
            new_text_graphic_intersections=graphic_overlap_warnings(
                scene, old_boxes, new_boxes, scale, offset
            ),
            new_text_overlaps=sorted(new - old),
            artboard_overflow=[
                t["id"]
                for t in audit
                if t["bbox_pt"][0] < 0
                or t["bbox_pt"][1] < 0
                or t["bbox_pt"][2] > size[0]
                or t["bbox_pt"][3] > size[1]
            ],
            limitations=[
                "Only straight-axis anchors are inferred conservatively; legend roles and panel boundaries require explicit metadata. Graphic intersection warnings are conservative bounding-box candidates."
            ],
        ),
        configs=dict(scale=asdict(scale_config), typography=asdict(typography), stroke=asdict(stroke)),
    )


def scale_ai(
    source,
    output,
    scale=None,
    typography=None,
    stroke=None,
    *,
    page=1,
    report=None,
    font_files=None,
    cleanup=None,
    layout=None,
):
    """Export one selected PDF page to native AI, without Adobe or PDF round-trips."""
    scale = scale if isinstance(scale, ScaleConfig) else ScaleConfig(**(scale or {}))
    typography = (
        typography if isinstance(typography, TypographyConfig) else TypographyConfig(**(typography or {}))
    )
    stroke = stroke if isinstance(stroke, StrokeConfig) else StrokeConfig(**(stroke or {}))
    source, output = Path(source).resolve(), Path(output).resolve()
    report = Path(report).resolve() if report else None
    if output.suffix.lower() != ".ai" or source == output or report in (source, output):
        raise ValueError("Use a distinct .ai output and report; inputs must not be overwritten")
    cleanup_options = dict(remove_backgrounds=True, remove_duplicates=True, release_text_clipping=True)
    if cleanup is not None:
        if (
            not isinstance(cleanup, dict)
            or set(cleanup) - set(cleanup_options)
            or any(type(v) is not bool for v in cleanup.values())
        ):
            raise ValueError(
                "Cleanup accepts boolean remove_backgrounds, remove_duplicates and release_text_clipping"
            )
        cleanup_options.update(cleanup)
    runtime = NativeRuntime(font_files, typography.font_family)
    with pymupdf.open(source) as doc:
        if type(page) is not int or not 1 <= page <= len(doc):
            raise ValueError("Page must be a valid one-based integer")
        with pymupdf.open() as single:
            single.insert_pdf(doc, from_page=page - 1, to_page=page - 1)
            single[0].remove_rotation()
            data = single.tobytes()
            bounds = tuple(single[0].rect)
            if scale.reference == "artwork":
                from .compose import trim_bounds

                bounds, warnings = trim_bounds(single[0], True)
                logger.info("Artwork bounds: %s; %s", bounds, warnings)
    with tempfile.TemporaryDirectory(prefix="scale-", dir=runtime.work) as folder:
        folder = Path(folder)
        geometry, scene = runtime.prepare(data, folder, cleanup_options)
        result = normalize_scene(
            geometry,
            scene,
            folder / "scaled.svg",
            scale,
            typography,
            stroke,
            FontCatalog(runtime.fonts),
            bounds,
        )
        if layout is not None:
            from .layout import optimize_scene

            try:
                optimize_scene(folder / "scaled.svg", scene, result, data, layout)
                result["optimization"]["scientific_inkscape_plot_detection"] = runtime.plot_area_evidence(
                    geometry, result["optimization"], folder
                )
            except ValueError as exc:
                result.setdefault("optimization", {})["status"] = "infeasible"
                result["optimization"]["reason"] = str(exc)
                if report:
                    report.parent.mkdir(parents=True, exist_ok=True)
                    report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
                logger.exception("Scientific layout failed before native serialization")
                raise
        result["cleanup"] = dict(
            options=cleanup_options,
            conversions=scene["conversions"],
            svg_path_elements={
                name: len(etree.parse(str(folder / name)).xpath('//*[local-name()="path"]'))
                for name in ("import.svg", "flat.svg", "geometry.svg", "scaled.svg")
            },
        )
        runtime.write(folder / "scaled.svg", folder / "result.ai")
        result["native"] = native_check(folder / "result.ai", len(scene["texts"]))
        result["native"]["cleanup"] = getattr(runtime, "last_cleanup", {})
        with pymupdf.open(folder / "result.ai") as doc:
            validate_export(doc[0], result, FontCatalog(runtime.fonts))
            if layout is not None:
                from .layout import validate_optimized_export

                validate_optimized_export(doc[0], result)
            actual = [doc[0].rect.width, doc[0].rect.height]
            error = max(abs(a - b) / PT_PER_MM for a, b in zip(actual, result["final_size_pt"]))
            if error > 0.01:
                raise ValueError(f"Artboard dimension error: {error} mm")
            result["actual_size_mm"] = [v / PT_PER_MM for v in actual]
            result["artboard_error_mm"] = error
            result["pdf_preview_text_spans"] = [
                dict(font=s["font"], size=s["size"], text="".join(chr(c[0]) for c in s["chars"]))
                for s in doc[0].get_texttrace()
            ]
        result.update(
            source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            adobe_runtime_required=False,
            limitations=[
                "Native records checked statically; Illustrator reopening is a separate development check."
            ],
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as temp:
            temp.write((folder / "result.ai").read_bytes())
        Path(temp.name).replace(output)
    if report:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def validate_export(page, result, catalog):
    """Match actual PDF-compatible glyphs to expected native scene glyphs."""
    from collections import defaultdict
    from scipy.optimize import linear_sum_assignment

    expected, actual = defaultdict(list), defaultdict(list)
    for ti, t in enumerate(result["texts"]):
        for i, (char, pos, font, size) in enumerate(
            zip(t["text"], t["expected_origins_pt"], t["fonts"], t["sizes_pt"])
        ):
            expected[char].append(
                dict(
                    text=ti,
                    index=i,
                    pos=pos,
                    font=font,
                    size=size,
                    source_pos=t["original_scaled_origins_pt"][i],
                )
            )
    for span in page.get_texttrace():
        for char in span["chars"]:
            actual[chr(char[0])].append(
                dict(pos=char[2], font=span["font"], size=span["size"], direction=span["dir"], gid=char[1])
            )
    if {k: len(v) for k, v in expected.items()} != {k: len(v) for k, v in actual.items()}:
        raise ValueError("Exported character inventory differs from the normalized scene")
    errors, substitutions, size_errors, boxes = [], [], [], defaultdict(list)
    source_errors = []
    for char, records in expected.items():
        observed = actual[char]
        distances = np.linalg.norm(
            np.array([r["pos"] for r in records])[:, None] - np.array([r["pos"] for r in observed])[None, :],
            axis=2,
        )
        rows, cols = linear_sum_assignment(distances)
        for i, j in zip(rows, cols):
            e, a = records[i], observed[j]
            errors.append(
                dict(
                    id=result["texts"][e["text"]]["id"],
                    index=e["index"],
                    character=char,
                    displacement_pt=float(distances[i, j]),
                )
            )
            size_errors.append(abs(e["size"] - a["size"]))
            if not result["texts"][e["text"]]["intentional_change"]:
                source_errors.append(float(np.linalg.norm(np.array(e["source_pos"]) - a["pos"])))
            if e["font"] != re.sub(r"^[A-Z]{6}\+", "", a["font"]):
                substitutions.append(dict(expected=e["font"], actual=a["font"], character=char))
            box, _ = glyph_bounds(catalog.fonts[e["font"]], char, a["size"])
            boxes[e["text"]].append(global_box(box, a["pos"], a["direction"], 1, (0, 0)))
    if substitutions:
        raise ValueError(f"Unexpected export font substitution: {substitutions[:3]}")
    if max(size_errors, default=0) > 0.01:
        raise ValueError("Exported font sizes differ from the normalized scene")
    actual_boxes = [union(boxes[i]) for i in range(len(result["texts"]))]
    for t, box in zip(result["texts"], actual_boxes):
        t["actual_bbox_pt"] = box
    source_boxes = [t.get("source_bbox_pt") for t in result["texts"]]
    if all(source_boxes):
        original_pairs = overlap_pairs(source_boxes)
    else:
        original_pairs = set(map(tuple, result["layout"]["original_text_overlaps"]))
    result["layout"]["new_text_overlaps"] = sorted(overlap_pairs(actual_boxes) - original_pairs)
    result["layout"]["bounds_source"] = (
        "exported glyph origins and full-font outlines (kerning/ligatures disabled)"
    )
    result["layout"]["artboard_overflow"] = [
        t["id"] for t in result["texts"] if not page.rect.contains(pymupdf.Rect(t["actual_bbox_pt"]))
    ]
    maximum = max((e["displacement_pt"] for e in errors), default=0)
    result["glyph_validation"] = dict(
        characters=len(errors),
        unchanged_text_source_maximum_displacement_pt=max(source_errors, default=None),
        maximum_displacement_pt=maximum,
        target_pt=0.05,
        passed=maximum <= 0.05,
        font_substitutions=0,
        maximum_font_size_error_pt=max(size_errors, default=0),
        outliers=[e for e in errors if e["displacement_pt"] > 0.05],
    )
