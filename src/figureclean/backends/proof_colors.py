"""Preserve numeric RGB precision across the pinned writer's CSS parser."""

from pathlib import Path
import re

from lxml import etree
from .proof_geometry import properties, set_properties


def prepare_writer_colors(source, target):
    """Use CSS Color 4 only at the PROOF boundary, after legacy SVG queries."""
    root = etree.parse(str(source))
    changes = []
    for node in root.iter():
        if not isinstance(node.tag, str):
            continue
        for paint in ("fill", "stroke"):
            value = properties(node).get(paint, "none")
            if value == "none":
                continue
            recorded = node.get("data-figureclean-" + paint + "-rgb")
            if recorded:
                channels = [float(v) for v in recorded.split()]
            else:
                match = re.fullmatch(r"rgb\(([^)]+)\)", value)
                if not match:
                    continue
                parts = [v.strip() for v in match[1].split(",")]
                if len(parts) != 3:
                    continue
                channels = [float(v[:-1]) / 100 if v.endswith("%") else float(v) / 255 for v in parts]
            if len(channels) != 3 or not all(0 <= v <= 1 for v in channels):
                raise ValueError("Invalid explicit RGB channels at writer boundary")
            set_properties(node, **{paint: "color(srgb " + " ".join(f"{v:.12g}" for v in channels) + ")"})
            changes.append(
                dict(kind="writer_rgb_precision_preserved", id=node.get("id"), paint=paint, rgb=channels)
            )
    Path(target).write_bytes(etree.tostring(root, xml_declaration=True, encoding="utf-8"))
    return changes
