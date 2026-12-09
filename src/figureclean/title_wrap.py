"""Wrap horizontal titles at existing whitespace without dropping characters."""

from .backends.proof_geometry import PX


def wrap_title(node, text, maximum_width, scale, gap):
    """Set explicit SVG line starts while preserving one rich text object."""
    content = text["text"]
    boxes = text.get("glyph_ink_offsets_pt")
    spans = list(node)
    if (
        not boxes
        or len(boxes) != len(content)
        or len(spans) != len(content)
        or any(len(span.text or "") != 1 for span in spans)
        or maximum_width <= 0
    ):
        return None
    if text["bbox_pt"][2] - text["bbox_pt"][0] <= maximum_width:
        return None
    breakpoints = [i + 1 for i, c in enumerate(content) if c.isspace()] + [len(content)]
    ranges, start = [], 0
    while start < len(content):
        choices = []
        for end in breakpoints:
            if end <= start:
                continue
            ink = [b for b in boxes[start:end] if b[2] > b[0] and b[3] > b[1]]
            width = max((b[2] for b in ink), default=0) - min((b[0] for b in ink), default=0)
            if width <= maximum_width:
                choices.append(end)
        if not choices:
            return None
        end = max(choices)
        ranges.append((start, end))
        start = end
    if len(ranges) < 2:
        return None
    origin = text["expected_origins_pt"][0]
    old_origins = [p[:] for p in text["expected_origins_pt"]]
    height = text["bbox_pt"][3] - text["bbox_pt"][1]
    leading = max(height + gap, 1.2 * max(text["sizes_pt"]))
    new_boxes = []
    for line, (start, end) in enumerate(ranges):
        dx = origin[0] - old_origins[start][0]
        dy = line * leading
        spans[start].set("x", "0")
        spans[start].set("y", f"{dy / scale * PX:.15g}")
        for i in range(start, end):
            text["expected_origins_pt"][i] = [old_origins[i][0] + dx, old_origins[i][1] + dy]
            new_boxes.append([boxes[i][0] + dx, boxes[i][1] + dy, boxes[i][2] + dx, boxes[i][3] + dy])
    ink = [b for b in new_boxes if b[2] > b[0] and b[3] > b[1]]
    text["glyph_ink_offsets_pt"] = new_boxes
    text["ink_offsets_pt"] = ink
    text["bbox_pt"] = [
        origin[i % 2] + (min(b[i] for b in ink) if i < 2 else max(b[i] for b in ink)) for i in range(4)
    ]
    text["intentional_change"] = True
    record = dict(
        id=text["id"],
        lines=[content[a:b] for a, b in ranges],
        maximum_width_pt=maximum_width,
        character_count=len(content),
        leading_pt=leading,
        characters_removed=0,
        font_sizes_changed=False,
    )
    text["title_wrap"] = record
    return record
