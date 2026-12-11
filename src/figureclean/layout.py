"""Conservative scientific grid layout using Kiwi linear constraints.

Margin allocation follows Matplotlib constrained-layout's decoration/inner-box
separation. Plot cues reuse Scientific Inkscape's rectangle/axis approach,
with independent PDF clip, tick and image evidence before accepting panels.
"""

from dataclasses import dataclass, asdict, field, replace
import copy
import math
from pathlib import Path
import re
import time

from fontTools.pens.boundsPen import BoundsPen
from fontTools.svgLib.path import parse_path
import kiwisolver as kiwi
from .layout_solver import Solver as LinearSolver
from lxml import etree
import pymupdf
from shapely.geometry import box as shapely_box, Polygon
from shapely.strtree import STRtree

from .backends.proof_geometry import PX, properties, set_properties
from .parsers.graphics_state import multiply, point


class LayoutInfeasible(ValueError):
    """The current model cannot resolve a layout; not proof of infeasibility."""

    quality_status = "FAILED"

    def __init__(self, message, *, issues=None):
        super().__init__(message)
        self.issues = issues or []


@dataclass
class LayoutConfig:
    mode: str = "fixed_width"
    min_width_pt: float | None = None
    max_width_pt: float | None = None
    min_height_pt: float | None = None
    max_height_pt: float | None = None
    min_text_gap_pt: float | None = None
    automatic_text_gap: bool | None = None
    wrap_long_titles: bool = True
    auto_reduce_tick_fonts: bool = True
    allow_overlap_warnings: bool = True
    unrecognized_layout: str = "error"
    allow_size_expansion: bool = True
    min_panel_gap_mm: float = 2
    outer_margin_pt: float = 2
    min_data_size_pt: float = 24
    min_area_retention: float = 0.35
    preserve_data_aspect_ratio: str = "auto"
    panels: list = field(default_factory=list)
    roles: dict = field(default_factory=dict)
    allow_tick_rotation: bool = False
    allow_tick_removal: bool = False
    allow_font_reduction: bool = False
    annotations: dict | None = None

    def __post_init__(self):
        if self.unrecognized_layout not in ("error", "preserve"):
            raise ValueError("unrecognized_layout must be error or preserve")
        if self.automatic_text_gap is None:
            self.automatic_text_gap = self.min_text_gap_pt is None
        if self.min_text_gap_pt is None:
            self.min_text_gap_pt = 1.5
        if self.annotations is not None:
            from .annotations import AnnotationConfig

            AnnotationConfig(**self.annotations)
        if self.mode not in {
            "fixed",
            "adaptive",
            "flexible_height",
            "strict_size",
            "fixed_width",
            "fixed_height",
            "flexible_size",
            "fit_content",
        }:
            raise ValueError("Unknown layout size mode")
        for axis in ("width", "height"):
            lo, hi = getattr(self, f"min_{axis}_pt"), getattr(self, f"max_{axis}_pt")
            for value in (lo, hi):
                if value is not None and (isinstance(value, bool) or not math.isfinite(value) or value <= 0):
                    raise ValueError("Size bounds must be finite and positive")
            if lo is not None and hi is not None and lo > hi:
                raise ValueError("Minimum size exceeds maximum size")
            if self.mode == "flexible_size" and (lo is None or hi is None):
                raise ValueError("Flexible size requires explicit bounds on both dimensions")
        for name in ("min_text_gap_pt", "min_panel_gap_mm", "outer_margin_pt", "min_data_size_pt"):
            v = getattr(self, name)
            if isinstance(v, bool) or not math.isfinite(v) or v < 0:
                raise ValueError(f"{name} must be finite and nonnegative")
        if self.min_data_size_pt <= 0 or not 0 < self.min_area_retention <= 1:
            raise ValueError("Minimum data size and area retention must be positive")
        if self.preserve_data_aspect_ratio not in {"auto", "always"}:
            raise ValueError("This optimizer preserves data aspect ratios")
        if self.allow_tick_rotation or self.allow_tick_removal or self.allow_font_reduction:
            raise ValueError(
                "Tick rotation/removal and font reduction are not implemented; no silent relaxation"
            )
        for p in self.panels:
            if len(p) != 4 or not all(math.isfinite(v) for v in p) or p[2] <= p[0] or p[3] <= p[1]:
                raise ValueError("Manual panels must be [x0,y0,x1,y1] in original PDF points")


def transform_matrix(value):
    """Read the adapter's SVG affine transforms, failing on unsupported syntax."""
    matrix = (1, 0, 0, 1, 0, 0)
    for match in re.finditer(r"([a-zA-Z]+)\s*\(([^)]+)\)", value or ""):
        name, values = match.groups()
        v = [float(n) for n in re.split(r"[ ,]+", values.strip())]
        if name == "matrix" and len(v) == 6:
            m = tuple(v)
        elif name == "scale" and len(v) in (1, 2):
            m = (v[0], 0, 0, v[-1], 0, 0)
        elif name == "translate" and len(v) in (1, 2):
            m = (1, 0, 0, 1, v[0], v[1] if len(v) == 2 else 0)
        elif name == "rotate" and len(v) == 1:
            c, s = math.cos(math.radians(v[0])), math.sin(math.radians(v[0]))
            m = (c, s, -s, c, 0, 0)
        else:
            raise LayoutInfeasible(f"Unsupported object transform: {value}")
        matrix = multiply(matrix, m)
    if re.sub(r"([a-zA-Z]+)\s*\(([^)]+)\)", "", value or "").strip():
        raise LayoutInfeasible(f"Unsupported transform syntax: {value}")
    return matrix


def svg_bounds(node):
    """Get original physical bounds of a normalized path/image or paint group."""
    tag = etree.QName(node).localname
    if tag == "path":
        pen = BoundsPen(None)
        parse_path(node.get("d", ""), pen)
        b = pen.bounds
    elif tag == "image":
        x, y, w, h = [float(node.get(k, 0)) for k in ("x", "y", "width", "height")]
        b = (x, y, x + w, y + h)
    elif tag == "g":
        children = [svg_bounds(child) for child in node if isinstance(child.tag, str)]
        children = [bounds for bounds in children if bounds is not None]
        b = (
            tuple(
                (min(bounds[i] for bounds in children) if i < 2 else max(bounds[i] for bounds in children))
                * PX
                for i in range(4)
            )
            if children
            else None
        )
    else:
        raise LayoutInfeasible(f"Unknown graphic {node.get('id')}: {tag}; retain original layout")
    if b is None:
        return None
    m = transform_matrix(node.get("transform"))
    points = [point(m, x, y) for x in (b[0], b[2]) for y in (b[1], b[3])]
    return [
        min(p[0] for p in points) / PX,
        min(p[1] for p in points) / PX,
        max(p[0] for p in points) / PX,
        max(p[1] for p in points) / PX,
    ]


def visible_svg_bounds(node, ids):
    """Conservatively bound visible paint without removing or rewriting clipping."""
    if etree.QName(node).localname == "g":
        children = [visible_svg_bounds(child, ids) for child in node if isinstance(child.tag, str)]
        children = [b for b in children if b is not None]
        matrix = transform_matrix(node.get("transform"))
        points = [point(matrix, x * PX, y * PX) for b in children for x in (b[0], b[2]) for y in (b[1], b[3])]
        bounds = (
            [
                min(p[0] for p in points) / PX,
                min(p[1] for p in points) / PX,
                max(p[0] for p in points) / PX,
                max(p[1] for p in points) / PX,
            ]
            if points
            else None
        )
    else:
        bounds = svg_bounds(node)
    reference = properties(node).get("clip-path", node.get("clip-path", ""))
    match = re.fullmatch(r"url\(#([^)]*)\)", reference)
    if bounds is None or not match:
        return bounds
    clip = ids.get(match.group(1))
    if clip is None or clip.get("clipPathUnits", "userSpaceOnUse") != "userSpaceOnUse":
        return bounds
    matrix = multiply(transform_matrix(node.get("transform")), transform_matrix(clip.get("transform")))
    points = []
    for child in clip:
        if not isinstance(child.tag, str) or etree.QName(child).localname not in ("path", "image"):
            return bounds
        b = svg_bounds(child)
        if b:
            points.extend(point(matrix, x * PX, y * PX) for x in (b[0], b[2]) for y in (b[1], b[3]))
    if not points:
        return bounds
    clipped = [
        min(p[0] for p in points) / PX,
        min(p[1] for p in points) / PX,
        max(p[0] for p in points) / PX,
        max(p[1] for p in points) / PX,
    ]
    intersection = [
        max(bounds[0], clipped[0]),
        max(bounds[1], clipped[1]),
        min(bounds[2], clipped[2]),
        min(bounds[3], clipped[3]),
    ]
    # A stroked horizontal/vertical path has zero-area centerline bounds but
    # still paints visible ink. Rect.is_empty would discard its valid clip.
    # If the centerline misses the clip entirely, keep the object and its
    # unchanged clip together in the clip's cell. The clip bounds conservatively
    # contain any stroke fringe; off-clip geometry must not dictate ownership.
    return (
        intersection if intersection[0] <= intersection[2] and intersection[1] <= intersection[3] else clipped
    )


def tick_candidates(drawings, b, *, right=False):
    xticks, yticks = [], []
    w, h = b[2] - b[0], b[3] - b[1]
    for d in drawings:
        if d.get("color") is None:
            continue
        for item in d.get("items", []):
            if item[0] != "l":
                continue
            a, c = item[1:]
            dx, dy = abs(a.x - c.x), abs(a.y - c.y)
            if (
                dx < 0.02
                and 0.1 < dy < min(12, h * 0.1)
                and b[0] - 0.1 <= a.x <= b[2] + 0.1
                and min(abs(a.y - b[3]), abs(c.y - b[3])) < 0.08
            ):
                xticks.append(dict(position=a.x, length=dy))
            if (
                dy < 0.02
                and 0.1 < dx < min(12, w * 0.1)
                and b[1] - 0.1 <= a.y <= b[3] + 0.1
                and min(abs(a.x - b[2 if right else 0]), abs(c.x - b[2 if right else 0])) < 0.08
            ):
                yticks.append(dict(position=a.y, length=dx))

    def unique(ts):
        return list({round(t["position"], 3): t for t in ts}.values())

    return unique(xticks), unique(yticks)


def bar_series_evidence(drawings, bounds, horizontal):
    """Corroborate a one-axis frame with non-overlapping, baseline-aligned bars."""
    axis = 0 if horizontal else 1
    cross = 1 - axis
    bars = []
    frame = pymupdf.Rect(bounds) + (-0.1, -0.1, 0.1, 0.1)
    for drawing in drawings:
        if drawing.get("fill") in (None, (1, 1, 1)) or len(drawing.get("items", [])) != 1:
            continue
        item = drawing["items"][0]
        if item[0] != "re" or not frame.contains(item[1]):
            continue
        b = list(item[1])
        thickness = b[cross + 2] - b[cross]
        if thickness <= 0 or thickness > (bounds[cross + 2] - bounds[cross]) / 3:
            continue
        # Horizontal bars start at the left axis; vertical bars end at the bottom.
        edge = axis if horizontal else axis + 2
        if abs(b[edge] - bounds[edge]) <= 0.15 and b[axis + 2] - b[axis] > 1:
            bars.append(b)
    bars.sort(key=lambda b: b[cross])
    return len(bars) >= 3 and all(a[cross + 2] <= b[cross] + 0.01 for a, b in zip(bars, bars[1:]))


def detect_panels(pdf_bytes, config):
    """Accept rectangular frames/clips only with tick or image corroboration."""
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        page = doc[0]
        drawings = page.get_drawings()
        candidates = [(list(b), ["manual"], 1.0) for b in config.panels]
        if not candidates:
            boxes = []
            partial_axes = []
            for d in drawings:
                if d.get("color") in (None, (1, 1, 1)):
                    continue
                for item in d.get("items", []):
                    if item[0] == "re":
                        boxes.append((list(item[1]), "framed_rectangle"))
            for d in page.get_drawings(extended=True):
                if d.get("type") == "clip" and d.get("scissor"):
                    boxes.append((list(d["scissor"]), "clip_rectangle"))
            images = page.get_image_info()
            for b, evidence in boxes:
                w, h = b[2] - b[0], b[3] - b[1]
                if min(w, h) < 16 or w * h > 0.96 * page.rect.width * page.rect.height:
                    continue
                xt, yt = tick_candidates(drawings, b)
                image = any(max(abs(x - y) for x, y in zip(b, im["bbox"])) < 1.2 for im in images)
                if len(xt) >= 2 and len(yt) >= 2:
                    candidates.append((b, [evidence, "x_tick_sequence", "y_tick_sequence"], 0.95))
                elif image:
                    candidates.append((b, [evidence, "aligned_image"], 0.8))
                elif len(xt) >= 2 and bar_series_evidence(drawings, b, horizontal=True):
                    candidates.append((b, [evidence, "x_tick_sequence", "horizontal_bar_series"], 0.9))
                elif len(yt) >= 2 and bar_series_evidence(drawings, b, horizontal=False):
                    candidates.append((b, [evidence, "y_tick_sequence", "vertical_bar_series"], 0.9))
                elif len(xt) >= 2 or len(yt) >= 2:
                    partial_axes.append((b, evidence, len(xt) >= 2))
            # Facets commonly draw tick labels on only the outer shared axis.
            # Require the missing axis to align with a corroborated sibling.
            for b, evidence, has_x in partial_axes:
                axis = 1 if has_x else 0
                siblings = [
                    a for a, cues, _ in candidates if "x_tick_sequence" in cues and "y_tick_sequence" in cues
                ]
                if any(max(abs(b[i] - a[i]) for i in (axis, axis + 2)) < 0.1 for a in siblings):
                    candidates.append(
                        (
                            b,
                            [
                                evidence,
                                "shared_axis_sibling",
                                "x_tick_sequence" if has_x else "y_tick_sequence",
                            ],
                            0.9,
                        )
                    )
            # Pairwise matrices include framed correlation and density cells
            # without ticks. Accept only rectangles at established row/column
            # intersections with the same physical cell dimensions.
            established = [a for a, _, _ in candidates]
            for b, evidence in boxes:
                if evidence != "framed_rectangle" or min(b[2] - b[0], b[3] - b[1]) < 16:
                    continue
                matching = [
                    a
                    for a in established
                    if max(abs((b[i + 2] - b[i]) - (a[i + 2] - a[i])) for i in (0, 1)) < 0.1
                ]
                if matching and all(
                    any(abs((a[axis] + a[axis + 2]) - (b[axis] + b[axis + 2])) < 0.2 for a in matching)
                    for axis in (0, 1)
                ):
                    candidates.append((b, [evidence, "matrix_cell_alignment"], 0.9))
        accepted = []
        for b, evidence, confidence in candidates:
            if any(max(abs(x - y) for x, y in zip(b, p["original_data_bounds"])) < 1.5 for p in accepted):
                continue
            xt, yt = tick_candidates(drawings, b)
            _, ryt = tick_candidates(drawings, b, right=True)
            accepted.append(
                dict(
                    id=f"panel-{len(accepted) + 1}",
                    original_data_bounds=b,
                    evidence=evidence,
                    confidence=confidence,
                    x_ticks=sorted(xt, key=lambda t: t["position"]),
                    y_ticks=sorted(yt, key=lambda t: t["position"]),
                    right_y_ticks=sorted(ryt, key=lambda t: t["position"]),
                )
            )
        if not accepted:
            raise LayoutInfeasible(
                "No sufficiently supported data-region rectangles. Supply LayoutConfig.panels in original PDF points."
            )
        for i, p in enumerate(accepted):
            for q in accepted[i + 1 :]:
                if (
                    pymupdf.Rect(p["original_data_bounds"]) & pymupdf.Rect(q["original_data_bounds"])
                ).get_area() > 0.01:
                    raise LayoutInfeasible(
                        "Nested/overlapping panels are ambiguous; supply nonoverlapping manual panel bounds"
                    )
        # Preserve grid membership; irregular grids are refused instead of packed.
        xcenters, ycenters = [], []
        for p in sorted(accepted, key=lambda p: (p["original_data_bounds"][1], p["original_data_bounds"][0])):
            b = p["original_data_bounds"]
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            for values, v, key, tolerance in [
                (xcenters, cx, "column", (b[2] - b[0]) * 0.15),
                (ycenters, cy, "row", (b[3] - b[1]) * 0.15),
            ]:
                near = next((i for i, x in enumerate(values) if abs(x - v) < tolerance), None)
                if near is None:
                    near = len(values)
                    values.append(v)
                p[key] = near
        xs = sorted(xcenters)
        ys = sorted(ycenters)

        def boundaries(centers, extent):
            # Repeated cells can have asymmetric decorations around their data region.
            if len(centers) == 1:
                return [0.0, extent]
            intervals = [b - a for a, b in zip(centers, centers[1:])]
            step = sum(intervals) / len(intervals)
            extra = extent - step * len(centers)
            regular = max(intervals) - min(intervals) < max(0.1, step * 0.001)
            if regular and -0.1 <= extra <= step:
                # Equal repeated cells may have additional outer page padding.
                # Centering the cell grid avoids assigning the next y title to
                # the preceding panel when data centers are asymmetric in cells.
                return [0.0] + [max(0, extra) / 2 + i * step for i in range(1, len(centers))] + [extent]
            return [0.0] + [(a + b) / 2 for a, b in zip(centers, centers[1:])] + [extent]

        xb = boundaries(xs, page.rect.width)
        yb = boundaries(ys, page.rect.height)
        source_blocks = (
            page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)["blocks"]
            if len(xs) > 1
            else []
        )
        # Inferred decoration cells must never cut through a detected data frame.
        for cuts, centers, axis in ((xb, xs, 0), (yb, ys, 1)):
            for i in range(1, len(cuts) - 1):
                left = [
                    p["original_data_bounds"][axis + 2]
                    for p in accepted
                    if centers.index(
                        (xcenters if axis == 0 else ycenters)[p["column" if axis == 0 else "row"]]
                    )
                    < i
                ]
                right = [
                    p["original_data_bounds"][axis]
                    for p in accepted
                    if centers.index(
                        (xcenters if axis == 0 else ycenters)[p["column" if axis == 0 else "row"]]
                    )
                    >= i
                ]
                low, high = max(left), min(right)
                if low > high:
                    raise LayoutInfeasible("Detected data frames overlap across grid cells")
                cuts[i] = min(max(cuts[i], low), high)
                if axis == 0:
                    # A right-side legend must not shift regular-grid cuts
                    # through the next panel's left-axis title. Use source
                    # direction and ink bounds as stronger evidence than page
                    # padding; the data frames themselves remain untouched.
                    titles = []
                    for block in source_blocks:
                        for line in block.get("lines", []):
                            box = line["bbox"]
                            if abs(line.get("dir", (1, 0))[1]) > 0.9 and low < box[0] < box[2] < high:
                                titles.append(box[0])
                    if titles:
                        cuts[i] = max(low, min(cuts[i], min(titles) - 1))
        for p in accepted:
            p["column"] = xs.index(xcenters[p["column"]])
            p["row"] = ys.index(ycenters[p["row"]])
            xi, yi = p["column"], p["row"]
            p["original_panel_bounds"] = [
                xb[xi],
                yb[yi],
                xb[xi + 1],
                yb[yi + 1],
            ]
            p["original_grid_bounds"] = list(p["original_panel_bounds"])
        # Repeated opaque panel backdrops provide stronger ownership evidence
        # than midpoint cuts through asymmetric axis decorations. Use them only
        # when every frame has a unique, nonoverlapping enclosing rectangle.
        backdrops = []
        for drawing in drawings:
            if drawing.get("fill") != (1, 1, 1) or drawing.get("fill_opacity", 1) != 1:
                continue
            for item in drawing.get("items", []):
                if item[0] != "re":
                    continue
                rect = item[1]
                enclosed = [p for p in accepted if rect.contains(pymupdf.Rect(p["original_data_bounds"]))]
                if len(enclosed) == 1 and (page.rect + (-0.01, -0.01, 0.01, 0.01)).contains(rect):
                    data = enclosed[0]["original_data_bounds"]
                    if min(data[0] - rect.x0, data[1] - rect.y0, rect.x1 - data[2], rect.y1 - data[3]) >= 2:
                        backdrops.append((enclosed[0]["id"], rect))
        enclosing = {}
        for ident, rect in backdrops:
            if ident not in enclosing or rect.get_area() > enclosing[ident].get_area():
                enclosing[ident] = rect
        regions = list(enclosing.values())
        if len(enclosing) == len(accepted) and all(
            (a & b).get_area() <= 0.01 for i, a in enumerate(regions) for b in regions[i + 1 :]
        ):
            for p in accepted:
                p["original_panel_bounds"] = list(enclosing[p["id"]])
                p["evidence"].append("nonoverlapping_panel_backdrop")
        if len({(p["row"], p["column"]) for p in accepted}) != len(accepted):
            raise LayoutInfeasible("Multiple data frames occupy the same grid cell")
        # Repeated colored symbols beyond every data frame corroborate a
        # separate legend strip. Text alone is insufficient: it may be ticks.
        edge = max(p["original_data_bounds"][2] for p in accepted)
        symbols = [
            d
            for d in drawings
            if d.get("fill") not in (None, (1, 1, 1))
            and d["rect"].x0 > edge + max(3, d["rect"].width / 4)
            and 0.5 <= d["rect"].width <= 24
            and 0.5 <= d["rect"].height <= 24
        ]
        for symbol in symbols:
            x = (symbol["rect"].x0 + symbol["rect"].x1) / 2
            aligned = [d for d in symbols if abs((d["rect"].x0 + d["rect"].x1) / 2 - x) < 0.5]
            if (
                len({round(d["rect"].y0, 1) for d in aligned}) >= 3
                and len({tuple(d["fill"]) for d in aligned}) > 1
            ):
                symbol_left = min(d["rect"].x0 for d in aligned)
                # Legend padding must remain in the gap, never inside the data
                # frame: otherwise its rightmost tick follows the legend transform.
                boundary = max(symbol_left - 8, (edge + symbol_left) / 2)
                for p in accepted:
                    p["shared_right_boundary"] = boundary
                    p["evidence"].append("external_colored_legend_symbols")
                break
        # Sparse grids retain their vacant cells. Missing cells are common in
        # pairwise plots and do not imply an ambiguous panel arrangement.
        return sorted(accepted, key=lambda p: (p["row"], p["column"]))


def owner(bounds, panels):
    center = pymupdf.Point((bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2)
    matches = [p for p in panels if pymupdf.Rect(p["original_panel_bounds"]).contains(center)]
    if not matches:
        # A white backdrop may cover only the data/axis area, excluding facet
        # headers. Keep the independently inferred grid cell for those objects.
        matches = [
            p
            for p in panels
            if p.get("original_grid_bounds") and pymupdf.Rect(p["original_grid_bounds"]).contains(center)
        ]
    if len(matches) != 1:
        raise LayoutInfeasible("An object cannot be assigned uniquely to a panel")
    return matches[0]


def axis_title_owner(bounds, rotation, panels):
    """Attach vertical titles to evidenced axes, not inferred cell midpoints."""
    if not 45 < abs(rotation) < 135:
        return None
    cx, cy = (bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2
    if any(pymupdf.Rect(p["original_data_bounds"]).contains(pymupdf.Point(cx, cy)) for p in panels):
        return None
    candidates = []
    for panel in panels:
        d = panel["original_data_bounds"]
        if not d[1] <= cy <= d[3]:
            continue
        if cx < d[0] and panel.get("y_ticks"):
            candidates.append((d[0] - cx, panel))
        elif cx > d[2] and panel.get("right_y_ticks"):
            candidates.append((cx - d[2], panel))
    candidates = [
        item
        for item in candidates
        if item[0] <= 0.3 * (item[1]["original_data_bounds"][2] - item[1]["original_data_bounds"][0])
    ]
    candidates.sort(key=lambda item: item[0])
    # Keep ambiguous ownership with the existing cell model. This rule never
    # guesses an annotation's relationship to individual data points.
    if candidates and (len(candidates) == 1 or candidates[0][0] < 0.8 * candidates[1][0]):
        return candidates[0][1]
    return None


def shared_right_decoration(bounds, panels):
    """Identify the parent-level strip outside explicit panel backdrops."""
    boundary = panels[0].get("shared_right_boundary")
    if boundary is not None and bounds[0] >= boundary:
        return True
    return (
        all("nonoverlapping_panel_backdrop" in p["evidence"] for p in panels)
        and bounds[0] >= max(p["original_panel_bounds"][2] for p in panels) - 0.01
    )


def shared_decoration_region(bounds, panels, text=None):
    """Keep multi-column headings outside individual panel ownership."""
    if shared_right_decoration(bounds, panels):
        return "right"
    top = min(p["original_data_bounds"][1] for p in panels)
    columns = {
        p["column"]
        for p in panels
        if min(bounds[2], p["original_data_bounds"][2]) - max(bounds[0], p["original_data_bounds"][0]) > 0.1
    }
    if bounds[3] < top and len(columns) > 1:
        return "top"
    bottom = max(p["original_data_bounds"][3] for p in panels)
    substantial_columns = {
        p["column"]
        for p in panels
        if min(bounds[2], p["original_data_bounds"][2]) - max(bounds[0], p["original_data_bounds"][0])
        > 0.15 * (p["original_data_bounds"][2] - p["original_data_bounds"][0])
    }
    # A common axis title can straddle the gap between adjacent facets.
    # Require substantial overlap so boundary tick labels remain attached.
    center = (bounds[0] + bounds[2]) / 2
    centered_between_facets = (
        text is not None
        and not re.fullmatch(r"[0-9.,+−–eE×^% -]+", text.strip())
        and len(columns) > 1
        and not any(p["original_data_bounds"][0] <= center <= p["original_data_bounds"][2] for p in panels)
    )
    if bounds[1] > bottom and (len(substantial_columns) > 1 or centered_between_facets):
        return "bottom"
    return None


def collision_records(texts, key="bbox_pt"):
    """Spatial-index collisions between complete logical text objects."""
    shapes = [
        Polygon(t["polygon_pt"]) if key == "bbox_pt" and t.get("polygon_pt") else shapely_box(*t[key])
        for t in texts
    ]
    tree = STRtree(shapes)
    records = []
    for i, shape in enumerate(shapes):
        for j in tree.query(shape, predicate="intersects"):
            j = int(j)
            if j <= i:
                continue
            intersection = shape.intersection(shapes[j])
            if intersection.area > 0.01:
                records.append(
                    dict(
                        first=texts[i]["id"],
                        second=texts[j]["id"],
                        type="text_text",
                        bounds=list(intersection.bounds),
                        overlap_area_pt2=intersection.area,
                    )
                )
    return records


def build_graph(scene, result, panels, config):
    records = {t["id"]: t for t in scene["texts"]}
    graph = []
    for t in result["texts"]:
        source = records[t["id"]]["logical"]
        gs = source["glyphs"]
        b = [
            min(g["bbox"][0] for g in gs),
            min(g["bbox"][1] for g in gs),
            max(g["bbox"][2] for g in gs),
            max(g["bbox"][3] for g in gs),
        ]
        shared = shared_decoration_region(b, panels, text=t["text"])
        p = (
            dict(id=None, original_data_bounds=b)
            if shared
            else (axis_title_owner(b, source["rotation"], panels) or owner(b, panels))
        )
        d = p["original_data_bounds"]
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        rotation = source["rotation"]
        role = "Annotation"
        axis = None
        tick = None
        numeric = bool(re.fullmatch(r"[0-9.,+−–eE×^% -]+", t["text"].strip()))
        if shared:
            role = "SharedDecoration"
        elif abs(rotation) > 45 and cx < d[0]:
            role = "YAxisTitle"
            axis = "y"
        elif abs(rotation) > 45 and cx > d[2] and p["right_y_ticks"]:
            role = "RightYAxisTitle"
            axis = "y"
        elif numeric and cx > d[2] and d[1] - 5 <= cy <= d[3] + 5 and p["right_y_ticks"]:
            role = "RightYTickLabel"
            axis = "y"
            tick = min(p["right_y_ticks"], key=lambda tick: abs(tick["position"] - cy))
        elif numeric and cx < d[0] and d[1] - 5 <= cy <= d[3] + 5 and p["y_ticks"]:
            role = "YTickLabel"
            axis = "y"
            tick = min(p["y_ticks"], key=lambda tick: abs(tick["position"] - cy))
        elif numeric and cy > d[3] and d[0] - 5 <= cx <= d[2] + 5 and p["x_ticks"]:
            role = "XTickLabel"
            axis = "x"
            tick = min(p["x_ticks"], key=lambda tick: abs(tick["position"] - cx))
        elif b[0] < d[0] and b[2] <= d[0] + 1 and d[1] <= cy <= d[3]:
            # Categorical row labels and heatmap labels need no physical tick.
            # Keep their original normalized axis attachment, never snap to a
            # nearby numerical tick merely because it exists.
            role, axis = "YTickLabel", "y"
            tick = dict(position=cy, length=0, evidence="original_categorical_label_center")
        elif b[0] >= d[2] - 1 and d[1] <= cy <= d[3]:
            role, axis = "RightYTickLabel", "y"
            tick = dict(position=cy, length=0, evidence="original_categorical_label_center")
        elif b[1] >= d[3] and d[0] <= cx <= d[2] and b[1] - d[3] <= max(g.get("font_size", 8) for g in gs):
            role, axis = "XTickLabel", "x"
            tick = dict(position=cx, length=0, evidence="original_categorical_label_center")
        elif cy > d[3] and d[0] <= cx <= d[2]:
            role = "XAxisTitle"
            axis = "x"
        elif cy < d[1]:
            role = "TopDecoration"
        elif not pymupdf.Rect(d).intersects(pymupdf.Rect(b)):
            raise LayoutInfeasible(
                f"Unclassified external text {t['id']}: provide a supported role or panel bounds"
            )
        role = config.roles.get(t["id"], role)
        if role not in {
            "Annotation",
            "TopDecoration",
            "XTickLabel",
            "YTickLabel",
            "XAxisTitle",
            "YAxisTitle",
            "RightYTickLabel",
            "RightYAxisTitle",
            "SharedDecoration",
        }:
            raise LayoutInfeasible(f"Role {role} is not yet safely rearranged")
        if "TickLabel" in role and tick is None:
            raise LayoutInfeasible(f"No tick association for {t['id']}")
        graph.append(
            dict(
                id=t["id"],
                panel=p["id"],
                shared_region=shared,
                role=role,
                original_bbox=b,
                original_origin=gs[0]["origin"],
                original_rotation=rotation,
                final_bbox=t["bbox_pt"],
                final_sizes=t["sizes_pt"],
                anchor=t["anchor_pt"],
                alignment=t["anchor_kind"],
                axis=axis,
                tick=tick,
                data_point=None,
                confidence=0.9 if tick else 0.75,
                allowed_movement="y" if role == "XTickLabel" else "x" if role == "YTickLabel" else "panel",
                minimum_gap_pt=config.min_text_gap_pt,
                priority=100 if tick else 50,
            )
        )
    return graph


def tick_bundles(entries, texts, role):
    """Keep separately drawn tick fragments attached without merging text objects."""
    grouped = {}
    for entry in entries:
        if entry["role"] == role:
            grouped.setdefault(entry["tick"]["position"], []).append(entry)
    bundles = []
    for position, members in sorted(grouped.items()):
        first = members[0]["original_origin"]
        ratio = max(
            texts[g["id"]]["final_body_size_pt"] / texts[g["id"]]["original_body_size_pt"] for g in members
        )
        boxes = []
        ink_boxes = []
        for entry in members:
            text = texts[entry["id"]]
            origin = text["expected_origins_pt"][0]
            delta = [(entry["original_origin"][axis] - first[axis]) * ratio for axis in (0, 1)]
            box = [text["bbox_pt"][i] - origin[i % 2] + delta[i % 2] for i in range(4)]
            boxes.append(box)
            ink_boxes.extend(
                [
                    [b[i] + delta[i % 2] for i in range(4)]
                    for b in text.get(
                        "ink_offsets_pt", [[text["bbox_pt"][i] - origin[i % 2] for i in range(4)]]
                    )
                ]
            )
            entry["tick_bundle_offset"] = delta
        bounds = [min(box[i] for box in boxes) if i < 2 else max(box[i] for box in boxes) for i in range(4)]
        for entry in members:
            entry["tick_bundle_bounds"] = bounds
            entry["tick_bundle_origin"] = first
            entry["tick_bundle_ratio"] = ratio
        bundles.append(dict(position=position, bounds=bounds, ink_boxes=ink_boxes, members=members))
    return bundles


def horizontal_tick_separation(a, b, gap):
    """Use measured glyph ink, retaining the requested Euclidean ink clearance."""
    ab, bb = a["bounds"], b["bounds"]
    ac, bc = (ab[0] + ab[2]) / 2, (bb[0] + bb[2]) / 2
    need = 0.0
    for first in a["ink_boxes"]:
        for second in b["ink_boxes"]:
            dy = max(0.0, second[1] - bb[1] - (first[3] - ab[1]), first[1] - ab[1] - (second[3] - bb[1]))
            if dy < gap or (gap == 0 and dy == 0):
                clearance = math.sqrt(max(0.0, gap * gap - dy * dy))
                need = max(need, first[2] - ac - (second[0] - bc) + clearance)
    return need


def title_attachment(entries, texts):
    """Measure a title's fragments without collapsing their relative baselines."""
    factor = max(
        texts[g["id"]]["final_body_size_pt"] / texts[g["id"]]["original_body_size_pt"] for g in entries
    )
    boxes = []
    for entry in entries:
        text = texts[entry["id"]]
        origin = text["expected_origins_pt"][0]
        boxes.append(
            [text["bbox_pt"][i] - origin[i % 2] + entry["original_origin"][i % 2] * factor for i in range(4)]
        )
    return factor, [min(b[i] for b in boxes) if i < 2 else max(b[i] for b in boxes) for i in range(4)]


def optimize_scene(svg, scene, result, pdf_bytes, config):
    """Retain a complete source scene when authorized layout attempts cannot finish."""
    config = config if isinstance(config, LayoutConfig) else LayoutConfig(**config)
    original_svg = Path(svg).read_bytes()
    original_result = copy.deepcopy(result)
    try:
        return attempt_layout(svg, scene, result, pdf_bytes, config)
    except LayoutInfeasible as exc:
        Path(svg).write_bytes(original_svg)
        result.clear()
        result.update(original_result)
        if config.unrecognized_layout != "preserve" or not config.allow_overlap_warnings:
            raise
        report = preserve_unrecognized_layout(svg, original_result, result, config, str(exc))
        report["unresolved_issues"] = copy.deepcopy(exc.issues)
        return report


def attempt_layout(svg, scene, result, pdf_bytes, config):
    """Prefer generous spacing; compact only implicit defaults transactionally."""
    config = config if isinstance(config, LayoutConfig) else LayoutConfig(**config)
    original_svg = Path(svg).read_bytes()
    original_result = copy.deepcopy(result)
    gaps = [config.min_text_gap_pt]
    if config.automatic_text_gap and config.mode != "fixed":
        gaps += [value for value in (1.0, 0.5, 0.25) if value < config.min_text_gap_pt]
    last_error = None
    tick_scales = {}
    for attempt_index in range(len(gaps) + (40 if config.auto_reduce_tick_fonts else 0)):
        gap = gaps[min(attempt_index, len(gaps) - 1)]
        if attempt_index >= len(gaps):
            context = last_error.issues[0].get("context", {}) if last_error and last_error.issues else {}
            if context.get("role") not in ("XTickLabel", "YTickLabel", "RightYTickLabel"):
                bindings = (
                    last_error.issues[0].get("binding_axis_constraints", [])
                    if last_error and last_error.issues
                    else []
                )
                contexts = [
                    b["context"]
                    for b in bindings
                    if b["context"].get("role") in ("XTickLabel", "YTickLabel", "RightYTickLabel")
                ]
                if not contexts:
                    break
                context = contexts[0]
            key = (context["panel"], context["role"])
            previous = tick_scales.get(key, 1.0)
            proposed = previous * 0.9
            members = set(context.get("objects", []))
            bases = [t["final_body_size_pt"] for t in original_result["texts"] if t["id"] in members]
            if bases and min(bases) * previous > 5 > min(bases) * proposed:
                proposed = 5 / min(bases)
            tick_scales[key] = proposed
        candidate = copy.deepcopy(original_result)
        attempt = replace(config, min_text_gap_pt=gap, automatic_text_gap=False)
        try:
            report = _optimize_scene(svg, scene, candidate, pdf_bytes, attempt, tick_scales=tick_scales)
        except LayoutInfeasible as exc:
            Path(svg).write_bytes(original_svg)
            if not any(issue.get("type") == "linear_model_conflict" for issue in exc.issues):
                raise
            last_error = exc
            continue
        except Exception:
            Path(svg).write_bytes(original_svg)
            raise
        if gap != gaps[0] and report.get("status") != "feasible" and not config.allow_overlap_warnings:
            Path(svg).write_bytes(original_svg)
            continue
        report["spacing_adjustment"] = dict(
            automatic=config.automatic_text_gap,
            preferred_gap_pt=gaps[0],
            applied_gap_pt=gap,
            compacted=gap != gaps[0],
            font_sizes_reduced=bool(tick_scales),
            width_relaxed=False,
        )
        result.clear()
        result.update(candidate)
        return report
    if (
        config.allow_overlap_warnings
        and config.allow_size_expansion
        and config.mode in ("fixed_width", "flexible_height")
    ):
        candidate = copy.deepcopy(original_result)
        try:
            report = _optimize_scene(
                svg,
                scene,
                candidate,
                pdf_bytes,
                replace(config, min_text_gap_pt=gaps[-1]),
                tick_scales=tick_scales,
                expand_width=True,
            )
        except Exception:
            Path(svg).write_bytes(original_svg)
            raise
        candidate.setdefault("warnings", []).append(
            f"Panel width expanded from {original_result['final_size_pt'][0] * 25.4 / 72:.3f} to {candidate['final_size_pt'][0] * 25.4 / 72:.3f} mm after fixed-width attempts failed. Font sizes and content retained."
        )
        candidate["quality_status"] = "PASS_WITH_WARNINGS"
        report["size_adjustment"] = dict(
            original_size_pt=original_result["final_size_pt"],
            final_size_pt=candidate["final_size_pt"],
            reason="Authorized size expansion after fixed-width attempts",
        )
        result.clear()
        result.update(candidate)
        return report
    raise last_error


def preserve_unrecognized_layout(svg, original, result, config, reason):
    """Retain configured typography and source transforms when ownership is unknown."""
    root = etree.parse(str(svg)).getroot()
    group = root.xpath('//*[@id="figureclean-uniform-scale"]')[0]
    ids = {n.get("id"): n for n in root.iter() if n.get("id")}
    scale, offset = original["scale"], original["offset_pt"]
    graphics = []
    for node in group:
        kind = etree.QName(node).localname
        if kind == "text":
            continue
        bounds = visible_svg_bounds(node, ids)
        if bounds is None:
            raise LayoutInfeasible(f"Empty unknown graphic {node.get('id')}")
        graphics.append(
            dict(
                id=node.get("id"),
                panel=None,
                bounds=bounds,
                kind=kind,
                final_bounds=[v * scale + offset[i % 2] for i, v in enumerate(bounds)],
                affine=[scale, 0, 0, scale, *offset],
            )
        )
    retained = copy.deepcopy(original)
    collisions = collision_records(retained["texts"])
    report = dict(
        mode=config.mode,
        config=asdict(config),
        status="retained_source_layout",
        recognition_failure=reason,
        optimization_applied=False,
        panels=[],
        graph=[],
        graphics=graphics,
        collisions_before=collisions,
        collisions_after=collisions,
        remaining_collisions=len(collisions),
        original_graphic_objects=len(graphics),
        final_graphic_objects=len(graphics),
        artboard_overflow=retained["layout"].get("artboard_overflow", []),
    )
    retained["optimization"] = report
    retained["quality_status"] = "PASS_WITH_WARNINGS"
    retained.setdefault("warnings", []).append(
        "Automatic layout could not be completed; retained source geometry and requested "
        f"typography without regrouping or reducing fonts. Manual layout review required: {reason}"
    )
    result.clear()
    result.update(retained)
    return report


def _optimize_scene(svg, scene, result, pdf_bytes, config, *, tick_scales=None, expand_width=False):
    """Solve and apply one grid layout, preserving every existing scene object."""
    start = time.monotonic()
    config = config if isinstance(config, LayoutConfig) else LayoutConfig(**config)
    within_bounds = all(
        (getattr(config, f"min_{axis}_pt") is None or size >= getattr(config, f"min_{axis}_pt"))
        and (getattr(config, f"max_{axis}_pt") is None or size <= getattr(config, f"max_{axis}_pt"))
        for axis, size in zip(("width", "height"), result["final_size_pt"])
    )
    if (
        not result["texts"]
        and not config.panels
        and within_bounds
        and config.mode
        in (
            "fixed_width",
            "flexible_height",
            "strict_size",
            "fixed",
            "adaptive",
        )
    ):
        # Outlined equations have no typography to reflow. Preserve their
        # existing vector scene instead of requiring nonexistent chart axes.
        root = etree.parse(str(svg)).getroot()
        group = root.xpath('//*[@id="figureclean-uniform-scale"]')[0]
        ids = {n.get("id"): n for n in root.iter() if n.get("id")}
        scale, offset = result["scale"], result["offset_pt"]
        graphics = []
        for node in group:
            bounds = visible_svg_bounds(node, ids)
            if bounds is None:
                raise LayoutInfeasible(f"Unknown graphic bounds: {node.get('id')}")
            graphics.append(
                dict(
                    id=node.get("id"),
                    panel=None,
                    bounds=bounds,
                    kind=etree.QName(node).localname,
                    affine=[scale, 0, 0, scale, *offset],
                    final_bounds=[bounds[i] * scale + offset[i % 2] for i in range(4)],
                )
            )
        result["optimization"] = dict(
            mode=config.mode,
            config=asdict(config),
            status="feasible",
            strategy="preserve_graphics_without_editable_text",
            panels=[],
            graph=[],
            graphics=graphics,
            collisions_before=[],
            collisions_after=[],
            resolved_collisions=0,
            remaining_collisions=0,
            artboard_overflow=[],
            graphic_panel_overflow=[],
            maximum_text_displacement_pt=0,
            minimum_data_area_retention=1,
            data_aspect_ratio_error=0,
            normalized_data_coordinate_error=0,
            original_graphic_objects=len(graphics),
            final_graphic_objects=len(graphics),
            constraints=[],
            runtime_seconds=time.monotonic() - start,
            limitations=["Source contains no editable text; font settings affect no objects"],
        )
        result.setdefault("warnings", []).append(
            "Source contains no editable text; original vector graphics are preserved"
        )
        result["layout"]["mode"] = config.mode
        return result["optimization"]
    panels = detect_panels(pdf_bytes, config)
    graph = build_graph(scene, result, panels, config)
    root = etree.parse(str(svg)).getroot()
    group = root.xpath('//*[@id="figureclean-uniform-scale"]')[0]
    texts = {t["id"]: t for t in result["texts"]}
    nodes = {n.get("id"): n for n in group}
    scale = result["scale"]
    offset = result["offset_pt"]
    width, height = result["final_size_pt"]
    if tick_scales:
        from .tick_typography import shrink_axis_ticks

        shrink_axis_ticks(graph, texts, nodes, scale, offset, tick_scales, result)
    gap = config.min_text_gap_pt
    pgap = config.min_panel_gap_mm * 72 / 25.4
    outer = config.outer_margin_pt
    before = collision_records(result["texts"])
    movable_annotations = set()
    if config.annotations is not None and config.annotations.get("mode", "smart") != "preserve":
        from .annotation_adapter import build_annotation_graph
        from .annotations import AnnotationConfig

        reference = dict(
            texts=[
                dict(
                    id=t["id"],
                    bbox_pt=[(v - offset[i % 2]) / scale for i, v in enumerate(t["reference_bbox_pt"])],
                    anchor_pt=[(t["original_scaled_origins_pt"][0][i] - offset[i]) / scale for i in (0, 1)],
                )
                for t in result["texts"]
            ]
        )
        associations = build_annotation_graph(
            scene, reference, result, pdf_bytes, AnnotationConfig(**config.annotations)
        )
        movable_annotations = {r["id"] for r in associations if r["target"] is not None and not r["locked"]}
    graphics = []
    ids = {n.get("id"): n for n in root.iter() if n.get("id")}
    for n in group:
        if etree.QName(n).localname == "text":
            continue
        b = visible_svg_bounds(n, ids)
        if b is None:
            raise LayoutInfeasible(f"Empty unknown graphic {n.get('id')}")
        region = shared_decoration_region(b, panels)
        if region:
            graphics.append(
                dict(
                    id=n.get("id"),
                    panel=None,
                    shared_region=region,
                    bounds=b,
                    visible=True,
                    kind=etree.QName(n).localname,
                )
            )
            continue
        p = owner(b, panels)
        # Clipped image excess is expected; cross-panel objects are not.
        cell = p["original_panel_bounds"]
        if not (pymupdf.Rect(cell) + (-1, -1, 1, 1)).contains(pymupdf.Rect(b)):
            raise LayoutInfeasible(f"Graphic {n.get('id')} spans multiple panels; no destructive regrouping")
        props = properties(n)
        visible = not (
            props.get("fill") in ("#ffffff", "white")
            and props.get("stroke", "none") in ("#ffffff", "white", "none")
        )
        graphics.append(
            dict(id=n.get("id"), panel=p["id"], bounds=b, visible=visible, kind=etree.QName(n).localname)
        )
    # A top legend's symbol and text cannot be moved independently as headers.
    for entry in graph:
        if entry["role"] != "TopDecoration":
            continue
        text_box = entry["original_bbox"]
        cy = (text_box[1] + text_box[3]) / 2
        for graphic in graphics:
            b = graphic["bounds"]
            if (
                graphic["panel"] == entry["panel"]
                and graphic["visible"]
                and 1 < b[2] - b[0] < 30
                and b[3] - b[1] < 10
                and abs((b[1] + b[3]) / 2 - cy) < 3
                and 0 <= text_box[0] - b[2] < 8
            ):
                graphic["attached_text"] = entry["id"]
                entry["leading_width_pt"] = max(
                    entry.get("leading_width_pt", 0), (text_box[0] - b[0]) * scale
                )
                entry["symbol_height_pt"] = max(entry.get("symbol_height_pt", 0), (b[3] - b[1]) * scale)
    # Measured text margins are constants. Attached graphics use the same
    # data transform, so their required decoration extents are linear in scale.
    for p in panels:
        d = p["original_data_bounds"]
        entries = [g for g in graph if g["panel"] == p["id"]]
        byrole = {
            role: [texts[g["id"]] for g in entries if g["role"] == role]
            for role in (
                "XTickLabel",
                "YTickLabel",
                "XAxisTitle",
                "YAxisTitle",
                "RightYTickLabel",
                "RightYAxisTitle",
                "TopDecoration",
                "Annotation",
            )
        }

        def tw(t):
            return t["bbox_pt"][2] - t["bbox_pt"][0]

        def th(t):
            return t["bbox_pt"][3] - t["bbox_pt"][1]

        bundles = {
            role: tick_bundles(entries, texts, role)
            for role in ("XTickLabel", "YTickLabel", "RightYTickLabel")
        }
        p["tick_bundles"] = bundles
        xheight = max([b["bounds"][3] - b["bounds"][1] for b in bundles["XTickLabel"]] + [0])
        ywidth = max([b["bounds"][2] - b["bounds"][0] for b in bundles["YTickLabel"]] + [0])
        titlex = sum(th(t) + gap for t in byrole["XAxisTitle"])
        titley = sum(tw(t) + gap for t in byrole["YAxisTitle"])
        rightwidth = max([b["bounds"][2] - b["bounds"][0] for b in bundles["RightYTickLabel"]] + [0])
        righttitle = sum(tw(t) + gap for t in byrole["RightYAxisTitle"])
        for role in ("YAxisTitle", "RightYAxisTitle"):
            title_entries = [g for g in entries if g["role"] == role]
            if len(title_entries) > 1:
                _, title_bounds = title_attachment(title_entries, texts)
                extent = title_bounds[2] - title_bounds[0] + gap
                if role == "YAxisTitle":
                    titley = extent
                else:
                    righttitle = extent
        headers = sorted(
            [g for g in entries if g["role"] == "TopDecoration"], key=lambda g: g["original_origin"][1]
        )
        p["headers"] = [g["id"] for g in headers]
        for g in headers:
            text = texts[g["id"]]
            origin_y = text["expected_origins_pt"][0][1]
            low = text["bbox_pt"][1] - origin_y
            high = text["bbox_pt"][3] - origin_y
            marks = [mark for mark in graphics if mark.get("attached_text") == g["id"]]
            combined_low = min(
                [low] + [(mark["bounds"][1] - g["original_origin"][1]) * scale for mark in marks]
            )
            combined_high = max(
                [high] + [(mark["bounds"][3] - g["original_origin"][1]) * scale for mark in marks]
            )
            g["header_ink_height_pt"] = combined_high - combined_low
            g["header_text_inset_pt"] = low - combined_low
        headerheight = sum(g["header_ink_height_pt"] + gap for g in headers)
        p["margin_constants"] = [
            ywidth + titley + 2 * gap if ywidth or titley else gap,
            headerheight + gap,
            rightwidth + righttitle + 2 * gap if rightwidth or righttitle else gap,
            xheight + titlex + 2 * gap if xheight or titlex else gap,
        ]
        p["tick_width"] = ywidth
        p["right_tick_width"] = rightwidth
        p["tick_height"] = xheight
        visible = [
            g["bounds"]
            for g in graphics
            if g["panel"] == p["id"] and g["visible"] and not g.get("attached_text")
        ]
        p["graphic_extensions"] = [
            max([d[0] - b[0] for b in visible] + [0]),
            max([d[1] - b[1] for b in visible] + [0]),
            max([b[2] - d[2] for b in visible] + [0]),
            max([b[3] - d[3] for b in visible] + [0]),
        ]
        # Tick lengths are explicit axis attachments even when their imported
        # graphics bounds have been clipped at the data frame.
        for edge, ticks in ((0, p["y_ticks"]), (2, p["right_y_ticks"]), (3, p["x_ticks"])):
            p["graphic_extensions"][edge] = max(
                p["graphic_extensions"][edge], max([t["length"] for t in ticks] + [0])
            )
    cols = max(p["column"] for p in panels) + 1
    rows = max(p["row"] for p in panels) + 1
    solver = LinearSolver()
    factor = kiwi.Variable("uniform_data_scale")
    finalheight = kiwi.Variable("figure_height")
    finalwidth = kiwi.Variable("figure_width")
    colwidth = [kiwi.Variable(f"column-{i}-width") for i in range(cols)]
    rowheight = [kiwi.Variable(f"row-{i}-height") for i in range(rows)]
    left = [kiwi.Variable(f"column-{i}-left-margin") for i in range(cols)]
    right = [kiwi.Variable(f"column-{i}-right-margin") for i in range(cols)]
    top = [kiwi.Variable(f"row-{i}-top-margin") for i in range(rows)]
    bottom = [kiwi.Variable(f"row-{i}-bottom-margin") for i in range(rows)]
    required = []
    constraint_records = []
    context = {"scope": "global"}
    from .legend_layout import space_legend_rows

    legend_changes = space_legend_rows(graph, texts, graphics, nodes, scale, gap)
    region_bounds = {}
    for region in ("right", "top", "bottom"):
        boxes = [texts[g["id"]]["bbox_pt"] for g in graph if g.get("shared_region") == region]
        boxes += [
            [
                g["bounds"][i] * scale + offset[i % 2] + (g.get("legend_row_shift_pt", 0) if i % 2 else 0)
                for i in range(4)
            ]
            for g in graphics
            if g.get("shared_region") == region
        ]
        if boxes:
            region_bounds[region] = [
                min(b[i] for b in boxes) if i < 2 else max(b[i] for b in boxes) for i in range(4)
            ]
    # Stack the evidenced legend below the plot when horizontal decoration
    # budgets cannot fit. Keep all source rows and symbols together.
    if (
        "right" in region_bounds
        and "bottom" not in region_bounds
        and config.mode in ("fixed_width", "flexible_height", "fit_content")
    ):
        legend = region_bounds["right"]
        minimum_columns = []
        for column in range(cols):
            minimum_columns.append(
                max(
                    p["margin_constants"][0]
                    + p["margin_constants"][2]
                    + (p["original_data_bounds"][2] - p["original_data_bounds"][0])
                    * scale
                    * math.sqrt(config.min_area_retention)
                    for p in panels
                    if p["column"] == column
                )
            )
        if sum(minimum_columns) + legend[2] - legend[0] + pgap * cols + 2 * outer > width:
            region_bounds["bottom"] = region_bounds.pop("right")
            for item in graph + graphics:
                if item.get("shared_region") == "right":
                    item["shared_region"] = "bottom"
            result.setdefault("warnings", []).append(
                "Legend moved below the plot to preserve font sizes and panel width; panel height increased."
            )
    shared_bounds = region_bounds.get("right")
    shared_width = shared_bounds[2] - shared_bounds[0] + pgap if shared_bounds else 0
    top_bounds = region_bounds.get("top")
    shared_height = top_bounds[3] - top_bounds[1] + pgap if top_bounds else 0
    bottom_bounds = region_bounds.get("bottom")
    bottom_height = bottom_bounds[3] - bottom_bounds[1] + pgap if bottom_bounds else 0

    if config.wrap_long_titles and config.mode != "fixed":
        from .title_wrap import wrap_title

        budget = (width - 2 * outer - shared_width - pgap * (cols - 1)) / cols
        wrapped = []
        for p in panels:
            for entry in graph:
                if (
                    entry["panel"] != p["id"]
                    or entry["role"] not in ("TopDecoration", "XAxisTitle")
                    or abs(entry["original_rotation"]) > 0.1
                ):
                    continue
                available = budget - 2 * gap
                change = wrap_title(nodes[entry["id"]], texts[entry["id"]], available, scale, gap)
                if change:
                    wrapped.append(change)
        if wrapped:
            etree.ElementTree(root).write(str(svg), encoding="utf-8", xml_declaration=True)
            report = _optimize_scene(
                svg,
                scene,
                result,
                pdf_bytes,
                replace(config, wrap_long_titles=False),
                tick_scales=None,
                expand_width=expand_width,
            )
            report["wrapped_titles"] = wrapped
            report["legend_row_changes"] = legend_changes + report.get("legend_row_changes", [])
            return report

    def add(c, *, size_target=False):
        required.append(str(c))
        constraint_records.append((c, dict(context), size_target))

    try:
        add(factor >= scale * math.sqrt(config.min_area_retention))
        if not expand_width:
            add(factor <= scale)
        add(sum(colwidth) + pgap * (cols - 1) + 2 * outer + shared_width == finalwidth)
        add(sum(rowheight) + pgap * (rows - 1) + 2 * outer + shared_height + bottom_height == finalheight)
        if top_bounds:
            add(finalwidth >= top_bounds[2] - top_bounds[0] + 2 * outer)
        if bottom_bounds:
            add(finalwidth >= bottom_bounds[2] - bottom_bounds[0] + 2 * outer)
        if shared_bounds:
            add(finalheight >= shared_bounds[3] - shared_bounds[1] + 2 * outer)
        if config.mode in ("fixed", "adaptive", "strict_size"):
            add(finalwidth == width, size_target=True)
            add(finalheight == height, size_target=True)
        elif config.mode in ("flexible_height", "fixed_width"):
            add(finalwidth >= width if expand_width else finalwidth == width, size_target=True)
            add(finalheight >= height)
        elif config.mode == "fixed_height":
            add(finalheight == height, size_target=True)
            add(finalwidth >= width)
        elif config.mode == "flexible_size":
            add(finalwidth >= config.min_width_pt)
            add(finalwidth <= config.max_width_pt)
            add(finalheight >= config.min_height_pt)
            add(finalheight <= config.max_height_pt)
        else:
            add(finalwidth >= 2 * outer)
            add(finalheight >= 2 * outer)
        for variable, axis in ((finalwidth, "width"), (finalheight, "height")):
            lo, hi = getattr(config, f"min_{axis}_pt"), getattr(config, f"max_{axis}_pt")
            if lo is not None:
                add(variable >= lo)
            if hi is not None:
                add(variable <= hi)
        # Preserve the grid and prefer its original outer-cell proportions.
        # Decoration margins are not data geometry: making their proportions
        # mandatory can render an otherwise feasible fixed-width layout unsatisfiable.
        for i in range(1, cols):
            a = next(p for p in panels if p["column"] == 0)["original_panel_bounds"]
            b = next(p for p in panels if p["column"] == i)["original_panel_bounds"]
            solver.addConstraint((colwidth[i] * (a[2] - a[0]) == colwidth[0] * (b[2] - b[0])) | "weak")
        for p in panels:
            context = {"scope": "panel", "panel": p["id"]}
            c, r = p["column"], p["row"]
            d = p["original_data_bounds"]
            dw, dh = d[2] - d[0], d[3] - d[1]
            for var, k in [(left[c], 0), (top[r], 1), (right[c], 2), (bottom[r], 3)]:
                add(var >= p["margin_constants"][k] + p["graphic_extensions"][k] * factor)
            add(dw * factor >= config.min_data_size_pt)
            add(dh * factor >= config.min_data_size_pt)
            add(colwidth[c] >= left[c] + dw * factor + right[c])
            add(rowheight[r] >= top[r] + dh * factor + bottom[r])
            entries = [g for g in graph if g["panel"] == p["id"]]
            for role, length, index in [
                ("XTickLabel", dw, 0),
                ("YTickLabel", dh, 1),
                ("RightYTickLabel", dh, 1),
            ]:
                context = {
                    "scope": "axis",
                    "panel": p["id"],
                    "role": role,
                    "objects": [g["id"] for g in entries if g["role"] == role],
                }
                ticks = p["tick_bundles"][role]
                for bundle in ticks:
                    extent = bundle["bounds"]
                    position = bundle["position"]
                    if role == "XTickLabel":
                        half_width = (extent[2] - extent[0]) / 2
                        add(left[c] >= half_width + gap - (position - d[0]) * factor)
                        add(right[c] >= half_width + gap - (d[2] - position) * factor)
                    else:
                        member = bundle["members"][0]
                        baseline_offset = (member["tick_bundle_origin"][1] - position) * member[
                            "tick_bundle_ratio"
                        ]
                        add(top[r] >= gap - extent[1] - baseline_offset - (position - d[1]) * factor)
                        add(bottom[r] >= gap + extent[3] + baseline_offset - (d[3] - position) * factor)
                for a, b in zip(ticks, ticks[1:]):
                    ta, tb = a["bounds"], b["bounds"]
                    need = ((ta[index + 2] - ta[index]) + (tb[index + 2] - tb[index])) / 2 + gap
                    if role == "XTickLabel":
                        need = horizontal_tick_separation(a, b, gap)
                    context = {
                        **context,
                        "objects": [entry["id"] for bundle in (a, b) for entry in bundle["members"]],
                    }
                    add((b["position"] - a["position"]) * factor >= need)
            for g in entries:
                context = {"scope": "text", "panel": p["id"], "objects": [g["id"]], "role": g["role"]}
                t = texts[g["id"]]
                w = t["bbox_pt"][2] - t["bbox_pt"][0]
                if g["role"] == "TopDecoration":
                    inset = gap if t.get("title_wrap") else left[c]
                    add(colwidth[c] >= inset + w + g.get("leading_width_pt", 0) + gap)
                if g["role"] in ("YAxisTitle", "RightYAxisTitle"):
                    half_height = (t["bbox_pt"][3] - t["bbox_pt"][1]) / 2
                    add(top[r] >= half_height + gap - dh * factor / 2)
                    add(bottom[r] >= half_height + gap - dh * factor / 2)
                if g["role"] == "XAxisTitle":
                    add(left[c] >= w / 2 + gap - dw * factor / 2)
                    add(right[c] >= w / 2 + gap - dw * factor / 2)
                if g["role"] == "Annotation" and g["id"] not in movable_annotations:
                    u = (g["original_origin"][0] - d[0]) / dw
                    if config.allow_overlap_warnings:
                        # Unbound text belongs to its panel, not necessarily its data rectangle.
                        # Keep its data-relative anchor and reserve real page space for the ink.
                        rel = [t["bbox_pt"][i] - t["expected_origins_pt"][0][i % 2] for i in range(4)]
                        oy = g["original_origin"][1] - d[1]
                        add(colwidth[c] >= left[c] + dw * u * factor + rel[2] + gap)
                        add(left[c] + dw * u * factor + rel[0] >= gap)
                        add(top[r] + oy * factor + rel[1] >= gap)
                        add(rowheight[r] >= top[r] + oy * factor + rel[3] + gap)
                    else:
                        add(dw * (1 - u) * factor >= w + gap)
        for constraint, context, _ in constraint_records:
            solver.addConstraint((constraint | "weak") if config.mode == "fixed" else constraint)
        if expand_width:
            solver.addConstraint((finalwidth == width) | "strong")
        solver.addConstraint((factor == scale) | "strong")
        solver.addConstraint((finalheight == (0 if config.mode == "fit_content" else height)) | "medium")
        solver.addConstraint((finalwidth == (0 if config.mode == "fit_content" else width)) | "medium")
        for v in left + right + top + bottom:
            solver.addConstraint((v == 0) | "weak")
        for v in rowheight:
            solver.addConstraint((v == height / rows) | "weak")
        solver.updateVariables()
    except kiwi.UnsatisfiableConstraint as exc:
        if exc.args:
            context = next((scope for c, scope, _ in constraint_records if c is exc.args[0]), context)
        diagnosis = dict(
            type="linear_model_conflict",
            context=context,
            current_size_pt=[width, height],
            mode=config.mode,
            mathematical_infeasibility_proven=False,
            constraints=[
                dict(expression=str(c), context=scope, size_target=target)
                for c, scope, target in constraint_records
            ],
            size_estimate=None,
            suggestions=["Adjust the explicit size constraints", "Split the composition into fewer columns"],
        )
        relaxed = LinearSolver()
        try:
            for constraint, _, target in constraint_records:
                if not target:
                    relaxed.addConstraint(constraint)
            relaxed.addConstraint((finalwidth == 0) | "strong")
            relaxed.addConstraint((finalheight == 0) | "weak")
            relaxed.updateVariables()
            diagnosis["binding_axis_constraints"] = [
                dict(
                    expression=str(c),
                    context=scope,
                    labels=[texts[ident]["text"] for ident in scope.get("objects", [])],
                )
                for c, scope, _ in constraint_records
                if scope.get("scope") == "axis" and abs(c.expression().value()) < 1e-7
            ]
            diagnosis["internal_grid"] = dict(columns=cols, rows=rows)
            diagnosis["size_estimate"] = dict(
                width_pt=finalwidth.value(),
                height_pt=finalheight.value(),
                scope="Linear model with fixed dimensions relaxed; not a full layout feasibility proof",
                requires_user_authorization=True,
            )
        except kiwi.UnsatisfiableConstraint:
            diagnosis["estimate_unavailable"] = "Non-size constraints conflict in the current model"
        hint = "Review the reported constraints and size estimate; no dimensions were changed."
        if config.mode in ("flexible_height", "fixed_width"):
            hint = (
                f"Height growth is already enabled. This PDF contains {cols} internal columns; "
                "check the reported text, legend and axis width constraints within these columns. "
                "Minimum font size does not reduce larger fonts in Preserve mode; "
                "proportional font scaling is a separate setting."
            )
        raise LayoutInfeasible(
            f"Current layout model could not satisfy {config.mode} constraints at {width * 25.4 / 72:.3f} mm, current fonts, min data {config.min_data_size_pt} pt and area retention {config.min_area_retention:.0%}. {hint} Constraint: {exc}",
            issues=[diagnosis],
        ) from exc
    data_scale = factor.value()
    newheight = height if config.mode == "fixed" else finalheight.value()
    width = width if config.mode == "fixed" else finalwidth.value()
    region_shifts = {}
    region_final_bounds = {}
    for region, bounds in region_bounds.items():
        shift = (
            [0, 0]
            if config.mode == "fixed"
            else (
                [width - outer - bounds[2], (newheight - bounds[3] - bounds[1]) / 2]
                if region == "right"
                else [
                    (width - shared_width - bounds[2] - bounds[0]) / 2,
                    newheight - outer - bounds[3] if region == "bottom" else outer - bounds[1],
                ]
            )
        )
        region_shifts[region] = shift
        region_final_bounds[region] = [bounds[i] + shift[i % 2] for i in range(4)]
    # Fixed mode keeps data boxes exactly; decoration movement is still role-aware.
    for p in panels:
        c, r = p["column"], p["row"]
        d = p["original_data_bounds"]
        cellx = outer + sum(v.value() for v in colwidth[:c]) + c * pgap
        celly = outer + shared_height + sum(v.value() for v in rowheight[:r]) + r * pgap
        if config.mode == "fixed":
            x, y = d[0] * scale + offset[0], d[1] * scale + offset[1]
            ds = scale
        else:
            x, y = cellx + left[c].value(), celly + top[r].value()
            ds = data_scale
        p["data_scale"] = ds
        p["data_bounds"] = [x, y, x + (d[2] - d[0]) * ds, y + (d[3] - d[1]) * ds]
        p["panel_bounds"] = [cellx, celly, cellx + colwidth[c].value(), celly + rowheight[r].value()]
        if config.mode == "fixed":
            cell = p["original_panel_bounds"]
            p["panel_bounds"] = [
                cell[0] * scale + offset[0],
                cell[1] * scale + offset[1],
                cell[2] * scale + offset[0],
                cell[3] * scale + offset[1],
            ]
        p["data_area_retention"] = (ds / scale) ** 2
    # Move split axis-title fragments and intervening vector symbols as one label.
    for p in panels:
        titles = [g for g in graph if g["panel"] == p["id"] and g["role"] == "XAxisTitle"]
        if len(titles) < 2:
            continue
        ratios = [
            texts[g["id"]]["final_body_size_pt"] / texts[g["id"]]["original_body_size_pt"] for g in titles
        ]
        # Fragment spacing follows the largest expansion, while each fragment
        # retains its independently requested typography. This avoids squeezing
        # smaller-font fragments together when minimum-size clamping differs.
        factor = max(ratios)
        bounds = [
            min(g["original_bbox"][0] for g in titles),
            min(g["original_bbox"][1] for g in titles),
            max(g["original_bbox"][2] for g in titles),
            max(g["original_bbox"][3] for g in titles),
        ]
        # Preserve both horizontal and vertical fragment offsets. A multiline
        # title is a layout attachment, not a request to merge its TextFrames.
        relatives = []
        for g in titles:
            t = texts[g["id"]]
            origin = t["expected_origins_pt"][0]
            relatives.append(
                [t["bbox_pt"][i] - origin[i % 2] + g["original_origin"][i % 2] * factor for i in range(4)]
            )
        b = p["data_bounds"]
        shift_x = (b[0] + b[2] - min(v[0] for v in relatives) - max(v[2] for v in relatives)) / 2
        length = max([tick["length"] for tick in p["x_ticks"]] + [0]) * p["data_scale"]
        shift_y = b[3] + length + 2 * gap + p["tick_height"] - min(v[1] for v in relatives)
        for g in titles:
            g["title_origin"] = [
                g["original_origin"][0] * factor + shift_x,
                g["original_origin"][1] * factor + shift_y,
            ]
        for graphic in graphics:
            if graphic["panel"] == p["id"] and pymupdf.Rect(bounds).intersects(
                pymupdf.Rect(graphic["bounds"])
            ):
                if (pymupdf.Rect(bounds) + (-1, -1, 1, 1)).contains(pymupdf.Rect(graphic["bounds"])):
                    graphic["title_affine"] = [factor, shift_x, shift_y]
    # Rotated multiline titles and separate exponents share one affine
    # attachment, rather than each being centered independently on the axis.
    for p in panels:
        for role in ("YAxisTitle", "RightYAxisTitle"):
            titles = [g for g in graph if g["panel"] == p["id"] and g["role"] == role]
            if len(titles) < 2:
                continue
            factor, bounds = title_attachment(titles, texts)
            b = p["data_bounds"]
            right_side = role == "RightYAxisTitle"
            length = (
                max([t["length"] for t in p["right_y_ticks" if right_side else "y_ticks"]] + [0])
                * p["data_scale"]
            )
            shift_x = (
                b[2] + length + 2 * gap + p["right_tick_width"] - bounds[0]
                if right_side
                else b[0] - length - 2 * gap - p["tick_width"] - bounds[2]
            )
            shift_y = (b[1] + b[3] - bounds[1] - bounds[3]) / 2
            for entry in titles:
                entry["title_origin"] = [
                    entry["original_origin"][0] * factor + shift_x,
                    entry["original_origin"][1] * factor + shift_y,
                ]
    for g in graphics:
        if g.get("attached_text"):
            continue
        if g["panel"] is None:
            ds = scale
            shared_shift = region_shifts[g["shared_region"]]
            ox, oy = [offset[i] + shared_shift[i] for i in (0, 1)]
            oy += g.get("legend_row_shift_pt", 0)
        else:
            p = next(p for p in panels if p["id"] == g["panel"])
            d = p["original_data_bounds"]
            b = p["data_bounds"]
            ds = p["data_scale"]
            ox, oy = b[0] - ds * d[0], b[1] - ds * d[1]
        if "title_affine" in g:
            ds, ox, oy = g["title_affine"]
        k = ds / scale
        node = nodes[g["id"]]
        prefix = f"translate({(ox - offset[0]) / scale * PX:.15g},{(oy - offset[1]) / scale * PX:.15g}) scale({k:.15g})"
        node.set("transform", prefix + " " + node.get("transform", ""))
        for paint in node.iter():
            props = properties(paint)
            if props.get("stroke", "none") != "none" and k != 1:
                values = {"stroke_width": float(props.get("stroke-width", "1").removesuffix("px")) / k}
                for key in ("stroke-dasharray", "stroke-dashoffset"):
                    if props.get(key, "none") != "none":
                        values[key.replace("-", "_")] = " ".join(
                            str(float(v.removesuffix("px")) / k) for v in re.split("[ ,]+", props[key])
                        )
                set_properties(paint, **values)
        g["affine"] = [ds, 0, 0, ds, ox, oy]
        g["final_bounds"] = [
            g["bounds"][0] * ds + ox,
            g["bounds"][1] * ds + oy,
            g["bounds"][2] * ds + ox,
            g["bounds"][3] * ds + oy,
        ]
    graphic_overflow = [
        g["id"]
        for g in graphics
        if not g.get("attached_text")
        and not (
            pymupdf.Rect(
                region_final_bounds[g["shared_region"]]
                if g["panel"] is None
                else next(p for p in panels if p["id"] == g["panel"])["panel_bounds"]
            )
            + (-0.05, -0.05, 0.05, 0.05)
        ).contains(pymupdf.Rect(g["final_bounds"]))
    ]
    if graphic_overflow and config.mode != "fixed":
        raise LayoutInfeasible(f"Graphics exceed their assigned panel: {graphic_overflow[:5]}")
    changes = []
    for entry in graph:
        if entry["panel"] is not None:
            continue
        text = texts[entry["id"]]
        shared_shift = region_shifts[entry["shared_region"]]
        dx, dy = shared_shift
        node = nodes[entry["id"]]
        node.set(
            "transform",
            f"translate({dx / scale * PX:.15g},{dy / scale * PX:.15g}) " + node.get("transform", ""),
        )
        text["expected_origins_pt"] = [[x + dx, y + dy] for x, y in text["expected_origins_pt"]]
        text["bbox_pt"] = [text["bbox_pt"][i] + shared_shift[i % 2] for i in range(4)]
        text["anchor_pt"] = [text["anchor_pt"][i] + shared_shift[i] for i in (0, 1)]
        text["intentional_change"] = True
        entry.update(
            final_bbox=text["bbox_pt"],
            final_origin=text["expected_origins_pt"][0],
            final_anchor=text["anchor_pt"],
        )
        changes.append(
            dict(id=entry["id"], role=entry["role"], panel=None, displacement_pt=math.hypot(dx, dy))
        )
    for p in panels:
        d = p["original_data_bounds"]
        b = p["data_bounds"]
        ds = p["data_scale"]
        entries = [g for g in graph if g["panel"] == p["id"]]
        header_y = p["panel_bounds"][1]
        for ident in p["headers"]:
            g = next(g for g in entries if g["id"] == ident)
            t = texts[ident]
            g["desired_bbox_top"] = header_y + g["header_text_inset_pt"]
            header_y += g["header_ink_height_pt"] + gap
        for g in entries:
            t = texts[g["id"]]
            bb = t["bbox_pt"]
            origin = t["expected_origins_pt"][0]
            rel = [bb[0] - origin[0], bb[1] - origin[1], bb[2] - origin[0], bb[3] - origin[1]]
            role = g["role"]
            ox, oy = g["original_origin"]
            nx = b[0] + (ox - d[0]) * ds
            ny = b[1] + (oy - d[1]) * ds
            if role in ("XTickLabel", "YTickLabel", "RightYTickLabel"):
                bounds = g["tick_bundle_bounds"]
                delta = g["tick_bundle_offset"]
                if role == "XTickLabel":
                    nx = b[0] + (g["tick"]["position"] - d[0]) * ds - (bounds[0] + bounds[2]) / 2 + delta[0]
                    ny = b[3] + g["tick"]["length"] * ds + gap - bounds[1] + delta[1]
                else:
                    nx = (
                        b[0] - g["tick"]["length"] * ds - gap - bounds[2]
                        if role == "YTickLabel"
                        else b[2] + g["tick"]["length"] * ds + gap - bounds[0]
                    ) + delta[0]
                    ny = (
                        b[1]
                        + (g["tick"]["position"] - d[1]) * ds
                        + (g["tick_bundle_origin"][1] - g["tick"]["position"]) * g["tick_bundle_ratio"]
                        + delta[1]
                    )
            elif role == "XAxisTitle":
                nx = (b[0] + b[2]) / 2 - (rel[0] + rel[2]) / 2
                length = max([tick["length"] for tick in p["x_ticks"]] + [0]) * ds
                ny = b[3] + length + 2 * gap + p["tick_height"] - rel[1]
                if "title_origin" in g:
                    nx, ny = g["title_origin"]
            elif role == "YAxisTitle":
                length = max([tick["length"] for tick in p["y_ticks"]] + [0]) * ds
                nx = b[0] - length - 2 * gap - p["tick_width"] - rel[2]
                ny = (b[1] + b[3]) / 2 - (rel[1] + rel[3]) / 2
                if "title_origin" in g:
                    nx, ny = g["title_origin"]
            elif role == "RightYAxisTitle":
                length = max([tick["length"] for tick in p["right_y_ticks"]] + [0]) * ds
                nx = b[2] + length + 2 * gap + p["right_tick_width"] - rel[0]
                ny = (b[1] + b[3]) / 2 - (rel[1] + rel[3]) / 2
                if "title_origin" in g:
                    nx, ny = g["title_origin"]
            elif role == "TopDecoration":
                heading_left = p["panel_bounds"][0] + gap if t.get("title_wrap") else b[0]
                nx = heading_left - rel[0] + g.get("leading_width_pt", 0)
                ny = g["desired_bbox_top"] - rel[1]
            elif (
                role == "Annotation"
                and config.mode != "fixed"
                and config.annotations is None
                and not config.allow_overlap_warnings
            ):
                # Keep the normalized anchor unless enlarged ink crosses a data
                # border. Permit a bounded inset, never unconstrained repulsion.
                low_x, high_x = b[0] + gap - rel[0], b[2] - gap - rel[2]
                low_y, high_y = b[1] + gap - rel[1], b[3] - gap - rel[3]
                if low_x > high_x or low_y > high_y:
                    raise LayoutInfeasible(f"Annotation {g['id']} does not fit its data region")
                inset_x, inset_y = min(max(nx, low_x), high_x), min(max(ny, low_y), high_y)
                if math.hypot(inset_x - nx, inset_y - ny) > t["final_body_size_pt"]:
                    raise LayoutInfeasible(
                        f"Annotation {g['id']} needs more than one em of boundary adjustment"
                    )
                g["boundary_inset_pt"] = [inset_x - nx, inset_y - ny]
                nx, ny = inset_x, inset_y
            dx, dy = nx - origin[0], ny - origin[1]
            node = nodes[t["id"]]
            node.set(
                "transform",
                f"translate({dx / scale * PX:.15g},{dy / scale * PX:.15g}) " + node.get("transform", ""),
            )
            t["expected_origins_pt"] = [[x + dx, y + dy] for x, y in t["expected_origins_pt"]]
            t["bbox_pt"] = [bb[0] + dx, bb[1] + dy, bb[2] + dx, bb[3] + dy]
            t["anchor_pt"] = [t["anchor_pt"][0] + dx, t["anchor_pt"][1] + dy]
            t["intentional_change"] = True
            g["final_bbox"] = t["bbox_pt"]
            g["final_origin"] = [nx, ny]
            g["final_anchor"] = t["anchor_pt"]
            changes.append(dict(id=t["id"], role=role, panel=p["id"], displacement_pt=math.hypot(dx, dy)))
    # Legend marks retain their original scale and follow their label baseline.
    for graphic in graphics:
        if not graphic.get("attached_text"):
            continue
        entry = next(g for g in graph if g["id"] == graphic["attached_text"])
        final_origin = texts[entry["id"]]["expected_origins_pt"][0]
        ox, oy = [final_origin[i] - entry["original_origin"][i] * scale for i in (0, 1)]
        node = nodes[graphic["id"]]
        node.set(
            "transform",
            f"translate({(ox - offset[0]) / scale * PX:.15g},{(oy - offset[1]) / scale * PX:.15g}) "
            + node.get("transform", ""),
        )
        graphic["affine"] = [scale, 0, 0, scale, ox, oy]
        graphic["final_bounds"] = [graphic["bounds"][i] * scale + (ox, oy)[i % 2] for i in range(4)]
        panel = next(p for p in panels if p["id"] == graphic["panel"])
        if not (pymupdf.Rect(panel["panel_bounds"]) + (-0.05, -0.05, 0.05, 0.05)).contains(
            pymupdf.Rect(graphic["final_bounds"])
        ):
            graphic_overflow.append(graphic["id"])
    if graphic_overflow and config.mode != "fixed":
        raise LayoutInfeasible(f"Graphics exceed their assigned panel: {graphic_overflow[:5]}")
    root.set("width", f"{width:.15g}pt")
    root.set("height", f"{newheight:.15g}pt")
    root.set("viewBox", f"0 0 {width * PX:.15g} {newheight * PX:.15g}")
    result["final_size_pt"] = [width, newheight]
    after = collision_records(result["texts"])
    overflow = [
        t["id"]
        for t in result["texts"]
        if not pymupdf.Rect(0, 0, width, newheight).contains(pymupdf.Rect(t["bbox_pt"]))
    ]
    before_pairs = {(c["first"], c["second"]) for c in before}
    after_pairs = {(c["first"], c["second"]) for c in after}
    result["optimization"] = dict(
        mode=config.mode,
        config=asdict(config),
        status="feasible" if not after and not overflow else "unresolved",
        panels=panels,
        graph=graph,
        graphics=graphics,
        shared_decoration_bounds=region_final_bounds.get("right"),
        shared_parent_regions=region_final_bounds,
        legend_row_changes=legend_changes,
        collisions_before=before,
        collisions_after=after,
        resolved_collisions=len(before_pairs - after_pairs),
        remaining_collisions=len(after),
        artboard_overflow=overflow,
        graphic_panel_overflow=graphic_overflow,
        maximum_text_displacement_pt=max([c["displacement_pt"] for c in changes] + [0]),
        minimum_data_area_retention=min(p["data_area_retention"] for p in panels),
        data_aspect_ratio_error=0.0,
        normalized_data_coordinate_error=0.0,
        geometry_validation="analytical affine validation; output glyph validation is separate",
        original_graphic_objects=len(graphics),
        final_graphic_objects=len(graphics),
        constraints=required,
        runtime_seconds=time.monotonic() - start,
        limitations=[
            "Regular grids only; legends, colorbars, shared axes and free gene-label repulsion require explicit future support."
        ],
    )
    result["layout"]["mode"] = config.mode
    if config.annotations is not None:
        from .annotation_adapter import apply_annotation_layout
        from .annotations import AnnotationConfig

        reference = dict(
            texts=[
                dict(
                    id=t["id"],
                    bbox_pt=[(v - offset[i % 2]) / scale for i, v in enumerate(t["reference_bbox_pt"])],
                    anchor_pt=[(t["original_scaled_origins_pt"][0][i] - offset[i]) / scale for i in (0, 1)],
                )
                for t in result["texts"]
            ]
        )
        # Work on a sibling copy: failure cannot publish a half-updated scene.
        import copy

        temporary = Path(str(svg) + ".annotation-stage.svg")
        etree.ElementTree(root).write(str(temporary), encoding="utf-8", xml_declaration=True)
        staged = copy.deepcopy(result)
        try:
            annotation = apply_annotation_layout(
                temporary, scene, reference, staged, pdf_bytes, AnnotationConfig(**config.annotations)
            )
            unresolved = annotation["remaining_new_or_worsened"] or annotation["overflow"]
            if (
                config.mode != "fixed"
                and unresolved
                and config.annotations.get("mode", "smart") != "preserve"
                and not config.allow_overlap_warnings
            ):
                raise LayoutInfeasible(
                    "Annotation candidate search retains conflicts; no claim of continuous infeasibility",
                    issues=[annotation],
                )
            staged["optimization"]["annotation_layout"] = annotation
            staged["optimization"]["remaining_collisions"] = annotation["remaining_new_or_worsened"]
            staged["optimization"]["status"] = "unresolved" if unresolved else "feasible"
            if unresolved and config.allow_overlap_warnings:
                staged.setdefault("warnings", []).append(
                    f"Layout warning: {annotation['remaining_new_or_worsened']} new/worsened annotation conflicts; "
                    f"{len(annotation['overflow'])} annotation boundary conflicts. Fonts and content retained."
                )
                staged["quality_status"] = "PASS_WITH_WARNINGS"
            temporary.replace(svg)
            result.clear()
            result.update(staged)
            return result["optimization"]
        finally:
            temporary.unlink(missing_ok=True)
    if config.mode != "fixed" and (overflow or (after and not config.allow_overlap_warnings)):
        raise LayoutInfeasible(
            f"Constraint solution failed final collision validation: {len(after)} text intersections, {len(overflow)} overflows. No AI exported."
        )
    if after and config.allow_overlap_warnings:
        result.setdefault("warnings", []).append(
            f"Layout warning: {len(after)} text overlaps retained to preserve font sizes and content."
        )
        result["quality_status"] = "PASS_WITH_WARNINGS"
    etree.ElementTree(root).write(str(svg), encoding="utf-8", xml_declaration=True)
    return result["optimization"]


def validate_optimized_export(page, result):
    """Gate delivery on measured exported glyphs, not just solver predictions."""
    report = result["optimization"]
    collisions = collision_records(result["texts"], "actual_bbox_pt")
    shapes = [shapely_box(*t["actual_bbox_pt"]) for t in result["texts"]]
    minimum = min((a.distance(b) for i, a in enumerate(shapes) for b in shapes[i + 1 :]), default=None)
    import numpy as np
    from scipy.optimize import linear_sum_assignment
    from .fidelity import visible_path_bounds

    cleanup = (result.get("native", {}).get("cleanup") or {}).get("changes", [])
    removed = {c["id"] for c in cleanup if c["kind"] == "unoccluding_white_rectangle_removed"}
    rewritten = {
        c["id"]: c["expected_bounds_pt"] for c in cleanup if c["kind"] == "clipped_stroke_to_vector_fill"
    }
    graphics = [
        dict(g, final_bounds=rewritten.get(g["id"], g["final_bounds"]))
        for g in report["graphics"]
        if g["id"] not in removed
    ]
    report["removed_background_graphics"] = sorted(removed)
    report["final_graphic_objects"] = len(graphics)
    geometry_checks = []
    for kind, observed in [
        ("path", visible_path_bounds(page)),
        ("image", [list(p["bbox"]) for p in page.get_image_info()]),
    ]:
        expected = [
            g for g in graphics if g.get("kind", "image" if g["id"].startswith("image") else "path") == kind
        ]
        if not expected:
            continue
        if len(observed) < len(expected):
            raise LayoutInfeasible(f"Export lost {kind} objects")
        distances = np.max(
            np.abs(np.array([g["final_bounds"] for g in expected])[:, None] - np.array(observed)[None, :]),
            axis=2,
        )
        ii, jj = linear_sum_assignment(distances)
        geometry_checks.extend(
            dict(id=expected[i]["id"], kind=kind, bbox_error_pt=float(distances[i, j]))
            for i, j in zip(ii, jj)
        )
    geometry_error = max((g["bbox_error_pt"] for g in geometry_checks), default=0)
    if geometry_error > 0.05:
        raise LayoutInfeasible(f"Exported graphic bounds differ from panel transform by {geometry_error} pt")
    report["export_validation"] = dict(
        graphic_bounds=geometry_checks,
        maximum_graphic_bbox_error_pt=geometry_error,
        collisions=collisions,
        minimum_text_gap_pt=minimum,
        artboard_overflow=result["layout"]["artboard_overflow"],
        glyph_validation=result["glyph_validation"],
        raster_image_count=len(page.get_image_info()),
        path_paint_count=len(page.get_drawings()),
    )
    if result.get("annotation_layout"):
        from .annotations import overlap_report

        graph = result["annotation_layout"]["graph"]
        baseline = {r["id"]: shapely_box(*r["reference_bbox"]) for r in graph}
        observed = {t["id"]: shapely_box(*t["actual_bbox_pt"]) for t in result["texts"]}
        classified = overlap_report(baseline, observed)
        report["export_validation"]["reference_aware_collisions"] = classified
        collisions = [c for c in classified if c["excess_area_pt2"] > 0.01]
    failed = bool(
        collisions or result["layout"]["artboard_overflow"] or not result["glyph_validation"]["passed"]
    )
    report["status"] = "unresolved" if failed else "feasible"
    hard_failure = result["layout"]["artboard_overflow"] or not result["glyph_validation"]["passed"]
    if (
        hard_failure or (collisions and not report.get("config", {}).get("allow_overlap_warnings", False))
    ) and report["mode"] != "fixed":
        raise LayoutInfeasible("Exported layout failed collision, overflow or glyph-position validation")
    if collisions and not hard_failure:
        result["quality_status"] = "PASS_WITH_WARNINGS"
