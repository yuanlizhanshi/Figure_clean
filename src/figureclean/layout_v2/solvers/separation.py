"""L1 minimum-displacement separation with preserved source ordering."""

import warnings

import numpy as np
from scipy.optimize import linprog
from scipy.optimize import OptimizeWarning


def solve(nodes, reference, page, *, max_shift, gap=0.1, direction="minimum"):
    ids = sorted(nodes)
    index = {name: i for i, name in enumerate(ids)}
    n = len(ids)
    rows, rhs = [], []
    bounds = []
    for ident in ids:
        node = nodes[ident]
        b = node.bounds
        for axis in (0, 1):
            permitted = not node.locked and ("xy"[axis] in node.movement)
            low, high = max(-max_shift, -b[axis]), min(max_shift, page[axis] - b[axis + 2])
            if not permitted:
                low = high = 0
            if low > high:
                return None
            bounds.append((low, high))
    # Two coordinates per node, followed by their absolute-value slacks.
    for i in range(2 * n):
        for sign in (-1, 1):
            row = np.zeros(4 * n)
            row[i], row[2 * n + i] = sign, -1
            rows.append(row)
            rhs.append(0)
    for ai, a in enumerate(ids):
        for b in ids[ai + 1 :]:
            ra, rb = reference[a], reference[b]
            options = []
            for axis in (0, 1):
                if ra[axis + 2] <= rb[axis] + 0.01:
                    options.append((axis, a, b))
                elif rb[axis + 2] <= ra[axis] + 0.01:
                    options.append((axis, b, a))
            # Existing overlaps are not rewritten into fabricated topology constraints.
            if not options:
                continue

            def cost(option):
                axis, left, right = option
                required = nodes[left].bounds[axis + 2] - nodes[right].bounds[axis] + gap
                movable = any(not nodes[k].locked and "xy"[axis] in nodes[k].movement for k in (left, right))
                return (
                    not movable and required > 0,
                    axis != (0 if direction == "x" else 1) if direction != "minimum" else False,
                    max(0, required),
                )

            axis, left, right = min(options, key=cost)
            row = np.zeros(4 * n)
            row[2 * index[left] + axis] = 1
            row[2 * index[right] + axis] = -1
            rows.append(row)
            rhs.append(nodes[right].bounds[axis] - nodes[left].bounds[axis + 2] - gap)
    objective = np.r_[np.zeros(2 * n), np.ones(2 * n)]
    # The bounded worker is intentionally limited to two cores; keep the
    # numerical solver single-threaded instead of saturating its CPU limit.
    # SciPy forwards this HiGHS option verbatim and warns once per call.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", OptimizeWarning)
        solution = linprog(
            objective,
            A_ub=np.array(rows),
            b_ub=rhs,
            bounds=bounds + [(0, None)] * (2 * n),
            method="highs",
            options={"threads": 1},
        )
    if not solution.success:
        return None
    return {ident: solution.x[2 * i : 2 * i + 2].tolist() for i, ident in enumerate(ids)}
