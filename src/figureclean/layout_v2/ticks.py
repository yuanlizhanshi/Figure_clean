"""Best-effort, axis-uniform tick font reduction.

Ticks are the only text allowed to shrink for layout reasons.  The preferred
size is applied by typography first; this module only reduces it when the same
axis has overlapping labels, never below the configured lower bound.  Tick
positions, data mapping and character content are unchanged.
"""

from __future__ import annotations

import re
from pathlib import Path

from lxml import etree

from ..backends.proof_geometry import PX
from .collision_graph import overlaps

SIZE_PROPERTIES = ("font-size", "baseline-shift", "letter-spacing")
NUMBER = re.compile(r"(-?\d*\.?\d+(?:[eE][-+]?\d+)?)(px|pt|em|%)?$")


def _scale_style(style, factor):
    parts = []
    for declaration in (style or "").split(";"):
        if ":" not in declaration:
            parts.append(declaration)
            continue
        key, value = declaration.split(":", 1)
        if key.strip() in SIZE_PROPERTIES:
            match = NUMBER.fullmatch(value.strip())
            if match:
                value = f"{float(match.group(1)) * factor:.15g}{match.group(2) or ''}"
        parts.append(f"{key}:{value}")
    return ";".join(parts)


def _apply_factor(source, ids, factors, translations=None, local_offset=None):
    root = etree.fromstring(source)
    elements = {node.get("id"): node for node in root.iter() if node.get("id")}
    translations = translations or {}
    local_offset = local_offset or {}
    for ident in ids:
        node = elements.get(ident)
        if node is None:
            continue
        factor = factors.get(ident, 1.0)
        if abs(factor - 1) > 1e-9:
            for item in (node, *[child for child in node.iter() if child is not node]):
                style = item.get("style")
                if style:
                    item.set("style", _scale_style(style, factor))
                for name in SIZE_PROPERTIES:
                    if item.get(name):
                        match = NUMBER.fullmatch(item.get(name).strip())
                        if match:
                            item.set(
                                name,
                                f"{float(match.group(1)) * factor:.15g}{match.group(2) or ''}",
                            )
        dx = local_offset.get(ident, 0.0)
        if abs(dx) > 1e-12:
            node.set(
                "transform",
                f"translate({dx:.15g},0) " + node.get("transform", ""),
            )
    return etree.tostring(root)


def _anchor_kind(text, axis):
    kind = text.get("anchor_kind")
    if kind in ("center-baseline", "right", "left"):
        return kind
    return "center-baseline" if axis == "x" else "right"


def _body_size(text):
    value = text.get("final_body_size_pt")
    if value:
        return float(value)
    sizes = [size for size in text.get("sizes_pt", []) if size]
    return max(sizes) if sizes else 0.0


def _group_key(node):
    role = node.role
    if role == "XTickLabel":
        axis = "x"
    elif role in ("YTickLabel", "RightYTickLabel"):
        axis = "y"
    else:
        return None
    return (node.parent, axis)


def _overlap_pairs(bounds, ids, tolerance=0.01):
    subset = {ident: bounds[ident] for ident in ids if ident in bounds}
    found = overlaps(subset)
    return [pair for pair, area in found.items() if area > tolerance]


def _required_size(pair, bounds, axis, actual_pt):
    first, second = pair
    a, b = bounds[first], bounds[second]
    if axis == "x":
        available = abs((a[0] + a[2]) - (b[0] + b[2])) / 2
        extent = (a[2] - a[0]) + (b[2] - b[0])
    else:
        available = abs((a[1] + a[3]) - (b[1] + b[3])) / 2
        extent = (a[3] - a[1]) + (b[3] - b[1])
    if extent <= 0:
        return 0.0
    return max(0.0, actual_pt * available / extent)


def _estimate_required(pairs, bounds, axis, actual_pt):
    estimates = [_required_size(pair, bounds, axis, actual_pt) for pair in pairs]
    return min(estimates, default=0.0)


def reduce_tick_fonts(
    svg, result, graph, measure, runtime, bounds, tolerance=0.01, max_measurements=24
):
    """Return a report; modify the SVG and result only for accepted reductions."""
    source = Path(svg).read_bytes()
    typography = (result.get("configs") or {}).get("typography") or {}
    allow = bool(typography.get("allow_tick_font_reduction", False))
    minimum = typography.get("min_tick_font_size_pt")
    texts = {text["id"]: text for text in result["texts"]}
    groups = {}
    for node in graph.nodes.values():
        if node.metadata.get("kind") != "text":
            continue
        key = _group_key(node)
        if key is not None and key[0] not in (None, "unknown", "figure"):
            groups.setdefault(key, []).append(node.id)
    report = dict(changed=False, groups=[], warnings=[], conflicts_before=0, conflicts_after=0)
    current = source
    all_ids = [ident for ident in texts if ident in bounds]
    before_all = _overlap_pairs(bounds, all_ids, tolerance)
    report["conflicts_before"] = len(before_all)
    group_bounds = dict(bounds)
    measurements = 0
    temp = Path(str(svg) + ".ticks.svg")
    try:
        for (parent, axis), ids in sorted(groups.items()):
            ids = sorted(ident for ident in ids if ident in texts and ident in bounds)
            if len(ids) < 2:
                continue
            for ident in ids:
                # Keep the typography/compliance contract explicit: these are
                # axis ticks even when role inference originally abstained.
                texts[ident]["role"] = "tick_label"
                texts[ident]["tick_axis"] = axis
            initial_pairs = _overlap_pairs(group_bounds, ids, tolerance)
            sizes = [_body_size(texts[ident]) for ident in ids]
            preferred = max(sizes)
            lower = float(minimum) if minimum is not None else preferred
            record = dict(
                parent=parent,
                axis=axis,
                ids=ids,
                preferred_pt=preferred,
                minimum_pt=lower,
                final_pt=preferred,
                overlaps_before=len(initial_pairs),
                overlaps_after=len(initial_pairs),
                required_pt=None,
                status="unchanged",
            )
            if not initial_pairs:
                report["groups"].append(record)
                continue
            if not allow:
                required = _estimate_required(initial_pairs, group_bounds, axis, preferred)
                record.update(
                    status="reduction_disabled",
                    required_pt=required,
                    warning=(
                        f"{axis.upper()}-axis tick labels overlap at {preferred:.2f} pt in {parent}; "
                        f"approximately {required:.2f} pt would avoid overlap, but tick-font reduction "
                        "is not authorized."
                    ),
                )
                report["warnings"].append(record["warning"])
                report["groups"].append(record)
                continue
            if minimum is None or lower >= preferred - 1e-6:
                required = _estimate_required(initial_pairs, group_bounds, axis, preferred)
                if minimum is None:
                    detail = "no lower bound is configured; keeping the preferred size"
                else:
                    detail = (
                        f"the configured minimum is {lower:.2f} pt; keeping that minimum and "
                        "continuing export"
                    )
                record.update(
                    status="at_minimum",
                    required_pt=required,
                    warning=(
                        f"{axis.upper()}-axis tick labels overlap at {preferred:.2f} pt in {parent}; "
                        f"approximately {required:.2f} pt would be required; {detail}."
                    ),
                )
                report["warnings"].append(record["warning"])
                report["groups"].append(record)
                continue
            rotated = [
                ident
                for ident in ids
                if (group_bounds[ident][3] - group_bounds[ident][1])
                > 1.5 * (group_bounds[ident][2] - group_bounds[ident][0])
                and (group_bounds[ident][3] - group_bounds[ident][1]) > 2 * _body_size(texts[ident])
            ]
            if rotated:
                record.update(
                    status="rotated_skipped",
                    warning=(
                        f"{axis.upper()}-axis rotated tick labels overlap in {parent}; preserving their "
                        "text-anchor geometry instead of changing alignment."
                    ),
                )
                report["warnings"].append(record["warning"])
                report["groups"].append(record)
                continue

            scale = float(result.get("scale") or 1.0)

            def try_size(target):
                nonlocal measurements
                factors = {
                    ident: target / _body_size(texts[ident])
                    for ident in ids
                    if _body_size(texts[ident]) > 0
                }
                measurements += 2
                # First pass measures the smaller advance width; second pass
                # restores the tick anchor (center or right edge), preserving
                # the label-to-tick association.
                temp.write_bytes(_apply_factor(current, ids, factors))
                first = measure(temp, runtime)
                translations, local_offset = {}, {}
                for ident in ids:
                    old = group_bounds[ident]
                    new = first["bounds"][ident]
                    kind = _anchor_kind(texts[ident], axis)
                    if kind == "center-baseline":
                        shift = ((old[0] + old[2]) - (new[0] + new[2])) / 2
                    elif kind == "right":
                        shift = old[2] - new[2]
                    else:
                        shift = 0.0
                    translations[ident] = shift
                    local_offset[ident] = shift / scale * PX
                patched = _apply_factor(current, ids, factors, local_offset=local_offset)
                temp.write_bytes(patched)
                observed = measure(temp, runtime)
                merged = dict(group_bounds)
                merged.update(
                    {ident: observed["bounds"][ident] for ident in ids if ident in observed["bounds"]}
                )
                return (
                    factors,
                    observed,
                    merged,
                    _overlap_pairs(merged, ids, tolerance),
                    translations,
                    local_offset,
                )

            if measurements >= max_measurements:
                record.update(
                    status="budget_skipped",
                    warning=(
                        f"{axis.upper()}-axis tick labels overlap in {parent}; the bounded tick "
                        "measurement budget was exhausted before this axis could be adjusted."
                    ),
                )
                report["warnings"].append(record["warning"])
                report["groups"].append(record)
                continue
            # Estimate the uniform size directly from the measured center
            # distance and extents, then verify once.  This avoids a binary
            # search with repeated external measurements per axis.
            required = _estimate_required(initial_pairs, group_bounds, axis, preferred)
            if 0 < required < preferred:
                target = max(lower, required * 0.98)
            else:
                target = lower
            factors, observed, merged, pairs, translations, local_offset = try_size(target)
            best = (target, factors, observed, merged, translations, local_offset)
            if pairs and target > lower + 0.05 and measurements < max_measurements:
                required_next = _estimate_required(pairs, merged, axis, target)
                target_next = max(lower, min(target - 0.05, required_next * 0.98))
                if target_next < target - 0.02:
                    candidate = try_size(target_next)
                    if len(candidate[3]) <= len(pairs):
                        best = (
                            target_next,
                            candidate[0],
                            candidate[1],
                            candidate[2],
                            candidate[4],
                            candidate[5],
                        )
            target, factors, observed, merged, translations, local_offset = best
            all_after = _overlap_pairs(merged, all_ids, tolerance)
            new_pairs = set(all_after) - set(before_all)
            if new_pairs:
                record.update(status="rejected_new_conflict")
                report["groups"].append(record)
                continue
            current = _apply_factor(current, ids, factors, local_offset=local_offset)
            for ident in ids:
                text = texts[ident]
                text["sizes_pt"] = [value * factors[ident] for value in text.get("sizes_pt", [])]
                text["final_body_size_pt"] = _body_size(text) * factors[ident]
                text["glyph_ink_offsets_pt"] = [
                    [value * factors[ident] for value in offsets]
                    for offsets in text.get("glyph_ink_offsets_pt", [])
                ]
                text["ink_offsets_pt"] = [
                    [value * factors[ident] for value in offsets]
                    for offsets in text.get("ink_offsets_pt", [])
                ]
                origins = text.get("expected_origins_pt") or []
                base = origins[0] if origins else (text.get("anchor_pt") or [0, 0])
                text["expected_origins_pt"] = [
                    [
                        base[0] + (point[0] - base[0]) * factors[ident] + translations[ident],
                        base[1] + (point[1] - base[1]) * factors[ident],
                    ]
                    for point in origins
                ]
                text["bbox_pt"] = list(observed["bounds"][ident])
                text["intentional_change"] = True
                graph.nodes[ident].bounds = list(observed["bounds"][ident])
                graph.nodes[ident].metadata["tick_font_size_pt"] = target
                group_bounds[ident] = list(observed["bounds"][ident])
            remaining = _overlap_pairs(group_bounds, ids, tolerance)
            record.update(
                final_pt=target,
                overlaps_after=len(remaining),
                status="reduced" if not remaining else "reduced_with_residual",
            )
            if remaining:
                required = _estimate_required(remaining, group_bounds, axis, target)
                record.update(
                    required_pt=required,
                    warning=(
                        f"{axis.upper()}-axis tick labels still overlap at the configured minimum of "
                        f"{target:.2f} pt in {parent}; approximately {required:.2f} pt is required. "
                        "Keeping the minimum and continuing export."
                    ),
                )
                report["warnings"].append(record["warning"])
            report["groups"].append(record)
            report["changed"] = True
            before_all = all_after
        if report["changed"]:
            Path(svg).write_bytes(current)
            observed_final = measure(svg, runtime)
            merged_final = {
                ident: observed_final["bounds"][ident]
                for ident in all_ids
                if ident in observed_final["bounds"]
            }
            for ident in all_ids:
                if ident in observed_final["bounds"]:
                    texts[ident]["bbox_pt"] = list(observed_final["bounds"][ident])
                    graph.nodes[ident].bounds = list(observed_final["bounds"][ident])
            report["bounds"] = merged_final
            report["conflicts_after"] = len(_overlap_pairs(merged_final, all_ids, tolerance))
        else:
            report["bounds"] = group_bounds
            report["conflicts_after"] = report["conflicts_before"]
    finally:
        temp.unlink(missing_ok=True)
    return report
