"""Apply explicitly authorized axis tick font reduction without moving anchors."""

from .backends.proof_geometry import PX


def shrink_axis_ticks(graph, texts, nodes, scale, offset, factors, result):
    changes = []
    for entry in graph:
        factor = factors.get((entry["panel"], entry["role"]), 1)
        if entry["role"] not in ("XTickLabel", "YTickLabel", "RightYTickLabel") or factor >= 1:
            continue
        text = texts[entry["id"]]
        origin = text["expected_origins_pt"][0]
        x, y = [(origin[i] - offset[i]) / scale * PX for i in (0, 1)]
        node = nodes[entry["id"]]
        node.set(
            "transform",
            f"matrix({factor},0,0,{factor},{x * (1 - factor)},{y * (1 - factor)}) "
            + node.get("transform", ""),
        )
        text["expected_origins_pt"] = [
            [origin[i] + (p[i] - origin[i]) * factor for i in (0, 1)] for p in text["expected_origins_pt"]
        ]
        text["bbox_pt"] = [
            origin[i % 2] + (v - origin[i % 2]) * factor for i, v in enumerate(text["bbox_pt"])
        ]
        for key in ("ink_offsets_pt", "glyph_ink_offsets_pt"):
            if key in text:
                text[key] = [[v * factor for v in b] for b in text[key]]
        old = text["final_body_size_pt"]
        text["final_body_size_pt"] *= factor
        text["sizes_pt"] = [v * factor for v in text["sizes_pt"]]
        text["intentional_change"] = True
        changes.append(dict(id=entry["id"], role=entry["role"], before_pt=old, after_pt=old * factor))
    result["axis_tick_font_adjustments"] = changes
    if changes:
        minimum = min(c["after_pt"] for c in changes)
        result.setdefault("warnings", []).append(
            f"Axis tick fonts automatically reduced to avoid overlap; minimum body size {minimum:.3f} pt."
            + (" Below the 5 pt threshold, as authorized; inspect readability." if minimum < 5 else "")
        )
