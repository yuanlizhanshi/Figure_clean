"""Reference-aware local annotation placement using SciPy/HiGHS.

Only explicitly associated annotations may move. Raster occupancy is a visual
soft cost, never a reconstruction of point coordinates or biological identity.
"""

from dataclasses import dataclass, field
import copy
import math
import time
import warnings

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import lil_matrix
from scipy.ndimage import gaussian_filter
from shapely.geometry import box, Point, LineString
from shapely.affinity import translate
from shapely.strtree import STRtree


@dataclass
class AnnotationConfig:
    mode: str = "smart"
    componentwise: bool = False
    locked: list = field(default_factory=list)
    panels: list = field(default_factory=list)
    protected_markers: list = field(default_factory=list)
    targets: dict = field(default_factory=dict)
    positions: dict = field(default_factory=dict)
    time_limit: float = 5.0
    max_labels: int = 60
    max_candidates: int = 25
    distance_multipliers: tuple = (0.5, 1.0, 2.0)
    area_tolerance_pt2: float = 0.01

    def __post_init__(self):
        if self.mode not in {"preserve", "smart", "full"}:
            raise ValueError("Annotation mode must be preserve, smart or full")
        if not math.isfinite(self.time_limit) or self.time_limit <= 0:
            raise ValueError("Annotation time limit must be positive")
        if type(self.max_candidates) is not int or type(self.max_labels) is not int:
            raise ValueError("Annotation candidate and label budgets must be integers")
        if not 1 <= self.max_candidates <= 65 or not 1 <= self.max_labels <= 200:
            raise ValueError("Annotation search exceeds supported bounds")
        if not isinstance(self.locked, list) or any(not isinstance(i, str) for i in self.locked):
            raise ValueError("Annotation locks must be text identifiers")
        for mapping in (self.targets, self.positions):
            if not isinstance(mapping, dict) or any(
                not isinstance(k, str) or len(v) != 2 or not all(math.isfinite(x) for x in v)
                for k, v in mapping.items()
            ):
                raise ValueError("Annotation coordinates must map text IDs to two finite numbers")
        for bounds in [*self.panels, *self.protected_markers]:
            if (
                len(bounds) != 4
                or not all(math.isfinite(v) for v in bounds)
                or bounds[2] <= bounds[0]
                or bounds[3] <= bounds[1]
            ):
                raise ValueError("Annotation regions must be nonempty finite rectangles")
        if any(not math.isfinite(x) or x <= 0 for x in self.distance_multipliers):
            raise ValueError("Candidate distances must be finite and positive")


class DensityMap:
    """Smoothed visual occupancy with constant-time rectangle integration."""

    def __init__(self, values, bounds):
        values = np.asarray(values, dtype=float)
        if values.ndim != 2 or not np.isfinite(values).all():
            raise ValueError("Density must be a finite two-dimensional array")
        self.shape = values.shape
        self.bounds = bounds
        self.integral = (
            np.pad(gaussian_filter(np.clip(values, 0, 1), 1), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
        )

    def cost(self, bounds):
        x0, y0, x1, y1 = self.bounds
        h, w = self.shape
        a, b, c, d = bounds
        a, c = sorted(np.clip(np.array([(a - x0) / (x1 - x0), (c - x0) / (x1 - x0)]) * w, 0, w).astype(int))
        b, d = sorted(np.clip(np.array([(b - y0) / (y1 - y0), (d - y0) / (y1 - y0)]) * h, 0, h).astype(int))
        s = self.integral
        return float((s[d, c] - s[b, c] - s[d, a] + s[b, a]) / max(1, (c - a) * (d - b)))


def overlap_report(reference, current, tolerance=0.01):
    """Compare objects in one physical coordinate system, including worsening."""
    rows = []
    ids = sorted(current)
    shapes = [reference[i].union(current[i]).envelope for i in ids]
    tree = STRtree(shapes)
    pairs = [
        (i, int(j))
        for i, shape in enumerate(shapes)
        for j in tree.query(shape, predicate="intersects")
        if int(j) > i
    ]
    for i, j in sorted(pairs):
        a, b = ids[i], ids[j]
        old = reference[a].intersection(reference[b]).area
        new = current[a].intersection(current[b]).area
        if max(old, new) <= tolerance:
            continue
        rows.append(
            dict(
                first=a,
                second=b,
                reference_area_pt2=old,
                area_pt2=new,
                excess_area_pt2=max(0, new - old),
                classification="new_text_overlap"
                if old <= tolerance and new > tolerance
                else "worsened_text_overlap"
                if new > old + tolerance
                else "original_text_overlap"
                if new > tolerance
                else "resolved",
            )
        )
    return rows


def boundary_endpoint(bounds, target):
    """Connect the fixed data-side endpoint to the nearest label boundary."""
    shape = box(*bounds)
    p = shape.boundary.interpolate(shape.boundary.project(Point(target)))
    return [p.x, p.y]


def leader_shape(record, bounds, delta=(0, 0)):
    """Measure actual line/Bezier ink with a 0.01 pt flattening tolerance."""
    if not record.get("target"):
        return None
    if record.get("pdf_items"):
        from fontTools.misc.bezierTools import splitCubicAtT

        segments = copy.deepcopy(record["pdf_items"])
        for segment in segments:
            for k in range(1, len(segment)):
                segment[k] = [segment[k][i] * record["data_scale"] + record["data_offset"][i] for i in (0, 1)]
        if math.hypot(*delta) > 1e-9:
            idx, point = (0, 1) if record["text_at_start"] else (-1, -1)
            endpoint = boundary_endpoint(bounds, record["target"])
            movement = np.array(endpoint) - segments[idx][point]
            segments[idx][point] = endpoint
            if segments[idx][0] == "c":
                control = 2 if record["text_at_start"] else -2
                segments[idx][control] = (np.array(segments[idx][control]) + movement).tolist()
        di, dp = (-1, -1) if record["text_at_start"] else (0, 1)
        segments[di][dp] = record["target"]
        points = [segments[0][1]]

        def flatten(curve, depth=0):
            line = LineString([curve[0], curve[-1]])
            if depth >= 12 or max(line.distance(Point(p)) for p in curve[1:3]) <= 0.01:
                return [curve[-1]]
            left, right = splitCubicAtT(*curve, 0.5)
            return flatten(left, depth + 1) + flatten(right, depth + 1)

        for segment in segments:
            points.extend(flatten(segment[1:]) if segment[0] == "c" else [segment[-1]])
        return LineString(points)
    if math.hypot(*delta) < 1e-9 and record.get("leader_points"):
        return LineString(record["leader_points"])
    points = copy.deepcopy(record.get("leader_points") or [record["target"], record["target"]])
    points[0] = boundary_endpoint(bounds, record["target"])
    return LineString(points)


def optimize_annotations(
    records, *, density=None, protected=(), structural=(), config=None, reference_aware=True
):
    """Choose exactly one candidate per label without changing any data object.

    Lexicographic solves prioritize excess text overlap, protected/leader
    interference, displacement, then raster background density. Failure is
    limited to this finite candidate set, never a continuous infeasibility claim.
    """
    config = config or AnnotationConfig()
    if config.componentwise:
        from .layout_v2.annotation import optimize

        return optimize(
            records,
            density=density,
            protected=protected,
            structural=structural,
            config=config,
            reference_aware=reference_aware,
        )
    started = time.monotonic()
    records = copy.deepcopy(records)
    if len({r["id"] for r in records}) != len(records):
        raise ValueError("Annotation identifiers must be unique")
    ref = {r["id"]: box(*r["reference_bbox"]) for r in records}
    current = {r["id"]: box(*r["bbox"]) for r in records}
    initial = overlap_report(ref, current, config.area_tolerance_pt2)
    active = {
        r[k] for r in initial if r["excess_area_pt2"] > config.area_tolerance_pt2 for k in ("first", "second")
    }
    for r in records:
        if not box(*r["panel_bounds"]).covers(current[r["id"]]):
            active.add(r["id"])
        if any(
            current[r["id"]].intersection(p).area
            > ref[r["id"]].intersection(p).area + config.area_tolerance_pt2
            for p in protected
        ):
            active.add(r["id"])
    # Font growth can newly cover another label's leader without touching its
    # text. Activate both owners, retaining unbound neighbors as locked context.
    for r in records:
        line = leader_shape(r, r["bbox"])
        if line is None:
            continue
        for other in records:
            if r["id"] == other["id"]:
                continue
            old = line.intersection(ref[other["id"]]).length
            new = line.intersection(current[other["id"]]).length
            if new > old + 0.01:
                active.update((r["id"], other["id"]))
    movable = {
        r["id"]
        for r in records
        if r.get("target") is not None and not r.get("locked") and r["id"] not in config.locked
    }
    if config.mode == "full":
        active = set(movable)
    if config.mode == "preserve":
        active.clear()
    active &= movable
    if len(active) > config.max_labels:
        active.clear()
        budget_reason = "Active annotation count exceeds configured budget; preserved"
    else:
        budget_reason = None
    # Include nearby movable neighbors only when their candidate neighborhoods
    # touch an active component. Unrelated components remain exactly fixed.
    reach = max(config.distance_multipliers, default=0)
    while active:
        extra = {
            r["id"]
            for r in records
            if r["id"] in movable - active
            and any(
                current[r["id"]].intersects(
                    current[a].buffer(reach * max(1, current[a].bounds[3] - current[a].bounds[1]))
                )
                for a in active
            )
        }
        if not extra or len(active | extra) > config.max_labels:
            break
        active |= extra
    candidates = []
    groups = []
    for r in records:
        shape = current[r["id"]]
        h = max(1, shape.bounds[3] - shape.bounds[1])
        shifts = [(0.0, 0.0)]
        if r["id"] in active:
            shifts += list(r.get("candidate_shifts", []))[:8]
            shifts += [
                (math.cos(k * math.pi / 4) * m * h, math.sin(k * math.pi / 4) * m * h)
                for m in config.distance_multipliers
                for k in range(8)
            ]
        indices = []
        for dx, dy in shifts[: config.max_candidates]:
            s = translate(shape, dx, dy)
            if (dx or dy or r["id"] in active) and not box(*r["panel_bounds"]).covers(s):
                continue
            # Do not accept a moved label outside its panel or across structural ink.
            if (dx or dy) and any(
                s.intersection(p).area > shape.intersection(p).area + config.area_tolerance_pt2
                for p in structural
            ):
                continue
            line = leader_shape(r, s.bounds, (dx, dy))
            interference = sum(
                max(0, s.intersection(p).area - ref[r["id"]].intersection(p).area) for p in protected
            )
            indices.append(len(candidates))
            candidates.append(
                dict(
                    id=r["id"],
                    shape=s,
                    delta=(dx, dy),
                    line=line,
                    interference=interference,
                    displacement=math.hypot(dx, dy),
                    density=density.cost(s.bounds) if density else 0,
                )
            )
        if not indices:
            from dataclasses import replace

            fallback = optimize_annotations(
                records,
                density=density,
                protected=protected,
                structural=structural,
                config=replace(config, mode="preserve"),
            )
            fallback["mode"] = config.mode
            fallback["finite_candidates_exhausted"] = r["id"]
            return fallback
        groups.append(indices)
    n = len(candidates)
    pairs = []
    for ai, aa in enumerate(groups):
        for bi in range(ai + 1, len(groups)):
            bb = groups[bi]
            if len(aa) == len(bb) == 1:
                continue
            if len(pairs) > 50000 or time.monotonic() - started > config.time_limit:
                from dataclasses import replace

                fallback = optimize_annotations(
                    records,
                    density=density,
                    protected=protected,
                    structural=structural,
                    config=replace(config, mode="preserve"),
                )
                fallback.update(
                    mode=config.mode,
                    budget_reason="Candidate graph budget exhausted; original positions retained",
                )
                fallback["seconds"] = time.monotonic() - started
                return fallback
            ra, rb = records[ai], records[bi]
            baseline = ref[ra["id"]].intersection(ref[rb["id"]]).area if reference_aware else 0.0
            base_la = leader_shape(ra, ref[ra["id"]].bounds)
            base_lb = leader_shape(rb, ref[rb["id"]].bounds)
            for a in aa:
                for b in bb:
                    ca, cb = candidates[a], candidates[b]
                    excess = max(
                        0, ca["shape"].intersection(cb["shape"]).area - baseline - config.area_tolerance_pt2
                    )
                    interference = 0.0
                    for la, s, base_l, base_s in (
                        (ca["line"], cb["shape"], base_la, ref[rb["id"]]),
                        (cb["line"], ca["shape"], base_lb, ref[ra["id"]]),
                    ):
                        if la is not None:
                            interference += max(
                                0,
                                la.intersection(s).length
                                - (base_l.intersection(base_s).length if base_l is not None else 0),
                            )
                    cross = bool(
                        ca["line"] is not None and cb["line"] is not None and ca["line"].crosses(cb["line"])
                    )
                    old_cross = bool(base_la is not None and base_lb is not None and base_la.crosses(base_lb))
                    if excess or interference or (cross and not old_cross):
                        pairs.append((a, b, excess, interference + float(cross and not old_cross)))
    total = n + len(pairs)
    mat = lil_matrix((len(groups) + len(pairs), total))
    lo = []
    hi = []
    for i, g in enumerate(groups):
        mat[i, g] = 1
        lo.append(1)
        hi.append(1)
    objectives = np.zeros((4, total))
    for i, c in enumerate(candidates):
        objectives[1, i] = c["interference"]
        objectives[2, i] = c["displacement"]
        objectives[3, i] = c["density"]
    for k, (a, b, excess, interference) in enumerate(pairs):
        row = len(groups) + k
        mat[row, a] = 1
        mat[row, b] = 1
        mat[row, n + k] = -1
        lo.append(-np.inf)
        hi.append(1)
        objectives[0, n + k] = excess
        objectives[1, n + k] = interference
    constraints = [LinearConstraint(mat.tocsc(), lo, hi)]
    solutions = []
    chosen = None
    for objective in objectives:
        remaining = config.time_limit - (time.monotonic() - started)
        if remaining <= 0:
            break
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            res = milp(
                objective,
                integrality=np.ones(total),
                bounds=Bounds(np.zeros(total), np.ones(total)),
                constraints=constraints,
                options={"time_limit": remaining, "mip_rel_gap": 0.0, "threads": 1},
            )
        solutions.append(
            dict(
                status=int(res.status),
                message=str(res.message),
                objective=float(res.fun) if res.fun is not None else None,
            )
        )
        if res.x is None:
            break
        chosen = res.x
        if res.status != 0:
            break
        constraints.append(LinearConstraint(objective, -np.inf, float(objective @ chosen) + 1e-7))
    selected = []
    for group in groups:
        selected.append(
            candidates[max(group, key=lambda i: chosen[i])] if chosen is not None else candidates[group[0]]
        )
    final = {c["id"]: c["shape"] for c in selected}
    conflicts = overlap_report(ref, final, config.area_tolerance_pt2)
    moves = {c["id"]: list(c["delta"]) for c in selected}
    overflow = [r["id"] for r in records if not box(*r["panel_bounds"]).covers(final[r["id"]])]
    return dict(
        mode=config.mode,
        moves=moves,
        active_ids=sorted(active),
        before=initial,
        after=conflicts,
        before_excess_area_pt2=sum(x["excess_area_pt2"] for x in initial),
        after_excess_area_pt2=sum(x["excess_area_pt2"] for x in conflicts),
        remaining_new_or_worsened=sum(x["excess_area_pt2"] > config.area_tolerance_pt2 for x in conflicts),
        mean_displacement_pt=float(np.mean([c["displacement"] for c in selected])) if selected else 0,
        max_displacement_pt=max([c["displacement"] for c in selected] + [0]),
        labels_retained=len(selected),
        label_count=len(records),
        data_endpoint_error_pt=0.0,
        overflow=overflow,
        solver=solutions,
        budget_reason=budget_reason,
        continuous_infeasibility_proven=False,
        seconds=time.monotonic() - started,
        final_boxes={c["id"]: list(c["shape"].bounds) for c in selected},
    )
