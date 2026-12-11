"""Spatial conflict components, including potential movement envelopes."""

from shapely.geometry import box
from shapely.strtree import STRtree


def components(bounds, links=()):
    """Return deterministic connected components without all-pairs enumeration."""
    names = sorted(bounds)
    if not names:
        return []
    shapes = [box(*bounds[n]) for n in names]
    tree = STRtree(shapes)
    adjacency = {n: set() for n in names}
    for i, shape in enumerate(shapes):
        for j in tree.query(shape, predicate="intersects"):
            if i != j:
                adjacency[names[i]].add(names[j])
    for a, b in links:
        if a in adjacency and b in adjacency:
            adjacency[a].add(b)
            adjacency[b].add(a)
    remaining = set(names)
    output = []
    while remaining:
        todo = [min(remaining)]
        found = set()
        while todo:
            n = todo.pop()
            if n in found:
                continue
            found.add(n)
            todo.extend(adjacency[n] - found)
        remaining -= found
        output.append(sorted(found))
    return output


def overlaps(bounds):
    names = sorted(bounds)
    if not names:
        return {}
    shapes = [box(*bounds[n]) for n in names]
    tree = STRtree(shapes)
    found = {}
    for i, shape in enumerate(shapes):
        for j in tree.query(shape, predicate="intersects"):
            if j <= i:
                continue
            area = shape.intersection(shapes[j]).area
            if area > 0:
                found[(names[i], names[j])] = area
    return found


def excess(reference, current, tolerance=0.01):
    before = overlaps(reference)
    return [
        dict(
            first=a,
            second=b,
            area=area,
            reference_area=before.get((a, b), 0),
            excess_area=area - before.get((a, b), 0),
        )
        for (a, b), area in overlaps(current).items()
        if area - before.get((a, b), 0) > tolerance
    ]
