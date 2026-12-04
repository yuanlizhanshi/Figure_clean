"""Order-independent, style-constrained glyph correspondence with ambiguity reporting."""

from collections import defaultdict
import numpy as np
from scipy.optimize import linear_sum_assignment


def match_glyphs(before, after, max_distance=0.5):
    buckets = defaultdict(lambda: [[], []])
    for side, values in enumerate((before, after)):
        for g in values:
            key = (g.page, g.unicode_text, g.font_name, round(g.font_size, 2), g.direction, g.fill)
            buckets[key][side].append(g)
    matches = []
    unmatched = []
    ambiguous = []
    for key, (a, b) in buckets.items():
        if not a or not b:
            unmatched.extend([g.id for g in a])
            continue
        distances = np.linalg.norm(
            np.array([g.origin for g in a])[:, None, :] - np.array([g.origin for g in b])[None, :, :], axis=2
        )
        rows, cols = linear_sum_assignment(distances)
        selected = set()
        for i, j in zip(rows, cols):
            selected.add(int(i))
            distance = float(distances[i, j])
            alternatives = np.delete(distances[i], j)
            competing = np.delete(distances[:, j], i)
            uncertain = (len(alternatives) > 0 and float(alternatives.min()) - distance < 0.005) or (
                len(competing) > 0 and float(competing.min()) - distance < 0.005
            )
            if distance > max_distance:
                unmatched.append(a[i].id)
            elif uncertain:
                ambiguous.append(dict(before=a[i].id, after=b[j].id, distance=distance))
            else:
                matches.append(
                    dict(
                        before=a[i].id,
                        after=b[j].id,
                        distance=distance,
                        confidence="unique_spatial_assignment",
                    )
                )
        unmatched.extend(a[i].id for i in range(len(a)) if i not in selected)
    values = [m["distance"] for m in matches]
    return dict(
        matches=matches,
        unmatched=unmatched,
        ambiguous=ambiguous,
        before_count=len(before),
        after_count=len(after),
        mean=float(np.mean(values)) if values else None,
        p95=float(np.percentile(values, 95)) if values else None,
        maximum=max(values, default=None),
        complete=len(matches) == len(before) == len(after),
    )
