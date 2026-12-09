"""Reflow evidenced right-side legend rows without changing data geometry."""

from .backends.proof_geometry import PX


def space_legend_rows(graph, texts, graphics, nodes, scale, gap):
    rows = [g for g in graph if g.get("shared_region") == "right"]
    rows.sort(key=lambda g: (g["original_bbox"][1], g["original_bbox"][0]))
    if not rows:
        return []
    # Multiple text columns require a richer row model; do not reorder them.
    if any(a["original_bbox"][3] > b["original_bbox"][1] for a, b in zip(rows, rows[1:])):
        return []
    changes, bottom = [], None
    for row in rows:
        text = texts[row["id"]]
        b = text["bbox_pt"]
        dy = max(0, bottom + gap - b[1]) if bottom is not None else 0
        if dy:
            node = nodes[row["id"]]
            node.set("transform", f"translate(0,{dy / scale * PX:.15g}) " + node.get("transform", ""))
            text["expected_origins_pt"] = [[x, y + dy] for x, y in text["expected_origins_pt"]]
            text["bbox_pt"] = [b[0], b[1] + dy, b[2], b[3] + dy]
            text["anchor_pt"][1] += dy
            text["legend_row_shift_pt"] = text.get("legend_row_shift_pt", 0) + dy
            text["intentional_change"] = True
            changes.append(dict(id=row["id"], shift_y_pt=dy))
        bottom = text["bbox_pt"][3]
    for graphic in graphics:
        if graphic.get("shared_region") != "right":
            continue
        b = graphic["bounds"]
        cy = (b[1] + b[3]) / 2
        matches = []
        for row in rows:
            t = row["original_bbox"]
            h = t[3] - t[1]
            if t[1] - 1 <= cy <= t[3] + 1 and b[2] <= t[0] + 1 and t[0] - b[2] <= 4 * max(h, 1):
                matches.append(row)
        if len(matches) == 1:
            graphic["legend_row_shift_pt"] = texts[matches[0]["id"]].get("legend_row_shift_pt", 0)
            graphic["legend_text_id"] = matches[0]["id"]
    return changes
