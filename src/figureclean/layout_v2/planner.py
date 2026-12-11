"""Local repair planning with bounded height growth and no implicit width change."""

from .collision_graph import components, excess


def plan(graph, page, max_shift):
    texts = {i: n for i, n in graph.nodes.items() if n.metadata.get("kind") == "text"}
    reference = {i: n.original_bounds for i, n in texts.items()}
    current = {i: n.bounds for i, n in texts.items()}
    active = {c[k] for c in excess(reference, current) for k in ("first", "second")}
    active |= {i for i, b in current.items() if b[0] < 0 or b[1] < 0 or b[2] > page[0] or b[3] > page[1]}
    envelopes = {}
    for i, node in texts.items():
        dx = max_shift if not node.locked and "x" in node.movement else 0
        dy = max_shift if not node.locked and "y" in node.movement else 0
        a, b, c, d = node.bounds
        envelopes[i] = [a - dx, b - dy, c + dx, d + dy]
    return [group for group in components(envelopes) if active.intersection(group)]
