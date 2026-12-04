"""Conservative SI logical-group to original content-order glyph correspondence.

This adapter does not infer text groups. SI supplies their exact membership and
order. Repeated strings are resolved using SVG spatial anchors. Unsupported
noncontiguous source sequences are reported, never destructively guessed.
"""

import math
import re
from lxml import etree
from ..text.native_models import RichTextObject, RichTextRun


def match_logical_svg(svg, glyphs):
    root = etree.parse(str(svg))
    sequence = "".join(g.unicode_text for g in glyphs)
    used, objects, failures = set(), [], []
    for element in sorted(root.xpath('//*[local-name()="text"]'), key=lambda e: -len("".join(e.itertext()))):
        text = "".join(element.itertext())
        ident = element.get("id")
        # SI flattened transforms express CSS pixels; original PDF units are points.
        matrix = re.search(r"matrix\(([^)]+)\)", element.get("transform", ""))
        if matrix is None:
            failures.append(dict(id=ident, text=text, reason="unsupported SI transform"))
            continue
        a, b, c, d, e, f = map(float, re.split(r"[ ,]+", matrix[1].strip()))
        x, y = float(element.get("x", "0").split()[0]), float(element.get("y", "0").split()[0])
        anchor = ((a * x + c * y + e) * 0.75, (b * x + d * y + f) * 0.75)
        candidates = []
        start = 0
        while text and (start := sequence.find(text, start)) >= 0:
            group = glyphs[start : start + len(text)]
            if not any(g.id in used for g in group):
                distance = min(math.dist(anchor, g.origin) for g in group)
                candidates.append((distance, group))
            start += 1
        candidates.sort(key=lambda v: v[0])
        if (
            not candidates
            or candidates[0][0] > max(12, len(text) * 2)
            or (len(candidates) > 1 and candidates[1][0] - candidates[0][0] < 1)
        ):
            failures.append(
                dict(id=ident, text=text, reason="missing or ambiguous spatial/source-order mapping")
            )
            continue
        group = candidates[0][1]
        first = group[0]
        dx, dy = first.direction
        if any(abs(g.direction[0] - dx) + abs(g.direction[1] - dy) > 0.001 for g in group):
            failures.append(dict(id=ident, text=text, reason="inconsistent direction"))
            continue
        runs = []
        for g in group:
            shift = (g.origin[0] - first.origin[0]) * dy - (g.origin[1] - first.origin[1]) * dx
            runs.append(RichTextRun(g.unicode_text, g.font_name, g.font_size, shift, g.fill))
        objects.append(
            RichTextObject(
                ident,
                text,
                runs,
                first.origin,
                -math.degrees(math.atan2(dy, dx)),
                [g.origin for g in group],
                [g.id for g in group],
                [],
                first.clip_context,
                first.draw_order,
                1.0,
                group,
            )
        )
        used.update(g.id for g in group)
    return objects, failures
