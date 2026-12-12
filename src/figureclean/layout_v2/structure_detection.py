"""Evidence-based structure recovery for arbitrary vector scientific figures.

The legacy detector accepts only rectangular frames with tick strokes.  This
module instead combines several independent cues (frames, clips, images,
text-derived tick rows/columns, aligned cell grids and repeated legend
swatches) so that heatmaps, frame-less axes, nested insets and irregular
panels are represented without forcing the whole figure into a grid.

Every decision is local and carries its evidence.  Objects that cannot be
classified with sufficient margin go to the UnknownGroup.  No rule inspects a
file name, a gene name or a fixed page position.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from lxml import etree
from shapely.geometry import box
from shapely.strtree import STRtree

from ..layout import visible_svg_bounds
from .scene_graph import LayoutNode, Relation, SceneGraph

NUMERIC = re.compile(r"^[0-9.,+−–eE×^%\- ]+$")
ROLE_PRIORITY = {
    "XTickLabel": 100,
    "YTickLabel": 100,
    "RightYTickLabel": 100,
    "XAxisTitle": 80,
    "YAxisTitle": 80,
    "RightYAxisTitle": 80,
    "PlotTitle": 70,
    "Annotation": 60,
    "LegendText": 55,
    "ColorbarLabel": 55,
    "UnknownText": 30,
}


@dataclass
class Region:
    id: str
    role: str
    bounds: list[float]
    original_bounds: list[float]
    confidence: float
    evidence: list[str] = field(default_factory=list)
    parent: str | None = None
    x_ticks: list[dict] = field(default_factory=list)
    y_ticks: list[dict] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)

    @property
    def kind(self):
        return self.metadata.get("kind", self.role)


def _area(b):
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _center(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def _intersection(a, b):
    return [max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])]


def _intersects(a, b, pad=0.0):
    return not (
        a[2] <= b[0] - pad or b[2] <= a[0] - pad or a[3] <= b[1] - pad or b[3] <= a[1] - pad
    )


def _iou(a, b):
    inter = _area(_intersection(a, b))
    union = _area(a) + _area(b) - inter
    return inter / union if union > 0 else 0.0


def _map(b, scale, offset):
    return [
        b[0] * scale + offset[0],
        b[1] * scale + offset[1],
        b[2] * scale + offset[0],
        b[3] * scale + offset[1],
    ]


def _unmap(b, scale, offset):
    return [
        (b[0] - offset[0]) / scale,
        (b[1] - offset[1]) / scale,
        (b[2] - offset[0]) / scale,
        (b[3] - offset[1]) / scale,
    ]


def _median(values, default=0.0):
    values = sorted(v for v in values if v is not None)
    if not values:
        return default
    return values[len(values) // 2]


def _text_size(record):
    sizes = [s for s in record.get("sizes_pt", []) if s]
    if sizes:
        return max(sizes)
    return (record["bbox_pt"][3] - record["bbox_pt"][1]) or 1.0


def _tick_anchor_line(record):
    """Return (axis, point) for a tick label, or None.

    The typography stage already records the reconstructed tick attachment:
    ``tick-x`` labels are anchored below a horizontal axis, ``tick-y`` labels
    to the right of a vertical axis.
    """
    kind = record.get("anchor_kind")
    role = record.get("role")
    reference = record.get("tick_reference_bounds_pt")
    b = record["bbox_pt"]
    if kind == "tick-x" or (role == "tick_label" and kind == "center-baseline"):
        if reference and len(reference) == 4 and kind == "tick-x":
            return "x", ((reference[0] + reference[2]) / 2, reference[1])
        # The scaling stage anchors a centered x tick at its baseline point.
        anchor = record.get("anchor_pt") or [(b[0] + b[2]) / 2, b[3]]
        return "x", (anchor[0], anchor[1])
    if kind == "tick-y" or (role == "tick_label" and kind == "right"):
        if reference and len(reference) == 4 and kind == "tick-y":
            return "y", (reference[0], (reference[1] + reference[3]) / 2)
        # Right-aligned numeric/categorical y labels attach at their right edge.
        anchor = record.get("anchor_pt") or [b[2], (b[1] + b[3]) / 2]
        return "y", (anchor[0], anchor[1])
    return None


def _collect_ticks(texts, scale, offset):
    x_ticks, y_ticks = [], []
    for record in texts:
        line = _tick_anchor_line(record)
        if line is None:
            continue
        b = record["bbox_pt"]
        size = _text_size(record)
        # Rotated text is an axis title (or a rotated annotation), never a
        # horizontal/vertical tick sequence member.
        if (b[3] - b[1]) > 1.5 * (b[2] - b[0]) and (b[3] - b[1]) > 2 * size:
            continue
        axis, point = line
        item = dict(
            id=record["id"],
            text=record.get("text", ""),
            size=size,
            bbox=b,
            point=point,
            reference=list(record.get("tick_reference_bounds_pt") or []),
            numeric=bool(NUMERIC.fullmatch((record.get("text") or "").strip())),
        )
        (x_ticks if axis == "x" else y_ticks).append(item)
    return x_ticks, y_ticks


def _near_bottom(region, tick, pad):
    x, y = tick["point"]
    return region[0] - pad <= x <= region[2] + pad and region[3] - pad <= y <= region[3] + 2 * pad


def _near_left(region, tick, pad):
    x, y = tick["point"]
    return region[1] - pad <= y <= region[3] + pad and region[0] - 2 * pad <= x <= region[0] + pad


def _near_right(region, tick, pad):
    x, y = tick["point"]
    return region[1] - pad <= y <= region[3] + pad and region[2] - pad <= x <= region[2] + 2 * pad


def _tick_support(bounds, x_ticks, y_ticks, pad):
    xs = [t for t in x_ticks if _near_bottom(bounds, t, pad)]
    left = [t for t in y_ticks if _near_left(bounds, t, pad)]
    right = [t for t in y_ticks if _near_right(bounds, t, pad)]
    return xs, left, right


def _frames(size, pdf_page, scale, offset):
    """Frame, clip and image candidates in final coordinates."""
    frames = []

    def add(b, evidence):
        b = _map(list(b), scale, offset)
        w, h = b[2] - b[0], b[3] - b[1]
        if min(w, h) < 8:
            return
        page_area = size[0] * size[1]
        if w * h > 0.94 * page_area:
            return
        # Matplotlib emits one marker-sized clip per scatter symbol.  A frame
        # below 0.2% of the page cannot be a data region unless separate axis
        # evidence promotes it; those clips are handled by their parent axes.
        if w * h < 0.002 * page_area:
            return
        frames.append(dict(bounds=b, evidence=[evidence]))

    drawings = pdf_page.get_drawings()
    for drawing in drawings:
        fill = drawing.get("fill")
        stroke = drawing.get("color")
        colored = fill not in (None, (1, 1, 1)) and drawing.get("fill_opacity", 1) >= 0.99
        outlined = stroke not in (None, (1, 1, 1))
        if not (colored or outlined):
            continue
        for item in drawing.get("items", []):
            if item[0] == "re":
                add(item[1], "framed_rectangle" if outlined else "colored_rectangle")
    for drawing in pdf_page.get_drawings(extended=True):
        if drawing.get("type") == "clip" and drawing.get("scissor"):
            add(drawing["scissor"], "clip_rectangle")
    for image in pdf_page.get_image_info():
        add(image["bbox"], "aligned_image")
    # Near-identical cells from drawing/clip/image views collapse to one frame.
    unique = []
    for frame in sorted(frames, key=lambda f: -_area(f["bounds"])):
        match = next((u for u in unique if _iou(u["bounds"], frame["bounds"]) > 0.97), None)
        if match:
            for evidence in frame["evidence"]:
                if evidence not in match["evidence"]:
                    match["evidence"].append(evidence)
        else:
            unique.append(frame)
    return unique


def _ink(size, pdf_page, scale, offset):
    shapes = []
    for drawing in pdf_page.get_drawings():
        fill = drawing.get("fill")
        stroke = drawing.get("color")
        if fill in (None, (1, 1, 1)) and stroke in (None, (1, 1, 1)):
            continue
        b = _map(list(drawing["rect"]), scale, offset)
        if _area(b) < 0.05 or _area(b) > 0.95 * size[0] * size[1]:
            continue
        shapes.append(
            dict(
                bounds=b,
                fill=fill,
                stroke=stroke,
                color=fill if fill not in (None, (1, 1, 1)) else stroke,
                items=len(drawing.get("items", [])),
            )
        )
    return shapes


def _cell_grid(shapes, bounds):
    """Return aligned-cell evidence inside a region."""
    cells = [
        s
        for s in shapes
        if s["fill"] not in (None, (1, 1, 1))
        and 0.25 <= _area(s["bounds"]) <= 0.25 * _area(bounds)
        and bounds[0] - 0.5 <= s["bounds"][0] and s["bounds"][2] <= bounds[2] + 0.5
        and bounds[1] - 0.5 <= s["bounds"][1] and s["bounds"][3] <= bounds[3] + 0.5
    ]
    if len(cells) < 4:
        return dict(cells=len(cells), rows=0, columns=0, coverage=0.0)

    def distinct(values):
        values = sorted(values)
        count = 1
        for a, b in zip(values, values[1:]):
            if b - a > 0.2:
                count += 1
        return count

    xs = {round(s["bounds"][0], 1) for s in cells}
    ys = {round(s["bounds"][1], 1) for s in cells}
    coverage = sum(_area(s["bounds"]) for s in cells) / max(1.0, _area(bounds))
    return dict(cells=len(cells), rows=distinct(ys), columns=distinct(xs), coverage=coverage)


def _cluster_line(values, tolerance):
    groups = []
    for value in sorted(values):
        if groups and abs(value - groups[-1][-1]) <= tolerance:
            groups[-1].append(value)
        else:
            groups.append([value])
    return groups


def _tick_regions(x_ticks, y_ticks, page, ink):
    """Derive frame-less Cartesian regions by pairing tick rows and columns."""
    if not x_ticks and not y_ticks:
        return []
    sizes = [t["size"] for t in x_ticks + y_ticks]
    size = _median(sizes, 3.0)
    pad = max(2.0, 2.5 * size)
    rows = []
    for group in _cluster_line([t["point"][1] for t in x_ticks], max(1.2, 0.35 * size)):
        members = [t for t in x_ticks if t["point"][1] in group]
        if len(members) >= 2:
            rows.append(members)
    columns = []
    for group in _cluster_line([t["point"][0] for t in y_ticks], max(1.2, 0.35 * size)):
        members = [t for t in y_ticks if t["point"][0] in group]
        if len(members) >= 2:
            columns.append(members)
    regions = []
    for row in rows:
        row_y = _median([t["point"][1] for t in row])
        row_left = min(t["point"][0] for t in row)
        row_right = max(t["point"][0] for t in row)
        for column in columns:
            col_x = _median([t["point"][0] for t in column])
            col_top = min(t["point"][1] for t in column)
            col_bottom = max(t["point"][1] for t in column)
            if col_x > row_right + 2 * size:
                continue
            if not (col_bottom - pad <= row_y <= col_bottom + 0.45 * max(1.0, row_y - col_top)):
                continue
            if row_left < col_x - 2 * size:
                continue
            bounds = [col_x, col_top, row_right + size, row_y]
            # Snap to nearby ink, but only expand: never invent a data region
            # larger than the ink that motivated it.
            near = [
                s["bounds"]
                for s in ink
                if _intersects(s["bounds"], [bounds[0] - pad, bounds[1] - pad, bounds[2] + pad, bounds[3] + pad])
                and _center(s["bounds"])[0] >= col_x - pad
                and _center(s["bounds"])[1] >= col_top - pad
            ]
            if near:
                bounds = [
                    min(bounds[0], min(b[0] for b in near)),
                    min(bounds[1], min(b[1] for b in near)),
                    max(bounds[2], min(page[0], max(b[2] for b in near))),
                    max(bounds[3], min(page[1], max(b[3] for b in near))),
                ]
                if bounds[2] - bounds[0] > 0.9 * page[0]:
                    bounds[0], bounds[2] = col_x, row_right + size
            if bounds[2] > bounds[0] + 2 * size and bounds[3] > bounds[1] + 2 * size:
                regions.append(dict(bounds=bounds, x_ticks=row, y_ticks=column, evidence=["paired_tick_axes"]))
    return regions


def _legend_groups(shapes, texts, page):
    """Find repeated swatches with adjacent labels (legends/color keys)."""
    swatches = [
        s
        for s in shapes
        if s["fill"] not in (None, (1, 1, 1))
        and 0.5 <= min(s["bounds"][2] - s["bounds"][0], s["bounds"][3] - s["bounds"][1])
        and max(s["bounds"][2] - s["bounds"][0], s["bounds"][3] - s["bounds"][1]) <= 24
    ]
    if len(swatches) < 3:
        return []
    size = _median([_text_size(t) for t in texts], 3.0)
    groups = []
    used = set()
    accepted_labels = set()

    def compact_and_regular(items, axis):
        if len(items) < 3:
            return False
        if axis == "y":
            centers = sorted(_center(s["bounds"])[1] for s in items)
            span = centers[-1] - centers[0]
            limit = 0.5 * page[1]
        else:
            centers = sorted(_center(s["bounds"])[0] for s in items)
            span = centers[-1] - centers[0]
            limit = 0.5 * page[0]
        if span <= 0 or span > limit:
            return False
        gaps = [b - a for a, b in zip(centers, centers[1:]) if b - a > 0.05]
        if len(gaps) < 2:
            return False
        median = _median(gaps, 0)
        if median <= 0:
            return False
        spread = (max(gaps) - min(gaps)) / median
        sizes = [
            max(s["bounds"][2] - s["bounds"][0], s["bounds"][3] - s["bounds"][1]) for s in items
        ]
        median_size = _median(sizes, 0)
        size_spread = (max(sizes) - min(sizes)) / max(1e-6, median_size)
        return spread <= 0.75 and size_spread <= 0.3

    def accept(bounds, labels, evidence):
        nonlocal accepted_labels
        names = {t["id"] for t in labels}
        # Random scatter markers can align with three labels by chance; the
        # regularity, gap and uniqueness gates above are the evidence.  Three
        # aligned entries with consistent gaps are accepted.
        minimum = 3
        if len(names) < minimum or names & accepted_labels:
            return False
        if any(_iou(bounds, group["bounds"]) > 0.2 for group in groups):
            return False
        if _area(bounds) > 0.12 * page[0] * page[1]:
            return False
        accepted_labels |= names
        width = bounds[2] - bounds[0]
        titles = [
            t
            for t in texts
            if t["id"] not in names
            and _center(t["bbox_pt"])[0] >= bounds[0] - 0.1 * width
            and _center(t["bbox_pt"])[0] <= bounds[2] + 0.1 * width
            and -8 * size <= bounds[1] - t["bbox_pt"][3] <= 4 * size
        ]
        if len(titles) == 1:
            bounds[1] = min(bounds[1], titles[0]["bbox_pt"][1])
            names.add(titles[0]["id"])
            accepted_labels.add(titles[0]["id"])
        groups.append(
            dict(
                bounds=bounds,
                evidence=evidence,
                labels=sorted(names),
                kind="LegendGroup",
            )
        )
        return True

    def labels_beside(swatch):
        """Text whose vertical center matches this swatch and starts just right of it."""
        sy = _center(swatch["bounds"])[1]
        return [
            t
            for t in texts
            if abs(_center(t["bbox_pt"])[1] - sy) <= 0.8 * _text_size(t)
            and 0 <= t["bbox_pt"][0] - swatch["bounds"][2] <= 8 * _text_size(t)
        ]

    def labels_below(swatch):
        sx = _center(swatch["bounds"])[0]
        return [
            t
            for t in texts
            if abs(_center(t["bbox_pt"])[0] - sx) <= 0.8 * _text_size(t)
            and 0 <= t["bbox_pt"][1] - swatch["bounds"][3] <= 4 * _text_size(t)
        ]

    def column_group(by_left):
        nonlocal used
        for first in by_left:
            if id(first) in used:
                continue
            column = [
                s
                for s in by_left
                if abs(s["bounds"][0] - first["bounds"][0]) <= 1.2 and id(s) not in used
            ]
            if len(column) < 3 or len({round(s["bounds"][1], 1) for s in column}) < 3:
                continue
            aligned = [(s, labels_beside(s)) for s in column]
            aligned = [(s, names) for s, names in aligned if names]
            if len(aligned) < 3:
                continue
            column = [s for s, _ in aligned]
            labels = [name for _, names in aligned for name in names]
            gaps = [
                min(t["bbox_pt"][0] - s["bounds"][2] for t in names)
                for s, names in aligned
            ]
            if max(gaps, default=0) > 2.5 * size or max(gaps, default=0) - min(gaps, default=0) > 0.6 * size:
                continue
            if len(labels) != len(column) or not compact_and_regular(column, "y"):
                continue
            bounds = [
                min(s["bounds"][0] for s in column),
                min(s["bounds"][1] for s in column),
                max(t["bbox_pt"][2] for t in labels),
                max(s["bounds"][3] for s in column),
            ]
            for t in labels:
                bounds[1] = min(bounds[1], t["bbox_pt"][1])
                bounds[3] = max(bounds[3], t["bbox_pt"][3])
            if accept(bounds, labels, ["aligned_colored_swatches", "row_aligned_labels"]):
                used |= {id(s) for s in column}

    def row_group(by_top):
        nonlocal used
        for first in by_top:
            if id(first) in used:
                continue
            row = [
                s
                for s in by_top
                if abs(s["bounds"][1] - first["bounds"][1]) <= 1.2 and id(s) not in used
            ]
            if len(row) < 3 or len({round(s["bounds"][0], 1) for s in row}) < 3:
                continue
            aligned = [(s, labels_below(s)) for s in row]
            aligned = [(s, names) for s, names in aligned if names]
            if len(aligned) < 3:
                continue
            row = [s for s, _ in aligned]
            labels = [name for _, names in aligned for name in names]
            gaps = [
                min(t["bbox_pt"][1] - s["bounds"][3] for t in names)
                for s, names in aligned
            ]
            if max(gaps, default=0) > 2.5 * size or max(gaps, default=0) - min(gaps, default=0) > 0.6 * size:
                continue
            if len(labels) != len(row) or not compact_and_regular(row, "x"):
                continue
            bounds = [
                min(s["bounds"][0] for s in row),
                min(s["bounds"][1] for s in row),
                max(s["bounds"][2] for s in row),
                max(t["bbox_pt"][3] for t in labels),
            ]
            if accept(bounds, labels, ["aligned_colored_swatches", "column_aligned_labels"]):
                used |= {id(s) for s in row}

    column_group(sorted(swatches, key=lambda s: (round(s["bounds"][0], 1), s["bounds"][1])))
    row_group(sorted(swatches, key=lambda s: (round(s["bounds"][1], 1), s["bounds"][0])))
    merged = []
    for group in sorted(groups, key=lambda g: g["bounds"][0]):
        match = next(
            (
                m
                for m in merged
                if abs(m["bounds"][1] - group["bounds"][1]) <= 1.5
                and abs(m["bounds"][3] - group["bounds"][3]) <= 1.5
                and (
                    group["bounds"][0] - m["bounds"][2] <= 0.8 * (m["bounds"][2] - m["bounds"][0])
                    or m["bounds"][0] - group["bounds"][2] <= 0.8 * (group["bounds"][2] - group["bounds"][0])
                )
            ),
            None,
        )
        if match:
            match["bounds"] = [
                min(match["bounds"][0], group["bounds"][0]),
                min(match["bounds"][1], group["bounds"][1]),
                max(match["bounds"][2], group["bounds"][2]),
                max(match["bounds"][3], group["bounds"][3]),
            ]
            match["labels"] = sorted(set(match["labels"]) | set(group["labels"]))
        else:
            merged.append(dict(group))
    for group in merged:
        bounds = group["bounds"]
        labels = set(group["labels"])
        titles = [
            t
            for t in texts
            if t["id"] not in labels
            and _center(t["bbox_pt"])[0] >= bounds[0] - 0.1 * (bounds[2] - bounds[0])
            and _center(t["bbox_pt"])[0] <= bounds[2] + 0.1 * (bounds[2] - bounds[0])
            and -8 * size <= bounds[1] - t["bbox_pt"][3] <= 4 * size
        ]
        if len(titles) == 1:
            bounds[1] = min(bounds[1], titles[0]["bbox_pt"][1])
            group["labels"] = sorted(labels | {titles[0]["id"]})
    return merged


def _merge_regions(regions):
    """Merge duplicate evidence views and establish nesting; never reject."""
    merged = []
    for region in sorted(regions, key=lambda r: -_area(r["bounds"])):
        match = next(
            (
                m
                for m in merged
                if _iou(m["bounds"], region["bounds"]) > 0.55
                # Containment is hierarchy, not a duplicate view.  Only
                # similarly sized rectangles are merged.
                and 0.6 <= _area(region["bounds"]) / max(1e-6, _area(m["bounds"])) <= 1.67
            ),
            None,
        )
        if match:
            for evidence in region["evidence"]:
                if evidence not in match["evidence"]:
                    match["evidence"].append(evidence)
            if region["x_ticks"]:
                match["x_ticks"] = region["x_ticks"]
            if region["y_ticks"]:
                match["y_ticks"] = region["y_ticks"]
            match["confidence"] = max(match["confidence"], region["confidence"])
        else:
            merged.append(dict(region))
    # Deduplicate regions with near-equal frames that the IoU test missed when
    # one view is slightly larger.
    final = []
    for region in merged:
        duplicate = next(
            (
                m
                for m in final
                if abs(m["bounds"][0] - region["bounds"][0]) < 1.5
                and abs(m["bounds"][1] - region["bounds"][1]) < 1.5
                and abs(m["bounds"][2] - region["bounds"][2]) < 1.5
                and abs(m["bounds"][3] - region["bounds"][3]) < 1.5
            ),
            None,
        )
        if duplicate is None:
            final.append(region)
    return final


def _rbounds(region):
    return region.bounds if hasattr(region, "bounds") else region["bounds"]


def _rcore(region):
    """The measured data core, excluding frame margins when known."""
    if hasattr(region, "metadata"):
        return region.metadata.get("core") or region.bounds
    return region.get("core") or region["bounds"]


def _rid(region):
    return region.id if hasattr(region, "id") else region["id"]


def _score_text_region(record, region):
    """Score how strongly a text belongs to a region without using page coordinates.

    Scores are based on the measured gap between the text and the region core.
    Two equal gaps produce two equal scores and the association is left
    unresolved; a clear gap difference resolves without page-position rules.
    """
    b = record["bbox_pt"]
    size = max(1.0, _text_size(record))
    r = _rcore(region)
    shape = box(*b)
    candidates = []
    inter = shape.intersection(box(*r)).area
    if inter > 0:
        candidates.append((1.0 + inter / max(1e-6, shape.area), "inside_region"))
    horizontal_overlap = min(b[2], r[2]) - max(b[0], r[0])
    vertical_overlap = min(b[3], r[3]) - max(b[1], r[1])
    # Corner tick labels can sit just outside both edges.  "Near" allows a
    # small negative overlap; the gap score still decides the owner.
    if horizontal_overlap > -4 * size:
        below_gap = b[1] - r[3]
        above_gap = r[1] - b[3]
        if -size <= below_gap <= 14 * size:
            candidates.append((1.0 / (1.0 + max(0.0, below_gap) / size), "below_or_above_plot"))
        if -size <= above_gap <= 14 * size:
            candidates.append((1.0 / (1.0 + max(0.0, above_gap) / size), "above_plot"))
    if vertical_overlap > -4 * size or inter > 0:
        left_gap = r[0] - b[2]
        right_gap = b[0] - r[2]
        if -size <= left_gap <= 16 * size:
            candidates.append((1.0 / (1.0 + max(0.0, left_gap) / size), "left_of_plot"))
        if -size <= right_gap <= 16 * size:
            candidates.append((1.0 / (1.0 + max(0.0, right_gap) / size), "right_of_plot"))
    if not candidates:
        return 0.0, ""
    score, evidence = max(candidates)
    cy, cx = _center(b)[1], _center(b)[0]
    # A label whose cross-axis coordinate lies inside the region is stronger
    # evidence than a neighbouring region that merely reaches it with padding.
    if evidence in ("left_of_plot", "right_of_plot") and r[1] <= cy <= r[3]:
        score += 0.25
    if evidence in ("below_or_above_plot", "above_plot") and r[0] <= cx <= r[2]:
        score += 0.25
    return score, evidence


def _nearest_region(record, regions):
    scored = sorted(
        [(_score_text_region(record, r)[0], _area(_rcore(r)), r) for r in regions if _area(_rbounds(r)) > 0],
        key=lambda item: (-item[0], item[1]),
    )
    if not scored or scored[0][0] <= 0:
        return None, 0.0, ""
    if len(scored) > 1 and scored[0][0] < 1.08 * scored[1][0]:
        top_evidence = _score_text_region(record, scored[0][2])[1]
        if top_evidence == "inside_region":
            # A facet is nested in its panel group.  The smallest containing
            # region is the specific owner; this is hierarchy, not ambiguity.
            return scored[0][2], scored[0][0], top_evidence
        # An enclosing group and a facet share the same edge gap.  Prefer the
        # substantially smaller region when one is available.
        if scored[0][1] < 0.8 * scored[1][1]:
            return scored[0][2], scored[0][0], top_evidence
        # Equivalent evidence for two distinct owners: do not guess.
        return None, scored[0][0], "ambiguous_region"
    return scored[0][2], scored[0][0], _score_text_region(record, scored[0][2])[1]


def _tick_owner(record, regions):
    line = _tick_anchor_line(record)
    if line is None:
        return None, ""
    axis, (x, y) = line
    size = _text_size(record)
    candidates = []
    for region in regions:
        r = _rcore(region)
        if axis == "x":
            if r[3] - 3 * size <= y <= r[3] + 12 * size and r[0] - 2 * size <= x <= r[2] + 2 * size:
                candidates.append((abs(y - r[3]) + abs(x - min(max(x, r[0]), r[2])), region, "x_tick_attachment"))
        else:
            left = r[0] - 12 * size <= x <= r[0] + 2 * size
            right = r[2] - 2 * size <= x <= r[2] + 12 * size
            if left or right:
                if r[1] - 2 * size <= y <= r[3] + 2 * size:
                    side = "left" if left else "right"
                    candidates.append(
                        (abs(x - (r[0] if left else r[2])) + abs(y - min(max(y, r[1]), r[3])), region, side)
                    )
    if not candidates:
        return None, ""
    candidates.sort(key=lambda item: item[0])
    if (
        len(candidates) > 1
        and candidates[0][0] > 0
        and candidates[1][0] < 1.35 * candidates[0][0]
        and candidates[1][0] - candidates[0][0] < 0.2 * size
    ):
        return None, "ambiguous_tick_owner"
    return candidates[0][1], candidates[0][2]


def _assign_text(record, regions, legends, figure):
    """Return (role, parent, movement, confidence, evidence, axis, tick)."""
    b = record["bbox_pt"]
    size = _text_size(record)
    text = (record.get("text") or "").strip()
    cx, cy = _center(b)
    rotated = (b[3] - b[1]) > 1.5 * (b[2] - b[0]) and (b[3] - b[1]) > 2 * size
    in_legend = next((g for g in legends if _intersects(b, _rbounds(g), pad=2)), None)
    if in_legend is not None:
        kind = in_legend.get("kind") if isinstance(in_legend, dict) else getattr(
            in_legend, "metadata", {}
        ).get("kind")
        role = "ColorbarLabel" if kind == "Colorbar" else "LegendText"
        return role, _rid(in_legend), "none", 0.8, ["inside_legend_region"], None, None
    region, score, evidence = _nearest_region(record, regions)
    tick_region, tick_evidence = _tick_owner(record, regions)
    if tick_region is not None:
        r = _rbounds(tick_region)
        axis = _tick_anchor_line(record)[0]
        # Tick labels may only spread tangentially along their own axis.  The
        # perpendicular coordinate stays on the axis line, preserving the
        # label-to-tick association; tick marks and data mapping never move.
        if axis == "x":
            role, movement = "XTickLabel", "x"
        elif record["bbox_pt"][0] >= r[2] - size:
            role, movement = "RightYTickLabel", "y"
        else:
            role, movement = "YTickLabel", "y"
        return role, _rid(tick_region), movement, 0.92, [tick_evidence], axis, None
    if region is not None:
        r = _rcore(region)
        width = max(1.0, r[2] - r[0])
        height = max(1.0, r[3] - r[1])
        if evidence == "inside_region":
            if NUMERIC.fullmatch(text):
                # Scale/axis numbers drawn as plain labels have no explicit
                # tick anchor.  Only edge proximity (relative to this region)
                # may classify them; otherwise they stay annotations.
                if cx <= r[0] + 0.08 * width:
                    return "YTickLabel", _rid(region), "xy", 0.6, ["numeric_near_left_edge"], "y", None
                if cx >= r[2] - 0.08 * width:
                    return "RightYTickLabel", _rid(region), "xy", 0.6, ["numeric_near_right_edge"], "y", None
                if cy >= r[3] - 0.1 * height:
                    return "XTickLabel", _rid(region), "xy", 0.6, ["numeric_near_bottom_edge"], "x", None
            return "Annotation", _rid(region), "none", 0.6, ["inside_plot_region"], None, None
        if evidence in ("below_or_above_plot", "above_plot"):
            if evidence == "above_plot":
                role = "PlotTitle"
            elif cy > r[3]:
                # A label between two facet rows belongs to the panel below it
                # when that gap is clearly smaller than the gap to the panel
                # above.  Otherwise it is an axis decoration of the upper plot.
                lower = []
                for other in regions:
                    if other is region:
                        continue
                    top = other.bounds[1]
                    gap = top - b[3]
                    overlap = min(b[2], other.bounds[2]) - max(b[0], other.bounds[0])
                    if 0 <= gap <= 4 * size and overlap > 0.5 * max(1.0, b[2] - b[0]):
                        lower.append((gap, other))
                nearest = min(lower, key=lambda item: item[0]) if lower else None
                if (
                    nearest
                    and not NUMERIC.fullmatch(text)
                    and (
                        record.get("role") != "axis_label"
                        or not getattr(region, "x_ticks", [])
                    )
                    and nearest[0] <= 8 * size
                    and (b[2] - b[0]) < 0.5 * max(1.0, nearest[1].bounds[2] - nearest[1].bounds[0])
                ):
                    target = min(lower, key=lambda item: item[0])[1]
                    return (
                        "PlotTitle",
                        _rid(target),
                        "none",
                        0.65,
                        ["smaller_gap_to_lower_panel"],
                        None,
                        None,
                    )
                if NUMERIC.fullmatch(text) or (
                    record.get("role") != "axis_label" and (b[2] - b[0]) < 0.35 * width
                ):
                    role = "XTickLabel"
                else:
                    role = "XAxisTitle"
            else:
                role = "PlotTitle"
            movement = "xy" if role in ("XAxisTitle", "XTickLabel") else "none"
            return role, _rid(region), movement, 0.7, [evidence], "x" if "X" in role else None, None
        if evidence in ("left_of_plot", "right_of_plot"):
            if rotated or record.get("role") == "axis_label":
                role = "YAxisTitle" if evidence == "left_of_plot" else "RightYAxisTitle"
                return role, _rid(region), "xy", 0.72, [evidence, "axis_title_evidence"], "y", None
            # Categorical row labels need no physical tick.  Horizontal text
            # immediately beside a data core is an axis label, not a title.
            return (
                "YTickLabel" if evidence == "left_of_plot" else "RightYTickLabel",
                _rid(region),
                "xy",
                0.65,
                [evidence, "adjacent_row_label"],
                "y",
                None,
            )
        return "Annotation", _rid(region), "none", 0.5, [evidence], None, None
    if record.get("anchor_kind") in ("tick-x", "tick-y"):
        axis = "x" if record["anchor_kind"] == "tick-x" else "y"
        role = "XTickLabel" if axis == "x" else "YTickLabel"
        return role, "unknown", "xy", 0.35, ["unowned_tick_anchor"], axis, None
    if record.get("role") == "axis_label":
        return (
            "XAxisTitle" if not rotated else "YAxisTitle",
            "unknown",
            "xy",
            0.35,
            ["unowned_axis_label"],
            None,
            None,
        )
    return "UnknownText", "unknown", "none", 0.2, ["no_supported_evidence"], None, None


def _heatmap_kind(region, grid):
    if grid["cells"] >= 6 and grid["rows"] >= 2 and grid["columns"] >= 2 and grid["coverage"] >= 0.25:
        return "Heatmap", 0.85
    if grid["cells"] >= 4 and grid["coverage"] >= 0.35:
        return "Heatmap", 0.7
    return None


def _bar_series(shapes, bounds):
    """Count horizontal or vertical filled bars with a shared baseline/edge."""
    width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
    if width <= 0 or height <= 0:
        return dict(horizontal=0, vertical=0)
    filled = [
        s
        for s in shapes
        if s["fill"] not in (None, (1, 1, 1))
        and _area(s["bounds"]) >= 0.002 * width * height
        and box(*s["bounds"]).buffer(0.5).intersects(box(*bounds))
    ]
    horizontal = [
        s
        for s in filled
        if s["bounds"][3] - s["bounds"][1] <= 0.22 * height
        and s["bounds"][2] - s["bounds"][0] >= 0.05 * width
    ]
    vertical = [
        s
        for s in filled
        if s["bounds"][2] - s["bounds"][0] <= 0.22 * width
        and s["bounds"][3] - s["bounds"][1] >= 0.05 * height
    ]
    return dict(
        horizontal=len({round(s["bounds"][1], 1) for s in horizontal if s["bounds"][1] >= bounds[1] - 1}),
        vertical=len({round(s["bounds"][0], 1) for s in vertical if s["bounds"][0] >= bounds[0] - 1}),
    )


def recover(svg, scene, result, pdf_bytes, config, overrides=None):
    """Build a semantic graph without requiring every object to classify."""
    import pymupdf

    overrides = overrides or {}
    graph = SceneGraph()
    width, height = result["final_size_pt"]
    page = [width, height]
    scale, offset = result["scale"], result["offset_pt"]
    graph.add(LayoutNode("figure", "Figure", bounds=[0, 0, width, height]))
    graph.add(
        LayoutNode(
            "unknown",
            "UnknownGroup",
            parent="figure",
            bounds=[0, 0, width, height],
            evidence=["Objects without sufficient evidence remain locked in place"],
        )
    )
    texts = result["texts"]
    x_ticks, y_ticks = _collect_ticks(texts, scale, offset)
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        pdf_page = doc[0]
        frames = _frames(page, pdf_page, scale, offset)
        ink = _ink(page, pdf_page, scale, offset)
    sizes = [t["size"] for t in x_ticks + y_ticks]
    size = _median(sizes, max(2.0, min(6.0, width / 80)))
    pad = max(2.0, 2.5 * size)
    candidates = []
    unclassified_frames = []
    for frame in frames:
        bounds = frame["bounds"]
        xs, left, right = _tick_support(bounds, x_ticks, y_ticks, pad)
        grid = _cell_grid(ink, bounds)
        bars = _bar_series(ink, bounds)
        image = "aligned_image" in frame["evidence"]
        kind, confidence = None, 0.0
        evidence = list(frame["evidence"])
        if len(xs) >= 2 and (len(left) >= 2 or len(right) >= 2):
            kind, confidence = "Plot", 0.95
            evidence.append("text_axis_sequences")
        elif (
            len(xs) >= 2
            and bars["horizontal"] >= 2
            and _area(bounds) >= 0.01 * page[0] * page[1]
        ):
            # Categorical horizontal bar charts commonly label rows inside the
            # bars and draw no left tick strokes.
            kind, confidence = "Plot", 0.85
            evidence.extend(["x_tick_sequence", "horizontal_bar_series"])
        elif (
            len(left) + len(right) >= 2
            and bars["vertical"] >= 2
            and _area(bounds) >= 0.01 * page[0] * page[1]
        ):
            kind, confidence = "Plot", 0.85
            evidence.extend(["y_tick_sequence", "vertical_bar_series"])
        elif len(xs) >= 2 or len(left) + len(right) >= 2:
            # Facets commonly share the missing axis with a sibling.
            kind, confidence = "Plot", 0.7
            evidence.append("partial_text_axis_sequences")
        elif image and (len(xs) >= 1 or len(left) + len(right) >= 1):
            kind, confidence = "Plot", 0.85
            evidence.append("image_with_axis")
        elif image:
            kind, confidence = "RasterPlot", 0.7
            evidence.append("aligned_raster_image")
        else:
            heatmap = _heatmap_kind(frame, grid)
            if heatmap and _area(bounds) >= 0.01 * page[0] * page[1]:
                kind, confidence = heatmap[0], heatmap[1]
                evidence.extend(["aligned_cell_grid", f"grid_{grid['rows']}x{grid['columns']}"])
            elif (
                (bars["horizontal"] >= 2 or bars["vertical"] >= 2)
                and _area(bounds) >= 0.01 * page[0] * page[1]
            ):
                kind, confidence = "CategoricalPlot", 0.7
                evidence.append("bar_series_without_axis_strokes")
        if (
            kind in ("Plot", "Heatmap", "RasterPlot", "CategoricalPlot")
            and _area(bounds) < 0.01 * page[0] * page[1]
            and not (len(xs) >= 2 and len(left) + len(right) >= 2)
        ):
            # A partial-axis fragment below 1% of the page is a bar/legend
            # slice, not a plot.  Tiny true axes retain both axis sequences.
            kind = None
        if os.environ.get("FIGURECLEAN_LAYOUT_DEBUG"):
            print(
                "V2 accept:", [round(v, 1) for v in bounds], "xs", len(xs), "left", len(left),
                "right", len(right), "bars", bars, "kind", kind, "evidence", evidence,
            )
        if kind is None:
            unclassified_frames.append(dict(bounds=bounds, evidence=evidence))
            continue
        candidates.append(
            dict(
                bounds=bounds,
                x_ticks=sorted(xs, key=lambda t: t["point"][0]),
                y_ticks=sorted(left + right, key=lambda t: t["point"][1]),
                evidence=evidence,
                confidence=confidence,
                kind=kind,
            )
        )
    for derived in _tick_regions(x_ticks, y_ticks, page, ink):
        candidates.append(
            dict(
                bounds=derived["bounds"],
                x_ticks=derived["x_ticks"],
                y_ticks=derived["y_ticks"],
                evidence=derived["evidence"],
                confidence=0.8,
                kind="Plot",
            )
        )
    # Independent aligned-cell grids (heatmaps without a frame).
    grid_cells = [
        s for s in ink if s["fill"] not in (None, (1, 1, 1)) and 0.2 <= _area(s["bounds"]) <= 0.02 * page[0] * page[1]
    ]
    if grid_cells:
        shapes = [box(*s["bounds"]) for s in grid_cells]
        tree = STRtree(shapes)
        seen = set()
        for i, shape in enumerate(shapes):
            if i in seen:
                continue
            component, todo = set(), [i]
            while todo:
                current = todo.pop()
                if current in seen or current in component:
                    continue
                component.add(current)
                for j in tree.query(shapes[current], predicate="intersects"):
                    if j not in component:
                        todo.append(int(j))
            seen |= component
            if len(component) < 6:
                continue
            boxes = [grid_cells[k]["bounds"] for k in component]
            bounds = [
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            ]
            grid = _cell_grid([grid_cells[k] for k in component], bounds)
            if _area(bounds) < 0.01 * page[0] * page[1]:
                continue
            if grid["rows"] >= 2 and grid["columns"] >= 2:
                # Markers and bars inside an already recovered plot are data,
                # not an independent heatmap.  This also prevents a cell-grid
                # view from disqualifying its own enclosing axes candidate.
                if any(_iou(bounds, c["bounds"]) > 0.5 for c in candidates):
                    continue
                candidates.append(
                    dict(
                        bounds=bounds,
                        x_ticks=[],
                        y_ticks=[],
                        evidence=["independent_cell_grid", f"grid_{grid['rows']}x{grid['columns']}"],
                        confidence=0.75,
                        kind="Heatmap",
                    )
                )
    candidates = _merge_regions(candidates)

    def tick_ids(candidate):
        ticks = candidate.get("x_ticks", []) + candidate.get("y_ticks", [])
        return {t["id"] for t in ticks if isinstance(t, dict) and "id" in t}

    if os.environ.get("FIGURECLEAN_LAYOUT_DEBUG"):
        print("V2 candidates:", [(c["bounds"], c["evidence"], c["kind"]) for c in candidates])
    # Cell fragments inside an already accepted heatmap are evidence for the
    # parent, not independent subplots.  A tick-derived rectangle inside a
    # frame is the frame's measured data core, not a second plot.
    filtered = []
    for candidate in sorted(candidates, key=lambda c: -_area(c["bounds"])):
        keep = True
        for outer in filtered:
            if _area(outer["bounds"]) <= _area(candidate["bounds"]):
                continue
            covered = _area(_intersection(outer["bounds"], candidate["bounds"])) / max(
                1e-6, _area(candidate["bounds"])
            )
            if covered < 0.85:
                continue
            if "independent_cell_grid" in candidate["evidence"]:
                keep = False
                break
            outer_has_axes = (
                "text_axis_sequences" in outer["evidence"]
                or "paired_tick_axes" in outer["evidence"]
                or outer.get("kind") in ("Plot", "Heatmap", "RasterPlot", "CategoricalPlot")
            )
            inner, outer_ticks = tick_ids(candidate), tick_ids(outer)
            independent_axes = bool(inner) and bool(outer_ticks) and not inner <= outer_ticks
            if outer_has_axes and not independent_axes:
                derived_union = (
                    "paired_tick_axes" in outer["evidence"]
                    and "paired_tick_axes" not in candidate["evidence"]
                )
                concrete_subplot = _area(candidate["bounds"]) >= 0.03 * _area(
                    outer["bounds"]
                ) and any(
                    evidence in candidate["evidence"]
                    for evidence in (
                        "framed_rectangle",
                        "text_axis_sequences",
                        "partial_text_axis_sequences",
                        "x_tick_sequence",
                        "y_tick_sequence",
                        "bar_series_without_axis_strokes",
                    )
                )
                if os.environ.get("FIGURECLEAN_LAYOUT_DEBUG"):
                    print(
                        "V2 suppress-check:", candidate["bounds"], outer["bounds"],
                        "covered", round(covered, 2), "derived", derived_union,
                        "concrete", concrete_subplot,
                    )
                if derived_union and concrete_subplot:
                    # The tick-pair rectangle spans several facet panels; it is
                    # a union, not the parent of the concrete frames.
                    continue
                # A raster tile or a sub-rectangle without independent axes is
                # data payload for the enclosing plot (facets, raster grids,
                # nested cell groups), not a second plot.
                for evidence in candidate["evidence"]:
                    if evidence not in outer["evidence"]:
                        outer["evidence"].append(evidence)
                if "paired_tick_axes" in candidate["evidence"]:
                    outer["core"] = candidate["bounds"]
                merged_x = {t["id"]: t for t in outer.get("x_ticks", []) if "id" in t}
                merged_y = {t["id"]: t for t in outer.get("y_ticks", []) if "id" in t}
                merged_x.update({t["id"]: t for t in candidate.get("x_ticks", []) if "id" in t})
                merged_y.update({t["id"]: t for t in candidate.get("y_ticks", []) if "id" in t})
                outer["x_ticks"] = list(merged_x.values())
                outer["y_ticks"] = list(merged_y.values())
                keep = False
                break
        if keep:
            filtered.append(candidate)
    if os.environ.get("FIGURECLEAN_LAYOUT_DEBUG"):
        print("V2 frames:", [(c["bounds"], c["evidence"]) for c in frames])
        print("V2 filtered:", [(c["bounds"], c["evidence"], c["kind"]) for c in filtered])
    # A tick-pair union containing multiple concrete axes is a facet grid, not
    # a plot.  Evaluate this after all concrete frames exist.
    concrete = [
        c
        for c in filtered
        if "paired_tick_axes" not in c["evidence"]
        and any(
            evidence in c["evidence"]
            for evidence in (
                "framed_rectangle",
                "text_axis_sequences",
                "partial_text_axis_sequences",
                "x_tick_sequence",
                "y_tick_sequence",
                "bar_series_without_axis_strokes",
            )
        )
    ]
    candidates = []
    for candidate in filtered:
        union = (
            "paired_tick_axes" in candidate["evidence"]
            and not any(
                evidence in candidate["evidence"]
                for evidence in ("framed_rectangle", "text_axis_sequences", "partial_text_axis_sequences")
            )
        )
        contained = [
            c
            for c in concrete
            if c is not candidate
            and _area(_intersection(c["bounds"], candidate["bounds"]))
            >= 0.85 * _area(c["bounds"])
        ]
        if union and len(contained) >= 1 and _area(contained[0]["bounds"]) < 0.9 * _area(
            candidate["bounds"]
        ):
            continue
        candidates.append(candidate)
    # Shared-axis facets may carry no text on an inner panel.  Promote equal,
    # aligned frame siblings of a recovered panel; this is a geometric grid
    # inference, never a fixed page grid.
    plot_like = [
        c
        for c in candidates
        if c["kind"] in ("Plot", "Heatmap", "RasterPlot", "CategoricalPlot")
    ]
    for frame in frames:
        bounds = frame["bounds"]
        if any(_iou(bounds, c["bounds"]) > 0.75 for c in candidates):
            continue
        width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
        siblings = [
            p
            for p in plot_like
            if abs((p["bounds"][2] - p["bounds"][0]) - width) <= 0.03 * width
            and abs((p["bounds"][3] - p["bounds"][1]) - height) <= 0.03 * height
            and (
                abs((p["bounds"][0] + p["bounds"][2]) - (bounds[0] + bounds[2])) <= 0.04 * width
                or abs((p["bounds"][1] + p["bounds"][3]) - (bounds[1] + bounds[3])) <= 0.04 * height
            )
        ]
        if len(siblings) >= 2 and _area(bounds) >= 0.01 * page[0] * page[1]:
            candidates.append(
                dict(
                    bounds=bounds,
                    x_ticks=[],
                    y_ticks=[],
                    evidence=list(frame["evidence"]) + ["aligned_facet_sibling"],
                    confidence=0.65,
                    kind="Plot",
                )
            )
            plot_like.append(candidates[-1])
    # A nested frame without its own tick text is an inset/legend candidate,
    # not a whole plot.  Require measured ink and a substantial area share of
    # the enclosing plot so clipping slivers and empty boxes never qualify.
    for frame in unclassified_frames:
        if _area(frame["bounds"]) < 0.01 * page[0] * page[1]:
            continue
        if any(_iou(frame["bounds"], c["bounds"]) > 0.5 for c in candidates):
            continue
        share = 0.0
        parent = None
        for plot in candidates:
            covered = _area(_intersection(plot["bounds"], frame["bounds"])) / max(
                1e-6, _area(frame["bounds"])
            )
            ratio = _area(frame["bounds"]) / max(1e-6, _area(plot["bounds"]))
            width_share = (frame["bounds"][2] - frame["bounds"][0]) / max(
                1e-6, plot["bounds"][2] - plot["bounds"][0]
            )
            height_share = (frame["bounds"][3] - frame["bounds"][1]) / max(
                1e-6, plot["bounds"][3] - plot["bounds"][1]
            )
            if (
                covered >= 0.85
                and 0.03 <= ratio <= 0.35
                and min(width_share, height_share) >= 0.12
                and (parent is None or _area(plot["bounds"]) < _area(parent["bounds"]))
            ):
                parent, share = plot, ratio
        if parent is None:
            continue
        ink_area = sum(
            _area(_intersection(s["bounds"], frame["bounds"]))
            for s in ink
        )
        if ink_area < 0.03 * _area(frame["bounds"]):
            continue
        candidates.append(
            dict(
                bounds=frame["bounds"],
                x_ticks=[],
                y_ticks=[],
                evidence=list(frame["evidence"]) + ["nested_frame_inside_plot"],
                confidence=0.55,
                kind="InsetPlot",
            )
        )
    # Prefer the smallest containing region for nested/inset structures.
    regions = []
    for index, candidate in enumerate(sorted(candidates, key=lambda c: -_area(c["bounds"]))):
        region = Region(
            id=f"region-{index + 1}",
            role=candidate["kind"],
            bounds=candidate["bounds"],
            original_bounds=_unmap(candidate["bounds"], scale, offset),
            confidence=candidate["confidence"],
            evidence=candidate["evidence"],
            x_ticks=candidate["x_ticks"],
            y_ticks=candidate["y_ticks"],
            metadata=dict(kind=candidate["kind"], core=candidate.get("core")),
        )
        regions.append(region)
    for region in regions:
        containers = [
            other
            for other in regions
            if other is not region
            and _area(other.bounds) > 1.05 * _area(region.bounds)
            and _iou(other.bounds, region.bounds) < 0.85
            and box(*other.bounds).buffer(0.01).covers(box(*region.bounds))
        ]
        if containers:
            parent = min(containers, key=lambda r: _area(r.bounds))
            region.parent = parent.id
            region.metadata["nested"] = True
            if region.role == "Plot":
                region.role = "InsetPlot"
    # A large rectangle containing several similar, non-overlapping panels is
    # a facet container, not a plot.  Keep the panels as explicit children.
    preliminary = [
        r for r in regions if r.role in ("Plot", "Heatmap", "RasterPlot", "CategoricalPlot", "InsetPlot")
    ]
    for outer in preliminary:
        children = [
            r
            for r in preliminary
            if r is not outer
            and _area(r.bounds) >= 0.05 * _area(outer.bounds)
            and _area(r.bounds) < 0.6 * _area(outer.bounds)
            and _area(_intersection(outer.bounds, r.bounds)) >= 0.85 * _area(r.bounds)
        ]
        if len(children) < 2:
            continue
        areas = sorted(_area(r.bounds) for r in children)
        if areas[-1] > 2.5 * areas[0]:
            continue
        overlapping = any(
            _area(_intersection(a.bounds, b.bounds)) > 0.1 * min(_area(a.bounds), _area(b.bounds))
            for i, a in enumerate(children)
            for b in children[i + 1 :]
        )
        if overlapping:
            continue
        outer.role = "FacetGrid"
        outer.metadata["kind"] = "FacetGrid"
        for child in children:
            child.parent = outer.id
            child.metadata["facet_panel"] = True
            if child.role == "InsetPlot":
                child.role = "Plot"
    legends = _legend_groups(ink, texts, page)
    plot_regions = [
        r for r in regions if r.role in ("Plot", "Heatmap", "RasterPlot", "CategoricalPlot", "InsetPlot")
    ]
    for index, legend in enumerate(legends):
        owner, _, _ = _nearest_region(
            dict(bbox_pt=legend["bounds"], sizes_pt=[size]), plot_regions
        ) if plot_regions else (None, 0, "")
        legend_region = Region(
            id=f"legend-{index + 1}",
            role="LegendGroup",
            bounds=legend["bounds"],
            original_bounds=_unmap(legend["bounds"], scale, offset),
            confidence=0.7,
            evidence=legend["evidence"],
            parent=owner.id if owner else "figure",
            metadata=dict(kind="LegendGroup", labels=legend["labels"]),
        )
        regions.append(legend_region)
    # Cross-region axes that bracket the page are shared decorations, not plots.
    for region in plot_regions:
        for tick_list, axis in ((region.x_ticks, "x"), (region.y_ticks, "y")):
            component = 0 if axis == "x" else 1
            positions = []
            for tick in tick_list:
                point = tick["point"] if isinstance(tick, dict) else tick
                if not isinstance(point, (list, tuple)) or len(point) != 2:
                    raise TypeError(f"Unsupported tick evidence: {tick!r}")
                positions.append(point[component])
            if len(positions) >= 2 and max(positions) - min(positions) > 0.8 * (
                page[0] if axis == "x" else page[1]
            ):
                region.metadata.setdefault("shared_axis", axis)
    for region in regions:
        graph.add(
            LayoutNode(
                region.id,
                region.role,
                parent=region.parent or "figure",
                original_bounds=region.original_bounds,
                bounds=region.bounds,
                scale_group=region.id if region.role != "LegendGroup" else None,
                scaling="uniform" if region.role != "LegendGroup" else "none",
                confidence=region.confidence,
                evidence=region.evidence,
                locked=region.role == "LegendGroup",
                metadata={**region.metadata, "kind": region.metadata.get("kind", region.role)},
            )
        )
        if region.role in ("Plot", "Heatmap", "RasterPlot", "CategoricalPlot", "InsetPlot"):
            graph.add(
                LayoutNode(
                    region.id + ":data",
                    "DataRegion",
                    parent=region.id,
                    original_bounds=region.original_bounds,
                    bounds=region.bounds,
                    scale_group=region.id,
                    scaling="uniform",
                    locked=True,
                    evidence=["recovered data rectangle"],
                    metadata=dict(kind="graphic"),
                )
            )
        if region.parent:
            graph.relations.append(Relation("contains", region.parent, region.id, "geometric containment"))
    legend_refs = [
        dict(id=f"legend-{i + 1}", bounds=g["bounds"], kind=g["kind"]) for i, g in enumerate(legends)
    ]
    assignments = {}
    for text in texts:
        role, parent, movement, confidence, evidence, axis, _ = _assign_text(
            text, plot_regions, legend_refs, "figure"
        )
        override = overrides.get(text["id"], {})
        role = override.get("role", role)
        parent = override.get("parent", parent)
        movement = override.get("movement", movement)
        if parent not in graph.nodes:
            graph.issues.append(
                dict(stage="association", id=text["id"], reason=f"Unknown semantic parent {parent}")
            )
            parent, movement, role = "unknown", "none", "UnknownText"
        if movement not in ("none", "x", "y", "xy"):
            raise ValueError("Unsupported semantic movement")
        if parent == "unknown" and not override:
            # Unclassified objects keep their original local relation.  Moving
            # them without a recovered owner would invent a relationship.
            movement = "none"
        locked = override.get("locked", movement == "none")
        node = graph.add(
            LayoutNode(
                text["id"],
                role,
                [text["id"]],
                parent,
                list(text.get("reference_bbox_pt") or text["bbox_pt"]),
                list(text["bbox_pt"]),
                list(text["anchor_pt"]),
                movement=movement,
                locked=locked,
                confidence=1.0 if override else confidence,
                evidence=["user override"] if override else evidence,
                metadata={"kind": "text", "text": text.get("text", ""), "axis": axis},
            )
        )
        assignments[text["id"]] = dict(
            role=role, panel=parent, movement=movement, confidence=confidence, evidence=evidence, axis=axis
        )
        if parent not in ("unknown", "figure"):
            kind = "anchored_to" if "TickLabel" in role else "attached_to"
            if parent in graph.nodes:
                graph.relations.append(Relation(kind, node.id, parent, ", ".join(evidence)))
    # Texts shared by several sibling panels (common axis titles, group titles)
    # are a decoration of their container, not an annotation of one panel.
    for text in texts:
        assignment = assignments[text["id"]]
        if assignment["panel"] != "unknown":
            continue
        b = text["bbox_pt"]
        size = _text_size(text)
        column = [
            r
            for r in plot_regions
            if min(r.bounds[2], b[2]) - max(r.bounds[0], b[0]) > 0.25 * max(1.0, b[2] - b[0])
        ]
        below = [r for r in column if r.bounds[3] <= b[1] + 0.5 * size]
        above = [r for r in column if r.bounds[1] >= b[3] - 0.5 * size]
        beside = [
            r
            for r in plot_regions
            if min(r.bounds[3], b[3]) - max(r.bounds[1], b[1]) > 0.25 * max(1.0, b[3] - b[1])
            and (b[2] <= r.bounds[0] + 0.5 * size or b[0] >= r.bounds[2] - 0.5 * size)
        ]
        parents = {r.parent for r in below + above + beside if r.parent}
        if os.environ.get("FIGURECLEAN_LAYOUT_DEBUG") == "shared":
            print(
                "V2 shared:", text["id"], text.get("text"), "below", [(r.id, r.bounds) for r in below],
                "above", [(r.id, r.bounds) for r in above], "beside", [(r.id, r.bounds) for r in beside],
                "parents", parents,
            )
        if len(below + above + beside) >= 2 and len(parents) == 1:
            parent = parents.pop()
            if parent not in graph.nodes:
                parent = "figure"
            if len(below) >= 2:
                role = "XAxisTitle"
            elif len(above) >= 2:
                role = "PlotTitle"
            elif len(beside) >= 2:
                role = "YAxisTitle"
            else:
                continue
            assignment.update(
                role=role,
                panel=parent,
                movement="none",
                confidence=0.6,
                evidence=["shared_across_sibling_panels"],
            )
            node = graph.nodes[text["id"]]
            node.role, node.parent, node.movement = role, parent, "none"
            node.locked = True
            node.evidence.append("shared_across_sibling_panels")
            if parent != "figure":
                graph.relations.append(
                    Relation("attached_to", node.id, parent, "shared across sibling panels")
                )
    # A shared axis/title may sit outside every child panel but still belong to
    # their facet container (for example a vertically centred shared y title).
    containers = [r for r in regions if r.role == "FacetGrid"]
    for text in texts:
        assignment = assignments[text["id"]]
        if assignment["panel"] != "unknown" or not containers:
            continue
        b = text["bbox_pt"]
        size = _text_size(text)
        for container in containers:
            r = container.bounds
            pad = 12 * size
            if not _intersects(b, [r[0] - pad, r[1] - pad, r[2] + pad, r[3] + pad]):
                continue
            if b[2] <= r[0] + 1.5 * size:
                role = "YAxisTitle"
            elif b[0] >= r[2] - 1.5 * size:
                role = "RightYAxisTitle"
            elif b[3] <= r[1] + 1.5 * size:
                role = "PlotTitle"
            elif b[1] >= r[3] - 1.5 * size:
                role = "XAxisTitle"
            else:
                continue
            assignment.update(
                role=role,
                panel=container.id,
                movement="none",
                confidence=0.55,
                evidence=["shared_decoration_of_facet_container"],
            )
            node = graph.nodes[text["id"]]
            node.role, node.parent, node.movement = role, container.id, "none"
            node.locked = True
            node.evidence.append("shared_decoration_of_facet_container")
            graph.relations.append(
                Relation("attached_to", node.id, container.id, "shared facet decoration")
            )
            break
    # A title/caption entirely outside every panel is figure-level decoration.
    # It remains locked; only its ownership changes from unknown to figure.
    plot_bounds = [r.bounds for r in plot_regions]
    if plot_bounds:
        top = min(b[1] for b in plot_bounds)
        bottom = max(b[3] for b in plot_bounds)
        left = min(b[0] for b in plot_bounds)
        right = max(b[2] for b in plot_bounds)
        for text in texts:
            assignment = assignments[text["id"]]
            if assignment["panel"] != "unknown":
                continue
            b = text["bbox_pt"]
            size = _text_size(text)
            outside = (
                b[3] <= top - 0.5 * size
                or b[1] >= bottom + 0.5 * size
                or b[2] <= left - 0.5 * size
                or b[0] >= right + 0.5 * size
            )
            if not outside:
                continue
            assignment.update(
                role="SharedDecoration",
                panel="figure",
                movement="none",
                confidence=0.4,
                evidence=["outside_all_panels"],
            )
            node = graph.nodes[text["id"]]
            node.role, node.parent, node.movement = "SharedDecoration", "figure", "none"
            node.locked = True
            node.evidence.append("outside_all_panels")
    # Attach painted objects by measured containment/overlap, never by center
    # proximity alone.  Unattached objects stay locked in UnknownGroup.
    root = etree.parse(str(svg)).getroot()
    ids = {node.get("id"): node for node in root.iter() if node.get("id")}
    group = ids.get("figureclean-uniform-scale")
    if group is None:
        graph.issues.append(dict(stage="association", reason="Missing normalized scene root"))
    else:
        for item in group:
            if etree.QName(item).localname == "text":
                continue
            ident = item.get("id")
            if not ident:
                graph.issues.append(dict(stage="association", reason="Painted object without stable ID"))
                continue
            bounds = visible_svg_bounds(item, ids)
            if not bounds:
                graph.issues.append(dict(stage="association", id=ident, reason="No visible bounds"))
                continue
            final_bounds = _map(bounds, scale, offset)
            owner, share = _graphic_owner(final_bounds, plot_regions, legends)
            override = overrides.get(ident, {})
            parent = override.get("parent", owner)
            if parent not in graph.nodes:
                graph.issues.append(
                    dict(stage="association", id=ident, reason=f"Unknown semantic parent {parent}")
                )
                parent = "unknown"
            graph.add(
                LayoutNode(
                    ident,
                    "DataObject" if parent not in ("unknown", "figure") else "UnknownGraphic",
                    [ident],
                    parent,
                    list(bounds),
                    final_bounds,
                    locked=override.get("locked", True),
                    scale_group=parent if parent not in ("unknown", "figure") else None,
                    scaling="uniform" if parent not in ("unknown", "figure") else "none",
                    confidence=share if parent not in ("unknown", "figure") else 0.0,
                    evidence=["measured containment or majority overlap"]
                    if parent not in ("unknown", "figure")
                    else ["ambiguous or shared footprint"],
                    metadata=dict(kind="graphic"),
                )
            )
            if parent not in ("unknown", "figure"):
                graph.relations.append(Relation("contains", parent, ident, "graphic ownership"))
    missing = set(overrides) - set(graph.nodes)
    if missing:
        raise ValueError(f"Unknown semantic object IDs: {sorted(missing)}")
    graph.validate()
    return graph, assignments, regions


def _graphic_owner(bounds, regions, legends):
    candidates = []
    shape = box(*bounds)
    for region in regions:
        target = box(*region.bounds)
        inter = shape.intersection(target).area
        if inter <= 0:
            continue
        coverage = inter / max(1e-6, shape.area)
        containment = inter / max(1e-6, target.area)
        if coverage >= 0.5:
            candidates.append((coverage, containment, region.id))
    for index, legend in enumerate(legends):
        target = box(*legend["bounds"])
        inter = shape.intersection(target).area
        if inter > 0 and inter / max(1e-6, shape.area) >= 0.5:
            candidates.append((inter / max(1e-6, shape.area), 0.0, f"legend-{index + 1}"))
    if not candidates:
        return "unknown", 0.0
    candidates.sort(reverse=True)
    if len(candidates) > 1:
        best = candidates[0]
        second = next((c for c in candidates[1:] if c[2] != best[2]), None)
        if second and second[0] > 0.75 * best[0]:
            return "unknown", 0.0
    return candidates[0][2], candidates[0][0]
