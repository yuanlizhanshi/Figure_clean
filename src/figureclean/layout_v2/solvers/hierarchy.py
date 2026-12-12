"""Independent plot scales with explicit topology and shared-scale constraints."""

import math
import warnings

import numpy as np
from scipy.optimize import linprog
from scipy.optimize import OptimizeWarning


def allocate(plots, page, *, grow_height=False, max_height=None, area_retention=0.35, same_scale=()):
    """Lexicographically maximize retained data scale, then minimize displacement.

    Each plot supplies a reference data rectangle and measured decoration margins.
    This solver consumes evidenced structure; it does not infer scientific links.
    """
    names = sorted(plots)
    if not names:
        return None
    n = len(names)
    index = {name: i for i, name in enumerate(names)}
    # x, y, uniform scale, |dx|, |dy| per plot, followed by final height.
    count = n * 5 + 1
    inequalities, rhs, equalities, eqrhs, bounds = [], [], [], [], []

    def inequality(terms, value):
        row = np.zeros(count)
        for i, coefficient in terms.items():
            row[i] = coefficient
        inequalities.append(row)
        rhs.append(value)

    for ident in names:
        i = index[ident] * 5
        p = plots[ident]
        x, y, right, bottom = p["bounds"]
        w, h = right - x, bottom - y
        left, top, mr, mb = p["margins"]
        bounds.extend([(left, None), (top, None), (math.sqrt(area_retention), 1), (0, None), (0, None)])
        inequality({i: 1, i + 2: w}, page[0] - mr)
        inequality({i + 1: 1, i + 2: h, count - 1: -1}, -mb)
        for axis, old in ((0, x), (1, y)):
            inequality({i + axis: 1, i + 3 + axis: -1}, old)
            inequality({i + axis: -1, i + 3 + axis: -1}, -old)
        if p.get("locked"):
            for k, value in ((i, x), (i + 1, y), (i + 2, 1)):
                row = np.zeros(count)
                row[k] = 1
                equalities.append(row)
                eqrhs.append(value)
    for ai, a in enumerate(names):
        for b in names[ai + 1 :]:
            pa, pb = plots[a], plots[b]
            ba, bb = pa["bounds"], pb["bounds"]
            options = []
            for axis in (0, 1):
                if ba[axis + 2] <= bb[axis]:
                    options.append((axis, a, b, bb[axis] - ba[axis + 2]))
                elif bb[axis + 2] <= ba[axis]:
                    options.append((axis, b, a, ba[axis] - bb[axis + 2]))
            if not options:
                # Overlapping/inset structures need an explicit parent model, not arbitrary separation.
                return None
            axis, first, second, _ = min(options, key=lambda v: v[3])
            i, j = index[first] * 5, index[second] * 5
            p, q = plots[first], plots[second]
            width = p["bounds"][axis + 2] - p["bounds"][axis]
            gap = p["margins"][axis + 2] + q["margins"][axis]
            inequality({i + axis: 1, i + 2: width, j + axis: -1}, -gap)
    for a, b in same_scale:
        row = np.zeros(count)
        row[index[a] * 5 + 2], row[index[b] * 5 + 2] = 1, -1
        equalities.append(row)
        eqrhs.append(0)
    bounds.append((page[1], max_height if grow_height else page[1]))
    preserve = np.zeros(count)
    preserve[2 : 5 * n : 5] = -1
    move = np.zeros(count)
    move[3 : 5 * n : 5] = 1
    move[4 : 5 * n : 5] = 1
    height_objective = np.zeros(count)
    height_objective[-1] = 1
    answer = None
    stages = []
    for objective in (preserve, move, height_objective):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", OptimizeWarning)
            answer = linprog(
                objective,
                A_ub=np.array(inequalities),
                b_ub=rhs,
                A_eq=np.array(equalities) if equalities else None,
                b_eq=eqrhs or None,
                bounds=bounds,
                method="highs",
                options={"threads": 1},
            )
        if not answer.success:
            return None
        stages.append(float(answer.fun))
        inequalities.append(objective)
        rhs.append(float(answer.fun) + 1e-7)
    return dict(
        plots={
            name: dict(origin=answer.x[i * 5 : i * 5 + 2].tolist(), scale=float(answer.x[i * 5 + 2]))
            for i, name in enumerate(names)
        },
        height=float(answer.x[-1]),
        objectives=stages,
    )
